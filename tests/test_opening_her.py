"""Coming in from her icon: the ticket, the browser, the launcher, off and on again."""

import os
import subprocess
import sys

import pytest

from src.commands import browser, runtime
from src.core.lifecycle import Lifecycle
from src.setup import launcher
from src.web import security
from src.web.app import app
from src.web.security.gate import Gate
from src.web.security.policy import resolve
from src.web.security.tickets import PRINTED_S, Tickets, link
from tests.web import local_client

ACCOUNT = {"username": "robin", "password": "a long enough passphrase"}


class Clock:
    now = 1_000_000.0

    def __call__(self):
        return self.now


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def fresh(tmp_path, clock) -> Gate:
    """Installed a minute ago, on this machine only, nobody in yet."""
    gate = Gate(resolve({}, {}, "127.0.0.1", 8000), tmp_path / "auth", clock=clock, monotonic=clock)
    security.configure(gate)
    gate.open_setup()
    return gate


def session(client):
    return client.get("/auth/session").json()


def test_a_ticket_opens_her_without_an_account(fresh):
    client = local_client(app)
    assert client.post("/auth/open", json={"ticket": fresh.tickets.issue()}).status_code == 200
    state = session(client)
    assert state["authenticated"] and not state["has_password"]


def test_a_ticket_works_once(fresh):
    ticket = fresh.tickets.issue()
    assert local_client(app).post("/auth/open", json={"ticket": ticket}).status_code == 200
    assert local_client(app).post("/auth/open", json={"ticket": ticket}).status_code == 401


def test_a_ticket_expires(fresh, clock):
    ticket = fresh.tickets.issue()
    clock.now += 601
    assert not fresh.tickets.redeem(ticket)


def test_a_ticket_from_a_clock_that_was_ahead_is_not_good_for_ever(tmp_path, clock):
    tickets = Tickets(tmp_path, clock)
    ticket = tickets.issue(PRINTED_S)
    clock.now -= PRINTED_S
    assert not tickets.redeem(ticket)


def test_a_made_up_ticket_is_refused_and_slowed_down(fresh):
    client = local_client(app)
    answers = [client.post("/auth/open", json={"ticket": f"guess-{n}"}).status_code for n in range(30)]
    assert set(answers) <= {401, 429} and 429 in answers


def test_whoever_chose_a_password_is_asked_for_it(fresh):
    ticket = fresh.tickets.issue()
    assert local_client(app).post("/auth/setup", json=ACCOUNT).status_code == 200
    assert local_client(app).post("/auth/open", json={"ticket": ticket}).status_code == 409


def test_a_server_others_can_reach_takes_no_ticket(tmp_path, clock):
    gate = Gate(resolve({}, {"BEA_PUBLIC_URL": "https://bea.example.com"}, "127.0.0.1", 8000),
                tmp_path / "auth", clock=clock, monotonic=clock)
    security.configure(gate)
    client = local_client(app, base_url="https://bea.example.com")
    assert client.post("/auth/open", json={"ticket": gate.tickets.issue()}).status_code == 409
    assert "#open" not in gate.address("https://bea.example.com")


def test_once_opened_the_next_visitor_cannot_make_themselves_an_account(fresh):
    owner = local_client(app)
    owner.post("/auth/open", json={"ticket": fresh.tickets.issue()})

    stranger = local_client(app)
    state = session(stranger)
    assert state["ticket_required"] and not state["setup_required"] and not state["authenticated"]
    assert stranger.post("/auth/setup", json=ACCOUNT).status_code == 403
    assert not fresh.owner.exists()


def test_who_came_in_with_a_ticket_can_add_a_password(fresh):
    owner = local_client(app)
    owner.post("/auth/open", json={"ticket": fresh.tickets.issue()})
    assert owner.post("/auth/setup", json=ACCOUNT).status_code == 200
    assert session(owner)["authenticated"] and session(owner)["has_password"]
    assert session(local_client(app))["ticket_required"] is False


def test_forgetting_the_password_brings_the_first_visit_back(fresh):
    local_client(app).post("/auth/open", json={"ticket": fresh.tickets.issue()})
    fresh.tickets.clear()
    assert session(local_client(app))["setup_required"]


# --- the browser ----------------------------------------------------------------


def test_the_engine_opens_the_browser_already_signed_in(fresh, monkeypatch):
    opened = []
    monkeypatch.setattr(browser, "there_is_one", lambda: True)
    monkeypatch.setattr(browser.webbrowser, "open", lambda url, new=0: opened.append(url) or True)
    monkeypatch.setattr(browser.threading, "Thread", Now)
    browser.open_her("http://0.0.0.0:8000")
    [url] = opened
    assert url.startswith("http://127.0.0.1:8000/#open=")
    assert fresh.tickets.redeem(url.partition("#open=")[2])


class Now:
    """A thread that has already finished."""

    def __init__(self, target, args=(), **_):
        self.start = lambda: target(*args)


def test_without_a_desktop_the_address_is_printed(fresh, monkeypatch, capsys):
    monkeypatch.setattr(browser, "there_is_one", lambda: False)
    browser._show("http://127.0.0.1:8000", link("http://127.0.0.1:8000", "abc"))
    assert "http://127.0.0.1:8000/#open=abc" in capsys.readouterr().out


def test_her_icon_clicked_twice_opens_the_page_and_not_a_second_one(monkeypatch):
    shown = []
    monkeypatch.setattr(browser, "running", lambda: "http://127.0.0.1:8000")
    monkeypatch.setattr(browser, "link_to", lambda url: url + "/#open=t")
    monkeypatch.setattr(browser, "_show", lambda url, address: shown.append(address))
    assert browser.open_if_running()
    assert shown == ["http://127.0.0.1:8000/#open=t"]


def test_with_nothing_running_the_icon_starts_her(monkeypatch):
    monkeypatch.setattr(runtime, "read", lambda: None)
    assert not browser.open_if_running()


def test_a_port_in_use_is_stepped_over():
    import socket

    with socket.socket() as taken:
        taken.bind(("127.0.0.1", 0))
        taken.listen()
        port = taken.getsockname()[1]
        assert browser.free_port("127.0.0.1", port) != port


# --- off and on again -------------------------------------------------------------


def test_a_restart_is_a_stop_that_asks_to_come_back():
    progress, stopped = Lifecycle(), []
    progress.on_stop(lambda: stopped.append(True))
    assert progress.request_restart() and stopped
    assert progress.restarting


def test_a_restart_nobody_can_carry_out_leaves_her_as_she_was():
    progress = Lifecycle()
    assert not progress.request_restart()
    assert not progress.restarting and not progress.stopping


def test_the_browser_opens_once_and_a_browser_that_fails_does_not_stop_her():
    progress, told = Lifecycle(), []

    def breaks(url):
        raise OSError("no browser")

    progress.on_ready(breaks)
    progress.on_ready(told.append)
    progress.ready("http://127.0.0.1:8000")
    progress.ready("http://127.0.0.1:8000")
    assert told == ["http://127.0.0.1:8000"] and progress.online


# --- the launcher -----------------------------------------------------------------


@pytest.fixture
def home(tmp_path, monkeypatch):
    home = tmp_path / "Home of Zoë"
    (home / "Bea's place").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.delenv("XDG_DATA_HOME", raising=False)
    return home


@pytest.mark.skipif(os.name == "nt", reason="a shell script")
def test_the_launcher_starts_her_again_when_she_asks(home):
    root = home / "Bea's place"
    uv = home / "fake uv"
    # asks for one restart, then ends well
    uv.write_text('#!/bin/sh\necho "$BEA_LAUNCHER $*" >> calls\n'
                  '[ "$(wc -l < calls)" -lt 2 ] && exit 75\nexit 3\n')
    uv.chmod(0o755)
    script = root / "bea"
    script.write_text(launcher.posix_script(str(uv), root))
    done = subprocess.run(["sh", str(script), "--web", "--open"], cwd="/")
    assert done.returncode == 3
    assert (root / "calls").read_text().splitlines() == ["1 run --quiet bea --web --open"] * 2


def test_the_windows_launcher_survives_a_percent_sign_and_starts_again():
    text = launcher.windows_script(r"C:\Users\100%\uv.exe", launcher.Path(r"C:\Bea 50%"))
    assert r'cd /d "C:\Bea 50%%"' in text and r'"C:\Users\100%%\uv.exe" run' in text
    assert "if %errorlevel%==75 goto again" in text
    assert "\n" not in text.replace("\r\n", "")


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="linux icons")
def test_installing_the_launcher_on_linux_leaves_an_icon_and_a_command(home, monkeypatch):
    root = home / "Bea's place"
    monkeypatch.setattr(launcher.toolchain, "uv", lambda: "/usr/bin/uv")
    monkeypatch.setattr(launcher, "_linux_desktop", lambda: None)
    [icon] = launcher.install(root)
    assert icon == home / ".local/share/applications/projectbea.desktop"
    assert "--web --open" in icon.read_text() and "Terminal=false" in icon.read_text()
    command = home / ".local/bin/bea"
    assert os.access(command, os.X_OK)
    assert launcher.install(root) == [icon]


@pytest.mark.skipif(os.name == "nt", reason="a posix path")
def test_another_program_called_bea_is_left_alone(home, monkeypatch):
    theirs = home / ".local/bin/bea"
    theirs.parent.mkdir(parents=True)
    theirs.write_text("#!/bin/sh\necho mine\n")
    monkeypatch.setattr(launcher.toolchain, "uv", lambda: "/usr/bin/uv")
    monkeypatch.setattr(launcher, "_linux_desktop", lambda: None)
    launcher.install(home / "Bea's place")
    assert theirs.read_text() == "#!/bin/sh\necho mine\n"


def test_without_her_pages_a_browser_is_told_what_to_do(monkeypatch, tmp_path):
    from src.web import app as web
    from tests.web import local_client

    monkeypatch.setattr(web, "frontend_path", tmp_path / "nothing")
    said = local_client(web.app).get("/dashboard")
    assert said.status_code == 503
    assert "her page is missing" in said.text


def test_an_install_from_before_the_icon_can_ask_for_one(monkeypatch, tmp_path):
    from src.setup import launcher
    from src.web.app import app
    from src.web.routers import system
    from tests.web import local_client

    monkeypatch.setattr(system, "_in_a_container", lambda: False)
    monkeypatch.delenv("INVOCATION_ID", raising=False)
    monkeypatch.setattr(launcher, "script_path", lambda root=None: tmp_path / "bea")
    monkeypatch.setattr(launcher, "install", lambda: [tmp_path / "Bea.desktop"])
    client = local_client(app)
    said = client.get("/system").json()
    assert said["can_make_icon"] and not said["has_icon"]
    assert client.post("/system/icon").json() == {"where": 1}


def test_a_server_is_never_given_an_icon(monkeypatch):
    from src.web.app import app
    from tests.web import local_client

    monkeypatch.setenv("INVOCATION_ID", "systemd")
    client = local_client(app)
    assert client.get("/system").json()["can_make_icon"] is False
    assert client.post("/system/icon").status_code == 409
