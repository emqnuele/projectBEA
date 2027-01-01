"""Deny by default, driven through the real app: who gets past, and who does not."""

import asyncio
import io
import json
import logging
import re
from types import SimpleNamespace
from typing import Any, List, Optional

import pytest
from fastapi.routing import APIRouter
from starlette.websockets import WebSocketDisconnect

from src.core.events import EventCategory, EventManager
from src.core.stage import StageChannel
from src.web import deps, security
from src.web.app import app
from src.web.routers import stage as stage_router
from src.web.routers import status as status_router
from src.web.security.accesslog import RedactSecrets
from src.web.security.gate import Gate
from src.web.security.policy import resolve
from tests.web import BOT, BOT_TOKEN, local_client

PASSWORD = "a long enough passphrase"
PUBLIC_URL = "https://bea.example.com"
SECRET = "donation-secret-for-tests"

# widening what a stranger may call has to show up in this file
PUBLIC = {
    ("GET", "/health"),
    ("GET", "/auth/session"),
    ("POST", "/auth/login"),
    ("POST", "/auth/setup"),
    ("POST", "/auth/open"),
    ("POST", "/stage/session"),
    ("GET", "/stage"),
    ("GET", "/assets"),
    ("GET", "/{full_path:path}"),
}
BOT_ONLY = [("post", "/discord/chat"), ("post", "/discord/audio"), ("post", "/voice/transcript"),
            ("post", "/voice/early")]
STAGE_READS = ["/stage/config", "/stage/model", "/stage/clips", "/stage/clips/wave",
               "/stage/stream", "/stage/preview"]


def brain_stub():
    channel = SimpleNamespace(transport=SimpleNamespace(api_token=BOT_TOKEN))
    return SimpleNamespace(
        skill_registry={"voice:discord": channel},
        donation_skill=SimpleNamespace(secret=lambda: SECRET,
                                       authorized=lambda given: given == SECRET),
        event_manager=EventManager(),
        stage=StageChannel(),
    )


@pytest.fixture
def brain(monkeypatch):
    stub = brain_stub()
    monkeypatch.setattr(deps, "brain_instance", stub)
    return stub


def serve(tmp_path, host="127.0.0.1", **env) -> Gate:
    gate = Gate(resolve({}, env, host, 8000), tmp_path / "auth")
    security.configure(gate)
    return gate


@pytest.fixture
def exposed(tmp_path, brain) -> Gate:
    """Published behind an https proxy, with an owner."""
    gate = serve(tmp_path, BEA_PUBLIC_URL=PUBLIC_URL)
    gate.set_password(PASSWORD)
    return gate


@pytest.fixture
def local(tmp_path, brain) -> Gate:
    return serve(tmp_path)


def anonymous():
    return local_client(app, base_url=PUBLIC_URL, raise_server_exceptions=False)


def owner():
    client = anonymous()
    assert client.post("/auth/login", json={"username": "owner", "password": PASSWORD}).status_code == 200
    return client


def stage_source(gate: Gate):
    client = anonymous()
    assert client.post("/stage/session", json={"key": gate.stage_key.get()}).status_code == 200
    return client


# --- the walk -------------------------------------------------------------------


def leaves(routes, out: Optional[List[Any]] = None) -> List[Any]:
    """Every leaf route: an included router is a wrapper, and a flat loop would see none."""
    out = [] if out is None else out
    for route in routes:
        inner = getattr(route, "original_router", None)
        nested = getattr(inner, "routes", None)
        if nested is None and isinstance(route, APIRouter):
            nested = route.routes
        if nested:
            leaves(nested, out)
        else:
            out.append(route)
    return out


def concrete(path: str) -> str:
    return re.sub(r"\{[^}]+\}", "x", path)


def endpoints():
    http, sockets = [], []
    for route in leaves(app.routes):
        if "WebSocket" in type(route).__name__:
            sockets.append(route.path)
        elif type(route).__name__ != "Mount":
            http.extend((method, route.path) for method in route.methods if method != "HEAD")
    return http, sockets


def test_every_route_outside_the_allowlist_refuses_an_anonymous_caller(exposed):
    http, sockets = endpoints()
    assert len(http) >= 94
    assert {("GET", "/config"), ("POST", "/config"), ("POST", "/update/apply"),
            ("GET", "/memory/people"), ("POST", "/plan/reset")} <= set(http)
    assert sockets == ["/voice/ws", "/companion/voice", "/minecraft/console"]

    client = anonymous()
    for method, path in http:
        if (method, path) in PUBLIC:
            continue
        answer = client.request(method, concrete(path))
        assert answer.status_code == 401, f"{method} {path} answered {answer.status_code}"
    for path in sockets:
        with pytest.raises(WebSocketDisconnect) as refused:
            with client.websocket_connect(f"wss://bea.example.com{path}"):
                pass
        assert refused.value.code == 1008


def test_a_route_added_later_is_owner_only(exposed):
    before = list(app.router.routes)

    @app.post("/added/later")
    def added_later():
        return {"ran": True}

    @app.get("/added/later")
    def read_later():
        return {"ran": True}

    # ahead of the catch-all, where an included router would put it
    app.router.routes.insert(0, app.router.routes.pop())
    try:
        for method in ("get", "post"):
            assert getattr(anonymous(), method)("/added/later").status_code == 401
            assert getattr(owner(), method)("/added/later").json() == {"ran": True}
    finally:
        app.router.routes[:] = before


def test_a_websocket_without_a_grant_is_closed(exposed):
    for headers in ({}, {"Authorization": "Bearer wrong"}):
        with pytest.raises(WebSocketDisconnect) as refused:
            with anonymous().websocket_connect("wss://bea.example.com/voice/ws", headers=headers):
                pass
        assert refused.value.code == 1008
    # the owner's cookie is not the bot's token
    with pytest.raises(WebSocketDisconnect):
        with owner().websocket_connect("wss://bea.example.com/voice/ws"):
            pass


def test_a_path_under_a_mount_prefix_is_judged_as_the_router_sees_it(exposed):
    mounted = local_client(app, base_url=PUBLIC_URL, root_path="/panel")
    assert mounted.get("/panel/config").status_code == 401
    assert mounted.get("/panel/health").status_code == 200


def test_an_app_nobody_configured_asks_for_sign_in(brain, monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    security.configure(None)
    assert local_client(app).get("/config").status_code == 401


# --- who is who -----------------------------------------------------------------


@pytest.mark.parametrize("method,path", BOT_ONLY)
def test_bot_routes_require_the_bot_token_in_local_mode(local, method, path):
    assert getattr(local_client(app), method)(path).status_code == 401
    wrong = local_client(app, headers={"Authorization": "Bearer wrong"})
    assert getattr(wrong, method)(path).status_code == 401
    # the real token gets as far as validating the body
    right = local_client(app, headers=BOT)
    assert getattr(right, method)(path).status_code == 422


@pytest.mark.parametrize("method,path", BOT_ONLY)
def test_bot_routes_refuse_the_owner_cookie(exposed, method, path):
    assert getattr(owner(), method)(path).status_code == 403


def test_the_bot_token_opens_nothing_else(exposed):
    bot = local_client(app, base_url=PUBLIC_URL, headers=BOT)
    assert bot.get("/config").status_code == 403
    assert bot.post("/plan/reset").status_code == 403


def test_the_bot_needs_no_browser_headers(exposed):
    bot = local_client(app, base_url=PUBLIC_URL, headers=BOT)
    del bot.headers["X-Bea-Request"]
    assert bot.post("/discord/chat").status_code == 422


def test_the_stage_key_reaches_only_stage_reads(exposed):
    source = stage_source(exposed)
    http, _ = endpoints()

    allowed = set()
    for method, path in http:
        if (method, path) in PUBLIC:
            continue
        # the stream never ends; its row is covered by the revocation test
        if path == "/stage/stream":
            allowed.add((method, path))
            continue
        client = anonymous()
        client.cookies = source.cookies
        if client.request(method, concrete(path)).status_code not in (401, 403):
            allowed.add((method, path))

    assert allowed == {("GET", re.sub("wave", "{name}", path)) for path in STAGE_READS}


def test_rotating_the_stage_key_ends_stage_sessions(exposed):
    source = stage_source(exposed)
    old_key = exposed.stage_key.get()
    assert source.get("/stage/clips").status_code != 401

    answer = owner().post("/auth/stage-key")

    assert answer.json()["key"] != old_key
    assert source.get("/stage/clips").status_code == 401
    assert anonymous().post("/stage/session", json={"key": old_key}).status_code == 401


def test_the_webhook_needs_a_secret_when_exposed(exposed, brain, monkeypatch):
    monkeypatch.delenv("DONATION_SECRET", raising=False)
    brain.donation_skill = SimpleNamespace(secret=lambda: "", authorized=lambda given: True)

    assert anonymous().post("/webhook/donation", json={}).status_code == 403


def test_the_webhook_takes_its_secret_in_a_header_or_the_url(exposed):
    # no browser headers: this is another service calling
    caller = local_client(app, base_url=PUBLIC_URL, raise_server_exceptions=False)
    del caller.headers["X-Bea-Request"]

    assert caller.post("/webhook/donation").status_code == 401
    assert caller.post("/webhook/donation?secret=wrong").status_code == 401
    assert caller.post(f"/webhook/donation?secret={SECRET}").status_code == 422
    assert caller.post("/webhook/donation", headers={"X-Bea-Secret": SECRET}).status_code == 422


def test_guessing_the_webhook_secret_is_locked_out(exposed):
    caller = anonymous()
    codes = [caller.post("/webhook/donation?secret=wrong").status_code for _ in range(6)]
    assert codes == [401] * 5 + [429]


def test_a_webhook_with_no_secret_is_still_closed_to_web_pages(local, brain, monkeypatch):
    brain.donation_skill = SimpleNamespace(secret=lambda: "", authorized=lambda given: True)
    page = local_client(app)
    del page.headers["X-Bea-Request"]
    assert page.post("/webhook/donation", json={}).status_code == 403


def test_the_access_log_does_not_keep_the_secret():
    record = logging.LogRecord(
        "uvicorn.access", logging.INFO, __file__, 1, '%s - "%s %s HTTP/%s" %d',
        ("203.0.113.9:1", "POST", f"/webhook/donation?a=1&secret={SECRET}&%73ecret={SECRET}",
         "1.1", 200), None)

    assert RedactSecrets().filter(record)

    assert SECRET not in record.getMessage()
    assert "/webhook/donation?a=1&secret=***" in record.getMessage()


# --- what a web page can fire -----------------------------------------------------


def test_a_post_without_the_request_header_is_refused_in_local_mode(local):
    page = local_client(app, raise_server_exceptions=False)
    del page.headers["X-Bea-Request"]
    for path in ("/plan/reset", "/interrupt", "/dream/run", "/skills/telegram/toggle",
                 "/update/apply", "/memory/save"):
        assert page.post(path).status_code == 403, path


@pytest.mark.parametrize("origin", [
    "https://evil.example", "null", "http://127.0.0.1:9999", "http://localhost.evil.example",
])
def test_a_foreign_origin_is_refused(local, origin):
    answer = local_client(app).post("/plan/reset", headers={"Origin": origin})
    assert answer.status_code == 403


@pytest.mark.parametrize("origin", ["http://127.0.0.1:8000", "http://localhost:5173"])
def test_the_dashboard_origin_is_accepted(local, origin):
    answer = local_client(app, raise_server_exceptions=False).post(
        "/plan/reset", headers={"Origin": origin})
    assert answer.status_code != 403


def test_a_foreign_origin_cannot_open_a_websocket(exposed):
    client = owner()
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect("wss://bea.example.com/voice/ws",
                                      headers={"Origin": "https://evil.example"}):
            pass


def test_a_cross_site_upload_is_refused(local):
    page = local_client(app)
    del page.headers["X-Bea-Request"]
    files = {"file": ("clip.wav", io.BytesIO(b"RIFF"), "audio/wav")}

    assert page.post("/audio", files=files).status_code == 403
    assert page.post("/discord/audio", files=files, data={"username": "x"}).status_code == 403
    assert page.post("/stage/library/clips/upload?filename=a.vrma", content=b"x",
                     headers={"Content-Type": "text/plain"}).status_code == 403


def test_a_text_plain_json_body_is_refused(local):
    local.set_password(PASSWORD)
    client = local_client(app, raise_server_exceptions=False)
    client.post("/auth/login", json={"username": "owner", "password": PASSWORD})
    answer = client.post(
        "/chat", content=json.dumps({"message": "hi"}), headers={"Content-Type": "text/plain"})
    assert answer.status_code == 422


@pytest.mark.parametrize("path", ["/update", "/vts/model"])
def test_another_site_cannot_fire_a_read_that_does_something(local, path):
    answer = local_client(app).get(path, headers={"Sec-Fetch-Site": "cross-site"})
    assert answer.status_code == 403


# --- hosts, proxies, cors -----------------------------------------------------------


@pytest.mark.parametrize("host", ["rebound.evil.example", "rebound.evil.example:8000"])
def test_a_foreign_host_header_is_refused(local, host):
    for client_call in (("get", "/config"), ("post", "/plan/reset"), ("get", "/health")):
        method, path = client_call
        answer = getattr(local_client(app), method)(path, headers={"Host": host})
        assert answer.status_code == 400
    with pytest.raises(WebSocketDisconnect):
        with local_client(app).websocket_connect("/voice/ws", headers={"Host": host, **BOT}):
            pass


@pytest.mark.parametrize("header", ["X-Forwarded-For", "X-Forwarded-Host", "Forwarded",
                                    "X-Real-IP", "X-Forwarded-Proto"])
def test_forwarded_requests_are_refused_when_auth_is_off(local, header):
    answer = local_client(app).get("/health", headers={header: "203.0.113.9"})
    assert answer.status_code == 403


def test_a_proxy_is_welcome_when_sign_in_is_on(exposed):
    answer = anonymous().get("/health", headers={"X-Forwarded-For": "203.0.113.9"})
    assert answer.status_code == 200


def preflight(client, origin):
    return client.options("/plan/reset", headers={
        "Origin": origin, "Access-Control-Request-Method": "POST",
        "Access-Control-Request-Headers": "x-bea-request"})


def test_cors_allows_only_what_the_policy_lists(exposed):
    allowed = preflight(anonymous(), PUBLIC_URL)
    assert allowed.headers["access-control-allow-origin"] == PUBLIC_URL

    for origin in ("https://evil.example", "http://localhost:5173"):
        refused = preflight(anonymous(), origin)
        assert "access-control-allow-origin" not in refused.headers


def test_the_dev_server_may_call_a_local_brain(local):
    answer = preflight(local_client(app), "http://localhost:5173")
    assert answer.headers["access-control-allow-origin"] == "http://localhost:5173"


# --- streams that outlive their sign-in ----------------------------------------------


async def open_stream(path: str, cookie: str):
    """Runs the real app on an endless response, which a test client would wait on for ever."""
    chunks: asyncio.Queue = asyncio.Queue()
    scope = {
        "type": "http", "asgi": {"version": "3.0", "spec_version": "2.4"}, "http_version": "1.1",
        "method": "GET", "scheme": "https", "path": path, "raw_path": path.encode(),
        "root_path": "", "query_string": b"", "client": ("203.0.113.9", 1),
        "server": ("bea.example.com", 443),
        "headers": [(b"host", b"bea.example.com"), (b"cookie", cookie.encode())],
    }

    async def receive():
        await asyncio.Event().wait()

    async def send(message):
        await chunks.put(message)

    task = asyncio.create_task(app(scope, receive, send))
    start = await asyncio.wait_for(chunks.get(), 2)
    assert start["status"] == 200
    return task, chunks


async def test_a_revoked_session_closes_its_event_stream(exposed, brain, monkeypatch):
    monkeypatch.setattr(status_router, "KEEPALIVE_S", 0.02)
    token = exposed.sessions.create()
    task, chunks = await open_stream("/events/stream", f"__Host-bea_session={token}")
    first = await asyncio.wait_for(chunks.get(), 2)
    assert first["body"] == b": keep-alive\n\n"

    exposed.sessions.revoke(token)
    brain.event_manager.publish(EventCategory.SYSTEM, "test", "said after signing out")

    await asyncio.wait_for(task, 2)
    sent = b""
    while not chunks.empty():
        sent += chunks.get_nowait().get("body", b"")
    assert b"said after signing out" not in sent


async def test_a_rotated_stage_key_closes_the_stage_stream(exposed, brain, monkeypatch):
    monkeypatch.setattr(stage_router, "KEEPALIVE_S", 0.02)
    task, chunks = await open_stream(
        "/stage/stream", f"__Secure-bea_stage={exposed.stage_key.cookie_value()}")
    snapshot = await asyncio.wait_for(chunks.get(), 2)
    assert b"snapshot" in snapshot["body"]

    exposed.stage_key.rotate()

    await asyncio.wait_for(task, 2)


@pytest.mark.parametrize("status, shown", [(200, False), (401, True), (503, True)])
def test_only_a_failed_discord_message_shows_in_the_access_log(status, shown):
    record = logging.LogRecord("uvicorn.access", logging.INFO, "", 0, "%s",
                               ("127.0.0.1", "POST", "/discord/chat", "1.1", status), None)

    assert bool(RedactSecrets().filter(record)) is shown
