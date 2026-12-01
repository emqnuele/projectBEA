"""The decisions behind sign-in, without a server: mode, password, sessions, lockouts."""

import os
import stat
from types import SimpleNamespace

import pytest

from src.web import security
from src.web.security.credential import OwnerCredential, check_strength
from src.web.security.gate import Gate, prepare, reset_owner
from src.web.security.policy import ServerPolicy, StartupRefused, resolve
from src.web.security.sessions import IDLE_S, LIFETIME_S, MAX_SESSIONS, SessionStore
from src.web.security.throttle import Locked, Throttle

PASSWORD = "a long enough passphrase"


class Clock:
    def __init__(self):
        self.now = 1_000_000.0

    def __call__(self):
        return self.now


def policy(host="127.0.0.1", env=None, **block) -> ServerPolicy:
    return resolve(block, env or {}, host, 8000)


# --- the mode ----------------------------------------------------------------


@pytest.mark.parametrize("host", ["127.0.0.1", "localhost", "::1", "127.0.0.2"])
def test_a_loopback_bind_asks_for_sign_in_without_being_exposed(host):
    assert policy(host).auth_required is True
    assert policy(host).exposed is False


@pytest.mark.parametrize("host", ["127.0.0.1", "::1"])
def test_sign_in_can_be_switched_off_on_loopback(host):
    assert policy(host, {"BEA_AUTH": "off"}).auth_required is False
    assert policy(host, {"BEA_AUTH": "off"}).exposed is False


def test_asking_for_it_on_treats_loopback_as_exposed():
    assert policy(env={"BEA_AUTH": "on"}).exposed is True


@pytest.mark.parametrize("host", ["0.0.0.0", "::", "", "192.168.1.10", "bea.lan"])
def test_any_other_bind_requires_sign_in(host):
    assert policy(host, {"BEA_ALLOW_PLAIN_HTTP": "1"}).auth_required is True


def test_a_public_url_requires_sign_in_on_loopback():
    assert policy(public_url="https://bea.example.com").auth_required is True


def test_an_unreadable_config_does_not_open_her_up():
    assert resolve({}, {}, "127.0.0.1", 8000, config_unreadable=True).auth_required is True


@pytest.mark.parametrize("host,env", [
    ("0.0.0.0", {"BEA_AUTH": "off"}),
    ("192.168.1.10", {"BEA_AUTH": "off", "BEA_ALLOW_PLAIN_HTTP": "1"}),
    ("127.0.0.1", {"BEA_AUTH": "off", "BEA_PUBLIC_URL": "https://bea.example.com"}),
])
def test_server_refuses_to_start_with_auth_off_on_a_public_bind(host, env):
    with pytest.raises(StartupRefused, match="Sign-in is off"):
        policy(host, env)


@pytest.mark.parametrize("host,env", [
    ("0.0.0.0", {}),
    ("0.0.0.0", {"BEA_PUBLIC_URL": "http://bea.example.com"}),
    ("127.0.0.1", {"BEA_PUBLIC_URL": "http://bea.example.com"}),
])
def test_server_refuses_to_send_a_password_in_clear(host, env):
    with pytest.raises(StartupRefused, match="BEA_ALLOW_PLAIN_HTTP"):
        policy(host, env)


def test_plain_http_can_be_accepted_and_is_announced():
    accepted = policy("0.0.0.0", {"BEA_ALLOW_PLAIN_HTTP": "1"})
    assert accepted.auth_required
    assert any("PLAIN HTTP" in warning for warning in accepted.warnings)


def test_an_https_public_url_needs_no_plain_http_opt_in():
    accepted = policy("0.0.0.0", {"BEA_PUBLIC_URL": "https://bea.example.com"})
    assert accepted.https
    assert not any("PLAIN HTTP" in warning for warning in accepted.warnings)


@pytest.mark.parametrize("env", [
    {"BEA_AUTH": "maybe"},
    {"BEA_PUBLIC_URL": "bea.example.com"},
    {"BEA_PUBLIC_URL": "https://bea.example.com/panel"},
    {"BEA_PUBLIC_URL": "https://someone:secret@bea.example.com"},
    {"BEA_TRUSTED_PROXIES": "the proxy"},
    {"BEA_ALLOW_PLAIN_HTTP": "yes"},
])
def test_an_unknown_value_stops_the_start(env):
    with pytest.raises(StartupRefused):
        policy(env=env)


def test_the_environment_wins_over_config():
    assert policy(env={"BEA_AUTH": "on"}, auth="off").auth_required is True


def test_foreign_origins_must_be_https_when_sign_in_is_on():
    with pytest.raises(StartupRefused, match="https"):
        policy(env={"BEA_AUTH": "on", "BEA_ALLOWED_ORIGINS": "http://panel.lan"})


# --- hosts, origins, addresses ------------------------------------------------


@pytest.mark.parametrize("header", ["localhost", "localhost:8000", "127.0.0.1:8000", "[::1]:8000"])
def test_loopback_names_are_always_answered(header):
    assert policy().host_allowed(header)


@pytest.mark.parametrize("header", [
    "rebound.evil.example", "rebound.evil.example:8000", "192.168.1.10", "", "localhost:abc",
])
def test_a_loopback_bind_answers_no_other_host(header):
    assert not policy().host_allowed(header)


def test_an_exposed_bind_answers_an_address_but_no_unknown_name():
    exposed = policy("0.0.0.0", {"BEA_ALLOW_PLAIN_HTTP": "1"}, allowed_hosts=["bea.lan"])
    assert exposed.host_allowed("192.168.1.10:8000")
    assert exposed.host_allowed("bea.lan:8000")
    assert not exposed.host_allowed("rebound.evil.example")


def test_with_a_public_url_it_is_the_only_origin():
    exposed = policy(env={"BEA_PUBLIC_URL": "https://bea.example.com",
                          "BEA_ALLOWED_ORIGINS": "https://panel.example.com"})
    assert exposed.origins() == ("https://bea.example.com",)
    assert not exposed.origin_allowed("http://localhost:8000", "localhost:8000")


def test_forwarded_address_is_ignored_from_an_untrusted_peer():
    exposed = policy(env={"BEA_AUTH": "on", "BEA_TRUSTED_PROXIES": "10.0.0.0/24"})
    assert exposed.client_address("203.0.113.9", ["198.51.100.1"]) == "203.0.113.9"
    assert exposed.client_address("10.0.0.2", ["198.51.100.1"]) == "198.51.100.1"
    # a client may write anything on the left; only what the proxy appended counts
    assert exposed.client_address("10.0.0.2", ["1.2.3.4, 198.51.100.1"]) == "198.51.100.1"


# --- the password -------------------------------------------------------------


@pytest.mark.parametrize("password", [
    "short", "elevenchars", "aaaaaaaaaaaaaaaa", "password1234", "x" * 129,
    "projectbea2026", "Beatrice-1234567",
])
def test_a_short_password_is_refused(password):
    with pytest.raises(security.WeakPassword):
        check_strength(password, ["Beatrice"])


def test_the_password_is_stored_only_as_a_hash(tmp_path):
    owner = OwnerCredential(tmp_path / "auth")
    owner.set("owner", PASSWORD)

    assert PASSWORD not in owner.path.read_text()
    assert owner.path.read_text().count("$argon2id$") == 1
    assert owner.verify(PASSWORD)
    assert not owner.verify(PASSWORD + "!")
    assert owner.verify(PASSWORD, "Owner")
    assert not owner.verify(PASSWORD, "somebody")


def test_the_sign_in_files_are_private(tmp_path):
    gate = Gate(ServerPolicy(), tmp_path / "auth")
    gate.set_password(PASSWORD)
    gate.sessions.create()

    # windows has no mode bits to check
    if os.name != "nt":
        assert stat.S_IMODE((tmp_path / "auth").stat().st_mode) == 0o700
        for name in ("owner.json", "sessions.json", "stage_key"):
            assert stat.S_IMODE((tmp_path / "auth" / name).stat().st_mode) == 0o600


def test_a_password_change_ends_every_session(tmp_path):
    gate = Gate(ServerPolicy(), tmp_path)
    gate.set_password(PASSWORD)
    token, key = gate.sessions.create(), gate.stage_key.get()

    gate.set_password(PASSWORD + " again")

    assert not gate.sessions.peek(token)
    assert not gate.stage_key.matches(key)


# --- sessions -----------------------------------------------------------------


def test_only_the_hash_of_a_session_is_kept(tmp_path):
    store = SessionStore(tmp_path)
    token = store.create()
    assert token not in store.path.read_text()


def test_an_idle_session_expires(tmp_path):
    clock = Clock()
    store = SessionStore(tmp_path, clock)
    token = store.create()

    clock.now += IDLE_S - 1
    assert store.use(token)
    clock.now += IDLE_S - 1
    assert store.use(token)
    clock.now += IDLE_S
    assert not store.use(token)


def test_looking_at_a_session_does_not_keep_it_alive(tmp_path):
    clock = Clock()
    store = SessionStore(tmp_path, clock)
    token = store.create()

    clock.now += IDLE_S - 1
    assert store.peek(token)
    clock.now += 1
    assert not store.peek(token)


def test_a_session_ends_after_its_lifetime(tmp_path):
    clock = Clock()
    store = SessionStore(tmp_path, clock)
    token = store.create()
    start = clock.now

    while clock.now - start < LIFETIME_S - IDLE_S / 2:
        clock.now += IDLE_S / 2
        assert store.use(token)
    clock.now = start + LIFETIME_S
    assert not store.use(token)


def test_a_session_survives_a_restart(tmp_path):
    clock = Clock()
    first = SessionStore(tmp_path, clock)
    token = first.create()
    clock.now += IDLE_S - 1
    assert first.use(token)
    first.flush()

    clock.now += IDLE_S - 1
    assert SessionStore(tmp_path, clock).use(token)


def test_a_pending_write_never_brings_back_a_revoked_session(tmp_path):
    clock = Clock()
    server = SessionStore(tmp_path, clock)
    token = server.create()
    clock.now += 120
    assert server.use(token)

    SessionStore(tmp_path, clock).revoke_all()
    server.flush()

    assert not server.peek(token)


def test_the_number_of_sessions_is_bounded(tmp_path):
    clock = Clock()
    store = SessionStore(tmp_path, clock)
    tokens = []
    for _ in range(MAX_SESSIONS + 3):
        clock.now += 1
        tokens.append(store.create())

    assert [store.peek(t) for t in tokens].count(True) == MAX_SESSIONS
    assert store.peek(tokens[-1])


# --- lockouts -----------------------------------------------------------------


def fail(throttle, address):
    with throttle.attempt(address) as attempt:
        attempt.failed()


def locked_for(throttle, address) -> int:
    with pytest.raises(Locked) as refused:
        fail(throttle, address)
    return refused.value.retry_after


def test_a_client_is_locked_after_five_failures_and_the_lock_doubles():
    clock = Clock()
    throttle = Throttle(clock=clock)
    for _ in range(5):
        fail(throttle, "203.0.113.9")

    assert locked_for(throttle, "203.0.113.9") == 60
    fail(throttle, "203.0.113.10")
    clock.now += 60
    fail(throttle, "203.0.113.9")
    assert locked_for(throttle, "203.0.113.9") == 120


def test_a_burst_cannot_walk_past_the_limit():
    throttle = Throttle(client_limit=2, clock=Clock())
    with throttle.attempt("a"), throttle.attempt("a"):
        locked_for(throttle, "a")


def test_an_ipv6_network_is_one_client():
    throttle = Throttle(clock=Clock())
    for i in range(5):
        fail(throttle, f"2001:db8::{i + 1}")
    locked_for(throttle, "2001:db8::ffff")


def test_failures_from_many_clients_lock_login_globally():
    clock = Clock()
    throttle = Throttle(clock=clock)
    for i in range(30):
        fail(throttle, f"198.51.100.{i}")

    assert locked_for(throttle, "203.0.113.200") == 300
    clock.now += 300
    with throttle.attempt("203.0.113.200") as attempt:
        attempt.succeeded()


# --- at start -----------------------------------------------------------------


def config(**fields):
    return SimpleNamespace(server={}, persona={"name": "Bea"}, load_error=None,
                           guarded_bind=None, **fields)


def test_the_environment_password_is_read_once_and_removed(tmp_path):
    secret = tmp_path / "secret"
    secret.write_text(PASSWORD + "\n")
    env = {"BEA_OWNER_PASSWORD_FILE": str(secret), "BEA_OWNER_PASSWORD": "ignored entirely"}

    gate = prepare(config(), "127.0.0.1", 8000, {**env, "BEA_AUTH": "on"}, tmp_path / "auth")

    assert gate.owner.verify(PASSWORD)
    assert gate.setup_code is None


def test_the_password_variables_never_stay_in_the_environment(tmp_path):
    env = {"BEA_OWNER_PASSWORD": PASSWORD}
    prepare(config(), "127.0.0.1", 8000, env, tmp_path)
    assert env == {}


def test_the_same_environment_password_keeps_sessions(tmp_path):
    env = {"BEA_AUTH": "on", "BEA_OWNER_PASSWORD": PASSWORD}
    first = prepare(config(), "127.0.0.1", 8000, dict(env), tmp_path)
    token = first.sessions.create()

    assert prepare(config(), "127.0.0.1", 8000, dict(env), tmp_path).sessions.peek(token)
    changed = {**env, "BEA_OWNER_PASSWORD": PASSWORD + " changed"}
    assert not prepare(config(), "127.0.0.1", 8000, changed, tmp_path).sessions.peek(token)


def test_the_setup_code_is_printed_and_never_logged(tmp_path):
    gate = prepare(config(), "127.0.0.1", 8000, {"BEA_AUTH": "on"}, tmp_path)
    printed, logged = [], []
    logger = SimpleNamespace(info=logged.append, warning=logged.append)

    gate.announce(logger, printed.append)

    assert gate.setup_code and gate.setup_code in "".join(printed)
    assert gate.setup_code not in "".join(logged)


def test_only_a_server_with_sign_in_guards_where_the_bot_calls_back(tmp_path):
    local, exposed = config(), config()
    prepare(local, "127.0.0.1", 8000, {}, tmp_path)
    prepare(exposed, "127.0.0.1", 8000, {"BEA_AUTH": "on"}, tmp_path)

    assert local.guarded_bind is None
    assert exposed.guarded_bind == "127.0.0.1"


def test_resetting_the_password_removes_every_credential(tmp_path):
    gate = Gate(ServerPolicy(), tmp_path)
    gate.set_password(PASSWORD)
    token, key = gate.sessions.create(), gate.stage_key.get()

    assert reset_owner(tmp_path) is True

    assert not gate.owner.exists()
    assert not gate.sessions.peek(token)
    assert not gate.stage_key.matches(key)
    assert reset_owner(tmp_path) is False


def test_the_environment_can_name_the_account(tmp_path):
    env = {"BEA_OWNER_PASSWORD": PASSWORD, "BEA_OWNER_USERNAME": "robin"}
    gate = prepare(None, "127.0.0.1", 8000, env=env, directory=tmp_path / "auth")
    assert gate.owner.verify(PASSWORD, "robin")
    assert "BEA_OWNER_USERNAME" not in env
