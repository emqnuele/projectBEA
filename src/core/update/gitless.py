"""The same repository, for a machine that has no git.

Most people who install her have never heard of git, and asking them to go and
get it was the first thing that ever happened to them. The installer now brings
her down without it, so the updater has to be able to follow: this answers the
same questions as `gitrepo.Repo`, through a library instead of a program, and
performs the same two writes.

The checkout it leaves behind is an ordinary one. Somebody who installs git
later goes back to the other implementation without noticing.
"""

import datetime
import io
import os
from pathlib import Path
from typing import Any, Iterable, List, Optional, Sequence, cast

from src.core.update.gitrepo import MAIN, NETWORK_TIMEOUT, Commit, GitError, Repo
from src.utils.logger import get_logger

logger = get_logger("bea.update.git")

# what git itself sends when asked for the whole history
EVERYTHING = 0x7FFFFFFF


def _text(value: bytes) -> str:
    return value.decode("utf-8", errors="replace")


def _under(path: str, prefixes: Sequence[str]) -> bool:
    if not prefixes:
        return True
    return any(path == p or path.startswith(p.rstrip("/") + "/") for p in prefixes)


def _said(error: Exception) -> str:
    text = " ".join(str(error).split())
    return text or type(error).__name__


class GitlessRepo(Repo):
    """`Repo`, answered without the git binary."""

    def __init__(self, root: Path):
        super().__init__(root)
        self._opened: Any = None

    @property
    def _repo(self) -> Any:
        if self._opened is None:
            from dulwich.errors import NotGitRepository
            from dulwich.repo import Repo as Dulwich

            try:
                self._opened = Dulwich(str(self.root))
            except NotGitRepository as e:
                raise GitError("this is not a git checkout") from e
        return self._opened

    def run(self, *args: str, **kwargs: Any) -> Any:
        # nothing in here shells out: anything the base class gains and this one
        # does not cover says so, instead of failing on a missing program
        raise GitError(f"git {args[0] if args else ''} needs git installed")

    def raw(self, *args: str, **kwargs: Any) -> Optional[bytes]:
        return self.run(*args)

    # --- what kind of checkout is this --------------------------------------

    def available(self) -> bool:
        try:
            import dulwich  # noqa: F401
            return True
        except ImportError:
            return False

    def is_repo(self) -> bool:
        try:
            return self._repo is not None
        except GitError:
            return False

    def is_shallow(self) -> bool:
        return bool(self._repo.get_shallow())

    def has_remote(self, name: str = "origin") -> bool:
        return self._remote_url(name) is not None

    def _remote_url(self, name: str) -> Optional[str]:
        try:
            return _text(self._repo.get_config().get((b"remote", name.encode()), b"url"))
        except KeyError:
            return None

    def branch(self) -> Optional[str]:
        chain, _ = self._repo.refs.follow(b"HEAD")
        prefix = b"refs/heads/"
        return _text(chain[-1][len(prefix):]) if chain[-1].startswith(prefix) else None

    def upstream(self) -> Optional[str]:
        name = self.branch()
        if name is None:
            return None
        section = (b"branch", name.encode())
        config = self._repo.get_config()
        try:
            remote, merge = _text(config.get(section, b"remote")), _text(config.get(section, b"merge"))
        except KeyError:
            return None
        ref = f"{remote}/{merge.removeprefix('refs/heads/')}"
        return ref if f"refs/remotes/{ref}".encode() in self._repo.refs else None

    # --- reading -------------------------------------------------------------

    def head(self) -> str:
        try:
            return _text(self._repo.head())
        except KeyError as e:
            raise GitError("this checkout has no commits") from e

    def _commit(self, rev: str) -> Any:
        from dulwich.objects import Commit as DulwichCommit
        from dulwich.objects import Tag

        refs = self._repo.refs
        for name in ("HEAD" if rev == "HEAD" else "", f"refs/remotes/{rev}", f"refs/heads/{rev}",
                     f"refs/tags/{rev}", rev):
            sha = refs[name.encode()] if name and name.encode() in refs else None
            if sha is None:
                continue
            found = self._repo[sha]
            while isinstance(found, Tag):
                found = self._repo[found.object[1]]
            return found
        try:
            found = self._repo[rev.encode()]
        except (KeyError, ValueError) as e:
            raise GitError(f"{rev} is not a revision here") from e
        if not isinstance(found, DulwichCommit):
            raise GitError(f"{rev} is not a commit")
        return found

    def resolve(self, rev: str) -> Optional[str]:
        try:
            return _text(self._commit(rev).id)
        except GitError:
            return None

    def _entries(self, rev: str) -> Iterable[Any]:
        from dulwich.object_store import iter_tree_contents

        return iter_tree_contents(self._repo.object_store, self._commit(rev).tree)

    def _on_disk(self, path: str) -> Optional[bytes]:
        full = self.root / path
        try:
            return os.readlink(full).encode() if full.is_symlink() else full.read_bytes()
        except OSError:
            return None

    def modified_tracked(self, *paths: str) -> List[str]:
        from dulwich.objects import Blob

        changed = []
        for entry in self._entries("HEAD"):
            path = _text(entry.path)
            if not _under(path, paths):
                continue
            content = self._on_disk(path)
            if content is not None and Blob.from_string(content).id == entry.sha:
                continue
            # the repository says every text file is LF; an editor that saved
            # CRLF changed the file on disk and nothing about what it says
            if content is not None and b"\r\n" in content and \
                    Blob.from_string(content.replace(b"\r\n", b"\n")).id == entry.sha:
                continue
            changed.append(path)
        return sorted(changed)

    def _changes(self, base: str, head: str) -> List[Any]:
        from dulwich.diff_tree import tree_changes

        return list(tree_changes(self._repo.object_store, self._commit(base).tree,
                                 self._commit(head).tree))

    def changed_between(self, base: str, head: str, *paths: str) -> List[str]:
        touched = set()
        for change in self._changes(base, head):
            for side in (change.old, change.new):
                if side is not None and side.path is not None:
                    touched.add(_text(side.path))
        return sorted(p for p in touched if _under(p, paths))

    def tracked_under(self, prefix: str) -> List[str]:
        return sorted(p for p in (_text(e.path) for e in self._entries("HEAD")) if _under(p, [prefix]))

    def file_at(self, rev: str, path: str) -> Optional[str]:
        from dulwich.object_store import tree_lookup_path

        try:
            _, sha = tree_lookup_path(self._repo.__getitem__, self._commit(rev).tree, path.encode())
            return self._repo[sha].data.decode("utf-8")
        except UnicodeDecodeError:
            logger.warning(f"{path} at {rev[:8]} is not valid UTF-8; it will not be merged")
            return None
        except (KeyError, GitError, ValueError, AttributeError):
            return None

    def _walk(self, base: str, head: str) -> Iterable[Any]:
        return (entry.commit for entry in self._repo.get_walker(
            include=[self._commit(head).id], exclude=[self._commit(base).id]))

    def count_between(self, base: str, head: str) -> int:
        try:
            return sum(1 for _ in self._walk(base, head))
        except (GitError, KeyError):
            return 0

    def commits_between(self, base: str, head: str, limit: int = 50) -> List[Commit]:
        commits: List[Commit] = []
        try:
            for found in self._walk(base, head):
                if len(found.parents) > 1:
                    continue
                zone = datetime.timezone(datetime.timedelta(seconds=found.commit_timezone))
                commits.append(Commit(
                    sha=_text(found.id),
                    subject=_text(found.message).strip().split("\n", 1)[0],
                    author=_text(found.author).split(" <", 1)[0],
                    date=datetime.datetime.fromtimestamp(found.commit_time, zone).date().isoformat(),
                ))
                if len(commits) >= limit:
                    break
        except (GitError, KeyError):
            return []
        return commits

    def is_ancestor(self, maybe_ancestor: str, head: str) -> bool:
        from dulwich.graph import can_fast_forward

        try:
            return can_fast_forward(self._repo, self._commit(maybe_ancestor).id, self._commit(head).id)
        except (GitError, KeyError):
            return False

    def object(self, sha: bytes) -> Any:
        return self._repo[sha]

    def entries(self, rev: str) -> Iterable[Any]:
        return self._entries(rev)

    def history(self, rev: str) -> Iterable[Any]:
        """Every commit up to `rev`, newest first."""
        return (entry.commit for entry in self._repo.get_walker(include=[self._commit(rev).id]))

    def index(self) -> Any:
        return self._repo.open_index()

    def close(self) -> None:
        if self._opened is not None:
            self._opened.close()
            self._opened = None

    # --- writing -------------------------------------------------------------

    def add_remote(self, name: str, url: str) -> None:
        config = self._repo.get_config()
        section = (b"remote", name.encode())
        config.set(section, b"url", url.encode())
        config.set(section, b"fetch", f"+refs/heads/{MAIN}:refs/remotes/{name}/{MAIN}".encode())
        config.write_to_path()

    def attach(self, branch: str, rev: str) -> None:
        ref = f"refs/heads/{branch}".encode()
        self._repo.refs[ref] = self._commit(rev).id
        self._repo.refs.set_symbolic_ref(b"HEAD", ref)
        config = self._repo.get_config()
        config.set((b"branch", branch.encode()), b"remote", b"origin")
        config.set((b"branch", branch.encode()), b"merge", ref)
        config.write_to_path()

    def _fetch(self, remote: str, depth: Optional[int] = None) -> None:
        """Brings down the one branch this checkout follows, and no other."""
        from dulwich.client import get_transport_and_path

        url = self._remote_url(remote)
        if url is None:
            raise GitError(f"there is no remote called {remote}")
        upstream = self.upstream() or f"{remote}/{MAIN}"
        name = upstream.removeprefix(f"{remote}/").encode()
        ref = b"refs/heads/" + name

        def wants(refs: Any, depth: Optional[int] = None) -> List[bytes]:
            return [refs[ref]] if ref in refs else []

        try:
            client, path = get_transport_and_path(
                url, config=self._repo.get_config_stack(), quiet=True, timeout=NETWORK_TIMEOUT)
            result = client.fetch(path, self._repo, determine_wants=cast(Any, wants), depth=depth)
        except Exception as e:  # noqa: BLE001 - every transport raises its own family
            raise GitError("the new version could not be downloaded", _said(e)) from e
        if ref not in result.refs:
            raise GitError(f"{url} has no branch called {_text(name)}")
        self._repo.refs[b"refs/remotes/" + remote.encode() + b"/" + name] = dict(result.refs)[cast(Any, ref)]

    def fetch(self, remote: str = "origin") -> None:
        self._fetch(remote)

    def unshallow(self, remote: str = "origin") -> None:
        try:
            self._fetch(remote, depth=EVERYTHING)
        except GitError as e:
            logger.warning(f"Could not unshallow, deepening instead: {e}")
            self._fetch(remote, depth=100)

    def checkout_paths(self, paths: Sequence[str]) -> None:
        wanted = set(paths)
        for entry in self._entries("HEAD"):
            path = _text(entry.path)
            if path in wanted:
                full = self.root / path
                full.parent.mkdir(parents=True, exist_ok=True)
                _write(full, self._repo[entry.sha].data)
                self._stage({entry.path: entry})

    def _stage(self, entries: dict, removed: Iterable[bytes] = ()) -> None:
        """Keeps git's own index true, for whoever opens this folder with git later."""
        from dulwich.index import index_entry_from_stat

        index = self._repo.open_index()
        for path, entry in entries.items():
            stat = os.lstat(self.root / _text(path))
            index[path] = index_entry_from_stat(stat, entry.sha, mode=entry.mode)
        for path in removed:
            if path in index:
                del index[path]
        index.write()

    def merge_ff_only(self, rev: str) -> None:
        target = self._commit(rev)
        if not self.is_ancestor("HEAD", rev):
            raise GitError("the new version does not follow from this one")

        written, removed = {}, []
        tracked = {entry.path for entry in self._entries("HEAD")}
        dirty = set(self.modified_tracked())
        for change in self._changes("HEAD", rev):
            old, new = change.old, change.new
            if old is not None and old.path is not None and (new is None or new.path != old.path):
                removed.append(old.path)
            if new is not None and new.path is not None:
                written[new.path] = new

        # every refusal comes before the first write
        for path in (*written, *removed):
            if _text(path) in dirty:
                raise GitError(f"{_text(path)} has local changes the update would overwrite")
        for path, entry in written.items():
            there = self._on_disk(_text(path))
            if path not in tracked and there is not None and there != self._repo[entry.sha].data:
                raise GitError(f"{_text(path)} is not hers and the update would overwrite it")

        for path in removed:
            full = self.root / _text(path)
            full.unlink(missing_ok=True)
            _prune(full.parent, self.root)
        for path, entry in written.items():
            full = self.root / _text(path)
            full.parent.mkdir(parents=True, exist_ok=True)
            _write(full, self._repo[entry.sha].data, executable=bool(entry.mode & 0o111))
        self._stage(written, removed)
        self._repo.refs.set_if_equals(b"HEAD", None, target.id)

    def merge_file(self, ours: Path, base: Path, theirs: Path) -> Optional[str]:
        from merge3 import Merge3

        def lines(path: Path) -> List[str]:
            return io.StringIO(path.read_bytes().decode("utf-8"), newline="").readlines()

        merge = Merge3(lines(base), lines(ours), lines(theirs))
        if any(region[0] == "conflict" for region in merge.merge_regions()):
            return None
        return "".join(merge.merge_lines())


def _write(path: Path, data: bytes, executable: bool = False) -> None:
    """Swapped in whole: the engine may be reading this very file."""
    from src.utils.files import patiently

    fresh = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        fresh.write_bytes(data)
        if executable and os.name != "nt":
            fresh.chmod(fresh.stat().st_mode | 0o111)
        patiently(lambda: os.replace(fresh, path))
    except BaseException:
        fresh.unlink(missing_ok=True)
        raise


def _prune(directory: Path, root: Path) -> None:
    """Takes away the folders a removed file leaves empty, as git does."""
    while directory != root:
        try:
            directory.rmdir()
        except OSError:
            return
        directory = directory.parent
