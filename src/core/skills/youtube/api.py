"""Writing in a YouTube chat, through the official API: the half that needs an account.

An access token lasts an hour, so what is stored is the refresh token it is
made from. Every message costs 20 of the 10,000 units a day a Google project is
given, which is about five hundred messages: when they run out she stops
trying for a while instead of failing at every line.
"""

import time
from typing import Any, Callable, Dict, FrozenSet, Optional, Tuple

import aiohttp

from src.utils.logger import get_logger

logger = get_logger("bea.skills.youtube.api")

TOKEN_URL = "https://oauth2.googleapis.com/token"
API_URL = "https://www.googleapis.com/youtube/v3"

# either of these lets a token write in a chat
SCOPES = frozenset({"https://www.googleapis.com/auth/youtube",
                    "https://www.googleapis.com/auth/youtube.force-ssl"})

TIMEOUT = 15.0
# how long she leaves it alone once the day's quota is gone, or the token is refused
REST_SECONDS = 1800.0
# refusals that come back the same however often it is asked
_HOPELESS = {"quotaExceeded", "dailyLimitExceeded", "invalid_grant", "invalid_client",
             "unauthorized_client", "insufficientPermissions", "accessNotConfigured",
             "youtubeSignupRequired"}

_WHY = {
    "quotaExceeded": "the day's API quota is used up",
    "invalid_grant": "the refresh token expired or was revoked. A Google app left in "
                     "\"testing\" gives tokens that last seven days: publish it and make a new one",
    "invalid_client": "the client id and secret do not match",
    "insufficientPermissions": "the refresh token was made without the youtube scope",
    "accessNotConfigured": "the YouTube Data API is not enabled in the Google project",
}


class Refused(Exception):
    """Google said no, and why."""

    def __init__(self, reason: str, detail: str = "") -> None:
        super().__init__(_WHY.get(reason) or detail or reason)
        self.reason = reason


class ChatWriter:
    """Says one line at a time in the chat of one stream."""

    def __init__(self, client_id: str, client_secret: str, refresh_token: str, *,
                 token_url: str = TOKEN_URL, api_url: str = API_URL,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self.credentials = (client_id, client_secret, refresh_token)
        self._token_url, self._api_url = token_url, api_url.rstrip("/")
        self._clock = clock
        self._access: Tuple[str, float] = ("", 0.0)
        self._scopes: FrozenSet[str] = frozenset()
        # the chat id of the stream last written in: one more call the first time only
        self._chat: Tuple[str, str] = ("", "")
        self._resting_until = 0.0
        self._session: Optional[aiohttp.ClientSession] = None

    @property
    def ready(self) -> bool:
        return all(self.credentials) and self._clock() >= self._resting_until

    async def close(self) -> None:
        if self._session is not None:
            await self._session.close()
            self._session = None

    async def say(self, video: str, text: str) -> bool:
        """Sends one message. False, with the reason in the log, when it did not go."""
        if not self.ready or not video:
            return False
        try:
            chat = await self._chat_id(video)
            await self._call("POST", "/liveChat/messages", params={"part": "snippet"}, json={
                "snippet": {"liveChatId": chat, "type": "textMessageEvent",
                            "textMessageDetails": {"messageText": text}}})
            return True
        except Refused as e:
            if e.reason in _HOPELESS:
                self._resting_until = self._clock() + REST_SECONDS
                logger.error(f"YouTube will not take her messages: {e}. "
                             f"Not trying again for {REST_SECONDS / 60:.0f} minutes.")
            else:
                # an ended chat has an id that is good for nothing
                self._chat = ("", "")
                logger.warning(f"YouTube refused a message: {e}")
        except Exception as e:
            logger.error(f"YouTube send failed: {type(e).__name__}: {e}")
        return False

    async def sign_in(self) -> None:
        """Tries the refresh token, and nothing else: no quota is spent. Raises `Refused`."""
        await self._token(renew=True)
        if self._scopes and not self._scopes & SCOPES:
            raise Refused("insufficientPermissions")

    async def _chat_id(self, video: str) -> str:
        if self._chat[0] != video:
            found = await self._call("GET", "/videos", params={
                "part": "liveStreamingDetails", "id": video})
            details = ((found.get("items") or [{}])[0]).get("liveStreamingDetails") or {}
            chat = str(details.get("activeLiveChatId") or "")
            if not chat:
                raise Refused("liveChatEnded", "this stream has no open chat")
            self._chat = (video, chat)
        return self._chat[1]

    async def _token(self, renew: bool = False) -> str:
        value, expires = self._access
        if value and not renew and self._clock() < expires:
            return value
        client_id, client_secret, refresh_token = self.credentials
        async with self._http().post(self._token_url, data={
            "client_id": client_id, "client_secret": client_secret,
            "refresh_token": refresh_token, "grant_type": "refresh_token",
        }) as response:
            data = await response.json(content_type=None) or {}
        if not data.get("access_token"):
            raise Refused(str(data.get("error") or f"HTTP {response.status}"),
                          str(data.get("error_description") or ""))
        self._scopes = frozenset(str(data.get("scope") or "").split())
        # a minute early: one that dies on the way is a message lost
        lasts = float(data.get("expires_in") or 3600) - 60
        self._access = (str(data["access_token"]), self._clock() + lasts)
        return self._access[0]

    async def _call(self, method: str, path: str, **kwargs: Any) -> Dict[str, Any]:
        for attempt in (0, 1):
            headers = {"Authorization": f"Bearer {await self._token(renew=attempt > 0)}"}
            async with self._http().request(method, f"{self._api_url}{path}",
                                            headers=headers, **kwargs) as response:
                data = await response.json(content_type=None) or {}
                if response.status == 401 and attempt == 0:
                    continue  # revoked or expired early: one fresh token, once
                if response.status >= 400:
                    error = data.get("error") or {}
                    first = (error.get("errors") or [{}])[0]
                    raise Refused(str(first.get("reason") or f"HTTP {response.status}"),
                                  str(error.get("message") or ""))
                return data
        raise Refused("unauthorized")

    def _http(self) -> aiohttp.ClientSession:
        if self._session is None:
            self._session = aiohttp.ClientSession(
                trust_env=True, timeout=aiohttp.ClientTimeout(total=TIMEOUT))
        return self._session
