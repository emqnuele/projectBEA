"""The dashboard, ready to open.

It is javascript that has to be built before a browser can show it, and
building it used to mean every person who installed her needed Node.js and a
few hundred megabytes of packages to look at one page. The pages are the same
for everybody, so they are built once, where the code lands, and downloaded.

What is downloaded is found by the fingerprint of the sources it was built
from. Somebody who changed the dashboard therefore never receives ours over
theirs: their sources match nothing that was published, and theirs is built.
"""

import argparse
import hashlib
import io
import shutil
import sys
import tempfile
import zipfile
from pathlib import Path
from typing import Iterable, Optional, Tuple

from src.utils.logger import get_logger

logger = get_logger("bea.setup.dashboard")

ROOT = Path(__file__).resolve().parents[2]
SOURCE = "src/web/frontend"
MARKER = ".built-from"
# one moving release holds the builds; see .github/workflows/dashboard.yml
PUBLISHED = "https://github.com/emqnuele/projectBEA/releases/download/dashboard/{name}.zip"

# what the build reads. Everything else in the folder (tests, probes, the
# readme) can change without the pages changing with it
INPUTS = ("index.html", "stage.html", "vite.config.js", "inlining.js", "compress.js", "postcss.config.js",
          "package.json", "package-lock.json", "src", "public")

# a build is a few megabytes; anything far past that is not one
LIMIT = 200 * 1024 * 1024
TIMEOUT = 60


def _files(source: Path) -> Iterable[Path]:
    for name in INPUTS:
        path = source / name
        if path.is_dir():
            yield from (p for p in path.rglob("*") if p.is_file() and p.name != ".DS_Store")
        elif path.is_file():
            yield path


def fingerprint(root: Optional[Path] = None) -> str:
    source = (root or ROOT) / SOURCE
    digest = hashlib.sha256()
    for path in sorted(_files(source), key=lambda p: p.relative_to(source).as_posix()):
        # an editor or a checkout that wrote CRLF did not write another dashboard
        content = path.read_bytes().replace(b"\r\n", b"\n")
        digest.update(path.relative_to(source).as_posix().encode() + b"\0")
        digest.update(hashlib.sha256(content).digest())
    return digest.hexdigest()[:20]


def built(root: Optional[Path] = None) -> bool:
    return ((root or ROOT) / SOURCE / "dist" / "index.html").is_file()


def current(root: Optional[Path] = None) -> bool:
    """Whether what is on disk was built from what is on disk."""
    marker = (root or ROOT) / SOURCE / "dist" / MARKER
    try:
        return built(root) and marker.read_text(encoding="utf-8").strip() == fingerprint(root)
    except OSError:
        return False


def ours(root: Optional[Path] = None) -> bool:
    """Whether what is on disk was put there by this module, and may be replaced by it."""
    return ((root or ROOT) / SOURCE / "dist" / MARKER).is_file()


def mark(root: Optional[Path] = None) -> None:
    """Records which sources the build on disk came from."""
    if built(root):
        ((root or ROOT) / SOURCE / "dist" / MARKER).write_text(fingerprint(root), encoding="utf-8")


def _download(url: str) -> bytes:
    import requests

    with requests.get(url, timeout=TIMEOUT, stream=True) as answer:
        answer.raise_for_status()
        content = io.BytesIO()
        for chunk in answer.iter_content(256 * 1024):
            content.write(chunk)
            if content.tell() > LIMIT:
                raise ValueError("the download is far larger than a dashboard")
    return content.getvalue()


def _unpack(archive: bytes, into: Path) -> None:
    with zipfile.ZipFile(io.BytesIO(archive)) as packed:
        if sum(entry.file_size for entry in packed.infolist()) > LIMIT:
            raise ValueError("the archive is far larger than a dashboard")
        for entry in packed.infolist():
            # extractall already refuses to leave the folder; a name that tries is
            # a reason not to trust the rest of it either
            if entry.filename.startswith(("/", "\\")) or ".." in Path(entry.filename).parts:
                raise ValueError(f"the archive holds a file outside itself: {entry.filename}")
        packed.extractall(into)
    if not (into / "index.html").is_file():
        raise ValueError("the archive holds no dashboard")


def download(root: Optional[Path] = None) -> Tuple[bool, str]:
    """Fetches the build of exactly these sources. Returns (ok, why not)."""
    root = root or ROOT
    source = root / SOURCE
    url = PUBLISHED.format(name=fingerprint(root))
    try:
        archive = _download(url)
        with tempfile.TemporaryDirectory(dir=source, prefix=".dist-") as scratch:
            fresh = Path(scratch) / "dist"
            _unpack(archive, fresh)
            _swap(fresh, source / "dist")
    except Exception as e:  # noqa: BLE001 - every reason leads to building it instead
        return False, f"no ready-made dashboard for this version ({e})"
    mark(root)
    return True, ""


def _swap(fresh: Path, live: Path) -> None:
    """New files first, old ones out after: she may be serving this folder.

    `index.html` goes last, so a page loaded in the middle names only files that
    are already there.
    """
    keep = {path.relative_to(fresh) for path in fresh.rglob("*") if path.is_file()}
    for relative in sorted(keep, key=lambda p: p.suffix == ".html"):
        target = live / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(fresh / relative, target)
    for path in [p for p in live.rglob("*") if p.is_file()]:
        if path.relative_to(live) not in keep:
            path.unlink(missing_ok=True)


def pack(target: Path, root: Optional[Path] = None) -> Path:
    """Zips the build on disk under its fingerprint, the way `download` looks for it."""
    root = root or ROOT
    dist = root / SOURCE / "dist"
    if not built(root):
        raise SystemExit("nothing has been built: run `npm run build` in src/web/frontend first")
    target.mkdir(parents=True, exist_ok=True)
    out = target / f"{fingerprint(root)}.zip"
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as packed:
        for path in sorted(p for p in dist.rglob("*") if p.is_file() and p.name != MARKER):
            packed.write(path, path.relative_to(dist).as_posix())
    return out


def main(argv: Optional[list] = None) -> int:
    parser = argparse.ArgumentParser(description="The published dashboard builds.")
    parser.add_argument("action", choices=["fingerprint", "pack"])
    parser.add_argument("--into", type=Path, default=Path("."))
    args = parser.parse_args(argv)
    print(fingerprint() if args.action == "fingerprint" else pack(args.into))
    return 0


if __name__ == "__main__":
    sys.exit(main())
