"""Whether a key works, asked the only way that settles it: by using it.

A provider's list of models is public on some services, so a wrong key read it
happily and was found out in the first conversation. Here the model that will
answer her owner is asked for one word, with a tool on the table as every turn
of hers has, and the refusal comes back as something to do about it.
"""

import asyncio
import copy
import re
from dataclasses import dataclass
from typing import Any, Optional

from src.modules.llm.base import ProviderError
from src.modules.llm.factory import LLMConfigError, build_client
from src.modules.llm.providers import PROVIDERS, get
from src.utils import aio
from src.utils.logger import get_logger

logger = get_logger("bea.llm.keycheck")

OK = "ok"
EMPTY = "empty"
WRONG_KEY = "wrong_key"
NO_CREDIT = "no_credit"
BUSY = "busy"
NO_MODEL = "no_model"
UNREACHABLE = "unreachable"
REFUSED = "refused"

# a model on this machine is loaded from disk by its first question
TIMEOUT_S = 25.0
LOCAL_TIMEOUT_S = 180.0

_STATUS = re.compile(r"HTTP (\d{3}):\s*(.*)$", re.S)
_SAID = re.compile(r'"message"\s*:\s*"((?:[^"\\]|\\.)*)"')
_SPENT = re.compile(r"quota|exhausted|insufficient|credit|billing|balance", re.I)
_NO_TOOLS = re.compile(r"does not support tools|no endpoints found that support tool", re.I)
_BAD_KEY = re.compile(r"api[ _-]?key|unauthori[sz]ed|authenticat", re.I)

# the most specific first: `sk-` is where three of them start
PREFIXES = (("sk-or-", "openrouter"), ("sk-ant-", "claude"), ("gsk_", "groq"),
            ("AIza", "google"), ("AQ.", "google"), ("sk-", "openai"))

NAMES = {"openrouter": "OpenRouter", "claude": "Anthropic", "groq": "Groq", "google": "Google",
         "openai": "OpenAI", "local": "Ollama", "openai_compat": "the endpoint",
         "anthropic_compat": "the endpoint"}

_WORD = [{"type": "function", "function": {
    "name": "say", "description": "Says something out loud.",
    "parameters": {"type": "object", "properties": {"text": {"type": "string"}},
                   "required": ["text"]}}}]


@dataclass(frozen=True)
class Verdict:
    outcome: str
    message: str = ""
    # what the provider said, for whoever wants to read it
    detail: str = ""

    @property
    def ok(self) -> bool:
        return self.outcome == OK

    @property
    def usable(self) -> bool:
        """Whether the key is good, even if this very moment is not."""
        return self.outcome in (OK, BUSY)


def clean(pasted: str) -> str:
    """The key inside whatever was copied along with it: a name, quotes, spaces, `Bearer`."""
    text = "".join(ch for ch in (pasted or "") if ch.isprintable() or ch.isspace()).strip()
    named = re.match(r"^(?:export\s+|set\s+)?[A-Z][A-Z0-9_]*\s*=\s*(.+)$", text, re.S)
    if named:
        text = named.group(1).strip()
    text = text.strip("\"'`“”‘’«»").strip()
    text = re.sub(r"^bearer\s+", "", text, flags=re.I)
    # no key holds a space: one is a line break the page put in the middle of it
    return re.sub(r"\s+", "", text).strip("\"'`“”‘’«»,;")


def provider_of(key: str) -> Optional[str]:
    """Which service a key is from, by how it starts. None when it does not say."""
    return next((provider for prefix, provider in PREFIXES if key.startswith(prefix)), None)


def _with(config: Any, provider: str, key: str, model: str, base_url: str) -> Any:
    preset = PROVIDERS[provider]
    trial = copy.copy(config)
    trial.models = dict(getattr(config, "models", None) or {})
    setattr(trial, preset.key_field, key or None)
    if preset.url_field and base_url:
        setattr(trial, preset.url_field, base_url)
    return trial


def explain(error: BaseException, provider: str, model: str) -> Verdict:
    """A failed call, as one of a few things a person can do something about."""
    who = NAMES.get(provider, provider)
    text = str(error)
    if isinstance(error, LLMConfigError):
        return Verdict(EMPTY, "Paste the key first.", text)
    answered = _STATUS.search(text)
    if answered is None:
        if isinstance(error, ProviderError):
            return Verdict(REFUSED, f"{who} answered with something that could not be read. "
                                    "Try again in a minute.", text[:300])
        if provider == "local":
            return Verdict(UNREACHABLE, "Ollama is not answering. Open it on this computer, "
                                        "then try again.", text[:300])
        return Verdict(UNREACHABLE, f"{who} could not be reached. Check the internet connection, "
                                    "then try again.", text[:300])
    status, body = int(answered.group(1)), answered.group(2)
    found = _SAID.search(body)
    said = found.group(1).replace('\\"', '"') if found else body[:200]
    if _NO_TOOLS.search(text):
        return Verdict(NO_MODEL, f"{model} cannot use tools, and she speaks through them. "
                                 "Pick another model.", said)
    # a free tier says "quota" about the last minute; only openai says it about the money
    if status == 402 or (_SPENT.search(body) and (
            status in (400, 403) or (status == 429 and provider == "openai"))):
        return Verdict(NO_CREDIT, f"The key is right, but the {who} account has no credit on it. "
                                  "Add some on their site, then try again.", said)
    if status in (401, 403) or (status == 400 and _BAD_KEY.search(body)):
        return Verdict(WRONG_KEY, f"{who} does not know this key. Copy it again from their page, "
                                  "all of it.", said)
    if status == 429:
        return Verdict(BUSY, f"The key is right. {who} is asking to slow down: "
                             "she may need a minute before she answers.", said)
    if status == 404:
        if provider == "local":
            return Verdict(NO_MODEL, f"Ollama does not have the model {model} yet.", said)
        return Verdict(NO_MODEL, f"{who} does not have a model called {model} for this key.", said)
    if status >= 500:
        return Verdict(BUSY if provider != "local" else REFUSED,
                       f"{who} is having trouble right now. Try again in a while.", said)
    return Verdict(REFUSED, f"{who} refused: {said}", said)


async def check(config: Any, provider: str, key: str = "", model: str = "",
                base_url: str = "") -> Verdict:
    """One word from the model she would think with, asked with this key."""
    preset = get(provider)
    if preset is None:
        return Verdict(REFUSED, f"There is no provider called {provider}.")
    model = (model or preset.default_model).strip()
    if preset.needs_key and not key:
        return Verdict(EMPTY, "Paste the key first.")
    if not key.isascii():
        return Verdict(WRONG_KEY, "That is not a key: it has letters no key has. Copy it again.")
    try:
        client = build_client(preset.id, model, _with(config, preset.id, key, model, base_url))
        limit = LOCAL_TIMEOUT_S if preset.id == "local" else TIMEOUT_S
        await aio.wait_for(client.complete([{"role": "user", "content": "Say hi."}], tools=_WORD),
                           limit)
    except asyncio.CancelledError:
        raise
    except (asyncio.TimeoutError, TimeoutError):
        return Verdict(UNREACHABLE, f"{NAMES.get(preset.id, preset.id)} took too long to answer. "
                                    "Try again.")
    except Exception as e:  # noqa: BLE001 - every transport fails in its own words
        verdict = explain(e, preset.id, model)
        logger.info(f"The {preset.id} key did not pass: {verdict.outcome} ({verdict.detail[:200]})")
        return verdict
    return Verdict(OK)


__all__ = ["Verdict", "check", "clean", "explain", "provider_of", "NAMES", "OK", "EMPTY",
           "WRONG_KEY", "NO_CREDIT", "BUSY", "NO_MODEL", "UNREACHABLE", "REFUSED"]
