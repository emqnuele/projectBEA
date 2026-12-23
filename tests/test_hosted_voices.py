"""The rented voices, against a real http server that speaks like each of them.

Nobody here holds an account on all four, so what is pinned is the request
their documentation asks for, and that their answer becomes sound.
"""

import asyncio
import base64
import dataclasses
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import numpy as np
import pytest

from src.core.expression.prosody import Prosody, for_mood
from src.modules.tts import hosted_tts, providers
from src.modules.tts.hosted_tts import SERVICES, HostedTTSWrapper

SAMPLES = (np.sin(np.arange(20000) / 10) * 12000).astype("<i2")


@pytest.fixture
def server():
    seen = []

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def _answer(self, status, body, kind="application/octet-stream"):
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            seen.append(SimpleNamespace(path=self.path, headers=self.headers, body=None))
            page = {
                "/v2/voices": {"voices": [{"voice_id": "v1", "name": "Ada", "labels": {
                    "gender": "female", "accent": "british", "language": "en"}}]},
                "/voices": {"data": [{"id": "c1", "name": "Bice", "tagline": "Warm host",
                                      "accents": [{"locale": "it-IT", "is_native": True}]}]},
            }[urlsplit(self.path).path]
            self._answer(200, json.dumps(page).encode(), "application/json")

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            seen.append(SimpleNamespace(path=self.path, headers=self.headers, body=body))
            if "refused" in json.dumps(body):
                self._answer(401, b'{"detail": "bad key"}', "application/json")
            elif "interactions" in self.path:
                sound = base64.b64encode(SAMPLES.tobytes()).decode()
                self._answer(200, json.dumps({"steps": [{"content": [{"data": sound}]}]}).encode(),
                             "application/json")
            else:
                self._answer(200, SAMPLES.tobytes())

        def log_message(self, *_args):
            pass

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield SimpleNamespace(url=f"http://127.0.0.1:{httpd.server_address[1]}", seen=seen)
    httpd.shutdown()
    httpd.server_close()


def config(**changed):
    base = dict(language="auto", elevenlabs_key="ek", elevenlabs_voice="abc",
                elevenlabs_model="eleven_v4_turbo", elevenlabs_stability=0.3,
                elevenlabs_similarity=0.8, elevenlabs_style=0.0,
                cartesia_key="ck", cartesia_voice="def", cartesia_model="sonic-3.6",
                deepgram_key="dk", deepgram_voice="aura-2-livia-it",
                google_key="gk", gemini_tts_voice="Kore", gemini_tts_model="gemini-3.8-flash-tts",
                gemini_tts_style="playful")
    return SimpleNamespace(**{**base, **changed})


def voice(server, name, **changed):
    return HostedTTSWrapper(dataclasses.replace(SERVICES[name], host=server.url), config(**changed))


def say(made, text="Ciao, come stai?", prosody=None):
    return asyncio.run(made.generate_audio(text, prosody))


@pytest.mark.parametrize("name", sorted(SERVICES))
def test_what_comes_back_is_what_is_heard_whole_or_in_parts(server, name):
    made = voice(server, name)
    audio, rate = say(made)
    assert rate == SERVICES[name].rate
    assert np.allclose(audio, SAMPLES / 32768.0, atol=1e-4)

    async def parts():
        return [part async for part, _ in made.generate_stream("Ciao, come stai?")]
    assert np.array_equal(np.concatenate(asyncio.run(parts())), audio)


def test_elevenlabs_is_asked_the_way_it_documents(server):
    say(voice(server, "elevenlabs"), prosody=Prosody(rate=1.5))
    asked = server.seen[0]
    assert asked.path == "/v1/text-to-speech/abc/stream?output_format=pcm_24000"
    assert asked.headers["xi-api-key"] == "ek"
    assert asked.body == {"text": "Ciao, come stai?", "model_id": "eleven_v4_turbo",
                          "voice_settings": {"stability": 0.3, "similarity_boost": 0.8,
                                             "style": 0.0, "speed": 1.2}}


def test_cartesia_is_told_the_language_and_the_feeling(server):
    say(voice(server, "cartesia"), prosody=for_mood("angry"))
    asked = server.seen[0]
    assert asked.path == "/tts/bytes"
    assert asked.headers["Authorization"] == "Bearer ck" and asked.headers["Cartesia-Version"]
    assert asked.body["voice"] == {"id": "def"} and asked.body["language"] == "it"
    assert asked.body["generation_config"]["emotion"] == "angry"
    assert asked.body["output_format"] == {
        "container": "raw", "encoding": "pcm_s16le", "sample_rate": 44100}


def test_deepgram_is_asked_through_the_address(server):
    say(voice(server, "deepgram"), prosody=Prosody(rate=0.5))
    asked = server.seen[0]
    query = parse_qs(urlsplit(asked.path).query)
    assert asked.headers["Authorization"] == "Token dk"
    assert query == {"model": ["aura-2-livia-it"], "encoding": ["linear16"], "container": ["none"],
                     "sample_rate": ["24000"], "speed": ["0.700"]}
    assert asked.body == {"text": "Ciao, come stai?"}


def test_gemini_is_directed_in_words(server):
    say(voice(server, "gemini"), prosody=for_mood("sad"))
    asked = server.seen[0]
    assert asked.headers["x-goog-api-key"] == "gk"
    line = asked.body["input"][0]["content"][0]
    assert line["text"] == "Ciao, come stai?"
    assert line["annotations"][0]["style"].startswith("playful, low, wounded")
    assert asked.body["generation_config"] == {"speech_config": [{"voice": "Kore"}]}


def test_every_mood_she_has_is_a_direction_and_not_an_error():
    from src.core.mind.moods import MOODS

    assert set(hosted_tts.GEMINI_DIRECTIONS) == set(MOODS) - {"neutral"}
    assert set(hosted_tts.CARTESIA_EMOTIONS) <= set(MOODS)


@pytest.mark.parametrize("name, first, language", [("elevenlabs", "v1", "en"), ("cartesia", "c1", "it")])
def test_with_no_voice_chosen_the_accounts_first_one_speaks(server, name, first, language):
    made = voice(server, name, **{f"{name}_voice": ""})
    assert say(made)[0].size
    assert made.voice == first
    listed = made.catalogue()
    assert listed[0]["id"] == first and listed[0]["language"] == language and listed[0]["about"]


def test_a_refused_key_is_silence_with_a_reason(server):
    made = voice(server, "elevenlabs", elevenlabs_model="refused")
    assert say(made)[0].size == 0
    assert made.last_error.startswith("401") and "bad key" in made.last_error


def test_without_a_key_nothing_is_sent(server):
    made = voice(server, "cartesia", cartesia_key=None)
    assert say(made)[0].size == 0
    assert server.seen == []


def test_every_service_has_a_row_that_says_where_its_key_and_voice_are():
    from src.core.config import SECRET_ENV_VARS, BrainConfig

    fields = BrainConfig.__dataclass_fields__
    for name, service in SERVICES.items():
        row = providers.PROVIDERS[name]
        assert row.needs_key and row.key_field in SECRET_ENV_VARS
        for field in (row.key_field, row.voice_field, row.model_field, *service.options):
            assert not field or field in fields, field
    for row in providers.PROVIDERS.values():
        assert row.voice_field in fields
        assert all(knob.field in fields for knob in row.knobs), row.id
