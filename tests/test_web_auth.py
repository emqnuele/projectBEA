"""Signing in over http: first run, login, cookies, logout, the password, the stage key."""

import pytest

from src.web import security
from src.web.app import app
from src.web.security.gate import Gate
from src.web.security.middleware import session_cookie, stage_cookie
from src.web.security.policy import resolve
from src.web.security.sessions import IDLE_S, LIFETIME_S, LOCAL_S
from tests.web import local_client

PASSWORD = "a long enough passphrase"
OTHER = "another long passphrase"
PUBLIC_URL = "https://bea.example.com"
LOGIN = {"username": "owner", "password": PASSWORD}


class Clock:
    def __init__(self):
        self.now = 1_000_000.0

    def __call__(self):
        return self.now


@pytest.fixture
def clock():
    return Clock()


def serve(tmp_path, clock, **env) -> Gate:
    gate = Gate(resolve({}, env, "127.0.0.1", 8000), tmp_path / "auth",
                clock=clock, monotonic=clock)
    security.configure(gate)
    return gate


@pytest.fixture
def exposed(tmp_path, clock) -> Gate:
    gate = serve(tmp_path, clock, BEA_PUBLIC_URL=PUBLIC_URL)
    gate.set_password(PASSWORD)
    return gate


@pytest.fixture
def unclaimed(tmp_path, clock) -> Gate:
    gate = serve(tmp_path, clock, BEA_PUBLIC_URL=PUBLIC_URL)
    gate.open_setup()
    return gate


def browser():
    return local_client(app, base_url=PUBLIC_URL)


def signed_in():
    client = browser()
    assert client.post("/auth/login", json=LOGIN).status_code == 200
    return client


def authenticated(client) -> bool:
    return client.get("/auth/session").json()["authenticated"]


# --- local install ------------------------------------------------------------------


def test_with_sign_in_off_everybody_local_is_in():
    session = local_client(app).get("/auth/session").json()
    assert session["auth_required"] is False
    assert session["authenticated"] is True
    assert session["setup_required"] is False


@pytest.fixture
def first_start(tmp_path, clock) -> Gate:
    """The default install on its first start: this machine only, no account."""
    gate = serve(tmp_path, clock)
    gate.open_setup()
    return gate


def account(**changed):
    return {"username": "robin", "password": PASSWORD, **changed}


def test_the_first_local_visit_creates_the_account_without_a_code(first_start):
    client = local_client(app)
    session = client.get("/auth/session").json()
    assert session["setup_required"] and not session["setup_code_required"]
    assert client.get("/config").status_code == 401

    assert client.post("/auth/setup", json=account()).status_code == 200

    session = client.get("/auth/session").json()
    assert session["authenticated"] and session["username"] == "robin"
    assert local_client(app).post("/auth/setup", json=account(username="late")).status_code == 409


def test_a_stranger_is_not_told_the_username(first_start):
    local_client(app).post("/auth/setup", json=account())
    assert local_client(app).get("/auth/session").json()["username"] == ""


@pytest.mark.parametrize("username", ["", "ab", "x" * 33, "two words", ".dot", "a/b"])
def test_a_username_that_will_not_do_is_refused(first_start, username):
    answer = local_client(app).post("/auth/setup", json=account(username=username))
    assert answer.status_code == 422
    assert not first_start.owner.exists()


def test_a_password_built_from_the_username_is_refused(first_start):
    answer = local_client(app).post(
        "/auth/setup", json=account(username="marianne", password="Marianne-2026!!"))
    assert answer.status_code == 422


@pytest.mark.parametrize("login,status", [
    ({"username": "robin", "password": PASSWORD}, 200),
    ({"username": " ROBIN ", "password": PASSWORD}, 200),
    ({"username": "owner", "password": PASSWORD}, 401),
    ({"username": "robin", "password": OTHER}, 401),
])
def test_signing_in_takes_both_the_name_and_the_password(first_start, login, status):
    local_client(app).post("/auth/setup", json=account())
    assert local_client(app).post("/auth/login", json=login).status_code == status


def test_changing_the_password_keeps_the_username(first_start):
    client = local_client(app)
    client.post("/auth/setup", json=account())
    change = {"current": PASSWORD, "new": OTHER}
    assert client.post("/auth/password", json=change).status_code == 200
    login = {"username": "robin", "password": OTHER}
    assert local_client(app).post("/auth/login", json=login).status_code == 200


def test_the_local_browser_source_needs_no_key(first_start):
    assert local_client(app).get("/stage/config").status_code != 401
    assert local_client(app).get("/config").status_code == 401


def test_a_proxy_in_front_of_a_local_bind_is_refused_before_the_account(first_start):
    proxied = local_client(app, headers={"X-Forwarded-For": "203.0.113.5"})
    assert proxied.post("/auth/setup", json=account()).status_code == 403
    assert not first_start.owner.exists()


@pytest.mark.parametrize("path,body", [
    ("/auth/login", LOGIN),
    ("/auth/setup", {"code": "x", "username": "owner", "password": PASSWORD}),
    ("/auth/logout", None),
    ("/auth/password", {"current": PASSWORD, "new": OTHER}),
])
def test_there_is_nothing_to_sign_into_while_sign_in_is_off(path, body):
    assert local_client(app).post(path, json=body).status_code == 409


# --- first run ------------------------------------------------------------------------


def test_setup_is_refused_without_the_printed_code(unclaimed):
    client = browser()
    assert client.get("/auth/session").json()["setup_required"]

    answer = client.post("/auth/setup", json={"code": "guess", "username": "owner", "password": PASSWORD})

    assert answer.status_code == 401
    assert answer.json()["detail"] == "Sign-in failed."
    assert not unclaimed.owner.exists()


def test_the_printed_code_claims_her_once(unclaimed):
    client = browser()
    code = unclaimed.setup_code

    assert client.post("/auth/setup", json={"code": code, "username": "owner", "password": PASSWORD}).status_code == 200

    assert authenticated(client)
    assert unclaimed.setup_code is None
    again = browser().post("/auth/setup", json={"code": code, "username": "owner", "password": OTHER})
    assert again.status_code == 409
    assert unclaimed.owner.verify(PASSWORD)


def test_a_weak_password_does_not_use_up_the_code(unclaimed):
    client = browser()
    code = unclaimed.setup_code

    assert client.post("/auth/setup", json={"code": code, "username": "owner", "password": "short"}).status_code == 422
    assert client.post("/auth/setup", json={"code": code, "username": "owner", "password": PASSWORD}).status_code == 200


def test_guessing_the_setup_code_is_locked_out(unclaimed):
    client = browser()
    codes = [client.post("/auth/setup", json={"code": "no", "username": "owner", "password": PASSWORD}).status_code
             for _ in range(6)]
    assert codes == [401] * 5 + [429]


# --- login ----------------------------------------------------------------------------


def test_the_right_password_signs_in(exposed):
    client = browser()
    assert client.get("/auth/stage-key").status_code == 401
    assert not authenticated(client)

    assert client.post("/auth/login", json=LOGIN).status_code == 200

    assert authenticated(client)
    assert client.get("/auth/stage-key").status_code == 200


def test_login_is_refused_after_five_failures(exposed, clock):
    client = browser()
    for _ in range(5):
        answer = client.post("/auth/login", json={"username": "owner", "password": "not the password"})
        assert answer.status_code == 401
        assert answer.json()["detail"] == "Sign-in failed."

    locked = client.post("/auth/login", json=LOGIN)

    assert locked.status_code == 429
    assert locked.json()["detail"] == "Sign-in failed."
    assert locked.headers["retry-after"] == "60"
    clock.now += 60
    assert client.post("/auth/login", json=LOGIN).status_code == 200


def test_session_cookie_is_http_only_strict_and_host_prefixed_over_https(exposed):
    cookie = browser().post("/auth/login", json=LOGIN).headers["set-cookie"].lower()

    assert cookie.startswith("__host-bea_session=")
    for attribute in ("httponly", "samesite=strict", "secure", "path=/", f"max-age={LIFETIME_S}"):
        assert attribute in cookie
    assert "domain=" not in cookie


def test_over_plain_http_the_cookie_is_not_marked_secure(tmp_path, clock):
    serve(tmp_path, clock, BEA_AUTH="on").set_password(PASSWORD)

    cookie = local_client(app).post("/auth/login", json=LOGIN).headers["set-cookie"].lower()

    assert cookie.startswith("bea_session_8000=")
    assert "secure" not in cookie


def test_a_session_id_from_the_client_is_never_adopted(exposed):
    client = browser()
    client.cookies.set("__Host-bea_session", "chosen-by-someone-else")

    client.post("/auth/login", json=LOGIN)

    assert not exposed.sessions.peek("chosen-by-someone-else")


def test_signing_in_again_replaces_the_session(exposed):
    client = signed_in()
    first = client.cookies["__Host-bea_session"]

    client.post("/auth/login", json=LOGIN)

    assert client.cookies["__Host-bea_session"] != first
    assert not exposed.sessions.peek(first)


def test_an_idle_session_is_signed_out(exposed, clock):
    client = signed_in()
    clock.now += IDLE_S - 1
    assert client.get("/auth/stage-key").status_code == 200
    clock.now += IDLE_S
    assert client.get("/auth/stage-key").status_code == 401


# --- leaving ------------------------------------------------------------------------------


def test_logout_revokes_the_session(exposed):
    client = signed_in()
    token = client.cookies["__Host-bea_session"]

    assert client.post("/auth/logout").status_code == 200

    thief = browser()
    thief.cookies.set("__Host-bea_session", token)
    assert thief.get("/auth/stage-key").status_code == 401
    assert not authenticated(client)


def test_a_password_change_ends_every_session(exposed):
    client, other = signed_in(), signed_in()
    key = exposed.stage_key.get()

    answer = client.post("/auth/password", json={"current": PASSWORD, "new": OTHER})

    assert answer.status_code == 200
    assert not authenticated(client)
    assert not authenticated(other)
    assert not exposed.stage_key.matches(key)
    assert browser().post("/auth/login", json=LOGIN).status_code == 401
    assert browser().post("/auth/login", json={"username": "owner", "password": OTHER}).status_code == 200


def test_changing_the_password_needs_the_current_one(exposed):
    client = signed_in()

    answer = client.post("/auth/password", json={"current": "wrong", "new": OTHER})

    assert answer.status_code == 403
    assert authenticated(client)
    assert exposed.owner.verify(PASSWORD)


def test_a_weak_new_password_changes_nothing(exposed):
    client = signed_in()
    answer = client.post("/auth/password", json={"current": PASSWORD, "new": "short"})
    assert answer.status_code == 422
    assert authenticated(client)


# --- the stage key --------------------------------------------------------------------------


def test_the_stage_address_keeps_the_key_in_the_fragment(exposed):
    body = signed_in().get("/auth/stage-key").json()
    assert body["url"] == f"{PUBLIC_URL}/stage#key={body['key']}"


def test_the_stage_cookie_is_scoped_to_the_stage(exposed):
    answer = browser().post("/stage/session", json={"key": exposed.stage_key.get()})

    cookie = answer.headers["set-cookie"].lower()
    assert cookie.startswith("__secure-bea_stage=")
    for attribute in ("httponly", "samesite=strict", "secure", "path=/stage"):
        assert attribute in cookie
    assert exposed.stage_key.get().lower() not in cookie


def test_a_stage_source_cannot_read_the_key_back(exposed):
    source = browser()
    source.post("/stage/session", json={"key": exposed.stage_key.get()})
    assert source.get("/auth/stage-key").status_code == 401


def test_a_session_nobody_else_can_present_lasts_longer(tmp_path, clock):
    gate = serve(tmp_path, clock)
    gate.set_password(PASSWORD)
    token = gate.sessions.create()

    clock.now += LIFETIME_S + 1
    assert gate.sessions.peek(token)
    clock.now += LOCAL_S
    assert not gate.sessions.peek(token)


def test_two_engines_on_one_host_keep_their_own_cookie(tmp_path, clock):
    first = Gate(resolve({}, {}, "127.0.0.1", 8000), tmp_path / "a")
    second = Gate(resolve({}, {}, "127.0.0.1", 8010), tmp_path / "b")

    assert session_cookie(first) != session_cookie(second)
    assert stage_cookie(first) != stage_cookie(second)
