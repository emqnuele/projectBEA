"""A library imported by the first line that uses it, not by the file that names it.

    if TYPE_CHECKING:
        import aiohttp
    else:
        aiohttp = late("aiohttp")

Most of what a start used to spend was reading libraries for things she was not going to
do: a web client for a skill that is off, an image library with no screen to look at.
The files that do this carry `from __future__ import annotations`, or their signatures
would be the first line.
"""

import importlib
import sys
from typing import Any, Callable, Dict


class _Late:
    # with no `__dict__` of its own, even that is asked of the library
    __slots__ = ("_name", "_named_in")

    def __init__(self, name: str, named_in: Dict[str, Any]):
        object.__setattr__(self, "_name", name)
        object.__setattr__(self, "_named_in", named_in)

    def _load(self) -> Any:
        module = importlib.import_module(self._name)
        # the file has the library itself from now on, and pays nothing more for having waited
        for alias in [alias for alias, value in self._named_in.items() if value is self]:
            self._named_in[alias] = module
        return module

    def __getattr__(self, attribute: str) -> Any:
        return getattr(self._load(), attribute)

    def __setattr__(self, attribute: str, value: Any) -> None:
        setattr(self._load(), attribute, value)

    def __delattr__(self, attribute: str) -> None:
        delattr(self._load(), attribute)


def late(name: str) -> Any:
    return _Late(name, sys._getframe(1).f_globals)


def exports(package: str, where: Dict[str, str]) -> Callable[[str], Any]:
    """The `__getattr__` of a package whose names live in modules most callers never need."""
    def find(name: str) -> Any:
        if name not in where:
            raise AttributeError(f"module {package!r} has no attribute {name!r}")
        value = getattr(importlib.import_module(where[name]), name)
        setattr(sys.modules[package], name, value)
        return value
    return find
