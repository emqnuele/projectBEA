"""Talking to a running engine over its own HTTP API, the way the dashboard does.

Everything the dashboard can do goes through the same endpoints, behind the
same sign-in: the command line is not a back door. Signing in once with
`bea login` keeps the session cookie in a file only this user can read, one per
engine address, exactly as a browser would keep it.
"""

from __future__ import annotations

import json
import os
import socket
import sys
from functools import cached_property
from pathlib import Path
from typing import TYPE_CHECKING, Any, Dict, Iterator, Optional
from urllib.parse import urlsplit

from src.commands import runtime
from src.utils.late import late

if TYPE_CHECKING:
    import requests
else:
    requests = late("requests")

DEFAULT_URL = "http://127.0.0.1:8000"
# the header every write needs: no browser attaches it to a forged request
REQUEST_HEADER = {"X-Bea-Request": "1"}
PROBE_TIMEOUT = 1.5
TIMEOUT = 30.0
# a chat turn or a dream can take as long as the model does
SLOW_TIMEOUT = 300.0


class EngineError(Exception):
    """A refusal or a failure from the engine, in words."""

    def __init__(self, message: str, status: int = 0):
        super().__init__(message)
        self.status = status


class NotRunning(EngineError):
    pass


class NeedsLogin(EngineError):
    pass


def state_file() -> Path:
    override = os.getenv("BEA_CLI_STATE")
    if override:
        return Path(override)
    if sys.platform == "win32":
        base = Path(os.getenv("APPDATA") or Path.home() / "AppData" / "Roaming")
    else:
        base = Path(os.getenv("XDG_CONFIG_HOME") or Path.home() / ".config")
    return base / "projectbea" / "cli.json"


def _load_state() -> Dict[str, Any]:
    try:
        data = json.loads(state_file().read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_state(data: Dict[str, Any]) -> None:
    path = state_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    # created private: it holds a session that is as good as the password
    fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        json.dump(data, handle, indent=2)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def resolve_url(explicit: Optional[str] = None) -> str:
    """Flag, then BEA_URL, then what the running server announced, then the default."""
    if explicit:
        return explicit.rstrip("/")
    env = os.getenv("BEA_URL", "").strip()
    if env:
        return env.rstrip("/")
    record = runtime.read()
    if record and record.get("url"):
        return str(record["url"]).rstrip("/")
    return DEFAULT_URL


def _detail(response: requests.Response) -> str:
    try:
        body = response.json()
    except ValueError:
        return response.text.strip()[:300] or response.reason
    if isinstance(body, dict):
        detail = body.get("detail") or body.get("message")
        if isinstance(detail, list):
            # pydantic's list of problems
            return "; ".join(
                f"{'.'.join(str(p) for p in item.get('loc', [])[1:])}: {item.get('msg')}"
                for item in detail if isinstance(item, dict))
        if detail:
            return str(detail)
    return str(body)[:300]


class Engine:
    """One engine, by address, with the session kept for it."""

    def __init__(self, url: Optional[str] = None):
        self.url = resolve_url(url)
        self._running: Optional[bool] = None

    @cached_property
    def http(self) -> requests.Session:
        http = requests.Session()
        # a proxy between the terminal and loopback is never wanted
        http.trust_env = False
        http.headers.update({"Accept": "application/json", "User-Agent": "bea-cli"})
        saved = _load_state().get("sessions", {}).get(self.url, {})
        for name, value in (saved.get("cookies") or {}).items():
            http.cookies.set(name, value)
        return http

    # --- whether she is there at all -----------------------------------------

    def running(self) -> bool:
        if self._running is None:
            if not self._somebody_listens():
                self._running = False
                return False
            try:
                response = self.http.get(f"{self.url}/health", timeout=PROBE_TIMEOUT)
                self._running = response.ok and response.headers.get(
                    "content-type", "").startswith("application/json")
            except requests.RequestException:
                self._running = False
        return self._running

    def _somebody_listens(self) -> bool:
        """A knock on the port: with nobody there, a client is a lot to load to be told so."""
        try:
            parts = urlsplit(self.url)
            port = parts.port or {"http": 80, "https": 443}[parts.scheme]
            with socket.create_connection((parts.hostname or "", port), PROBE_TIMEOUT):
                return True
        except (OSError, ValueError, KeyError):
            return False

    def require(self) -> "Engine":
        if not self.running():
            raise NotRunning(
                f"She is not running at {self.url}. Start her with `bea web`, "
                "or point at another address with --url.")
        return self

    # --- signing in ------------------------------------------------------------

    def session_state(self) -> Dict[str, Any]:
        return self.get("/auth/session")

    def _remember(self) -> None:
        state = _load_state()
        sessions = state.setdefault("sessions", {})
        sessions[self.url] = {"cookies": requests.utils.dict_from_cookiejar(self.http.cookies)}
        _save_state(state)

    def forget(self) -> None:
        self.http.cookies.clear()
        state = _load_state()
        if state.get("sessions", {}).pop(self.url, None) is not None:
            _save_state(state)

    def login(self, username: str, password: str) -> None:
        self.post("/auth/login", {"username": username, "password": password}, retry_login=False)
        self._remember()

    def create_owner(self, username: str, password: str, code: str = "") -> None:
        self.post("/auth/setup", {"username": username, "password": password, "code": code},
                  retry_login=False)
        self._remember()

    def open_with(self, ticket: str) -> None:
        self.post("/auth/open", {"ticket": ticket}, retry_login=False)
        self._remember()

    def logout(self) -> None:
        try:
            self.post("/auth/logout", retry_login=False)
        finally:
            self.forget()

    # --- requests -------------------------------------------------------------

    def request(self, method: str, path: str, *, json_body: Any = None,
                params: Optional[Dict[str, Any]] = None, timeout: float = TIMEOUT,
                retry_login: bool = True) -> Any:
        self.require()
        headers = dict(REQUEST_HEADER) if method not in ("GET", "HEAD") else {}
        try:
            response = self.http.request(method, f"{self.url}{path}", json=json_body,
                                         params=params, headers=headers, timeout=timeout)
        except requests.Timeout as e:
            raise EngineError(f"She did not answer within {timeout:.0f}s.") from e
        except requests.RequestException as e:
            raise EngineError(f"Could not reach {self.url}: {e}") from e

        if response.status_code == 401:
            if retry_login and self._sign_in_interactively():
                return self.request(method, path, json_body=json_body, params=params,
                                    timeout=timeout, retry_login=False)
            raise NeedsLogin(
                "This needs sign-in: run `bea login` first.", status=401)
        if not response.ok:
            raise EngineError(_detail(response), status=response.status_code)
        if not response.content:
            return None
        try:
            return response.json()
        except ValueError:
            return response.text

    def get(self, path: str, **kw) -> Any:
        return self.request("GET", path, **kw)

    def post(self, path: str, body: Any = None, **kw) -> Any:
        return self.request("POST", path, json_body=body, **kw)

    def put(self, path: str, body: Any = None, **kw) -> Any:
        return self.request("PUT", path, json_body=body, **kw)

    def patch(self, path: str, body: Any = None, **kw) -> Any:
        return self.request("PATCH", path, json_body=body, **kw)

    def delete(self, path: str, **kw) -> Any:
        return self.request("DELETE", path, **kw)

    def stream(self, path: str, params: Optional[Dict[str, Any]] = None) -> Iterator[Dict[str, Any]]:
        """Server-sent events, one decoded `data:` payload at a time."""
        self.require()
        try:
            response = self.http.get(f"{self.url}{path}", params=params, stream=True,
                                     timeout=(PROBE_TIMEOUT * 4, None),
                                     headers={"Accept": "text/event-stream"})
        except requests.RequestException as e:
            raise EngineError(f"Could not reach {self.url}: {e}") from e
        if response.status_code == 401:
            raise NeedsLogin("This needs sign-in: run `bea login` first.", status=401)
        if not response.ok:
            raise EngineError(_detail(response), status=response.status_code)
        event_name = ""
        with response:
            for raw in response.iter_lines(decode_unicode=True):
                if raw is None:
                    continue
                text = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else raw
                line = text.strip("\r")
                if not line:
                    event_name = ""
                    continue
                if line.startswith(":"):
                    continue
                if line.startswith("event:"):
                    event_name = line[6:].strip()
                    continue
                if line.startswith("data:"):
                    try:
                        data = json.loads(line[5:].strip())
                    except ValueError:
                        continue
                    if event_name:
                        yield {"live": event_name, "data": data}
                    elif isinstance(data, dict):
                        yield data

    # --- the one interactive fallback ---------------------------------------

    def _sign_in_interactively(self) -> bool:
        """At a terminal, a 401 asks for the password instead of failing."""
        if not (sys.stdin.isatty() and sys.stderr.isatty()):
            return False
        from src.commands import auth_flow

        try:
            return auth_flow.interactive(self)
        except (KeyboardInterrupt, EOFError):
            return False
