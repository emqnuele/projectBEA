"""Updating an install that runs in docker, from the machine that runs it.

Inside the container there is no git and nothing may be written to the code, so
this runs on the host: `make docker-update`, or `tools/docker-update.sh`. The
prompts, the merge and the backup are `runner`'s, the same as without docker.
What is added here is the image, and the way back.

**Either she is on the new version and healthy, or everything is as it was.** The
old version keeps running until the new image exists. If the new one does not
come up, the image, the checkout, the prompts and, when its tables changed, the
database go back to what they were.

**It can stop anywhere.** What has been done so far is in a journal on disk, and
the next run reads it before anything else: it finishes a switch or a way back
that was cut short, and carries on with a build that never happened.

Runs on the standard library of python 3.9: a server that only has docker on it
should not need a toolchain to update her.
"""

import argparse
import hashlib
import json
import logging
import os
import re
import shutil
import signal
import sys
import time
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import IO, Any, Callable, Dict, Iterator, List, Optional

from src.core.update import backup, lock, runner, state
from src.core.update.compose import (
    BUILD,
    SERVICE,
    Container,
    Docker,
    DockerError,
    Setup,
    setup_of,
)
from src.core.update.gitrepo import GitError, Repo
from src.core.update.reconcile import NEW_SUFFIX, PROMPTS, pending_reviews, resolve
from src.core.update.version import UNKNOWN, declared
from src.utils.files import atomic_write_text
from src.utils.logger import quieten

JOURNAL = Path("data/.docker-update.json")
# held open and locked for the whole run, so a second one can tell it is not alone
LOG = Path("data/.docker-update.log")
SOURCE = "docker"

BUILDING, SWITCHING, GOING_BACK = "building", "switching", "going back"

# her image gives itself 120 s to start and three tries 30 s apart
PATIENCE = 6 * 60
# with the healthcheck switched off, staying up this long is all there is to see
STEADY = 30
GIVE_UP_AFTER_RESTARTS = 3
POLL = 2.0

OK, STOPPED, INTERRUPTED = 0, 1, 130


class Stop(Exception):
    """The run ends here. `hints` are commands to copy."""

    def __init__(self, headline: str, detail: str = "", hints: Optional[List[str]] = None):
        super().__init__(headline)
        self.headline, self.detail, self.hints = headline, detail, hints or []


@dataclass
class Journal:
    """Everything the way back needs, written before the thing it undoes."""

    phase: str
    base: str
    target: str
    snapshot: str
    image: str
    rollback_image: str = ""
    old_version: str = ""
    was_up: bool = False
    built: str = ""
    # what only she writes: her settings and keys, and the database
    kept: List[str] = field(default_factory=list)
    database: str = backup.DATABASE
    # the prompts as the merge left them, to notice one edited since
    merged: Dict[str, str] = field(default_factory=dict)
    saved_at_switch: bool = False
    data_back: bool = False
    tree_back: bool = False
    setup: Dict[str, Any] = field(default_factory=dict)


class Screen:
    """The terminal and the log. A terminal that has gone away is not an error."""

    def __init__(self, log: Optional[IO[str]] = None):
        self.log = log
        self.tty = sys.stdout.isatty()
        self._passing = False

    def say(self, text: str = "") -> None:
        self._write(self._clear() + text + "\n")
        if self.log:
            self.log.write(text + "\n")
            self.log.flush()

    def step(self, mark: str, label: str, detail: str = "") -> None:
        self.say(f"  {mark} {label}" + (f"  ({detail})" if detail else ""))

    def passing(self, line: str) -> None:
        """One line that the next one replaces."""
        if not self.tty:
            return
        width = max(20, shutil.get_terminal_size().columns - 6)
        self._write(self._clear() + "    " + re.sub(r"[\x00-\x1f\x7f]", "", line)[:width])
        self._passing = True

    def _clear(self) -> str:
        was, self._passing = self._passing, False
        return "\r\x1b[K" if was else ""

    def _write(self, text: str) -> None:
        try:
            sys.stdout.write(text)
            sys.stdout.flush()
        except (OSError, ValueError):
            pass


class Update:
    def __init__(self, root: Path, files: Optional[List[str]] = None, project: str = "",
                 patience: float = PATIENCE, log: Optional[IO[str]] = None):
        self.root = Path(root).resolve()
        self.repo = Repo(self.root)
        self.screen = Screen(log)
        self.patience = patience
        self.docker = Docker(self.root, Setup(files=[str(Path(f).resolve()) for f in files or []],
                                              project=project), log, self.screen.passing)
        self.journal: Optional[Journal] = None
        self.image = ""
        self.others: Dict[str, str] = {}
        self.plan = backup.Plan(strict=True)
        self._deaf: Dict[int, Any] = {}

    # --- the run ---------------------------------------------------------------

    def run(self) -> int:
        self.journal = self._load()
        container = self._find()

        if self.journal and self.journal.phase == GOING_BACK:
            self.screen.say("  The last update was being undone when it was interrupted. Finishing that first.")
            self._go_back("the last update was interrupted while it was being undone")
        self._look(container)
        if self.journal and self.journal.phase == SWITCHING:
            self.screen.say("  The last update was interrupted while she was restarting. Finishing that first.")
            self._switch()
            self._close("The interrupted update is finished")
            container = self._find()
        self._forget_unless_moved()

        report = self._fetch_and_merge(container)
        if self.journal is None:
            if container and self._version_of(container) == self._version_here():
                self.screen.say()
                self.screen.say(f"  Nothing to do: she is already on {self._version_here()}.")
                self._mention_reviews()
                return OK
            self._start_journal(container, self.repo.head(), self.repo.head(), self._snapshot())
        self._remember_prompts()

        self._build()
        if self._journal().was_up:
            self._switch()
        self._close("Updated", report)
        self._mention_reviews()
        return OK

    # --- before anything changes -------------------------------------------------

    def _find(self) -> Optional[Container]:
        """Her container, and with it how she was started: the files, the name, the user."""
        docker, asked = self.docker, self.docker.setup
        found = docker.containers()
        up = [c for c in found if c.up]
        if len(up) > 1:
            raise Stop("She is running more than once from this folder",
                       "Say which one with `-p`: " + ", ".join(c.project for c in up))
        container = (up or found or [None])[0]

        known = Setup(**self.journal.setup) if self.journal else setup_of(container) if container else Setup()
        chosen = asked.files or os.getenv("COMPOSE_FILE") or self._in_env_file("COMPOSE_FILE")
        known.files = asked.files if chosen else known.files
        known.project = asked.project or known.project
        if container is None and not self.journal:
            known.env = self._who_writes()
        if container:
            for name, value in _online_values(container).items():
                if name not in os.environ and not self._in_env_file(name):
                    known.env.setdefault(name, value)
        docker.setup = known
        return container

    def _look(self, container: Optional[Container]) -> None:
        """Everything that can be refused is refused here."""
        for folder in (".git", "data", PROMPTS):
            if (self.root / folder).exists() and not os.access(self.root / folder, os.W_OK):
                raise Stop(f"You cannot write to {folder}",
                           "It belongs to another user. If it should be yours:",
                           [f"sudo chown -R $(id -u):$(id -g) {self.root / folder}"])

        if container and container.up and not self.docker.image_id(container.image):
            raise Stop("The image she runs on is gone, so there would be no way back. Nothing was changed",
                       "It was rebuilt without restarting her. Start her on the image you already have, "
                       "then run this again:", [self.docker.command("up", "-d", "--no-build")])

        config = self.docker.config()
        service = (config.get("services") or {}).get(SERVICE)
        if not service:
            raise Stop(f"The compose files do not define a `{SERVICE}` service")
        if not service.get("build"):
            raise Stop("The compose files do not build her image",
                       f"`{SERVICE}` has no `build:`, so new code in this folder would never reach her.")
        self.image = service.get("image") or f"{config.get('name')}-{SERVICE}"
        self.others = {name: other["image"] for name, other in config["services"].items()
                       if other.get("image") and not other.get("build")}
        self._plan_backup(service)
        self.screen.step("✓", "Checking docker", f"{'running' if container and container.up else 'not running'}, "
                                                 f"image {self.image}")

    def _plan_backup(self, service: dict) -> None:
        mounts = {v.get("target"): v for v in service.get("volumes") or []}
        data = mounts.get("/app/data") or {}
        if data.get("type") != "bind" or os.path.realpath(data["source"]) != str(self.root / "data"):
            raise Stop("She does not keep her data in ./data of this folder",
                       "The prompts she reads are then not the ones git updates, and merging the new "
                       "version into the wrong copy would change nothing. Mount ./data on /app/data.")

        extras = [str(state.STATE_FILE),
                  *(str(p.relative_to(self.root)) for p in (self.root / PROMPTS).glob(f"*{NEW_SUFFIX}"))]
        kept = mounts.get("/app/state") or {}
        config: dict = {}
        if kept.get("type") == "bind":
            folder = Path(os.path.realpath(kept["source"]))
            extras += [os.path.relpath(p, self.root) if folder.is_relative_to(self.root) else str(p)
                       for p in sorted(folder.glob("*")) if p.is_file()]
            try:
                config = json.loads((folder / "config.json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                pass
        self.plan = backup.Plan(extras=tuple(extras), database=_database(config), strict=True)

    def _who_writes(self) -> Dict[str, str]:
        """The container's user when none ever ran here: the owner of ./data, as docker sees them."""
        if "BEA_UID" in os.environ or self._in_env_file("BEA_UID"):
            return {}
        if self.docker.rootless():
            return {"BEA_UID": "0", "BEA_GID": "0"}  # root in there is the user out here
        return {"BEA_UID": str(os.getuid()), "BEA_GID": str(os.getgid())}

    def _in_env_file(self, name: str) -> bool:
        files = self.docker.setup.env_files or [str(self.root / ".env")]
        for path in files:
            try:
                text = Path(path).read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            if re.search(rf"^\s*(?:export\s+)?{name}\s*=", text, re.M):
                return True
        return False

    # --- the code and the prompts --------------------------------------------------

    def _fetch_and_merge(self, container: Optional[Container]) -> runner.Report:
        hidden = {"dependencies", *(p.name for p in runner.NODE_PROJECTS)}
        marks = {runner.DONE: "✓", runner.SKIPPED: "-", runner.FAILED: "✗"}

        def show(step: runner.Step) -> None:
            if step.status in marks and step.id not in hidden:
                self.screen.step(marks[step.status], step.label, step.detail)

        def saved(snapshot: backup.Snapshot, base: str, target: str) -> None:
            if self.journal is None:
                self._start_journal(container, base, target, snapshot.name)
            else:
                self.journal.target = target
                self._save()
            # milliseconds of git from here on, not worth being caught in the middle of
            self._ignore_interrupts()

        try:
            report = runner.apply(self.root, source=SOURCE, progress=show, rebuild=False,
                                  plan=self.plan, on_backup=saved, locked=True)
        finally:
            self._heed_interrupts()

        if not report.ok:
            self._forget_unless_moved()
            hints = []
            if any(p.startswith("docker-compose") for p in report.blocked_paths):
                hints.append("docker-compose.override.yml is the place for changes to docker-compose.yml: "
                             "see docs/updating.md")
            files = f" Files: {', '.join(report.blocked_paths)}." if report.blocked_paths else ""
            raise Stop(f"{report.headline}. Nothing was built", report.detail + files, hints)

        astray = [p for p in self.repo.modified_tracked() if not p.startswith(f"{PROMPTS}/")]
        if self.repo.head() != report.to_sha or astray:
            raise Stop("The code is not at the version it should be. Nothing was built",
                       f"Expected {report.to_sha[:8]}, found {self.repo.head()[:8]}"
                       + (f" with changes in {', '.join(astray)}" if astray else ""))
        return report

    def _snapshot(self) -> str:
        edited = self.repo.modified_tracked(PROMPTS)
        try:
            return backup.take(self.root, edited, self.repo.head(), self.plan).name
        except backup.Incomplete as e:
            raise Stop("The backup is not complete, so nothing was changed", str(e)) from e

    def _start_journal(self, container: Optional[Container], base: str, target: str, snapshot: str) -> None:
        journal = Journal(phase=BUILDING, base=base, target=target, snapshot=snapshot, image=self.image,
                          was_up=bool(container and container.up), setup=asdict(self.docker.setup),
                          kept=[e for e in self.plan.extras if not e.startswith("data/")],
                          database=self.plan.database)
        if container and container.up:
            journal.old_version = self._version_of(container)
            journal.rollback_image = self._keep_image(container)
        self.journal = journal
        self._save()

    def _keep_image(self, container: Container) -> str:
        """Names the image she runs on, or the build that takes its name would delete it."""
        name = f"projectbea-rollback:{re.sub(r'[^a-z0-9_.-]', '-', container.project.lower()) or 'bea'}"
        before = self.docker.image_id(name)
        self.docker.run("tag", container.image, name)
        if before and before not in (container.image, self.docker.image_id(self.image)):
            self._discard_image(before)
        return name

    def _discard_image(self, image: str) -> None:
        try:
            self.docker.run("image", "rm", image)
        except DockerError:
            pass  # something else still uses it

    def _version_here(self) -> str:
        return declared((self.root / "pyproject.toml").read_text(encoding="utf-8"))

    def _version_of(self, container: Container) -> str:
        try:
            return declared(self.docker.read_from_image(container.image, "/app/pyproject.toml"))
        except DockerError:
            return UNKNOWN

    # --- the image -----------------------------------------------------------------

    def _build(self) -> None:
        journal = self._journal()
        self.screen.step("·", "Building the new image",
                         "she keeps running meanwhile" if journal.was_up else "a few minutes")
        try:
            self.docker.follow(*self.docker.compose("build", SERVICE), timeout=BUILD)
            built = declared(self.docker.read_from_image(journal.image, "/app/pyproject.toml"))
            if built != self._version_here():
                raise DockerError(f"the image holds {built} and the checkout {self._version_here()}")
            for image in self.others.values():
                if not self.docker.image_id(image):
                    self.docker.follow("pull", image)
        except DockerError as e:
            self._undo_build()
            raise Stop("The new image could not be built, so nothing changed for her",
                       f"{e}. Your prompts and the code are back as they were. The whole output is in {LOG}.") from e
        journal.built = self.docker.image_id(journal.image)
        self._save()
        self.screen.step("✓", "Built the new image", self._version_here())

    def _undo_build(self) -> None:
        journal = self._journal()
        journal.phase = GOING_BACK
        journal.was_up = False  # she was never stopped
        self._save()
        self._tree_back()
        if journal.rollback_image:
            self.docker.run("tag", journal.rollback_image, journal.image)
        self._forget()

    # --- the switch ------------------------------------------------------------------

    def _switch(self) -> None:
        journal = self._journal()
        journal.phase = SWITCHING
        self._save()
        self.screen.step("·", "Restarting her on the new version")
        try:
            if not journal.saved_at_switch:
                # once she is stopped nothing writes any more: this copy misses nothing she was told
                self.docker.follow(*self.docker.compose("stop", SERVICE))
                backup.refresh(self.root, self._snapshot_dir(),
                               backup.Plan(extras=tuple(journal.kept), database=journal.database, strict=True))
                journal.saved_at_switch = True
                self._save()
            problem = self._start(journal.built)
        except (DockerError, backup.Incomplete) as e:
            problem = str(e)
        if problem:
            self._go_back(problem)

    def _start(self, image: str) -> str:
        # her alone first: with a proxy waiting for her, `up` would do the waiting, and for as long as it likes
        self.docker.follow(*self.docker.compose("up", "-d", "--no-build", SERVICE))
        problem = self._wait_until_healthy(image)
        if not problem:
            self.docker.follow(*self.docker.compose("up", "-d", "--no-build"))
        return problem

    def _wait_until_healthy(self, image: str) -> str:
        """What is wrong with her, or an empty string once she is well."""
        started = time.monotonic()
        while True:
            found = [c for c in self.docker.containers() if c.up]
            waited = time.monotonic() - started
            if found:
                her = found[0]
                if image and her.image != image:
                    return "the container is not running the image that was just built"
                # docker keeps the last verdict on a container that is between two starts
                health = her.health if her.status == "running" else "starting"
                if health == "healthy":
                    return ""
                if health == "unhealthy":
                    return "she started, and her health check says she is not well"
                if her.restarts >= GIVE_UP_AFTER_RESTARTS:
                    return "she keeps stopping right after she starts"
                if not health and her.status == "running" and waited > STEADY:
                    return ""
            elif waited > 10 * POLL:
                return "she stopped right after starting"
            if waited > self.patience:
                return f"she was not healthy after {int(waited)} seconds"
            self.screen.passing(f"waiting for her to be healthy, {int(waited)}s")
            time.sleep(POLL)

    # --- the way back ------------------------------------------------------------------

    def _go_back(self, why: str) -> None:
        """Always raises: with everything as it was, or saying what is left to do."""
        journal = self._journal()
        journal.phase = GOING_BACK
        self._save()
        self.screen.step("✗", "The new version did not come up", why)
        self.screen.step("·", "Putting the previous version back")

        said = self._last_words()
        kept: List[str] = []
        try:
            if journal.was_up:
                self.docker.follow(*self.docker.compose("stop", SERVICE))
                if journal.saved_at_switch and not journal.data_back:
                    kept += self._data_back()
                    journal.data_back = True
                    self._save()
            kept += self._tree_back()
            if journal.rollback_image:
                self.docker.run("tag", journal.rollback_image, journal.image)
            if journal.was_up:
                problem = self._start(self.docker.image_id(journal.rollback_image))
                if problem:
                    raise DockerError(problem)
        except (DockerError, GitError, OSError) as e:
            raise Stop("The new version did not come up, and putting the old one back did not finish",
                       f"{e}. Run the same command again to carry on from here. Your files are safe in "
                       f"{backup.BACKUP_ROOT}/{journal.snapshot}.",
                       [self.docker.command("logs", "--tail", "50", SERVICE)]) from e

        if journal.built and journal.built != self.docker.image_id(journal.rollback_image):
            self._discard_image(journal.built)
        self._forget()
        version = f" ({journal.old_version})" if journal.old_version else ""
        raise Stop(f"The update did not work, so she is back on the previous version{version}",
                   f"{why[:1].upper()}{why[1:]}. Your prompts are as they were before the update."
                   + "".join(f" {k}" for k in kept)
                   + (f" What the new version printed is in {said}." if said else ""))

    def _last_words(self) -> str:
        """Saves what the new version printed, which goes away with its container."""
        journal = self._journal()
        for container in self.docker.containers():
            if container.image != journal.built:
                continue
            text = self.docker.logs(container.id)
            path = self._snapshot_dir() / "new-version.log"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
            for line in text.strip().splitlines()[-8:]:
                self.screen.say(f"      | {line}")
            return str(path.relative_to(self.root))
        return ""

    def _data_back(self) -> List[str]:
        """The database only when its tables changed: otherwise the old version reads it as it is."""
        journal = self._journal()
        snapshot, aside = self._snapshot_dir(), self._snapshot_dir() / "after"
        notes: List[str] = []

        for relative in journal.kept:
            live, before = self.root / relative, backup.inside(snapshot, relative)
            if not before.is_file() or _digest(live) == _digest(before):
                continue
            _copy_once(live, backup.inside(aside, relative))
            backup.restore(self.root, snapshot, [relative])

        live, before = self.root / journal.database, backup.inside(snapshot, journal.database)
        if before.is_file() and backup.schema(live) != backup.schema(before):
            migrated = backup.inside(aside, journal.database)
            migrated.parent.mkdir(parents=True, exist_ok=True)
            for suffix in ("", "-wal", "-shm"):
                part = Path(f"{live}{suffix}")
                if part.exists() and not Path(f"{migrated}{suffix}").exists():
                    shutil.copy2(part, f"{migrated}{suffix}")
            fresh = live.with_name(live.name + ".part")
            shutil.copy2(before, fresh)
            # a log left beside another database would be replayed into it
            for suffix in ("-wal", "-shm"):
                Path(f"{live}{suffix}").unlink(missing_ok=True)
            os.replace(fresh, live)
            notes.append("The new version had changed her database, so the copy taken just before the restart "
                         f"is back in place. The changed one is in {migrated.relative_to(self.root)}.")
        return notes

    def _tree_back(self) -> List[str]:
        """The checkout on the old revision, with the prompts they had written."""
        journal = self._journal()
        if journal.tree_back or journal.base == journal.target:
            return []
        snapshot = self._snapshot_dir()
        saved = json.loads((snapshot / "manifest.json").read_text(encoding="utf-8"))["files"]
        ours = [f for f in saved if f.startswith(f"{PROMPTS}/") or f == str(state.STATE_FILE)]
        prompts = self.root / PROMPTS

        since = []
        for path in sorted(p for p in prompts.glob("*") if p.is_file()):
            relative = f"{PROMPTS}/{path.name}"
            _copy_once(path, snapshot / "after" / relative)
            if journal.merged and journal.merged.get(relative) != _digest(path):
                since.append(relative)

        if self.repo.head() != journal.base:
            self.repo.checkout_paths(self.repo.modified_tracked(PROMPTS))
            tracked = set(self.repo.tracked_under(PROMPTS))
            for relative in ours:
                if relative not in tracked:
                    (self.root / relative).unlink(missing_ok=True)
            self.repo.reset_keep(journal.base)
        for path in prompts.glob(f"*{NEW_SUFFIX}"):
            path.unlink()
        if str(state.STATE_FILE) not in ours:
            (self.root / state.STATE_FILE).unlink(missing_ok=True)
        missing = set(ours) - set(backup.restore(self.root, snapshot, ours))
        if missing:
            raise OSError(f"{', '.join(sorted(missing))} could not be put back")

        journal.tree_back = True
        self._save()
        if not since:
            return []
        return [f"You edited {', '.join(since)} during the update: that text is in "
                f"{(snapshot / 'after' / PROMPTS).relative_to(self.root)}."]

    # --- the end -------------------------------------------------------------------------

    def _close(self, headline: str, report: Optional[runner.Report] = None) -> None:
        journal = self._journal()
        self._forget()
        say = self.screen.say
        if journal.was_up:
            self.screen.step("✓", "She is up and healthy")
        say()
        for outcome in report.prompts if report else []:
            say(f"  {'!' if outcome.needs_review else '✓'} {Path(outcome.path).name}: {outcome.detail}")
        say(f"  {headline}: she is on {self._version_here()}.")
        say(f"  The backup is in {backup.BACKUP_ROOT}/{journal.snapshot}")
        if not journal.was_up:
            say("  She was not running, so she was not started. When you want her:")
            say("      " + self.docker.command("up", "-d"))

    def _mention_reviews(self) -> None:
        waiting = pending_reviews(self.root, self.repo)
        if not waiting:
            return
        say = self.screen.say
        say()
        say(f"  {len(waiting)} prompt(s) kept your version and could not take the new one, which is beside it:")
        for path in waiting:
            say(f"      diff {path} {path}{NEW_SUFFIX}")
        name = Path(waiting[0]).name
        say("  Once yours says what you want, or to take the new one instead:")
        say(f"      ./tools/docker-update.sh --mine {name}")
        say(f"      ./tools/docker-update.sh --theirs {name}")

    # --- the journal ------------------------------------------------------------------------

    def _journal(self) -> Journal:
        assert self.journal is not None
        return self.journal

    def _snapshot_dir(self) -> Path:
        return self.root / backup.BACKUP_ROOT / self._journal().snapshot

    def _remember_prompts(self) -> None:
        if not self._journal().merged:
            self._journal().merged = {f"{PROMPTS}/{p.name}": _digest(p)
                                      for p in (self.root / PROMPTS).glob("*") if p.is_file()}
            self._save()

    def _load(self) -> Optional[Journal]:
        path = self.root / JOURNAL
        try:
            return Journal(**json.loads(path.read_text(encoding="utf-8")))
        except FileNotFoundError:
            return None
        except (OSError, ValueError, TypeError) as e:
            raise Stop(f"{JOURNAL} cannot be read, and it says how far the last update got",
                       f"{e}. If she runs and her prompts look right, remove it and run this again:",
                       [f"rm {path}"]) from e

    def _save(self) -> None:
        atomic_write_text(self.root / JOURNAL, json.dumps(asdict(self._journal()), indent=2) + "\n")

    def _forget(self) -> None:
        (self.root / JOURNAL).unlink(missing_ok=True)
        self.journal = None

    def _forget_unless_moved(self) -> None:
        """A run that ended before the code moved leaves nothing to carry on with."""
        journal = self.journal
        if journal and journal.phase == BUILDING and self.repo.head() == journal.base != journal.target:
            self._forget()

    def _ignore_interrupts(self) -> None:
        for name in (signal.SIGINT, signal.SIGTERM):
            self._deaf.setdefault(name, signal.signal(name, signal.SIG_IGN))

    def _heed_interrupts(self) -> None:
        for name, handler in self._deaf.items():
            signal.signal(name, handler)
        self._deaf = {}


# --- small things -----------------------------------------------------------------


def _online_values(container: Container) -> Dict[str, str]:
    """What docker-compose.online.yml was given on a command line nobody should have to retype."""
    found = {}
    url = container.env.get("BEA_PUBLIC_URL", "")
    if url.startswith("https://"):
        found["BEA_DOMAIN"] = url[len("https://"):].rstrip("/")
    if container.env.get("BEA_OWNER_USERNAME"):
        found["BEA_OWNER_USERNAME"] = container.env["BEA_OWNER_USERNAME"]
    return found


def _database(config: dict) -> str:
    """Her database seen from the host. The image runs in /app, with ./data on /app/data."""
    memory = ((config.get("skills") or {}).get("memory") or {}) if isinstance(config, dict) else {}
    path = str(memory.get("db_path") or backup.DATABASE)
    path = path[len("/app/"):] if path.startswith("/app/") else os.path.normpath(path)
    return path if path.startswith("data/") else backup.DATABASE


def _digest(path: Path) -> str:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return ""


def _copy_once(source: Path, target: Path) -> None:
    if source.is_file() and not target.exists():
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)


def _refuse_root(root: Path) -> None:
    if os.geteuid() == 0 and root.stat().st_uid != 0:
        raise Stop("Run this as the user who owns the folder, not as root",
                   "As root it would leave files here that neither you nor she can write. If docker "
                   "needs sudo, join its group, then sign out and in again:",
                   ["sudo usermod -aG docker $USER"])


@contextmanager
def alone(root: Path) -> Iterator[IO[str]]:
    """The log, and the certainty that no other run is going. The kernel lets go if this one dies."""
    import fcntl

    path = root / LOG
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as log:
        try:
            fcntl.flock(log, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise Stop("An update is already running", "Follow it with:", [f"tail -f {path}"]) from None
        # its age would keep a dead run's lock for 45 minutes, but no docker run is alive now
        if (lock.holder(root) or {}).get("source") == SOURCE:
            (root / lock.LOCK_FILE).unlink(missing_ok=True)
        with lock.held(root, SOURCE):
            yield log


def settle(root: Path, name: str, choice: str) -> int:
    """The human ending to a conflict: the same as the dashboard's two buttons."""
    repo = Repo(root)
    path = next((p for p in pending_reviews(root, repo) if Path(p).name == Path(name).name), None)
    if path is None:
        raise Stop(f"{name} is not waiting for a decision")
    if choice == "theirs":
        mine = root / f"{path}.bak"
        shutil.copy2(root / path, mine)
        print(f"  Your version is in {mine.relative_to(root)}")
    outcome = resolve(root, repo, path, choice, repo.head())
    bases = state.load(root)
    if outcome.base:
        bases.set(path, outcome.base)
    state.save(root, bases)
    print(f"  {name}: {outcome.detail}. Restart her to load it.")
    return OK


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="docker-update.sh", description="Updates her in docker, keeping your prompts, settings and memory.")
    parser.add_argument("--root", type=Path, default=runner.ROOT, help="the folder she runs from")
    parser.add_argument("-f", "--file", action="append", default=[], help="a compose file, as in `docker compose -f`")
    parser.add_argument("-p", "--project-name", default="", help="the compose project, when there are two")
    parser.add_argument("--timeout", type=float, default=PATIENCE, metavar="SECONDS",
                        help="how long the new version has to become healthy (default: %(default)s)")
    decision = parser.add_mutually_exclusive_group()
    decision.add_argument("--mine", metavar="PROMPT", help="settle a conflict: keep your version")
    decision.add_argument("--theirs", metavar="PROMPT", help="settle a conflict: take the new version")
    args = parser.parse_args(argv)

    # what matters is in the report, and a raw log line above it says the same thing twice
    quieten(logging.CRITICAL)
    root = args.root.resolve()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")  # type: ignore[union-attr]
    if hasattr(signal, "SIGHUP"):
        # an ssh session that drops must not leave her half updated
        signal.signal(signal.SIGHUP, signal.SIG_IGN)
    signal.signal(signal.SIGTERM, signal.default_int_handler)

    def act(log: IO[str]) -> int:
        if args.mine or args.theirs:
            return settle(root, args.mine or args.theirs, "mine" if args.mine else "theirs")
        reason = runner.supported(root)
        if reason:
            raise Stop("This folder cannot be updated", reason)
        log.truncate(0)
        return Update(root, args.file, args.project_name, args.timeout, log).run()

    def locked() -> int:
        if not (root / "pyproject.toml").is_file():
            raise Stop(f"{root} is not her folder")
        _refuse_root(root)
        with alone(root) as log:
            # told in here as well: with the terminal gone, the log is the only place it is read
            return _told(Screen(log), lambda: act(log))

    return _told(Screen(), locked)


def _told(screen: Screen, act: Callable[[], int]) -> int:
    """Runs it, and turns however it ends into words and an exit code."""
    try:
        return act()
    except Stop as e:
        screen.say()
        screen.say(f"  {e.headline}.")
        if e.detail:
            screen.say(f"  {e.detail}")
        for hint in e.hints:
            screen.say(f"      {hint}")
        return STOPPED
    except lock.UpdateBusy as e:
        screen.say(f"  {e}")
        return STOPPED
    except (DockerError, GitError, OSError, ValueError) as e:
        screen.say()
        screen.say(f"  The update stopped: {e}")
        screen.say(f"  Running the same command again is safe. The whole output is in {LOG}.")
        return STOPPED
    except KeyboardInterrupt:
        screen.say()
        screen.say("  Interrupted. Run the same command again: it carries on from here.")
        return INTERRUPTED


if __name__ == "__main__":
    sys.exit(main())
