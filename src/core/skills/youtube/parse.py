"""What YouTube says, turned into chat lines and events. Pure: no network.

The live chat a browser shows is JSON all the way down, and this reads the same
JSON. Everything is looked up defensively: a renderer nobody has seen before is
a line she misses, never a chat she loses.
"""

import json
import re
from dataclasses import dataclass
from typing import Any, Dict, Iterator, List, Optional, Tuple
from urllib.parse import urlparse

_VIDEO_ID = r"[\w-]{11}"
_VIDEO_LINK = re.compile(
    rf"(?:[?&]v=|youtu\.be/|/live/|/embed/|/shorts/|/video/)({_VIDEO_ID})(?![\w-])")
_CHANNEL_ID = re.compile(r"^UC[\w-]{22}$")
_CHANNEL_PATH = re.compile(r"^/(@[^/]+|channel/UC[\w-]{22}|c/[^/]+|user/[^/]+)")

# what one unit of a currency is worth next to a euro or a dollar, roughly: her
# tally of who gave what adds these up, and 1,000 yen is not a thousand euros.
# Anything not listed counts as one
_WORTH = {
    "¥": 0.0065, "JP¥": 0.0065, "CN¥": 0.14, "₩": 0.0007, "₹": 0.012, "₫": 0.00004, "₱": 0.017,
    "₽": 0.011, "RUB": 0.011, "R$": 0.18, "MX$": 0.055, "NT$": 0.031, "HK$": 0.13,
    "A$": 0.65, "CA$": 0.72, "NZ$": 0.6, "ARS": 0.001, "CLP": 0.001, "COP": 0.00025,
    "PEN": 0.27, "IDR": 0.00006, "THB": 0.03, "TRY": 0.025, "PLN": 0.27, "CZK": 0.045,
    "HUF": 0.0028, "RON": 0.22, "SEK": 0.1, "NOK": 0.1, "DKK": 0.15, "ZAR": 0.055,
    "MYR": 0.23, "SGD": 0.77, "₪": 0.28, "UAH": 0.024, "EGP": 0.02, "SAR": 0.27, "AED": 0.27,
}

# what one membership is worth, on the same scale: about what a month costs
MEMBER_UNITS = 5.0

TEXT, SUPERCHAT, STICKER, GIFT, MEMBER, MILESTONE, GIFTED, RAID = (
    "text", "superchat", "supersticker", "gift", "member", "milestone", "giftedmembers", "raid")


@dataclass(frozen=True)
class Item:
    """One thing that appeared in the chat."""

    kind: str
    id: str
    name: str
    author_id: str = ""      # the channel id. Empty for the few things youtube does not sign
    text: str = ""
    usec: int = 0            # when it was written, by youtube's own clock
    paid: str = ""           # as youtube shows it: "€5.00"
    units: float = 0.0       # roughly what it is worth, on the donation scale
    count: int = 0           # memberships gifted
    broadcaster: bool = False
    moderator: bool = False
    member: bool = False

    def render(self) -> str:
        """The event in words. A plain line is its own text."""
        if self.kind == TEXT:
            return self.text
        if self.kind == SUPERCHAT:
            line = f"{self.name} sent a super chat of {self.paid}"
        elif self.kind == STICKER:
            line = f"{self.name} sent a super sticker of {self.paid}"
        elif self.kind == GIFT:
            return f"{self.name} {self.text or 'sent a gift'}"
        elif self.kind == MEMBER:
            return f"{self.name} just became a member of the channel"
        elif self.kind == MILESTONE:
            line = f"{self.name}: {self.paid}"
        elif self.kind == GIFTED:
            return f"{self.name} gifted {self.count} membership{'s' if self.count != 1 else ''}"
        else:
            return f"{self.name} raided with their viewers"
        return f'{line} and said: "{self.text}"' if self.text else line


# --- finding the stream --------------------------------------------------------


def locate(target: str) -> Tuple[str, str]:
    """What the owner typed, as `("video", id)` or `("channel", path)`.

    A handle, a channel id, or any link to the channel or the stream. Empty
    strings when it is none of those.
    """
    target = (target or "").strip()
    if not target:
        return "", ""
    if "/" in target:
        video = _VIDEO_LINK.search(target)
        if video:
            return "video", video.group(1)
        parsed = urlparse(target if "://" in target else f"https://{target}")
        channel = _CHANNEL_PATH.match(parsed.path)
        return ("channel", channel.group(1)) if channel else ("", "")
    if _CHANNEL_ID.match(target):
        return "channel", f"channel/{target}"
    if re.search(r"\s", target):
        return "", ""
    return "channel", target if target.startswith("@") else f"@{target}"


def embedded(page: str, name: str) -> Optional[Dict[str, Any]]:
    """A JSON object a page assigns to `name`, or None."""
    for match in re.finditer(rf'{re.escape(name)}(?:"\])?\s*=\s*(?=\{{)', page or ""):
        try:
            found, _ = json.JSONDecoder().raw_decode(page, match.end())
        except ValueError:
            continue
        if isinstance(found, dict):
            return found
    return None


def live_video(page: str) -> Optional[str]:
    """The stream a channel's `/live` page is showing, or None when it shows none.

    A stream about to start counts: its chat is already open.
    """
    # the page around the player says it even when the player is withheld, which
    # is what a server's address or a shared connection often gets
    data = embedded(page, "ytInitialData") or {}
    video = _dig(data, "currentVideoEndpoint", "watchEndpoint", "videoId")
    for part in _dig(data, "contents", "twoColumnWatchNextResults", "results", "results",
                     "contents") or []:
        if video and _dig(part, "videoPrimaryInfoRenderer", "viewCount",
                          "videoViewCountRenderer", "isLive"):
            return str(video)
    details = (embedded(page, "ytInitialPlayerResponse") or {}).get("videoDetails") or {}
    if details.get("videoId") and (details.get("isLive") or details.get("isUpcoming")):
        return str(details["videoId"])
    return None


def _dig(value: Any, *path: str) -> Any:
    """What is at the end of this path of keys, or None as soon as one is missing."""
    for key in path:
        value = value.get(key) if isinstance(value, dict) else None
    return value


def client_version(page: str) -> str:
    match = re.search(r'"INNERTUBE_CLIENT_VERSION":"([\w.]+)"', page or "")
    return match.group(1) if match else ""


# --- the chat ------------------------------------------------------------------


def opening(page: str) -> Optional[Dict[str, Any]]:
    """The chat a chat page opens on, or None when the stream has no chat."""
    data = embedded(page, "ytInitialData") or {}
    chat = (data.get("contents") or {}).get("liveChatRenderer")
    return chat if isinstance(chat, dict) and not chat.get("isReplay") else None


def every_message(chat: Dict[str, Any]) -> str:
    """Where to read on from, with nothing left out.

    A chat opens on "top chat", which hides whatever youtube finds less
    interesting; the other entry of that menu is all of it.
    """
    view = _dig(chat, "header", "liveChatHeaderRenderer", "viewSelector",
                "sortFilterSubMenuRenderer", "subMenuItems")
    for item in reversed(view or []):
        token = ((item.get("continuation") or {}).get("reloadContinuationData") or {}).get(
            "continuation")
        if token:
            return str(token)
    return following(chat)[0]


def following(chat: Dict[str, Any]) -> Tuple[str, float]:
    """The next continuation and how long it may wait, or empty when the chat is over."""
    for entry in chat.get("continuations") or []:
        for kind, data in entry.items():
            if "Replay" in kind or not isinstance(data, dict):
                continue
            if data.get("continuation"):
                return str(data["continuation"]), float(data.get("timeoutMs") or 0) / 1000
    return "", 0.0


def items(actions: Optional[List[Dict[str, Any]]]) -> List[Tuple[Item, bool]]:
    """What these actions added, each with whether it took the place of a held one.

    What a moderator removed within the same answer never happened.
    """
    found: List[Tuple[Item, bool]] = []
    gone, banned = set(), set()
    for action in actions or []:
        if not isinstance(action, dict):
            continue
        for name, body in action.items():
            if not isinstance(body, dict):
                continue
            if name == "removeChatItemAction":
                gone.add(body.get("targetItemId"))
            elif name == "removeChatItemByAuthorAction":
                banned.add(body.get("externalChannelId"))
            elif name in ("addChatItemAction", "replaceChatItemAction",
                          "addBannerToLiveChatCommand"):
                holder = (body.get("item") or body.get("replacementItem")
                          or body.get("bannerRenderer") or {})
                for item in _read(holder):
                    found.append((item, name == "replaceChatItemAction"))
    return [(item, held) for item, held in found
            if item.id not in gone and not (item.author_id and item.author_id in banned)]


def _read(holder: Dict[str, Any]) -> Iterator[Item]:
    for renderer, body in (holder or {}).items():
        reader = _READERS.get(renderer)
        if reader is None or not isinstance(body, dict):
            continue
        item = reader(body)
        if item is not None and item.id and item.name:
            yield item


def text_of(value: Any) -> str:
    """Text the way youtube writes it: a plain string, or runs with emoji in between."""
    if not isinstance(value, dict):
        return ""
    if "simpleText" in value:
        return str(value["simpleText"])
    if "content" in value:
        return str(value["content"])
    out = []
    for run in value.get("runs") or []:
        emoji = run.get("emoji")
        if isinstance(emoji, dict):
            # a channel's own emoji has no character: its shortcut says what it is
            custom = emoji.get("isCustomEmoji")
            shortcuts = emoji.get("shortcuts") or []
            out.append(str(shortcuts[0]) if custom and shortcuts else str(emoji.get("emojiId") or ""))
        else:
            out.append(str(run.get("text") or ""))
    return "".join(out).strip()


def worth(paid: str) -> float:
    """ "€5.00" or "¥1,000" as a number on the donation scale."""
    match = re.search(r"\d[\d,]*(?:\.\d+)?", paid or "")
    if not match:
        return 0.0
    amount = float(match.group(0).replace(",", ""))
    currency = f"{paid[:match.start()]}{paid[match.end():]}".strip()
    return round(amount * _WORTH.get(currency, 1.0), 2)


def _author(body: Dict[str, Any]) -> Dict[str, Any]:
    badges = [b.get("liveChatAuthorBadgeRenderer") or {} for b in body.get("authorBadges") or []]
    icons = {(b.get("icon") or {}).get("iconType") for b in badges}
    try:
        usec = int(body.get("timestampUsec") or 0)
    except (TypeError, ValueError):
        usec = 0
    return {
        "id": str(body.get("id") or ""),
        "usec": usec,
        "name": text_of(body.get("authorName")).strip().lstrip("@"),
        "author_id": str(body.get("authorExternalChannelId") or ""),
        "broadcaster": "OWNER" in icons,
        "moderator": "MODERATOR" in icons,
        # only a membership has a picture of its own for a badge
        "member": any("customThumbnail" in b for b in badges),
    }


def _line(body: Dict[str, Any]) -> Optional[Item]:
    text = text_of(body.get("message"))
    return Item(kind=TEXT, text=text, **_author(body)) if text else None


def _paid(kind: str):
    def read(body: Dict[str, Any]) -> Item:
        paid = text_of(body.get("purchaseAmountText"))
        return Item(kind=kind, paid=paid, units=worth(paid), text=text_of(body.get("message")),
                    **_author(body))
    return read


def _gift(body: Dict[str, Any]) -> Item:
    return Item(kind=GIFT, text=text_of(body.get("text")), **_author(body))


def _membership(body: Dict[str, Any]) -> Item:
    # a milestone says how long in its header; a new member only gets a welcome
    since = text_of(body.get("headerPrimaryText"))
    if since:
        return Item(kind=MILESTONE, paid=since, text=text_of(body.get("message")), **_author(body))
    return Item(kind=MEMBER, units=MEMBER_UNITS, **_author(body))


def _gifted(body: Dict[str, Any]) -> Item:
    header = (body.get("header") or {}).get("liveChatSponsorshipsHeaderRenderer") or {}
    who = _author({**header, **{k: v for k, v in body.items() if k != "header"}})
    many = re.search(r"\d+", text_of(header.get("primaryText")))
    count = int(many.group(0)) if many else 1
    return Item(kind=GIFTED, count=count, units=MEMBER_UNITS * count, **who)


def _banner(body: Dict[str, Any]) -> Optional[Item]:
    """A raid is announced as a banner. So are pinned lines, which are not news."""
    redirect = (body.get("contents") or {}).get("liveChatBannerRedirectRenderer") or {}
    runs = (redirect.get("bannerMessage") or {}).get("runs") or []
    # the same banner also sends the viewers off somewhere else, when it ends
    if len(runs) < 2 or "just joined" not in text_of({"runs": runs[1:]}):
        return None
    name = str(runs[0].get("text") or "").strip().lstrip("@")
    return Item(kind=RAID, id=str(body.get("actionId") or f"raid-{name}"), name=name)


_READERS = {
    "liveChatTextMessageRenderer": _line,
    "liveChatPaidMessageRenderer": _paid(SUPERCHAT),
    "liveChatPaidStickerRenderer": _paid(STICKER),
    "giftMessageViewModel": _gift,
    "liveChatMembershipItemRenderer": _membership,
    "liveChatSponsorshipsGiftPurchaseAnnouncementRenderer": _gifted,
    "liveChatBannerRenderer": _banner,
}
