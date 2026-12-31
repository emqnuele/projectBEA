"""The half of the installer the two shells share, and the end of it."""

import importlib.util
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from src.setup import arrive

ROOT = Path(__file__).resolve().parents[1]
HERS = '[project]\nname = "projectbea"\n'


@pytest.fixture
def bootstrap(monkeypatch):
    for name in ("BEA_DIR", "BEA_REPO", "BEA_BRANCH"):
        monkeypatch.delenv(name, raising=False)
    spec = importlib.util.spec_from_file_location("bootstrap", ROOT / "tools" / "bootstrap.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module.time, "sleep", lambda s: None)
    return module


def git(folder, *args):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false", *args],
                   cwd=folder, check=True, capture_output=True)


@pytest.fixture
def origin(tmp_path):
    if shutil.which("git") is None:
        pytest.skip("building a repository needs git")
    folder = tmp_path / "origin"
    folder.mkdir()
    git(folder, "init", "-b", "main")
    (folder / "pyproject.toml").write_text(HERS, encoding="utf-8")
    git(folder, "add", "-A")
    git(folder, "commit", "-m", "one")
    (folder / "second.txt").write_text("two\n", encoding="utf-8")
    git(folder, "add", "-A")
    git(folder, "commit", "-m", "two")
    return folder


def test_she_goes_in_the_folder_the_terminal_is_in(bootstrap, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert bootstrap.where() == Path.cwd() / "projectBEA"


def test_running_it_again_finds_the_same_folder(bootstrap, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "projectBEA").mkdir()
    (tmp_path / "projectBEA" / "pyproject.toml").write_text(HERS, encoding="utf-8")
    assert bootstrap.where() == Path.cwd() / "projectBEA"


def test_somebody_elses_folder_of_that_name_is_left_alone(bootstrap, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "projectBEA").mkdir()
    (tmp_path / "projectBEA" / "thesis.doc").write_text("mine", encoding="utf-8")
    assert bootstrap.where() == Path.cwd() / "projectBEA-2"
    monkeypatch.setenv("BEA_DIR", str(tmp_path / "projectBEA"))
    with pytest.raises(bootstrap.Gone):
        bootstrap.where()


def test_a_terminal_opened_in_the_system_folder_installs_at_home(bootstrap, tmp_path, monkeypatch):
    system, home = tmp_path / "Windows", tmp_path / "home"
    (system / "System32").mkdir(parents=True)
    home.mkdir()
    monkeypatch.chdir(system / "System32")
    monkeypatch.setenv("SystemRoot", str(Path.cwd().parent))
    monkeypatch.setattr(bootstrap.Path, "home", lambda: home)
    assert bootstrap.where() == home / "projectBEA"


@pytest.mark.parametrize("has_git", [True, False])
def test_what_arrives_is_an_ordinary_checkout(bootstrap, origin, tmp_path, monkeypatch, has_git):
    monkeypatch.setattr(bootstrap, "git_works", lambda: has_git)
    monkeypatch.setattr(bootstrap, "REPO", origin.as_uri() if has_git else str(origin))
    target = tmp_path / "home" / "projectBEA"
    bootstrap.fetch(target)

    def asked(*args):
        return subprocess.run(["git", *args], cwd=target, capture_output=True, text=True, check=True).stdout.strip()

    assert bootstrap.is_hers(target) and (target / "second.txt").is_file()
    assert asked("status", "--porcelain") == ""
    assert asked("rev-parse", "--abbrev-ref", "HEAD@{u}") == "origin/main"
    assert asked("rev-list", "--count", "HEAD") == "1", "the whole history came along"
    assert [p.name for p in target.parent.iterdir()] == ["projectBEA"], "something was left beside her"


def test_a_download_that_never_works_leaves_nothing_and_says_what_to_do(bootstrap, tmp_path, monkeypatch):
    tries = []

    def halfway(into):
        into.mkdir()
        (into / "half").write_text("x", encoding="utf-8")
        tries.append(into)
        raise OSError("connection reset")

    monkeypatch.setattr(bootstrap, "git_works", lambda: False)
    monkeypatch.setattr(bootstrap, "_without_git", halfway)
    with pytest.raises(bootstrap.Gone, match="internet connection"):
        bootstrap.fetch(tmp_path / "home" / "projectBEA")
    assert len(tries) == bootstrap.TRIES
    assert list((tmp_path / "home").iterdir()) == []


def test_a_mac_without_the_tools_of_apple_has_no_git(bootstrap, monkeypatch):
    asked = []

    def run(command, **_):
        asked.append(command[0])
        return subprocess.CompletedProcess(command, 2)

    monkeypatch.setattr(bootstrap.sys, "platform", "darwin")
    monkeypatch.setattr(bootstrap.shutil, "which", lambda name: "/usr/bin/git")
    monkeypatch.setattr(bootstrap.subprocess, "run", run)
    assert not bootstrap.git_works()
    assert "/usr/bin/git" not in asked, "running it opens a window asking to install a gigabyte"


def test_the_app_is_told_how_it_goes_and_does_the_rest_itself(bootstrap, tmp_path, monkeypatch, capsys):
    target = tmp_path / "projectBEA"
    monkeypatch.setattr(bootstrap, "APP", True)
    monkeypatch.setattr(bootstrap.sys, "argv", ["bootstrap.py"])
    monkeypatch.setenv("BEA_DIR", str(target))
    monkeypatch.setattr(bootstrap, "fetch", lambda folder: folder.mkdir())
    monkeypatch.setattr(bootstrap, "uv", lambda: sys.executable)
    monkeypatch.setattr(bootstrap, "_run_aloud", lambda command, folder: subprocess.CompletedProcess(command, 0, "", ""))
    monkeypatch.setattr(bootstrap.subprocess, "call", lambda *a, **k: pytest.fail("the app opens her, not this"))
    assert bootstrap.main() == 0
    said = [json.loads(line[5:]) for line in capsys.readouterr().out.splitlines() if line.startswith("@bea ")]
    assert said == [{"event": "folder", "path": str(target)}, {"event": "step", "step": "download"},
                    {"event": "step", "step": "packages"}]


def test_each_package_is_named_to_the_app_as_it_goes_by(bootstrap, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(bootstrap, "APP", True)
    done = bootstrap._run_aloud([sys.executable, "-c", "print('Downloading numpy (16.0MiB)'); print('Downloading rich (512.0KiB)');"
                                  "print('Built x'); print(' Downloaded numpy'); exit(3)"],
                                tmp_path)
    assert done.returncode == 3 and "Built x" in done.stdout
    told = [json.loads(line.removeprefix("@bea ")) for line in capsys.readouterr().out.splitlines()]
    assert told == [
        {"event": "packages", "waiting": [["numpy", 16.0]], "done": 0.0, "total": 16.0},
        {"event": "packages", "waiting": [["numpy", 16.0], ["rich", 0.5]], "done": 0.0, "total": 16.5},
        {"event": "packages", "waiting": [["rich", 0.5]], "done": 16.0, "total": 16.5},
    ]


# --- the end of it -------------------------------------------------------------


@pytest.fixture
def machine(monkeypatch, tmp_path):
    """A computer she has just been downloaded on, with a browser and nothing running."""
    seen = {"started": 0, "awake": False}

    def start(icon):
        seen["started"] += 1
        seen["awake"] = True
        return True

    for name in ("BEA_SETUP", "BEA_START"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(arrive.node, "install", lambda project: (True, ""))
    monkeypatch.setattr(arrive.launcher, "install", lambda: [tmp_path / "Bea"])
    monkeypatch.setattr(arrive.browser, "there_is_one", lambda: True)
    monkeypatch.setattr(arrive, "start", start)
    monkeypatch.setattr(arrive, "_awake", lambda: "http://127.0.0.1:8000" if seen["awake"] else None)
    monkeypatch.setattr(arrive, "_in_the_terminal", lambda: seen.update(asked=True) or 0)
    # main() silences her loggers for the process it owns, which is not this one
    monkeypatch.setattr(arrive.logging, "disable", lambda level: None)
    return seen


def test_she_is_open_when_the_installer_ends(machine, capsys):
    assert arrive.main() == 0
    assert machine["started"] == 1 and "asked" not in machine
    assert "open in your browser" in capsys.readouterr().out


@pytest.mark.parametrize("how", ["no browser", "asked for"])
def test_the_questions_are_asked_in_the_terminal_where_there_is_no_browser(machine, monkeypatch, how):
    if how == "no browser":
        monkeypatch.setattr(arrive.browser, "there_is_one", lambda: False)
    else:
        monkeypatch.setenv("BEA_SETUP", "terminal")
    assert arrive.main() == 0
    assert machine["asked"] and not machine["started"]


def test_she_can_be_installed_without_being_started(machine, monkeypatch):
    monkeypatch.setenv("BEA_START", "no")
    assert arrive.main() == 0
    assert not machine["started"]


def test_one_who_does_not_wake_up_is_said_with_where_to_look(machine, monkeypatch, capsys):
    monkeypatch.setattr(arrive, "wait_for_her", lambda: None)
    assert arrive.main() == 1
    assert "bea.log" in capsys.readouterr().out


def test_an_installation_that_worked_ends_asking_for_a_star(monkeypatch, capsys):
    monkeypatch.delenv("BEA_SETUP", raising=False)
    monkeypatch.delenv("BEA_START", raising=False)
    # it silences the whole process, and the tests after this one read the log
    monkeypatch.setattr(arrive.logging, "disable", lambda level: None)
    monkeypatch.setattr(arrive.node, "named", lambda name: name)
    monkeypatch.setattr(arrive.node, "install", lambda job: (True, ""))
    monkeypatch.setattr(arrive.launcher, "install", lambda: [])
    monkeypatch.setattr(arrive.browser, "there_is_one", lambda: True)
    monkeypatch.setattr(arrive, "_awake", lambda: None)
    monkeypatch.setattr(arrive, "start", lambda icon: True)
    monkeypatch.setattr(arrive, "wait_for_her", lambda: "http://127.0.0.1:8000")
    assert arrive.main() == 0
    assert capsys.readouterr().out.rstrip().endswith(arrive.banner.STAR)

    monkeypatch.setattr(arrive, "wait_for_her", lambda: None)
    assert arrive.main() == 1
    assert arrive.banner.REPO not in capsys.readouterr().out, "she did not wake up: not the time to ask"
