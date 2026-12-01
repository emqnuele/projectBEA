"""Whether a file the stage is asked to serve is what its name says it is.

The configured paths name any file the owner likes; what leaves the machine
over http is only a model that is a model and a picture that is a picture.
"""

from pathlib import Path

_PICTURES = {
    ".png": (b"\x89PNG\r\n\x1a\n",),
    ".jpg": (b"\xff\xd8\xff",),
    ".jpeg": (b"\xff\xd8\xff",),
    ".gif": (b"GIF87a", b"GIF89a"),
    ".webm": (b"\x1a\x45\xdf\xa3",),
}
# containers that name themselves a few bytes in
_AT = {".webp": (8, b"WEBP"), ".mp4": (4, b"ftyp"), ".mov": (4, b"ftyp")}


def _head(path: Path) -> bytes:
    try:
        if not path.is_file():
            return b""
        with open(path, "rb") as f:
            return f.read(16)
    except OSError:
        return b""


def is_model(path: Path) -> bool:
    return path.suffix.lower() == ".vrm" and _head(path).startswith(b"glTF")


def is_picture(path: Path) -> bool:
    suffix = path.suffix.lower()
    head = _head(path)
    if suffix in _AT:
        offset, magic = _AT[suffix]
        return head[offset:offset + len(magic)] == magic
    return any(head.startswith(magic) for magic in _PICTURES.get(suffix, ()))
