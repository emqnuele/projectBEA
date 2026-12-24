"""What Discord knows about her bot, asked with its token.

A bot takes a name, a token, a permission buried in a page of switches, an
invite link with a number in it and the owner's id. All of them but the token
can be read or set with the token itself, so the token is all anybody is asked.
"""

import re
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

import aiohttp

from src.utils import aio
from src.utils.logger import get_logger

logger = get_logger("bea.skills.voice.portal")

API = "https://discord.com/api/v10"
TIMEOUT_S = 15.0

# reading what people write: the full switch, and the one bots in few servers have
READS_MESSAGES = (1 << 18) | (1 << 19)
READS_MESSAGES_LIMITED = 1 << 19

# what the bot does and nothing else: invites, reactions, reading and writing
# with pictures, threads, and calls. Never an administrator
PERMISSIONS = sum(1 << bit for bit in (0, 6, 10, 11, 14, 15, 16, 18, 20, 21, 25, 38))

_TOKEN = re.compile(r"[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]{4,}\.[A-Za-z0-9_-]{20,}")


class Refused(Exception):
    """Why a token could not be used, in a sentence for whoever pasted it."""


@dataclass(frozen=True)
class Bot:
    id: str
    name: str
    owner_id: str
    reads_messages: bool

    @property
    def invite(self) -> str:
        return (f"https://discord.com/oauth2/authorize?client_id={self.id}"
                f"&scope=bot&permissions={PERMISSIONS}")

    @property
    def portal(self) -> str:
        return f"https://discord.com/developers/applications/{self.id}/bot"


def clean(pasted: str) -> str:
    """The token inside whatever was copied: quotes, `Bot `, a line break in the middle."""
    text = re.sub(r"\s+", "", re.sub(r"^\s*(Bot|Token)[\s:=]+", "", pasted or "", flags=re.I))
    found = _TOKEN.search(text)
    return found.group(0) if found else text.strip("\"'`")


def looks_whole(token: str) -> bool:
    return bool(_TOKEN.fullmatch(token))


async def _ask(method: str, path: str, token: str, payload: Optional[Dict[str, Any]] = None) -> Any:
    async def call() -> Any:
        async with aiohttp.ClientSession(trust_env=True) as http:
            async with http.request(method, API + path, json=payload,
                                    headers={"Authorization": f"Bot {token}"}) as answer:
                if answer.status in (401, 403):
                    raise Refused("Discord does not know this token. Press “Reset Token” on their "
                                  "page and copy the new one, all of it.")
                if answer.status >= 400:
                    raise Refused(f"Discord answered with an error ({answer.status}). Try again in a minute.")
                return await answer.json()
    try:
        return await aio.wait_for(call(), TIMEOUT_S)
    except (aiohttp.ClientError, TimeoutError, OSError) as e:
        raise Refused("Discord could not be reached. Check the internet connection and try again.") from e


async def look(token: str) -> Bot:
    """Who this token is, with the permission to read messages switched on if it was off."""
    app = await _ask("GET", "/applications/@me", token)
    flags = int(app.get("flags") or 0)
    if not flags & READS_MESSAGES:
        try:
            app = {**app, **await _ask("PATCH", "/applications/@me", token,
                                       {"flags": flags | READS_MESSAGES_LIMITED})}
            flags = int(app.get("flags") or 0)
        except Refused as e:
            logger.warning(f"The message content intent could not be switched on: {e}")
    team = app.get("team") or {}
    owner = team.get("owner_user_id") or (app.get("owner") or {}).get("id") or ""
    return Bot(id=str(app["id"]), name=str((app.get("bot") or {}).get("username") or app.get("name") or "Bea"),
               owner_id=str(owner), reads_messages=bool(flags & READS_MESSAGES))


async def servers(token: str) -> List[str]:
    return [str(guild.get("name", "")) for guild in await _ask("GET", "/users/@me/guilds", token)]
