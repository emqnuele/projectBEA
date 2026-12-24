"""The part of Twitch's API that runs a stream: polls, predictions, clips.

Everything is done as the broadcaster, with one token of theirs. Twitch itself
says whose token it is, which app made it and what it may do, so the token is
the only thing anybody has to paste.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Dict, FrozenSet, List, Optional

from src.utils.late import late

if TYPE_CHECKING:
    import aiohttp
else:
    aiohttp = late("aiohttp")


API_URL = "https://api.twitch.tv/helix"
VALIDATE_URL = "https://id.twitch.tv/oauth2/validate"
TIMEOUT = 15.0

CLIPS, POLLS, PREDICTIONS = (
    "clips:edit", "channel:manage:polls", "channel:manage:predictions")

ACTIVE, LOCKED = "ACTIVE", "LOCKED"
RESOLVED, CANCELED = "RESOLVED", "CANCELED"
# a poll or a prediction in one of these is still going on
OPEN = (ACTIVE, LOCKED)


class HelixError(Exception):
    """Twitch said no, with its reason. `status` 0 is a network that did not answer."""

    def __init__(self, status: int, reason: str) -> None:
        super().__init__(reason or f"HTTP {status}")
        self.status = status


@dataclass(frozen=True)
class Account:
    """Whose token this is, and what it may do."""

    id: str
    login: str
    client_id: str
    scopes: FrozenSet[str]
    # affiliate or partner: nobody else has channel points, polls or predictions
    monetized: bool
    expires_in: float = 0.0


@dataclass(frozen=True)
class Option:
    id: str
    title: str
    # votes in a poll, channel points in a prediction
    total: int = 0
    people: int = 0


@dataclass(frozen=True)
class Question:
    """A poll or a prediction, as Twitch has it now."""

    id: str
    title: str
    status: str
    options: List[Option] = field(default_factory=list)
    winner: str = ""

    @property
    def open(self) -> bool:
        return self.status in OPEN

    def option(self, title: str) -> Optional[Option]:
        wanted = title.strip().casefold()
        return next((o for o in self.options if o.title.casefold() == wanted), None)


class Helix:
    def __init__(self, token: str, *, api_url: str = API_URL,
                 validate_url: str = VALIDATE_URL) -> None:
        self.token = token.strip().removeprefix("oauth:")
        self._api_url = api_url.rstrip("/")
        self._validate_url = validate_url
        self.account: Optional[Account] = None
        self._session: Optional[aiohttp.ClientSession] = None

    async def close(self) -> None:
        if self._session is not None:
            await self._session.close()
            self._session = None

    async def sign_in(self) -> Account:
        """Asks Twitch who this token is. Twitch wants it asked again every hour."""
        data = await self._send("GET", self._validate_url,
                                headers={"Authorization": f"OAuth {self.token}"})
        if not data.get("user_id"):
            raise HelixError(401, "this is an app token: it has to belong to the broadcaster")
        client_id = str(data.get("client_id") or "")
        users = await self._send("GET", f"{self._api_url}/users", headers=self._headers(client_id))
        kind = ((users.get("data") or [{}])[0]).get("broadcaster_type")
        # only now: half an account would look like one that may do nothing
        self.account = Account(
            id=str(data["user_id"]), login=str(data.get("login") or ""), client_id=client_id,
            scopes=frozenset(data.get("scopes") or []), monetized=bool(kind),
            expires_in=float(data.get("expires_in") or 0))
        return self.account

    # --- polls ----------------------------------------------------------------

    async def poll(self, poll_id: str = "") -> Optional[Question]:
        """One poll, or the latest there was."""
        return self._question(await self._call("GET", "/polls", params=self._one(poll_id)),
                              "choices", "votes")

    async def start_poll(self, title: str, choices: List[str], seconds: int) -> Question:
        return self._made(await self._call("POST", "/polls", json={
            "broadcaster_id": self._me, "title": title, "duration": seconds,
            "choices": [{"title": c} for c in choices]}), "choices", "votes")

    async def end_poll(self, poll_id: str) -> Question:
        # terminated, not archived: the viewers get to see how it went
        return self._made(await self._call("PATCH", "/polls", json={
            "broadcaster_id": self._me, "id": poll_id, "status": "TERMINATED"}),
            "choices", "votes")

    # --- predictions ----------------------------------------------------------

    async def prediction(self, prediction_id: str = "") -> Optional[Question]:
        return self._question(
            await self._call("GET", "/predictions", params=self._one(prediction_id)),
            "outcomes", "channel_points")

    async def start_prediction(self, title: str, outcomes: List[str], seconds: int) -> Question:
        return self._made(await self._call("POST", "/predictions", json={
            "broadcaster_id": self._me, "title": title, "prediction_window": seconds,
            "outcomes": [{"title": o} for o in outcomes]}), "outcomes", "channel_points")

    async def lock_prediction(self, prediction_id: str) -> Question:
        """Stops the bets. Nobody is paid."""
        return self._made(await self._call("PATCH", "/predictions", json={
            "broadcaster_id": self._me, "id": prediction_id, "status": "LOCKED"}),
            "outcomes", "channel_points")

    async def settle_prediction(self, prediction_id: str, winner: str) -> Question:
        """Pays out the points. There is no way back from this one."""
        return self._made(await self._call("PATCH", "/predictions", json={
            "broadcaster_id": self._me, "id": prediction_id, "status": "RESOLVED",
            "winning_outcome_id": winner}), "outcomes", "channel_points")

    async def cancel_prediction(self, prediction_id: str) -> Question:
        """Gives everybody their points back."""
        return self._made(await self._call("PATCH", "/predictions", json={
            "broadcaster_id": self._me, "id": prediction_id, "status": "CANCELED"}),
            "outcomes", "channel_points")

    # --- clips ----------------------------------------------------------------

    async def start_clip(self, title: str = "", seconds: int = 30) -> str:
        """Asks for a clip of what just went out. Its id: the clip itself comes later, or never."""
        params: Dict[str, Any] = {"broadcaster_id": self._me, "duration": seconds}
        if title:
            params["title"] = title
        data = await self._call("POST", "/clips", params=params)
        return str((data.get("data") or [{}])[0].get("id") or "")

    async def clip_url(self, clip_id: str) -> str:
        """Where the clip is, or empty while Twitch is still making it."""
        data = await self._call("GET", "/clips", params={"id": clip_id})
        return str((data.get("data") or [{}])[0].get("url") or "")

    # --- the wire ---------------------------------------------------------------

    @property
    def _me(self) -> str:
        return self.account.id if self.account else ""

    def _one(self, question_id: str) -> Dict[str, Any]:
        return {"broadcaster_id": self._me, **({"id": question_id} if question_id else {"first": 1})}

    @staticmethod
    def _question(data: Dict[str, Any], options: str, total: str) -> Optional[Question]:
        found = (data.get("data") or [None])[0]
        if not found:
            return None
        return Question(
            id=str(found.get("id") or ""), title=str(found.get("title") or ""),
            status=str(found.get("status") or ""),
            winner=str(found.get("winning_outcome_id") or ""),
            options=[Option(id=str(o.get("id") or ""), title=str(o.get("title") or ""),
                            total=int(o.get(total) or 0), people=int(o.get("users") or 0))
                     for o in found.get(options) or []])

    def _made(self, data: Dict[str, Any], options: str, total: str) -> Question:
        question = self._question(data, options, total)
        if question is None:
            raise HelixError(0, "Twitch answered with nothing")
        return question

    async def _call(self, method: str, path: str, **kwargs: Any) -> Dict[str, Any]:
        return await self._send(method, f"{self._api_url}{path}", headers=self._headers(
            self.account.client_id if self.account else ""), **kwargs)

    def _headers(self, client_id: str) -> Dict[str, str]:
        return {"Authorization": f"Bearer {self.token}", "Client-Id": client_id}

    async def _send(self, method: str, url: str, **kwargs: Any) -> Dict[str, Any]:
        if self._session is None:
            self._session = aiohttp.ClientSession(
                trust_env=True, timeout=aiohttp.ClientTimeout(total=TIMEOUT))
        try:
            async with self._session.request(method, url, **kwargs) as response:
                try:
                    data = await response.json(content_type=None)
                except ValueError:
                    data = None
                data = data if isinstance(data, dict) else {}
                if response.status >= 400:
                    raise HelixError(response.status,
                                     str(data.get("message") or data.get("error") or ""))
                return data
        except (aiohttp.ClientError, TimeoutError) as e:
            raise HelixError(0, f"Twitch did not answer ({type(e).__name__})") from e
