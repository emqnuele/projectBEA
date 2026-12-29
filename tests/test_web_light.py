"""The dashboard over a slow line: small answers, and nothing sent twice."""

import gzip
import json
import os
import time

import pytest
from fastapi import FastAPI
from fastapi.responses import JSONResponse

from src.core.memory.db import Database
from src.core.memory.store import PeopleStore
from src.core.redact import MASK
from src.utils.history_manager import HistoryManager
from src.web.built import BuiltFiles, accepts
from src.web.security.outbound import Outbound
from tests.web import local_client

BIG = {"lines": ["the same words again"] * 400}


@pytest.fixture
def client(tmp_path):
    (tmp_path / "a-1f.js").write_text("plain")
    (tmp_path / "a-1f.js.br").write_bytes(b"as brotli")
    (tmp_path / "a-1f.js.gz").write_bytes(gzip.compress(b"plain"))
    (tmp_path / "only.js").write_text("alone")
    app = FastAPI()
    app.mount("/assets", BuiltFiles(directory=str(tmp_path)))
    app.add_api_route("/big", lambda: BIG)
    app.add_api_route("/small", lambda: {"a": 1})
    app.add_api_route("/auth/key", lambda: BIG)
    app.add_api_route("/broken", lambda: JSONResponse(BIG, 500))
    app.add_api_route("/leak", lambda: {"key": "sk-abcdefghijklmnopqrstuvwxyz", **BIG})
    app.add_middleware(Outbound)
    return local_client(app)


def raw(client, path, **headers):
    with client.stream("GET", path, headers={"Accept-Encoding": "identity", **headers}) as answer:
        return answer, b"".join(answer.iter_raw())


def test_a_large_answer_travels_compressed_and_says_the_same(client):
    answer, body = raw(client, "/big", **{"Accept-Encoding": "gzip, br"})
    assert answer.headers["content-encoding"] == "gzip"
    assert int(answer.headers["content-length"]) == len(body) < 500
    assert "Accept-Encoding" in answer.headers["vary"]
    assert json.loads(gzip.decompress(body)) == BIG


@pytest.mark.parametrize("path,encoding", [("/big", "identity"), ("/big", "gzip;q=0"),
                                           ("/small", "gzip"), ("/auth/key", "gzip")])
def test_what_is_small_private_or_not_wanted_so_travels_plain(client, path, encoding):
    answer, _ = raw(client, path, **{"Accept-Encoding": encoding})
    assert "content-encoding" not in answer.headers


def test_an_answer_the_page_already_has_is_not_sent_again(client):
    first, _ = raw(client, "/big")
    again, body = raw(client, "/big", **{"If-None-Match": first.headers["etag"]})
    assert again.status_code == 304
    assert body == b""
    other, body = raw(client, "/big", **{"If-None-Match": 'W/"another"'})
    assert other.status_code == 200 and body


def test_answers_are_still_never_written_to_disk(client):
    assert raw(client, "/big")[0].headers["cache-control"] == "no-store"


def test_a_failure_and_a_key_have_no_tag(client):
    assert "etag" not in raw(client, "/broken")[0].headers
    assert "etag" not in raw(client, "/auth/key")[0].headers


def test_a_secret_is_taken_out_before_the_answer_is_compressed(client):
    _, body = raw(client, "/leak", **{"Accept-Encoding": "gzip"})
    assert json.loads(gzip.decompress(body))["key"] == MASK


@pytest.mark.parametrize("asked,sent,body", [
    ("gzip, deflate, br", "br", b"as brotli"), ("gzip", "gzip", None), ("identity", None, b"plain")])
def test_a_built_file_goes_out_in_the_best_form_the_browser_takes(client, asked, sent, body):
    answer, got = raw(client, "/assets/a-1f.js", **{"Accept-Encoding": asked})
    assert answer.headers.get("content-encoding") == sent
    assert "javascript" in answer.headers["content-type"]
    assert (gzip.decompress(got) if body is None else got) == (body or b"plain")


def test_a_built_file_is_kept_for_ever_and_a_missing_one_is_not(client):
    answer, _ = raw(client, "/assets/a-1f.js")
    assert "immutable" in answer.headers["cache-control"]
    missing, _ = raw(client, "/assets/gone.js")
    assert missing.status_code == 404
    assert "immutable" not in missing.headers.get("cache-control", "")


def test_a_build_without_twins_is_served_as_it_is(client):
    answer, body = raw(client, "/assets/only.js", **{"Accept-Encoding": "br, gzip"})
    assert "content-encoding" not in answer.headers and body == b"alone"


def test_a_piece_of_a_file_is_a_piece_of_the_plain_one(client):
    answer, body = raw(client, "/assets/a-1f.js", **{"Accept-Encoding": "br", "Range": "bytes=0-1"})
    assert answer.status_code == 206 and body == b"pl"


def test_what_a_browser_says_it_takes():
    assert accepts("gzip, deflate, br;q=0.5", "br")
    assert not accepts("br;q=0.0", "br")
    assert not accepts("", "gzip")


def test_the_list_of_conversations_reads_again_only_the_one_that_changed(tmp_path, monkeypatch):
    monkeypatch.delenv("BEA_PERF", raising=False)
    history = HistoryManager(str(tmp_path), debounce_seconds=0)
    for name in ("one", "two"):
        (tmp_path / f"{name}.json").write_text(json.dumps(
            {"session_id": name, "start_time": name, "messages": [{"role": "user", "content": "hi"}]}))
    assert len(history.list_sessions()) == 2

    read = []
    summary = HistoryManager._summary
    monkeypatch.setattr(history, "_summary", lambda path: read.append(path.stem) or summary(path))
    (tmp_path / "one.json").write_text(json.dumps(
        {"session_id": "one", "start_time": "one", "title": "New name", "messages": []}))
    os.utime(tmp_path / "one.json", (time.time() + 5, time.time() + 5))
    listed = {s["id"]: s for s in history.list_sessions()}
    assert read == ["one"]
    assert listed["one"]["title"] == "New name"

    (tmp_path / "two.json").unlink()
    assert [s["id"] for s in history.list_sessions()] == ["one"]


def test_everybody_at_once_is_the_same_as_one_by_one(tmp_path):
    db = Database(str(tmp_path / "bea.db")).init()
    people = PeopleStore(db)
    for i in range(3):
        db.execute("INSERT INTO people (person_id, primary_name, created_at, updated_at) VALUES (?, ?, 1, ?)",
                   (f"p{i}", f"Person {i}", i))
        for n in range(i):
            db.execute("INSERT INTO identities VALUES (?, ?, 'twitch', ?, ?, 1, ?)",
                       (f"twitch:{i}{n}", f"p{i}", f"{i}{n}", f"nick {n}", n))
            db.execute("INSERT INTO facts (person_id, text, created_at) VALUES (?, ?, 1)", (f"p{i}", f"fact {n}"))
    assert people.all() == [people.get(f"p{i}") for i in (2, 1, 0)]
