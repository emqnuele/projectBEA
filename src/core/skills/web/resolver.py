"""The half of the guard that sits where a name becomes an address."""

import socket
from typing import List

from aiohttp.abc import AbstractResolver, ResolveResult
from aiohttp.resolver import ThreadedResolver

from src.core.skills.web import guard


class PublicOnlyResolver(AbstractResolver):
    """Resolves like the default resolver, and refuses anything private.

    Every address a name returns has to be public, not just one: a record set
    mixing a public and a private address is the shape of a rebinding attempt.
    """

    def __init__(self) -> None:
        self._inner = ThreadedResolver()

    async def resolve(self, host: str, port: int = 0,
                      family: socket.AddressFamily = socket.AF_INET) -> List[ResolveResult]:
        results = await self._inner.resolve(host, port, family)
        private = [r["host"] for r in results if not guard.is_public(r["host"])]
        if private:
            raise guard.BlockedAddress(f"{host} points to a private address")
        return results

    async def close(self) -> None:
        await self._inner.close()
