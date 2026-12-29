"""The update itself: what it checks, in what order, and what it refuses to do.

Two commitments shape everything below.

**Nothing the user wrote is ever lost.** Their prompts are read, backed up and
put back through a three-way merge; anything else of theirs that git tracks and
they have modified stops the run instead of being merged behind their back. The
update is fast-forward only, so a diverged checkout is reported rather than
rewritten. Every run is journalled, so one that dies halfway is undone by the
next one.

**Nothing happens halfway without saying so.** The git half and the rebuild half
can fail independently — a fetch can die on the network, `npm` can be missing
entirely — and rolling a successful fast-forward back because the dashboard did
not rebuild would trade a small problem for a large one. So each step reports
itself, and the report says plainly which ones ran.

The steps are a fixed sequence, named once here, because the terminal and the
dashboard both draw their progress from it.
"""

import http.client
import os
import shutil
import subprocess
import sysconfig
import time
import urllib.request
from contextlib import nullcontext
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, List, Mapping, Optional

from src.core.update import adopt, backup, lock, state
from src.core.update.gitrepo import MAIN, GitError, Repo, open_repo
from src.core.update.reconcile import (
    CONFLICT,
    PROMPTS,
    Outcome,
    new_file_for,
    pending_reviews,
    reconcile,
)
from src.core.update.version import UNKNOWN, current_version, declared, numbers
from src.setup import node, toolchain
from src.setup.node import PROJECTS as NODE_PROJECTS
from src.utils.logger import get_logger

logger = get_logger("bea.update")

ROOT = Path(__file__).resolve().parents[3]

# how long a check is trusted before the remote is asked again. The dashboard
# polls; without this a tab left open all day is a fetch every few minutes.
CHECK_TTL = 30 * 60

# the image has no git to ask with, so what is out there is read from the published file
PUBLISHED = "https://raw.githubusercontent.com/emqnuele/projectBEA/main/pyproject.toml"
DOCKER_COMMAND = "make docker-update"

# generated files nobody is ever asked to merge. `npm install` rewrites a
# lockfile on its own — a newer compatible version under a `^` range, a
# different npm version, or platform-specific optional deps — so a dirty
# lockfile after a plain install is the normal case, not a patch to the
# engine. The updater takes the new upstream copy, always, then rebuilds
# with `npm ci`, which installs exactly what the lockfile says and never
# rewrites it.
GENERATED_RESET = (
    "src/web/frontend/package-lock.json",
    "src/core/skills/voice/bot/package-lock.json",
)

# uv writes the package index into its lockfile, so a mirror changes every line of it
PYTHON_LOCK = "uv.lock"

# runtime state that used to live in the source tree: the discord bot writes
# it while running, so a tracked copy reads as local changes on every update.
# Unlike the lockfiles above it is user data, so it is kept, not discarded —
# stashed aside before the fast-forward and restored after it.
LEGACY_STATE_KEEP = (
    "src/core/skills/voice/bot/whitelist.json",
)

# where that state lives now: untracked, so it never blocks an update again
WHITELIST_DATA_PATH = "data/discord_whitelist.json"

# generous on purpose: a cold `uv sync` pulls a few hundred MB, and a first
# `npm install` on a slow link is measured in minutes, not seconds
DEPENDENCY_TIMEOUT = 30 * 60

# the launcher `uv run bea` starts, and so the one file `uv sync` cannot
# delete on windows while the update it started is still running from it
WINDOWS = os.name == "nt"
LAUNCHER = "bea.exe"

# the node projects contribute a step each, so adding one is a line in
# `setup/node.py` rather than four scattered through here
STEPS: List[tuple] = [
    ("preflight", "Checking your install"),
    ("download", "Downloading the new version"),
    ("backup", "Backing up your files"),
    ("apply", "Applying the update"),
    ("reconcile", "Putting your edits back"),
    ("dependencies", "Updating dependencies"),
] + [(p.name, f"Updating the {p.name}") for p in NODE_PROJECTS]

RUNNING, DONE, SKIPPED, FAILED = "running", "done", "skipped", "failed"

# what the run as a whole came to
UPDATED, CURRENT, BLOCKED, FAILED_RUN = "updated", "up-to-date", "blocked", "failed"


@dataclass
class Step:
    id: str
    label: str
    status: str
    detail: str = ""

    def describe(self) -> dict:
        return {"id": self.id, "label": self.label, "status": self.status, "detail": self.detail}


@dataclass
class Report:
    status: str
    headline: str
    detail: str = ""
    steps: List[Step] = field(default_factory=list)
    prompts: List[Outcome] = field(default_factory=list)
    commits: List[dict] = field(default_factory=list)
    blocked_paths: List[str] = field(default_factory=list)
    from_sha: str = ""
    to_sha: str = ""
    backup: str = ""
    restart_required: bool = False
    dependencies_on_restart: bool = False

    @property
    def ok(self) -> bool:
        return self.status in (UPDATED, CURRENT)

    @property
    def reviews(self) -> List[Outcome]:
        return [p for p in self.prompts if p.needs_review]

    def describe(self) -> dict:
        return {
            "status": self.status,
            "ok": self.ok,
            "headline": self.headline,
            "detail": self.detail,
            "steps": [s.describe() for s in self.steps],
            "prompts": [p.describe() for p in self.prompts],
            "commits": self.commits,
            "blocked_paths": self.blocked_paths,
            "from": self.from_sha[:8],
            "to": self.to_sha[:8],
            "backup": self.backup,
            "restart_required": self.restart_required,
            "dependencies_on_restart": self.dependencies_on_restart,
            "needs_review": len(self.reviews),
        }


@dataclass
class Availability:
    """What a check found, without changing anything."""

    supported: bool
    reason: str = ""
    behind: int = 0
    current: str = ""
    latest: str = ""
    version: str = ""
    commits: List[dict] = field(default_factory=list)
    reviews: List[str] = field(default_factory=list)
    busy: bool = False
    checked_at: float = 0.0
    # in docker: what to type on the host, and the version it would bring
    command: str = ""
    latest_version: str = ""

    @property
    def available(self) -> bool:
        newer = bool(self.latest_version) and numbers(self.latest_version) > numbers(self.version)
        return self.supported and (self.behind > 0 or newer)

    def describe(self) -> dict:
        return {
            "supported": self.supported,
            "available": self.available,
            "reason": self.reason,
            "behind": self.behind,
            "current": self.current[:8],
            "latest": self.latest[:8],
            "version": self.version,
            "latest_version": self.latest_version,
            "command": self.command,
            "commits": self.commits,
            "reviews": self.reviews,
            "busy": self.busy,
            "checked_at": self.checked_at,
        }


Progress = Callable[[Step], None]
# the snapshot, the revision they are on, the revision they are going to
BeforeChange = Callable[[backup.Snapshot, str, str], None]


def _noop(step: Step) -> None:
    pass


# --- is this install even updatable ------------------------------------------


def in_docker() -> bool:
    """Inside a container the source tree is the image: the host updates it, not her."""
    return Path("/.dockerenv").exists() or os.getenv("BEA_IN_DOCKER") == "1"


def _unsupported(repo: Repo) -> str:
    """The reason this checkout cannot be updated in place, or an empty string."""
    if in_docker():
        return f"She is running in Docker: update her with `{DOCKER_COMMAND}` in her folder on the host."
    if not repo.available():
        return "The part of her that downloads updates is missing. Run the installer again to put it back."
    if adopt.is_hers(repo.root):
        return ""
    if not repo.is_repo():
        return "This is not a git checkout, and her files are not here to make it one."
    if not repo.has_remote():
        return "This checkout has no `origin` remote to pull from."
    return ""


def supported(root: Path = ROOT) -> str:
    """Why this install cannot update itself, or an empty string when it can.

    Public because the diagnostic asks the same question, and reaching into a
    private helper to answer it is how the two end up disagreeing.
    """
    return _unsupported(open_repo(root))


def _target_ref(repo: Repo) -> str:
    """What we are updating towards: the tracking branch, or origin's main."""
    return repo.upstream() or f"origin/{MAIN}"


# --- checking ----------------------------------------------------------------

_cached: Optional[Availability] = None


def check(root: Path = ROOT, force: bool = False, fetch: bool = True) -> Availability:
    """Asks the remote whether there is anything new. Cached, because tabs stay open."""
    global _cached

    if _cached and not force and time.time() - _cached.checked_at < CHECK_TTL:
        return _cached

    if in_docker():
        _cached = _check_published(root, fetch)
        return _cached

    repo = open_repo(root)
    reason = _unsupported(repo)
    if reason:
        _cached = Availability(supported=False, reason=reason, version=current_version(),
                               checked_at=time.time())
        return _cached

    busy = lock.holder(root) is not None
    result = Availability(supported=True, version=current_version(), busy=busy, checked_at=time.time())

    try:
        if fetch and not busy:
            adopt.prepare(repo.root, repo)
        result.current = repo.head()
        # an update running right now is rewriting the very refs we would read
        if fetch and not busy:
            if repo.is_shallow():
                repo.unshallow()
            repo.fetch()

        target = repo.resolve(_target_ref(repo))
        if not target:
            result.reason = f"Could not find `{_target_ref(repo)}` — is the remote reachable?"
            _cached = result
            return result

        result.latest = target
        result.behind = repo.count_between(result.current, target)
        result.commits = [c.describe() for c in repo.commits_between(result.current, target)]
        result.reviews = pending_reviews(root, repo)
    except GitError as e:
        # being offline does not make this an install that cannot be updated
        result.reason = str(e)

    _cached = result
    return result


def _check_published(root: Path, fetch: bool) -> Availability:
    result = Availability(supported=True, version=current_version(), command=DOCKER_COMMAND,
                          busy=lock.holder(root) is not None, checked_at=time.time())
    if fetch:
        try:
            result.latest_version = _published_version()
        except (OSError, ValueError, http.client.HTTPException) as e:
            result.reason = f"Could not look for a new version: {e}"
    return result


def _published_version() -> str:
    with urllib.request.urlopen(PUBLISHED, timeout=10) as answer:
        found = declared(answer.read(1 << 20).decode("utf-8"))
    if found == UNKNOWN:
        raise ValueError("the published file names no version")
    return found


def invalidate() -> None:
    """Forgets the cached check. Called whenever we ourselves moved the repo."""
    global _cached
    _cached = None


# --- updating ----------------------------------------------------------------


def apply(root: Path = ROOT, source: str = "cli", progress: Progress = _noop,
          rebuild: bool = True, plan: backup.Plan = backup.Plan(),
          on_backup: Optional[BeforeChange] = None, locked: bool = False) -> Report:
    """Runs the whole update. Never raises for an expected failure — it reports it.

    `on_backup` is called once everything is saved and nothing is changed yet.
    `locked` is for a caller that already holds the lock around more than this.
    """
    root = Path(root)
    repo = open_repo(root)
    steps: List[Step] = []

    def step(step_id: str, status: str, detail: str = "") -> Step:
        label = dict(STEPS)[step_id]
        entry = Step(step_id, label, status, detail)
        # a step reported twice is the same step changing state, not a new one
        for index, existing in enumerate(steps):
            if existing.id == step_id:
                steps[index] = entry
                break
        else:
            steps.append(entry)
        progress(entry)
        return entry

    try:
        with nullcontext() if locked else lock.held(root, source):
            # the dashboard is a running server holding its own native modules
            # open, and windows will not let uv replace a file that is in use
            return _run(root, repo, step, steps, rebuild,
                        defer_sync=WINDOWS and source == "dashboard",
                        plan=plan, on_backup=on_backup)
    except lock.UpdateBusy as e:
        return Report(status=BLOCKED, headline="An update is already running", detail=str(e), steps=steps)
    except backup.Incomplete as e:
        return Report(status=FAILED_RUN, headline="The backup is not complete, so nothing was changed",
                      detail=str(e), steps=steps)
    except GitError as e:
        logger.error(f"Update failed: {e}")
        return Report(status=FAILED_RUN, headline="The update could not finish", detail=str(e), steps=steps)
    except Exception as e:  # noqa: BLE001 - the last line before a 500
        logger.exception("Unexpected failure during update")
        return Report(status=FAILED_RUN, headline="The update could not finish",
                      detail=f"{type(e).__name__}: {e}", steps=steps)


def _run(root: Path, repo: Repo, step, steps: List[Step], rebuild: bool,
         defer_sync: bool = False, plan: backup.Plan = backup.Plan(),
         on_backup: Optional[BeforeChange] = None) -> Report:
    # --- 1. preflight --------------------------------------------------------
    step("preflight", RUNNING)

    finished = _finish_interrupted(root, repo)
    recovered = backup.recover(root)
    if finished:
        step("preflight", RUNNING, f"Finished merging {len(finished)} file(s) from an interrupted update")
    elif recovered:
        step("preflight", RUNNING, f"Recovered {len(recovered)} file(s) from an interrupted update")

    reason = _unsupported(repo)
    if reason:
        step("preflight", FAILED, reason)
        return Report(status=BLOCKED, headline="This install cannot update itself",
                      detail=reason, steps=steps)
    adopt.prepare(repo.root, repo)

    # generated files are taken from upstream, always: a lockfile npm rewrote
    # during a plain install is not a patch to the engine
    dirty = repo.modified_tracked()
    generated_dirty = [p for p in dirty if p in GENERATED_RESET]
    # with the project file changed too, somebody added a package: that one is theirs
    if PYTHON_LOCK in dirty and "pyproject.toml" not in dirty:
        generated_dirty.append(PYTHON_LOCK)
    if generated_dirty:
        repo.checkout_paths(generated_dirty)
        logger.info(f"Discarded local changes to generated file(s): {', '.join(generated_dirty)}")

    # runtime state is user data: stashed aside so the fast-forward can move,
    # restored (to its new home) once it has
    kept_state = _stash_legacy_state(root, repo)

    # anything of theirs outside the prompts is code, and code is not ours to merge
    blocked = [p for p in repo.modified_tracked() if not p.startswith(f"{PROMPTS}/")]
    if blocked:
        detail = ("These tracked files have local changes. Commit, stash or revert them and "
                  "run the update again.")
        step("preflight", FAILED, detail)
        return Report(status=BLOCKED, headline="You have local changes to the engine itself",
                      detail=detail, steps=steps, blocked_paths=blocked)

    base_sha = repo.head()
    edited = repo.modified_tracked(PROMPTS)
    ours = _read_all(root, edited)
    step("preflight", DONE,
         f"{len(edited)} edited prompt(s) to preserve" if edited else "no local edits to preserve")

    # --- 2. download ---------------------------------------------------------
    step("download", RUNNING)
    if repo.is_shallow():
        repo.unshallow()
    repo.fetch()
    target = repo.resolve(_target_ref(repo))
    if not target:
        detail = f"Could not resolve `{_target_ref(repo)}` after fetching."
        step("download", FAILED, detail)
        return Report(status=FAILED_RUN, headline="The new version could not be found",
                      detail=detail, steps=steps)

    if target == base_sha:
        _restore_legacy_state(root, repo, kept_state, target=None)
        step("download", DONE, "already on the latest version")
        for pending in ("backup", "apply", "reconcile", "dependencies",
                        *(p.name for p in NODE_PROJECTS)):
            step(pending, SKIPPED, "nothing to update")
        return Report(status=CURRENT, headline="She is already up to date",
                      steps=steps, prompts=finished, from_sha=base_sha, to_sha=target)

    if not repo.is_ancestor(base_sha, target):
        _restore_legacy_state(root, repo, kept_state, target=None)
        detail = ("Your checkout has commits that are not upstream, so this cannot be a "
                  "fast-forward. Merge or reset it by hand.")
        step("download", FAILED, detail)
        return Report(status=BLOCKED, headline="Your checkout has diverged",
                      detail=detail, steps=steps, from_sha=base_sha, to_sha=target)

    detached = repo.branch() is None
    if detached and (theirs := repo.resolve(f"refs/heads/{MAIN}")) and not repo.is_ancestor(theirs, target):
        _restore_legacy_state(root, repo, kept_state, target=None)
        detail = f"Your `{MAIN}` branch has commits that are not upstream. Merge or reset it by hand."
        step("download", FAILED, detail)
        return Report(status=BLOCKED, headline="Your checkout has diverged",
                      detail=detail, steps=steps, from_sha=base_sha, to_sha=target)

    commits = [c.describe() for c in repo.commits_between(base_sha, target)]
    step("download", DONE, f"{repo.count_between(base_sha, target)} new commit(s)")

    # --- 3. backup -----------------------------------------------------------
    step("backup", RUNNING)
    snapshot = backup.take(root, [*edited, *kept_state], base_sha, plan)
    if on_backup:
        on_backup(snapshot, base_sha, target)
    built_on = _built_on(root, ours, base_sha)
    backup.open_journal(root, "reset", snapshot, base_sha, [*edited, *kept_state], built_on)
    step("backup", DONE, f"saved to {backup.BACKUP_ROOT}/{snapshot.name}")

    # --- 4. apply ------------------------------------------------------------
    step("apply", RUNNING)
    # last look before anything is destroyed: if a prompt changed underneath us
    # between the read and now, the snapshot is already out of date
    drifted = [p for p, text in ours.items() if _read(root / p) != text]
    if drifted:
        backup.close_journal(root)
        _restore_legacy_state(root, repo, kept_state, target=None)
        detail = f"{', '.join(drifted)} changed while the update was preparing. Nothing was touched."
        step("apply", FAILED, detail)
        return Report(status=BLOCKED, headline="Something edited a prompt mid-update",
                      detail=detail, steps=steps, blocked_paths=drifted,
                      backup=snapshot.name)

    if detached:
        repo.attach(MAIN, base_sha)
    repo.checkout_paths(edited)
    backup.mark_phase(root, "merge")
    repo.merge_ff_only(target)
    invalidate()
    _restore_legacy_state(root, repo, kept_state, target=target)
    step("apply", DONE, f"now on {target[:8]}")

    # --- 5. reconcile --------------------------------------------------------
    step("reconcile", RUNNING)
    backup.mark_phase(root, "reconcile")
    outcomes = _reconcile_all(root, repo, ours, built_on, target)
    backup.close_journal(root)

    conflicts = [o for o in outcomes if o.state == CONFLICT]
    if conflicts:
        step("reconcile", DONE, f"{len(conflicts)} file(s) need your eyes")
    else:
        step("reconcile", DONE,
             f"{len(outcomes)} edited prompt(s) preserved" if outcomes else "no local edits to restore")

    # --- 6 & 7. dependencies and the dashboard -------------------------------
    changed = repo.changed_between(base_sha, target)
    deferred = False
    if rebuild:
        deferred = _sync_dependencies(root, changed, step, defer=defer_sync)
        _rebuild_node(root, changed, step)
    else:
        step("dependencies", SKIPPED, "asked to skip")
        for project in NODE_PROJECTS:
            step(project.name, SKIPPED, "asked to skip")

    headline = "Updated" if not conflicts else "Updated — some prompts need a look"
    return Report(
        status=UPDATED,
        headline=headline,
        detail=f"{len(commits)} commit(s) applied.",
        steps=steps,
        prompts=outcomes,
        commits=commits,
        from_sha=base_sha,
        to_sha=target,
        backup=snapshot.name,
        restart_required=True,
        dependencies_on_restart=deferred,
    )


def _stash_legacy_state(root: Path, repo: Repo) -> Dict[str, str]:
    """Puts tracked runtime state aside so it never blocks the fast-forward.

    Returns what was stashed, keyed by repo-relative path. The working copy is
    left clean for those paths; the caller restores them, migrated, after the
    merge — or back where they were when the run bails out early.
    """
    kept: Dict[str, str] = {}
    dirty = set(repo.modified_tracked())
    for path in LEGACY_STATE_KEEP:
        if path not in dirty:
            continue
        text = _read(root / path)
        if text is not None:
            kept[path] = text
    if kept:
        repo.checkout_paths(list(kept))
        logger.info(f"Stashed runtime state for the update: {', '.join(kept)}")
    return kept


def _restore_legacy_state(root: Path, repo: Repo, kept: Dict[str, str],
                           target: Optional[str]) -> None:
    """Puts stashed runtime state back. `target=None` means the run bailed out:
    the file goes back where it was, byte for byte. Otherwise it migrates to
    its new untracked home, and — only when the new revision still ships the
    old path — back to the legacy one too, so an old bot keeps working."""
    from src.utils.files import atomic_write_text

    for legacy_path, text in kept.items():
        if target is None:
            (root / legacy_path).parent.mkdir(parents=True, exist_ok=True)
            atomic_write_text(root / legacy_path, text)
            continue
        fresh = root / WHITELIST_DATA_PATH
        if legacy_path.endswith("whitelist.json") and not fresh.is_file():
            fresh.parent.mkdir(parents=True, exist_ok=True)
            atomic_write_text(fresh, text)
            logger.info(f"Migrated {legacy_path} to {WHITELIST_DATA_PATH}")
        if repo.file_at(target, legacy_path) is not None:
            (root / legacy_path).parent.mkdir(parents=True, exist_ok=True)
            atomic_write_text(root / legacy_path, text)


def _base_for(root: Path, path: str, bases: state.BaseMap, head: str) -> Optional[str]:
    """Which revision this file's contents are built on.

    Recorded, when we have a record — which is not HEAD whenever an earlier
    conflict was left unresolved. Otherwise it depends on why there is no
    record, and an unresolved conflict leaves a `.new` on disk that says so
    independently of the state file. Without one, the file was checked out at
    the revision they are on and edited from there, which is every install that
    has never updated before; with one, we know their file predates something
    and not what, so the merge is refused rather than guessed.
    """
    recorded = bases.get(path)
    if recorded:
        return recorded
    return None if new_file_for(root, path).exists() else head


def _built_on(root: Path, ours: Dict[str, str], head: str) -> Dict[str, Optional[str]]:
    bases = state.load(root)
    return {path: _base_for(root, path, bases, head) for path in ours}


def _finish_interrupted(root: Path, repo: Repo) -> List[Outcome]:
    """Merges the prompts of a run that died after the code had already moved.

    Only putting them back would leave files built on the old revision sitting
    on the new one with nothing recording it, and the next merge would read
    what they never received as something they had deleted.
    """
    journal = backup.read_journal(root)
    if not journal or journal.get("phase") not in ("merge", "reconcile") or not repo.is_repo():
        return []
    base, head = str(journal.get("base", "")), repo.head()
    if head == base:
        return []

    snapshot = Path(root) / backup.BACKUP_ROOT / str(journal.get("snapshot", ""))
    prompts = [f for f in journal.get("files", []) if isinstance(f, str) and f.startswith(f"{PROMPTS}/")]
    ours = _read_all(root, backup.restore(root, snapshot, prompts))
    built_on = journal.get("built_on") or _built_on(root, ours, base)
    outcomes = _reconcile_all(root, repo, ours, built_on, head)
    backup.close_journal(root)
    return outcomes


def _reconcile_all(root: Path, repo: Repo, ours: Dict[str, str],
                   built_on: Mapping[str, Optional[str]], target: str) -> List[Outcome]:
    bases = state.load(root)
    outcomes: List[Outcome] = []

    for path, text in ours.items():
        outcome = reconcile(root, repo, path, text, built_on.get(path), target)
        outcomes.append(outcome)
        if outcome.base:
            bases.set(path, outcome.base)
        logger.info(f"{path}: {outcome.state} — {outcome.detail}")

    # files nobody edited are simply on the new version now
    for path in repo.tracked_under(PROMPTS):
        if path not in ours:
            bases.set(path, target)

    state.save(root, bases)
    return outcomes


# --- the rebuild half --------------------------------------------------------


def _sync_dependencies(root: Path, changed: List[str], step, defer: bool = False) -> bool:
    """Returns True when the sync was left for the restart to do."""
    if not any(p in ("uv.lock", "pyproject.toml") for p in changed):
        step("dependencies", SKIPPED, "no dependency changes in this update")
        return False
    if defer:
        # `uv run` syncs before it starts her, while nothing is in use yet
        step("dependencies", SKIPPED, "installed when you restart her with `uv run bea --web`")
        return True
    if not toolchain.uv():
        step("dependencies", FAILED, "uv is not on PATH — run `uv sync` yourself before starting her")
        return False

    step("dependencies", RUNNING)
    scripts = _scripts_dir() if WINDOWS else None
    aside = _move_launcher_aside(scripts) if scripts else None
    try:
        ok, detail = _command(root, ["uv", "sync"])
    finally:
        if scripts and aside:
            _restore_launcher(scripts, aside)
    step("dependencies", DONE if ok else FAILED, detail if not ok else "python dependencies are current")
    return False


def _scripts_dir() -> Optional[Path]:
    path = sysconfig.get_path("scripts")
    return Path(path) if path else None


def _move_launcher_aside(scripts: Path) -> Optional[Path]:
    """Frees the launcher's name so `uv sync` can write a new one there.

    Windows refuses to delete an executable that is running, and this one is:
    it is the process doing the update. It does allow renaming it, and the
    process carries on from the new name. Without this, every update that
    touches `pyproject.toml` fails with "Access is denied" on `bea.exe`.
    """
    for stale in scripts.glob(f"{LAUNCHER}.*.old"):
        try:
            stale.unlink()
        except OSError:
            pass  # still running from an earlier update; the next one gets it

    launcher = scripts / LAUNCHER
    if not launcher.is_file():
        return None
    aside = scripts / f"{LAUNCHER}.{os.getpid()}.old"
    try:
        os.replace(launcher, aside)
    except OSError as exc:
        logger.warning(f"could not move {launcher} aside before uv sync: {exc}")
        return None
    return aside


def _restore_launcher(scripts: Path, aside: Path) -> None:
    """Puts the old launcher back unless `uv sync` wrote a new one.

    It does not always: a failed sync, or one that did not reinstall the
    project itself, leaves the name empty, and without this `uv run bea` would
    have nothing to start.
    """
    launcher = scripts / LAUNCHER
    if launcher.exists():
        return
    try:
        os.replace(aside, launcher)
    except OSError as exc:
        logger.error(f"could not put {launcher} back from {aside.name}: {exc}")


def _rebuild_node(root: Path, changed: List[str], step) -> None:
    """Every javascript part of her, not only the one you can see.

    The discord bot was left out of this for as long as it existed: an update
    that changed its packages left the skill switched on in the UI and the bot
    unable to start, saying so nowhere but its own stderr.
    """
    for project in NODE_PROJECTS:
        if not any(p.startswith(project.path + "/") for p in changed):
            step(project.name, SKIPPED, f"the {project.name} did not change in this update")
            continue
        if not project.builds and not project.installed(root):
            step(project.name, SKIPPED, f"the {project.name} is installed the day it is turned on")
            continue

        step(project.name, RUNNING, "installing")
        ok, detail = node.install(project, root)
        # what npm builds is gitignored, so without the command the user updates
        # and gets the old screens — or no voice — with no clue why
        step(project.name, DONE if ok else FAILED,
             f"the {project.name} is current" if ok else
             f"{detail} — `uv run bea --install-node` tries again; until then the "
             f"{project.name} stays as it was")


def _command(cwd: Path, args: List[str]) -> tuple:
    """Runs one build command. Returns (ok, the last thing it said when it failed)."""
    program = toolchain.uv() if args[0] == "uv" else shutil.which(args[0])
    if program is None:
        return False, f"{args[0]} is not installed"
    try:
        result = subprocess.run(
            [program, *args[1:]], cwd=str(cwd), capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=DEPENDENCY_TIMEOUT,
        )
    except FileNotFoundError:
        return False, f"{args[0]} is not installed"
    except subprocess.TimeoutExpired:
        return False, f"`{' '.join(args)}` did not finish within {DEPENDENCY_TIMEOUT // 60} minutes"

    if result.returncode == 0:
        return True, ""
    tail = (result.stderr or result.stdout or "").strip().splitlines()
    return False, f"`{' '.join(args)}` failed: " + (tail[-1] if tail else f"exit code {result.returncode}")


# --- small file helpers ------------------------------------------------------


def _read(path: Path) -> Optional[str]:
    # newline="" so the file arrives written the way the user wrote it: the
    # reconciler needs to know, to hand it back in the same shape
    try:
        with path.open(encoding="utf-8", newline="") as handle:
            return handle.read()
    except (OSError, UnicodeDecodeError):
        return None


def _read_all(root: Path, paths: List[str]) -> Dict[str, str]:
    contents = {}
    for relative in paths:
        text = _read(Path(root) / relative)
        if text is not None:
            contents[relative] = text
    return contents
