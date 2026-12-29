"""Turning a copy of her that was never cloned into one that can be updated.

A zip from GitHub has every file of hers and none of the history, and the app
opens it like any other copy. What is missing can be downloaded: this brings the
history down, works out which commit the files came out of, and leaves an
ordinary checkout. No file of the person's is written, only `.git`.
"""

import os
import shutil
import stat
import tempfile
import threading
from pathlib import Path
from typing import Any, Dict, FrozenSet, Optional, Tuple

from src.core.update.gitrepo import MAIN, GitError, Repo
from src.utils.logger import get_logger

logger = get_logger("bea.update.adopt")

ORIGIN = "https://github.com/emqnuele/projectBEA.git"

# two tabs asking for updates at once would both start the download
_one_at_a_time = threading.Lock()


def is_hers(root: Path) -> bool:
    try:
        return 'name = "projectbea"' in (root / "pyproject.toml").read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return False


def is_bare_copy(root: Path) -> bool:
    """Her files without a history of their own, whatever repository is around them."""
    return is_hers(root) and not (root / ".git").exists()


def prepare(root: Path, repo: Repo) -> None:
    """Gives this copy what an update needs. Does nothing to one that has it."""
    if is_bare_copy(root):
        with _one_at_a_time:
            if is_bare_copy(root):
                _adopt(root)
    if is_hers(root) and not repo.has_remote():
        repo.add_remote("origin", ORIGIN)
        logger.info("This checkout had no origin; it follows the published one now")


def discard(folder: Path) -> None:
    """Deletes a folder with a repository in it: git's objects are read-only, and windows minds."""
    for path in folder.rglob("*"):
        if path.is_file() and not path.is_symlink():
            os.chmod(path, stat.S_IREAD | stat.S_IWRITE)
    shutil.rmtree(folder, ignore_errors=True)


def _adopt(root: Path) -> None:
    from dulwich.repo import Repo as Dulwich

    from src.core.update.gitless import GitlessRepo

    # beside its final place, so that the last step is a rename and a failure leaves nothing
    workshop = Path(tempfile.mkdtemp(prefix=".adopting-", dir=root))
    try:
        made = Dulwich.init(str(workshop))
        try:
            config = made.get_config()
            # a zip does not carry the executable bit, which is not a change of theirs
            config.set((b"core",), b"filemode", False)
            config.write_to_path()
        finally:
            made.close()

        fresh = GitlessRepo(workshop)
        fresh.add_remote("origin", ORIGIN)
        fresh.fetch()
        base = _came_from(fresh, root)
        fresh.attach(MAIN, base)
        _write_index(fresh, base)
        fresh.close()
        (workshop / ".git").rename(root / ".git")
        logger.info(f"This copy had no history; it was recognised as {base[:8]}")
    except OSError as e:
        raise GitError("her history could not be put beside her files", str(e)) from e
    finally:
        discard(workshop)


def _came_from(repo: Any, root: Path) -> str:
    """The commit these files are closest to.

    Among equals the oldest wins: a base that is too old merges a change twice,
    which is harmless, and one that is too new reads what an edited prompt never
    received as something the person deleted.
    """
    on_disk: Dict[str, Optional[FrozenSet[bytes]]] = {}
    scores: Dict[Tuple[bytes, str], int] = {}

    def shas(path: str) -> Optional[FrozenSet[bytes]]:
        from dulwich.objects import Blob

        if path not in on_disk:
            try:
                content = (root / path).read_bytes()
                on_disk[path] = frozenset(Blob.from_string(c).id
                                          for c in (content, content.replace(b"\r\n", b"\n")))
            except OSError:
                on_disk[path] = None
        return on_disk[path]

    def score(tree: bytes, prefix: str) -> int:
        # most folders are the same from one commit to the next
        if (tree, prefix) not in scores:
            total = 0
            for name, mode, sha in repo.object(tree).items():
                path = prefix + name.decode("utf-8", errors="replace")
                if mode == 0o040000:
                    total += score(sha, path + "/")
                else:
                    here = shas(path)
                    total += -1 if here is None else int(sha in here)
            scores[(tree, prefix)] = total
        return scores[(tree, prefix)]

    best: Optional[Tuple[int, str]] = None
    for commit in repo.history(f"origin/{MAIN}"):
        now = score(commit.tree, "")
        if best is None or now >= best[0]:
            best = (now, commit.id.decode())
    if best is None:
        raise GitError("the published history is empty")
    return best[1]


def _write_index(repo: Any, rev: str) -> None:
    from dulwich.index import IndexEntry

    index = repo.index()
    for entry in repo.entries(rev):
        # no size and no date: git compares the contents instead of trusting them
        index[entry.path] = IndexEntry(ctime=0, mtime=0, dev=0, ino=0, mode=entry.mode,
                                       uid=0, gid=0, size=0, sha=entry.sha)
    index.write()
