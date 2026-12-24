"""Updating her in docker: either she ends up on the new version, or nothing moved.

The repositories are real, as in `test_updater`. Docker is not: `FakeDocker` is
an engine that remembers which image has which name and which version is in it,
and starts whatever it is told to, well or badly. What is tested is what the
updater does with that, above all when it goes wrong.
"""

import json
import os
import shutil
import signal
import sqlite3
import subprocess
import sys
from dataclasses import replace as changed
from pathlib import Path

import pytest

from src.core.update import backup, compose, docker, lock, runner, state
from src.core.update.compose import Container, DockerError, Setup
from src.core.update.reconcile import new_file_for
from src.core.update.version import declared
from tests.test_updater import OPERATING, ORIGINAL, SOUL, commit, git, read, replace, write

ROOT = Path(__file__).resolve().parents[1]

pytestmark = pytest.mark.skipif(
    shutil.which("git") is None or os.name == "nt",
    reason="needs git and a posix host; on windows the command runs inside WSL",
)


class FakeDocker(compose.Docker):
    """One engine, one container. `broken` versions start and are not well."""

    images: dict = {}  # name -> id
    versions: dict = {}  # id -> the version inside
    her = None
    broken: set = set()
    calls: list = []
    fail: dict = {}  # a verb -> what to raise when it is used
    on_start = None  # called with the version that starts

    def run(self, *args, timeout=0):
        type(self).calls.append(args)
        if args[0] == "tag":
            source, name = args[1:]
            type(self).images[name] = self.images.get(source, source)
        elif args[:2] == ("image", "rm"):
            pass
        else:
            raise AssertionError(f"unexpected: docker {' '.join(args)}")
        return ""

    def follow(self, *args, timeout=0):
        cls = type(self)
        verb = next((v for v in ("build", "stop", "up", "pull") if v in args), None)
        cls.calls.append(args)
        if verb in self.fail:
            problem = self.fail[verb]
            raise problem if isinstance(problem, BaseException) else DockerError(problem)
        if verb == "build":
            version = declared(read(self.root, "pyproject.toml"))
            image = f"sha-{version}-{len(cls.versions)}"
            cls.versions[image] = version
            cls.images["bea-test:latest"] = image
        elif verb == "stop":
            cls.her = changed(cls.her, status="exited", health="")
        elif verb == "up":
            image = self.images["bea-test:latest"]
            version = self.versions[image]
            if cls.on_start:
                cls.on_start(version)
            cls.her = changed(cls.her, image=image, status="running",
                              health="unhealthy" if version in self.broken else "healthy")

    def config(self):
        return {"name": "bea-test", "services": {"bea": {
            "image": "bea-test:latest", "build": {"context": "."},
            "volumes": [
                {"type": "bind", "source": str(self.root / "data"), "target": "/app/data"},
                {"type": "bind", "source": str(self.root / "state"), "target": "/app/state"},
            ]}}}

    def rootless(self):
        return False

    def containers(self):
        return [self.her] if self.her else []

    def image_id(self, name):
        return self.images.get(name) or (name if name in self.versions else "")

    def read_from_image(self, image, path):
        return f'[project]\nversion = "{self.versions[self.image_id(image)]}"\n'

    def logs(self, container_id, lines=200):
        return "a line she printed\n"

    @classmethod
    def verbs(cls):
        return [v for call in cls.calls for v in ("build", "stop", "up") if v in call]


def release(upstream: Path, version: str) -> str:
    write(upstream, "pyproject.toml", f'[project]\nname = "projectbea"\nversion = "{version}"\n')
    return commit(upstream, version)


@pytest.fixture
def world(tmp_path, monkeypatch):
    """An upstream on 1.0.0, a clone of it, and her running from that clone."""
    upstream, clone = tmp_path / "upstream", tmp_path / "clone"
    upstream.mkdir()
    git(upstream, "init", "-q")
    git(upstream, "symbolic-ref", "HEAD", "refs/heads/main")
    write(upstream, SOUL, "# Soul\n\nShe is the one we ship.\n")
    write(upstream, OPERATING, ORIGINAL)
    write(upstream, "docker-compose.yml", "services: {}\n")
    shutil.copy(ROOT / ".gitignore", upstream / ".gitignore")
    release(upstream, "1.0.0")
    git(tmp_path, "clone", "-q", str(upstream), str(clone))

    write(clone, "state/config.json", '{"name": "bea"}\n')
    write(clone, "state/.env", "KEY=secret\n")
    with sqlite3.connect(clone / "data/bea.db") as db:
        db.execute("CREATE TABLE messages (content TEXT)")
        db.execute("INSERT INTO messages VALUES ('before the update')")
    db.close()

    her = Container(id="c1", image="sha-old", user="1234:1234", status="running", health="healthy", restarts=0,
                    labels={"com.docker.compose.project": "bea-test"})
    for name, value in {"images": {"bea-test:latest": "sha-old"}, "versions": {"sha-old": "1.0.0"}, "her": her,
                        "broken": set(), "calls": [], "fail": {}, "on_start": None}.items():
        monkeypatch.setattr(FakeDocker, name, value)
    monkeypatch.setattr(docker, "Docker", FakeDocker)
    monkeypatch.setattr(docker, "POLL", 0.001)
    monkeypatch.setattr(runner, "_cached", None)
    monkeypatch.setattr(runner, "in_docker", lambda: False)
    monkeypatch.delenv("COMPOSE_FILE", raising=False)

    # the command owns its process, and here that process is the whole suite
    monkeypatch.setattr(docker, "quieten", lambda level: None)
    handlers = {name: signal.getsignal(name) for name in (signal.SIGHUP, signal.SIGTERM, signal.SIGINT)}
    yield upstream, clone
    for name, handler in handlers.items():
        signal.signal(name, handler)


def update(clone: Path, *extra: str) -> int:
    return docker.main(["--root", str(clone), *extra])


def messages(clone: Path) -> list:
    db = sqlite3.connect(clone / "data/bea.db")
    try:
        return [row[0] for row in db.execute("SELECT content FROM messages")]
    finally:
        db.close()


def her_version() -> str:
    return FakeDocker.versions[FakeDocker.her.image]


def everything(clone: Path) -> dict:
    """What a way back has to give back, byte for byte."""
    paths = [*(clone / "data/prompts").glob("*"), *(clone / "state").glob("*"),
             clone / state.STATE_FILE, clone / "pyproject.toml"]
    return {str(p.relative_to(clone)): p.read_bytes() for p in paths if p.is_file()}


# --- it works -------------------------------------------------------------------


def test_an_edited_prompt_is_merged_and_she_runs_the_new_version(world):
    upstream, clone = world
    replace(clone, OPERATING, "She is curious.", "She is sarcastic and tired.")
    replace(upstream, OPERATING, "Use the speak tool.", "Use the speak tool, never narrate.")
    head = release(upstream, "1.1.0")

    assert update(clone) == 0

    merged = read(clone, OPERATING)
    assert "She is sarcastic and tired." in merged and "never narrate" in merged
    assert her_version() == "1.1.0"
    assert state.load(clone).bases[OPERATING] == head
    assert not (clone / docker.JOURNAL).exists()


def test_a_prompt_in_conflict_keeps_yours_and_leaves_the_new_one_beside_it(world, capsys):
    upstream, clone = world
    replace(clone, OPERATING, "She is curious.", "She is sarcastic.")
    mine = read(clone, OPERATING)
    replace(upstream, OPERATING, "She is curious.", "She is warm.")
    release(upstream, "1.1.0")

    assert update(clone) == 0

    assert read(clone, OPERATING) == mine
    assert "She is warm." in new_file_for(clone, OPERATING).read_text(encoding="utf-8")
    assert her_version() == "1.1.0"
    assert f"{OPERATING}.new" in capsys.readouterr().out


@pytest.mark.parametrize("choice, kept", [("--mine", "She is sarcastic."), ("--theirs", "She is warm.")])
def test_a_conflict_is_settled_from_the_host_and_does_not_come_back(world, choice, kept):
    upstream, clone = world
    replace(clone, OPERATING, "She is curious.", "She is sarcastic.")
    replace(upstream, OPERATING, "She is curious.", "She is warm.")
    head = release(upstream, "1.1.0")
    update(clone)

    assert update(clone, choice, "operating.md") == 0

    assert kept in read(clone, OPERATING)
    assert not new_file_for(clone, OPERATING).exists()
    assert state.load(clone).bases[OPERATING] == head


def test_she_is_stopped_only_once_the_new_image_exists(world):
    upstream, clone = world
    release(upstream, "1.1.0")

    update(clone)

    assert FakeDocker.verbs()[:3] == ["build", "stop", "up"]


def test_what_depends_on_her_is_started_once_she_is_healthy(world):
    """A proxy that waits for her would otherwise make `up` wait, past any limit of ours."""
    upstream, clone = world
    release(upstream, "1.1.0")

    update(clone)

    her, everything_else = [c for c in FakeDocker.calls if "up" in c]
    assert her[-1] == "bea" and everything_else[-1] == "--no-build"


def test_the_backup_holds_settings_keys_and_what_she_was_told_during_the_build(world):
    upstream, clone = world
    release(upstream, "1.1.0")
    follow = FakeDocker.follow

    def talked_to_meanwhile(self, *args, timeout=0):
        follow(self, *args, timeout=timeout)
        if "build" in args:
            with sqlite3.connect(clone / "data/bea.db") as db:
                db.execute("INSERT INTO messages VALUES ('during the build')")
            db.close()

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(FakeDocker, "follow", talked_to_meanwhile)
        assert update(clone) == 0

    saved = next((clone / backup.BACKUP_ROOT).iterdir())
    assert (saved / "state/.env").read_text() == "KEY=secret\n"
    assert (saved / "state/config.json").is_file()
    copy = sqlite3.connect(saved / "data/bea.db")
    assert copy.execute("SELECT count(*) FROM messages").fetchone() == (2,)
    copy.close()


def test_nothing_new_touches_neither_the_image_nor_her(world):
    _, clone = world

    assert update(clone) == 0

    assert FakeDocker.verbs() == []


def test_code_pulled_by_hand_and_never_built_is_built(world):
    """The checkout is current and she is not: `git pull` ran, the build never did."""
    upstream, clone = world
    release(upstream, "1.1.0")
    git(clone, "pull", "-q")

    assert update(clone) == 0

    assert her_version() == "1.1.0"


def test_she_is_not_started_when_she_was_not_running(world):
    upstream, clone = world
    FakeDocker.her = changed(FakeDocker.her, status="exited", health="")
    release(upstream, "1.1.0")

    assert update(clone) == 0

    assert FakeDocker.verbs() == ["build"]


# --- it stops before anything is built --------------------------------------------


def test_a_fetch_that_fails_builds_nothing(world, capsys):
    upstream, clone = world
    replace(clone, SOUL, "She is the one we ship.", "She is mine.")
    release(upstream, "1.1.0")
    before = everything(clone)
    git(clone, "remote", "set-url", "origin", str(upstream.parent / "gone"))

    assert update(clone) == 1

    assert FakeDocker.verbs() == []
    assert everything(clone) == before
    assert not (clone / docker.JOURNAL).exists()
    assert "Nothing was built" in capsys.readouterr().out


def test_code_that_is_not_the_expected_version_is_never_built(world, monkeypatch):
    upstream, clone = world
    release(upstream, "1.1.0")
    monkeypatch.setattr(docker.runner, "apply", lambda *a, **k: runner.Report(
        status=runner.UPDATED, headline="Updated", to_sha="f" * 40))

    assert update(clone) == 1

    assert FakeDocker.verbs() == []


def test_a_backup_that_misses_the_database_stops_the_update(world, capsys):
    upstream, clone = world
    release(upstream, "1.1.0")
    (clone / "data/bea.db").write_bytes(b"this is not a database at all, and long enough to be read" * 40)
    before = everything(clone)

    assert update(clone) == 1

    assert everything(clone) == before and FakeDocker.verbs() == []
    assert "backup is not complete" in capsys.readouterr().out


def test_an_edited_compose_file_is_pointed_at_the_override(world, capsys):
    upstream, clone = world
    write(clone, "docker-compose.yml", "services: {mine: {}}\n")
    release(upstream, "1.1.0")

    assert update(clone) == 1

    assert FakeDocker.verbs() == []
    assert "docker-compose.override.yml" in capsys.readouterr().out


def test_root_in_a_folder_of_somebody_else_is_refused_before_it_writes(world, monkeypatch, capsys):
    _, clone = world
    if clone.stat().st_uid == 0:
        os.chown(clone, 1234, 1234)
    monkeypatch.setattr(docker.os, "geteuid", lambda: 0)

    assert update(clone) == 1

    assert not (clone / docker.LOG).exists()
    assert "not as root" in capsys.readouterr().out


def test_an_image_already_deleted_is_refused_because_there_is_no_way_back(world, capsys):
    upstream, clone = world
    release(upstream, "1.1.0")
    FakeDocker.versions = {}

    assert update(clone) == 1

    assert FakeDocker.verbs() == []
    assert "up -d --no-build" in capsys.readouterr().out


# --- it goes back -------------------------------------------------------------------


def test_a_build_that_fails_leaves_the_checkout_as_it_was(world):
    upstream, clone = world
    replace(clone, OPERATING, "She is curious.", "She is sarcastic.")
    before = everything(clone)
    head = git(clone, "rev-parse", "HEAD")
    replace(upstream, OPERATING, "Use the speak tool.", "Use it.")
    release(upstream, "1.1.0")
    FakeDocker.fail = {"build": "npm ci: network unreachable"}

    assert update(clone) == 1

    assert everything(clone) == before and git(clone, "rev-parse", "HEAD") == head
    assert FakeDocker.verbs() == ["build"], "she was never stopped"

    FakeDocker.fail = {}
    assert update(clone) == 0
    assert her_version() == "1.1.0" and "She is sarcastic." in read(clone, OPERATING)


def test_a_version_that_is_not_healthy_is_undone(world, capsys):
    upstream, clone = world
    # a conflict already waiting, so the bookkeeping of the merge has to come back too
    replace(clone, OPERATING, "She is curious.", "She is sarcastic.")
    replace(upstream, OPERATING, "She is curious.", "She is warm.")
    release(upstream, "1.1.0")
    update(clone)
    replace(clone, SOUL, "She is the one we ship.", "She is mine.")
    before, head = everything(clone), git(clone, "rev-parse", "HEAD")

    replace(upstream, OPERATING, "Use the speak tool.", "Use it.")
    write(upstream, "data/prompts/extra.md", "a prompt the old version never had\n")
    git(upstream, "rm", "-q", SOUL)
    release(upstream, "1.2.0")
    FakeDocker.broken = {"1.2.0"}

    assert update(clone) == 1

    assert her_version() == "1.1.0" and FakeDocker.her.health == "healthy"
    assert everything(clone) == before and git(clone, "rev-parse", "HEAD") == head
    assert not (clone / docker.JOURNAL).exists()
    said = capsys.readouterr().out
    assert "back on the previous version (1.1.0)" in said and "a line she printed" in said


def _writes_when_it_starts(clone: Path, statement: str):
    def start(version):
        if version == "1.1.0":
            with sqlite3.connect(clone / "data/bea.db") as db:
                db.execute(statement)
                db.execute("INSERT INTO messages (content) VALUES ('from the new version')")
            db.close()
    return staticmethod(start)


def test_a_database_the_new_version_changed_goes_back_and_the_changed_one_is_kept(world):
    upstream, clone = world
    release(upstream, "1.1.0")
    FakeDocker.broken = {"1.1.0"}
    FakeDocker.on_start = _writes_when_it_starts(clone, "ALTER TABLE messages ADD COLUMN mood TEXT")

    assert update(clone) == 1

    assert messages(clone) == ["before the update"]
    saved = next((clone / backup.BACKUP_ROOT).iterdir())
    kept = sqlite3.connect(saved / "after/data/bea.db")
    assert kept.execute("SELECT count(*) FROM messages").fetchone() == (2,)
    kept.close()


def test_a_database_whose_tables_did_not_change_is_left_alone(world):
    upstream, clone = world
    release(upstream, "1.1.0")
    FakeDocker.broken = {"1.1.0"}
    FakeDocker.on_start = _writes_when_it_starts(clone, "SELECT 1")

    assert update(clone) == 1

    assert messages(clone) == ["before the update", "from the new version"]


def test_a_prompt_edited_during_the_build_is_kept_aside_when_it_goes_back(world, capsys):
    upstream, clone = world
    release(upstream, "1.1.0")
    FakeDocker.broken = {"1.1.0"}
    FakeDocker.on_start = staticmethod(
        lambda version: write(clone, SOUL, "written meanwhile\n") if version == "1.1.0" else None)

    assert update(clone) == 1

    saved = next((clone / backup.BACKUP_ROOT).iterdir())
    assert read(saved / "after", SOUL) == "written meanwhile\n"
    assert f"You edited {SOUL}" in capsys.readouterr().out


# --- it is interrupted, and run again --------------------------------------------------


def test_the_second_run_builds_what_the_first_never_did(world):
    upstream, clone = world
    replace(clone, OPERATING, "She is curious.", "She is sarcastic.")
    replace(upstream, OPERATING, "Use the speak tool.", "Use it.")
    release(upstream, "1.1.0")
    FakeDocker.fail = {"build": KeyboardInterrupt()}
    assert update(clone) == 130
    assert her_version() == "1.0.0", "she kept running"

    FakeDocker.fail = {}
    assert update(clone) == 0

    assert her_version() == "1.1.0"
    assert "She is sarcastic." in read(clone, OPERATING) and "Use it." in read(clone, OPERATING)


def test_the_second_run_still_goes_all_the_way_back(world):
    """The way back is to where the first run started, not to where it died."""
    upstream, clone = world
    replace(clone, OPERATING, "She is curious.", "She is sarcastic.")
    before = everything(clone)
    release(upstream, "1.1.0")
    FakeDocker.fail = {"build": KeyboardInterrupt()}
    update(clone)
    FakeDocker.fail, FakeDocker.broken = {}, {"1.1.0", "1.2.0"}
    release(upstream, "1.2.0")

    assert update(clone) == 1

    assert her_version() == "1.0.0" and everything(clone) == before


def test_a_run_that_died_while_she_restarted_is_finished_without_losing_the_old_database(world):
    upstream, clone = world
    release(upstream, "1.1.0")
    FakeDocker.on_start = _writes_when_it_starts(clone, "ALTER TABLE messages ADD COLUMN mood TEXT")
    with pytest.MonkeyPatch.context() as patch:
        def die(self, image):
            raise KeyboardInterrupt
        patch.setattr(docker.Update, "_wait_until_healthy", die)
        assert update(clone) == 130
    FakeDocker.on_start, FakeDocker.broken = None, {"1.1.0"}

    assert update(clone) == 1

    assert her_version() == "1.0.0"
    assert messages(clone) == ["before the update"], "the copy from before the first start was overwritten"


def test_a_way_back_that_was_cut_short_is_finished_first(world):
    upstream, clone = world
    replace(clone, SOUL, "She is the one we ship.", "She is mine.")
    before = everything(clone)
    release(upstream, "1.1.0")
    FakeDocker.broken = {"1.1.0"}
    with pytest.MonkeyPatch.context() as patch:
        def die(self):
            raise KeyboardInterrupt
        patch.setattr(docker.Update, "_tree_back", die)
        assert update(clone) == 130

    assert update(clone) == 1

    assert her_version() == "1.0.0" and everything(clone) == before
    assert not (clone / docker.JOURNAL).exists()


def test_two_updates_at_once_are_refused(world, capsys):
    upstream, clone = world
    release(upstream, "1.1.0")

    with docker.alone(clone):
        assert update(clone) == 1

    assert FakeDocker.verbs() == []
    assert "already running" in capsys.readouterr().out


def test_the_lock_of_a_run_that_was_killed_does_not_hold_up_the_next(world):
    upstream, clone = world
    release(upstream, "1.1.0")
    with lock.held(clone, docker.SOURCE):
        assert update(clone) == 0


# --- how she was started is how she is started again -------------------------------------


def _started_with(files: str, **more) -> Container:
    return Container(id="c", image="i", user=more.pop("user", "1234:1234"), status="running", health="healthy",
                     restarts=0, labels={"com.docker.compose.project": "p",
                                         "com.docker.compose.project.config_files": files}, **more)


def test_the_default_files_are_left_to_compose_so_an_override_counts():
    found = compose.setup_of(_started_with("/x/docker-compose.yml,/x/docker-compose.override.yml"))

    assert found.files == [] and found.project == "p"


def test_the_online_files_are_used_again():
    found = compose.setup_of(_started_with("/x/docker-compose.online.yml,/x/mine.yml"))

    assert found.files == ["/x/docker-compose.online.yml", "/x/mine.yml"]


def test_the_user_she_writes_as_does_not_change():
    """Rootless docker runs her as 0, whoever types the command."""
    assert compose.setup_of(_started_with("", user="0:0")).env == {"BEA_UID": "0", "BEA_GID": "0"}


def test_the_domain_given_on_the_command_line_is_remembered():
    her = _started_with("", env={"BEA_PUBLIC_URL": "https://bea.example.com", "BEA_OWNER_USERNAME": "me"})

    assert docker._online_values(her) == {"BEA_DOMAIN": "bea.example.com", "BEA_OWNER_USERNAME": "me"}


def test_a_first_start_on_rootless_docker_writes_as_the_owner(world, monkeypatch):
    _, clone = world
    monkeypatch.delenv("BEA_UID", raising=False)
    monkeypatch.setattr(FakeDocker, "her", None)
    monkeypatch.setattr(FakeDocker, "rootless", lambda self: True)
    run = docker.Update(clone)

    run._find()

    assert run.docker.setup.env == {"BEA_UID": "0", "BEA_GID": "0"}


def test_every_compose_command_repeats_the_files_the_name_and_the_env_file():
    engine = compose.Docker(Path("/x"), Setup(files=["/x/a.yml"], env_files=["/x/e"], project="p"))

    assert engine.compose("up") == ["compose", "--project-directory", "/x", "--env-file", "/x/e",
                                    "-f", "/x/a.yml", "-p", "p", "up"]


@pytest.mark.parametrize("path, seen", [
    ("data/bea.db", "data/bea.db"), ("/app/data/deep/m.db", "data/deep/m.db"), ("/elsewhere/m.db", "data/bea.db")])
def test_her_database_is_found_from_the_host(path, seen):
    assert docker._database({"skills": {"memory": {"db_path": path}}}) == seen


# --- the host needs nothing installed ------------------------------------------------------


def test_the_updater_starts_on_a_bare_python():
    """No site-packages: a server with docker has none of her dependencies."""
    result = subprocess.run(
        [sys.executable, "-I", "-S", "-c",
         f"import sys; sys.path.insert(0, {str(ROOT)!r}); import src.core.update.docker"],
        capture_output=True, text=True)

    assert result.returncode == 0, result.stderr


def _script(tmp_path: Path, *programs: str) -> subprocess.CompletedProcess:
    """Runs the shell half with only these programs on PATH."""
    for name in ("dirname", "uname", *programs):
        found = shutil.which(name)
        if found:
            (tmp_path / name).symlink_to(found)
    return subprocess.run(["/bin/sh", str(ROOT / "tools/docker-update.sh")], capture_output=True, text=True,
                          env={"PATH": str(tmp_path)})


def test_what_is_missing_is_named_with_the_command_that_installs_it(tmp_path):
    result = _script(tmp_path)

    assert result.returncode == 1
    assert "git is missing" in result.stderr
    assert "https://get.docker.com" in result.stderr
    assert "python 3.9" in result.stderr and "astral.sh/uv/install.sh" in result.stderr
    assert "Nothing was changed" in result.stderr


def test_the_journal_of_another_version_is_not_guessed_at(world, capsys):
    _, clone = world
    write(clone, str(docker.JOURNAL), json.dumps({"something": "else"}))

    assert update(clone) == 1

    assert FakeDocker.verbs() == []
    assert "cannot be read" in capsys.readouterr().out
