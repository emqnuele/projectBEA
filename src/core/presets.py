"""What she can be used for, and what she would do as she is set up now.

Not everybody runs her to stream. A preset is a starting point: it sets the
switches once and is then forgotten, so nothing in the engine ever asks which
one was picked. `overview` reads the switches back in plain words.
"""

import os
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

from src.core.expression import outlets

# how much of a voice a preset gives her, by name
VOICES: Dict[str, Dict[str, bool]] = {
    "none": {"enabled": False},
    "calls": {"enabled": True, "aloud": False, "calls": True},
    "aloud": {"enabled": True, "aloud": True, "calls": True},
}

VOICE_LABELS = {
    "none": "Never, only in writing",
    "calls": "Only in Discord calls",
    "aloud": "Yes, out loud",
}


@dataclass(frozen=True)
class Preset:
    key: str
    label: str
    blurb: str
    # what she is told she is there for; the owner can rewrite it
    role: str
    # the first is what it comes with
    voices: Tuple[str, ...]
    on: Tuple[str, ...] = ()
    off: Tuple[str, ...] = ()

    def describe(self) -> Dict[str, Any]:
        return {
            "key": self.key, "label": self.label, "blurb": self.blurb,
            "voices": [{"key": v, "label": VOICE_LABELS[v]} for v in self.voices],
            "on": list(self.on), "off": list(self.off),
        }


PRESETS: List[Preset] = [
    Preset(
        "companion", "Companion",
        "Someone to talk to, from the dashboard. No audience, no stream.",
        "You keep one person company. There is no audience and no stream: you are "
        "talking with somebody you know, so talk with them instead of performing.",
        voices=("aloud", "none"),
        off=("discord", "twitch", "youtube", "director", "donations", "minecraft"),
    ),
    Preset(
        "discord", "Friend on Discord",
        "One of the group in a Discord server.",
        "You hang out on Discord as one of the group. There is no stream and nobody "
        "to entertain: join in when you have something to say, like everybody else.",
        voices=("none", "calls"),
        on=("discord",), off=("twitch", "youtube", "director", "donations", "minecraft", "monologue"),
    ),
    Preset(
        "player", "Minecraft player",
        "Plays on a server and talks to people in the game chat.",
        "You are a player on a Minecraft server with other people. Nobody is watching "
        "you play: you play, and you talk to the others in the game chat.",
        voices=("none", "aloud"),
        on=("minecraft",), off=("discord", "twitch", "youtube", "director", "donations", "monologue"),
    ),
    Preset(
        "discord_minecraft", "Discord and Minecraft",
        "Plays with people and stays in touch with them on Discord.",
        "You play Minecraft with people you also talk to on Discord. There is no "
        "stream: answer each of them where they write to you.",
        voices=("none", "calls"),
        on=("discord", "minecraft"), off=("twitch", "youtube", "director", "donations", "monologue"),
    ),
    Preset(
        "streamer", "Streamer",
        "Live in front of an audience: Twitch chat, donations, thinking out loud.",
        "You are a streamer. People are watching you live and reading along in the "
        "chat: you are the show, so keep it worth watching.",
        voices=("aloud",),
        on=("twitch", "donations", "monologue"),
    ),
]

_BY_KEY = {p.key: p for p in PRESETS}

DISCORD, TELEGRAM, TWITCH, YOUTUBE, MINECRAFT, SCREEN, DIRECTOR, DONATIONS, MONOLOGUE = (
    "discord", "telegram", "twitch", "youtube", "minecraft", "screen", "director",
    "donations", "monologue")

# the chats of a stream, and what each is called
STREAM_CHATS = ((TWITCH, "Twitch"), (YOUTUBE, "YouTube"))


def find(key: str) -> Optional[Preset]:
    return _BY_KEY.get(key)


def switches(preset: Preset) -> Dict[str, bool]:
    """Every skill the preset has an opinion about."""
    return {**{k: False for k in preset.off}, **{k: True for k in preset.on}}


def configure(config: Any, preset: Preset, voice: str = "") -> None:
    """Writes the preset into the config. Raises ValueError for a voice it does not offer."""
    voice = voice or preset.voices[0]
    if voice not in preset.voices:
        raise ValueError(f"'{preset.key}' cannot have the voice '{voice}'")
    config.skills.setdefault(outlets.KEY, {}).update(VOICES[voice])
    for key, state in switches(preset).items():
        config.skills.setdefault(key, {})["enabled"] = state

    persona = dict(getattr(config, "persona", None) or {})
    # a sentence the owner wrote outlives any preset
    if str(persona.get("role") or "").strip() in {"", *(p.role for p in PRESETS)}:
        persona["role"] = preset.role
        config.persona = persona


# --- reading it back -----------------------------------------------------------


def _on(config: Any, key: str) -> bool:
    return bool((config.skills.get(key) or {}).get("enabled", False))


def _secret(config: Any, key: str, field: str, env: str) -> bool:
    return bool(os.getenv(env, "") or (config.skills.get(key) or {}).get(field, ""))


def _voice_of(config: Any) -> str:
    if outlets.aloud(config):
        return "aloud"
    return "calls" if outlets.in_calls(config) else "none"


def current(config: Any) -> Optional[Dict[str, str]]:
    """The preset the switches happen to add up to, or None."""
    voice = _voice_of(config)
    for preset in PRESETS:
        if voice in preset.voices and all(
                _on(config, k) == state for k, state in switches(preset).items()):
            return {"key": preset.key, "voice": voice}
    return None


def _writes_in(config: Any, chat: str) -> bool:
    """Whether she has an account to write in this stream chat with."""
    if not _on(config, chat):
        return False
    if chat == TWITCH:
        return _secret(config, TWITCH, "oauth_token", "TWITCH_OAUTH_TOKEN")
    return (_filled(config, YOUTUBE, "client_id")
            and _secret(config, YOUTUBE, "client_secret", "YOUTUBE_CLIENT_SECRET")
            and _secret(config, YOUTUBE, "refresh_token", "YOUTUBE_REFRESH_TOKEN"))


def _filled(config: Any, key: str, field: str) -> bool:
    return bool(str((config.skills.get(key) or {}).get(field) or "").strip())


def may_switch_scenes(config: Any) -> bool:
    return bool((config.skills.get(DIRECTOR) or {}).get("switch_scenes", True))


def switches_scenes(config: Any) -> bool:
    """Whether there is any scene she may put on air."""
    return may_switch_scenes(config) and bool((config.skills.get(DIRECTOR) or {}).get("scenes"))


def _comments_on_the_screen(config: Any) -> bool:
    """Whether she speaks up about it herself, rather than only when spoken to."""
    return bool((config.skills.get(SCREEN) or {}).get("comment_seconds", 60))


def whereabouts(config: Any) -> List[Dict[str, str]]:
    """Where she answers and how, one line per place."""
    aloud, calls = outlets.aloud(config), outlets.in_calls(config)
    discord = _on(config, DISCORD)
    if aloud:
        voice = ("Talks on this computer and in Discord calls" if calls and discord
                 else "Talks on this computer")
    elif calls and discord:
        voice = "Only talks in Discord calls"
    else:
        voice = "Never talks out loud"
    out = [
        {"key": outlets.KEY, "where": "Voice", "what": voice},
        {"key": "dashboard", "where": "Dashboard",
         "what": "Answers in writing" if outlets.dashboard_written(config)
         else "Answers out loud and in the chat"},
    ]
    if discord:
        out.append({"key": DISCORD, "where": "Discord",
                    "what": "Writes, and joins calls" if calls else "Only writes"})
    if _on(config, TELEGRAM):
        out.append({"key": TELEGRAM, "where": "Telegram", "what": "Writes"})
    if _on(config, MINECRAFT):
        out.append({"key": MINECRAFT, "where": "Minecraft",
                    "what": "Plays, and talks in the game chat and out loud" if aloud
                    else "Plays, and talks in the game chat"})
    for chat, name in STREAM_CHATS:
        if _on(config, chat):
            writes = _writes_in(config, chat)
            out.append({"key": chat, "where": name,
                        "what": "Answers out loud and in the chat" if aloud and writes
                        else "Answers out loud" if aloud
                        else "Answers in the chat" if writes
                        else "Reads the chat, and cannot answer"})
    if _on(config, SCREEN):
        comments = _comments_on_the_screen(config) and (aloud or (calls and discord))
        out.append({"key": SCREEN, "where": "Your screen",
                    "what": "Watches it, and comments" if comments else "Sees it when you talk to her"})
    if _on(config, DIRECTOR):
        full = _secret(config, DIRECTOR, "broadcaster_token", "TWITCH_BROADCASTER_TOKEN")
        scenes = switches_scenes(config)
        out.append({"key": DIRECTOR, "where": "Your stream",
                    "what": "Runs scenes, polls, predictions and clips" if full and scenes
                    else "Runs polls, predictions and clips" if full
                    else "Runs the OBS scenes" if scenes
                    else "Keeps clips with the OBS replay buffer"})
    if _on(config, MONOLOGUE) and (aloud or (calls and discord)):
        out.append({"key": MONOLOGUE, "where": "When it is quiet", "what": "Thinks out loud"})
    return out


def warnings(config: Any) -> List[Dict[str, str]]:
    """Combinations that cannot do what they look like they do."""
    out: List[Dict[str, str]] = []

    def warn(key: str, text: str) -> None:
        out.append({"key": key, "text": text})

    aloud, calls, discord = outlets.aloud(config), outlets.in_calls(config), _on(config, DISCORD)
    heard = aloud or (calls and discord)

    if outlets.enabled(config) and not heard:
        warn(outlets.KEY, "The voice is on, but there is nowhere to use it. Turn on talking "
                          "out loud, or Discord with its calls.")
    if discord and not _secret(config, DISCORD, "token", "DISCORD_TOKEN"):
        warn(DISCORD, "Discord is on, but the bot has no token yet.")
    if _on(config, TELEGRAM) and not _secret(config, TELEGRAM, "token", "TELEGRAM_TOKEN"):
        warn(TELEGRAM, "Telegram is on, but the bot has no token yet. Add it in Settings, Telegram.")
    for chat, name in STREAM_CHATS:
        if not _on(config, chat):
            continue
        if not _filled(config, chat, "channel"):
            warn(chat, f"{name} is on, but no channel is set. Add it in Settings, {name}.")
        elif not aloud and not _writes_in(config, chat):
            warn(chat, f"The {name} chat is read but never answered: there is no voice and no "
                       "token to write with.")
    if _on(config, DONATIONS) and not heard and not any(
            _writes_in(config, chat) for chat, _ in STREAM_CHATS):
        warn(DONATIONS, "Donations are on, but there is no way to thank anybody: no voice, and "
                        "no Twitch or YouTube token to write with.")
    if _on(config, SCREEN) and _comments_on_the_screen(config) and not heard:
        warn(SCREEN, "She watches your screen but cannot comment on it: that is said out loud, "
                     "and there is no voice.")
    if (_on(config, DIRECTOR) and not getattr(config, "obs_enabled", True)
            and not _secret(config, DIRECTOR, "broadcaster_token", "TWITCH_BROADCASTER_TOKEN")):
        warn(DIRECTOR, "Director is on, but there is nothing to direct: OBS is off, and there is "
                       "no Twitch broadcaster token.")
    if (_on(config, DIRECTOR) and getattr(config, "obs_enabled", True)
            and may_switch_scenes(config) and not switches_scenes(config)):
        warn(DIRECTOR, "She cannot change scene: none is chosen. Choose the ones she may use in "
                       "Settings, Director.")
    if _on(config, MONOLOGUE) and not heard:
        warn(MONOLOGUE, "Idle thoughts are on, but they are said out loud and there is no voice.")
    return out


def overview(config: Any) -> Dict[str, Any]:
    persona = getattr(config, "persona", None) or {}
    return {
        "presets": [p.describe() for p in PRESETS],
        "current": current(config),
        "where": whereabouts(config),
        "warnings": warnings(config),
        "role": str(persona.get("role") or ""),
    }
