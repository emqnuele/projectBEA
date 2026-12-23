"""The rented transcribers, against a real http server: what breaks here is the wire."""

import json
import threading
from email import message_from_bytes
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qsl, urlsplit

import pytest

from src.core.config import BrainConfig
from src.modules.STT.hosted_stt import SERVICES, HostedSTT, Service

KEYS = {"openai": "openai_key", "deepgram": "deepgram_key", "elevenlabs": "elevenlabs_key",
        "mistral": "mistral_key"}
DEEPGRAM = {"results": {"channels": [{"alternatives": [
    {"transcript": "ciao", "languages": ["it"]}]}]}}


class Server:
    def __init__(self, answer, status=200):
        self.seen: list = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args):
                pass

            def do_POST(self):
                body = self.rfile.read(int(self.headers["Content-Length"]))
                outer.seen.append((self.path, dict(self.headers), body))
                out = json.dumps(answer).encode()
                self.send_response(status)
                self.send_header("Content-Length", str(len(out)))
                self.end_headers()
                self.wfile.write(out)

        self.http = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.http.server_port}"
        threading.Thread(target=self.http.serve_forever, daemon=True).start()


@pytest.fixture
def ask(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    clip = tmp_path / "turn.wav"
    clip.write_bytes(b"RIFFaudio")
    servers = []

    def go(name, answer, status=200, language="auto", words=()):
        server = Server(answer, status)
        servers.append(server)
        config = BrainConfig()
        config.stt_model, config.stt_language = "", language
        setattr(config, KEYS[name], "k-123")
        row = SERVICES[name]
        hers = HostedSTT(config, name, Service(server.url, row.path, row.headers, row.request, row.read))
        hers.know(words)
        return hers, hers.transcribe(str(clip)), server.seen

    yield go
    for server in servers:
        server.http.shutdown()
        server.http.server_close()


def fields(headers, body):
    """The multipart form, as (name, value) pairs in order."""
    message = message_from_bytes(b"Content-Type: " + headers["Content-Type"].encode() + b"\r\n\r\n" + body)
    return [(part.get_param("name", header="content-disposition"), part.get_payload(decode=True))
            for part in message.get_payload()]


@pytest.mark.parametrize("name, words_field, language_field, auth", [
    ("openai", "keywords[]", "languages[]", ("Authorization", "Bearer k-123")),
    ("elevenlabs", "keyterms", "language_code", ("xi-api-key", "k-123")),
    ("mistral", "context_bias", "language", ("Authorization", "Bearer k-123")),
])
def test_a_form_carries_the_clip_the_language_and_every_name(ask, name, words_field, language_field, auth):
    _, heard, seen = ask(name, {"text": "ciao"}, language="it", words=["Bea", "Zorblax"])
    path, headers, body = seen[0]
    sent = fields(headers, body)
    assert heard == "ciao" and path == SERVICES[name].path
    assert headers[auth[0]] == auth[1]
    assert ("file", b"RIFFaudio") in sent and (language_field, b"it") in sent
    assert [value for field, value in sent if field == words_field] == [b"Bea", b"Zorblax"]


@pytest.mark.parametrize("name, language_field", [
    ("openai", "languages[]"), ("elevenlabs", "language_code"), ("mistral", "language")])
def test_a_language_nobody_pinned_is_left_out(ask, name, language_field):
    _, _, seen = ask(name, {"text": "ciao"})
    assert language_field not in dict(fields(seen[0][1], seen[0][2]))


def test_a_name_openai_would_refuse_is_not_sent(ask):
    _, _, seen = ask("openai", {"text": "ciao"}, words=["<3", "Bea"])
    sent = fields(seen[0][1], seen[0][2])
    assert [value for field, value in sent if field == "keywords[]"] == [b"Bea"]


def test_deepgram_takes_the_bytes_and_everything_else_in_the_address(ask):
    _, heard, seen = ask("deepgram", DEEPGRAM, words=["Bea", "Zorblax"])
    path, headers, body = seen[0]
    query = parse_qsl(urlsplit(path).query)
    assert heard == "ciao" and body == b"RIFFaudio"
    assert headers["Authorization"] == "Token k-123"
    assert ("model", "nova-3") in query and ("language", "multi") in query
    assert [value for key, value in query if key == "keyterm"] == ["Bea", "Zorblax"]


def test_a_refusal_is_kept_for_the_dashboard(ask):
    hers, heard, _ = ask("mistral", {"message": "no credit"}, status=402)
    assert heard == ""
    assert hers.status()["degraded"] and "no credit" in hers.last_error


def test_without_a_key_nothing_leaves_the_machine(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    config = BrainConfig()
    config.mistral_key = None
    hers = HostedSTT(config, "mistral")
    assert hers.transcribe("whatever.wav") == "" and not hers.status()["loaded"]
