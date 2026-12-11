"""Pictures people send her in a chat, ready for the model to look at.

A photo on telegram or an image on discord used to reach her as the word
"[photo]": she knew one was there and could only guess at it. Most of the
models she runs on see, so the picture goes into the turn as a data url, beside
the line it came with. A model that cannot see refuses it once; the skill that
sent it then stops offering pictures (`went_blind`) and she reads the label.
"""

import base64
from typing import Any, Dict, Iterable, List, Optional
from urllib.parse import urlparse

from src.utils.logger import get_logger

logger = get_logger("bea.skills.pictures")

# a picture larger than this is not worth a turn: the platforms already offer
# smaller copies, and the request would carry all of it on every step
MAX_BYTES = 5 * 1024 * 1024

# where an attachment link may point. Anything else is not a discord picture,
# and the brain does not go and fetch whatever a request names
DISCORD_HOSTS = ("cdn.discordapp.com", "media.discordapp.net")

META_KEY = "pictures"

_MAGIC = (
    (b"\x89PNG\r\n\x1a\n", "image/png"),
    (b"\xff\xd8\xff", "image/jpeg"),
    (b"GIF87a", "image/gif"),
    (b"GIF89a", "image/gif"),
)


def image_type(data: bytes) -> Optional[str]:
    """What kind of image these bytes are, read off the bytes themselves."""
    for magic, kind in _MAGIC:
        if data.startswith(magic):
            return kind
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def data_url(data: bytes) -> Optional[str]:
    """The picture as a data url, or None when it is not one or is too big."""
    if not data or len(data) > MAX_BYTES:
        return None
    kind = image_type(bytes(data[:16]))
    if kind is None:
        return None
    return f"data:{kind};base64,{base64.b64encode(bytes(data)).decode('ascii')}"


def allowed(url: str, hosts: Iterable[str] = DISCORD_HOSTS) -> bool:
    parsed = urlparse(url or "")
    return parsed.scheme == "https" and (parsed.hostname or "") in set(hosts)


async def fetch(url: str, *, hosts: Iterable[str] = DISCORD_HOSTS,
                timeout: float = 10.0) -> Optional[str]:
    """Downloads one picture from a known host, as a data url. None on any failure."""
    if not allowed(url, hosts):
        logger.warning(f"Not fetching a picture from an unknown host: {urlparse(url or '').hostname}")
        return None
    try:
        import aiohttp
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=timeout)) as session:
            async with session.get(url, allow_redirects=False) as response:
                if response.status != 200:
                    logger.warning(f"A picture did not come: HTTP {response.status}")
                    return None
                data = await response.content.read(MAX_BYTES + 1)
    except Exception as e:
        logger.warning(f"A picture could not be fetched: {e}")
        return None
    return data_url(data)


def attached(caption: str, urls: List[Optional[str]]) -> List[Dict[str, str]]:
    """What goes in a perception's meta: each picture that came, with its caption."""
    kept = [u for u in urls if u]
    if len(kept) == 1:
        return [{"caption": caption, "url": kept[0]}]
    return [{"caption": f"{caption} ({i} of {len(kept)})", "url": u}
            for i, u in enumerate(kept, 1)]


def caption_for(who: str, platform: str) -> str:
    return f"[The picture {who or 'someone'} sent you on {platform}, attached to their message.]"


def of(perception: Any) -> List[Dict[str, str]]:
    """The pictures a perception carries."""
    found = (getattr(perception, "meta", None) or {}).get(META_KEY) or []
    return [p for p in found if isinstance(p, dict) and p.get("url")]
