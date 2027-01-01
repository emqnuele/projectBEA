"""Every setting Bea has, declared once.

The dashboard renders this schema instead of hard-coding a form per skill, so
a new knob is one `Setting` here and nothing else. Validation lives here too:
the API layer only decides the status code.

A section either lives inside `config.skills[key]` (`scope="skills"`) or is a
top-level dict on the config (`scope="root"`).
"""

import os
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence

from src.core.config import MASK, SECRET_ENV_VARS
from src.core.config_policy import as_current, check_values
from src.core.mind.token_budget import (
    HOT_RATIO,
    TRIGGER_RATIO,
    WINDOW_MAX_TOKENS,
    WINDOW_MIN_TOKENS,
    WINDOW_STEP_TOKENS,
    budget_for,
)

TYPES = ("bool", "int", "float", "string", "secret", "select", "list")


class ValidationError(ValueError):
    """A rejected settings payload, with the offending keys named."""


@dataclass(frozen=True)
class Setting:
    key: str
    label: str
    type: str
    help: str
    default: Any = None
    options: Sequence[str] = ()
    minimum: Optional[float] = None
    maximum: Optional[float] = None
    # a value that only takes effect after a restart, so the ui can say so
    restart: bool = False
    # how the dashboard should draw it when a plain field is the wrong shape:
    # "slider" for a number whose range matters more than its digits
    ui: str = ""
    # granularity of that slider, in the setting's own unit
    step: Optional[float] = None
    # a knob most people should never touch: folded away behind a disclosure
    # rather than hidden, because hiding it is how it stops being auditable
    advanced: bool = False
    # other numbers this one implies, as (key, label, fraction) triples. Each
    # key is the setting that may pin that number instead, so the dashboard can
    # show what is actually in force. The dashboard
    # shows them beside the control so the owner sees the whole shape of what
    # they are moving; they are carried from here rather than recomputed in the
    # browser, so the ratios keep exactly one definition
    derives: Sequence = ()

    @property
    def secret(self) -> bool:
        return self.type == "secret"

    def describe(self) -> Dict[str, Any]:
        return {
            "key": self.key, "label": self.label, "type": self.type,
            "help": self.help, "default": self.default,
            "options": list(self.options), "min": self.minimum,
            "max": self.maximum, "restart": self.restart,
            "ui": self.ui, "step": self.step, "advanced": self.advanced,
            "derives": [{"key": key, "label": label, "ratio": ratio}
                        for key, label, ratio in self.derives],
        }


@dataclass(frozen=True)
class Section:
    key: str
    label: str
    blurb: str
    scope: str                      # "skills" | "root"
    settings: List[Setting] = field(default_factory=list)
    # a platform section has a live on/off switch the skill registry owns
    toggleable: bool = False

    def get(self, key: str) -> Optional[Setting]:
        return next((s for s in self.settings if s.key == key), None)


# --- coercion ---------------------------------------------------------------

_TRUE = {"1", "true", "yes", "on", "si", "sì"}
_FALSE = {"0", "false", "no", "off", ""}


def _as_bool(raw: Any) -> bool:
    if isinstance(raw, bool):
        return raw
    text = str(raw).strip().lower()
    if text in _TRUE:
        return True
    if text in _FALSE:
        return False
    raise ValueError("expected true or false")


def _as_number(raw: Any, cast) -> Any:
    if isinstance(raw, bool):
        raise ValueError("expected a number")
    try:
        return cast(raw)
    except (TypeError, ValueError) as e:
        raise ValueError("expected a number") from e


def _as_list(raw: Any) -> List[str]:
    if isinstance(raw, (list, tuple)):
        return [str(v).strip() for v in raw if str(v).strip()]
    return [part.strip() for part in str(raw).split(",") if part.strip()]


def coerce(setting: Setting, raw: Any) -> Any:
    """One value into the type the setting declares. Raises ValueError."""
    if setting.type == "bool":
        return _as_bool(raw)
    if setting.type == "int":
        return _bounded(setting, _as_number(raw, int))
    if setting.type == "float":
        return _bounded(setting, _as_number(raw, float))
    if setting.type == "list":
        return _as_list(raw)
    if setting.type == "select":
        value = str(raw)
        if setting.options and value not in setting.options:
            raise ValueError(f"expected one of {', '.join(setting.options)}")
        return value
    return "" if raw is None else str(raw)


def _bounded(setting: Setting, value):
    if setting.minimum is not None and value < setting.minimum:
        raise ValueError(f"must be at least {setting.minimum}")
    if setting.maximum is not None and value > setting.maximum:
        raise ValueError(f"must be at most {setting.maximum}")
    return value


# --- the schema -------------------------------------------------------------

_REASONING = ("off", "low", "medium", "high", "auto")
_OPENROUTER_SORT = ("latency", "throughput", "price", "default")

# the same one everywhere: the owner's own words, added to that skill's rules
INSTRUCTIONS = Setting(
    "instructions", "Your instructions", "string",
    "Anything you want from her here, in your own words: how to behave, what to avoid, who "
    "to look out for. She reads it on every turn while this is on.",
    "", ui="textarea")

TELEGRAM = Section(
    key="telegram", label="Telegram", scope="skills", toggleable=True,
    blurb="Groups and DMs. She reads everything and answers where she is wanted.",
    settings=[
        Setting("enabled", "On", "bool", "Whether she is connected to Telegram at all.", False),
        Setting("token", "Bot token", "secret",
                "From @BotFather. Saved to `.env` as TELEGRAM_TOKEN, never to config.json.",
                restart=True),
        Setting("owner_id", "Your Telegram id", "string",
                "Your numeric id. Messages from it are treated as coming from her owner."),
        Setting("allowed_chats", "Allowed chats", "list",
                "Chat ids she may speak in, comma separated. Empty means every chat.", []),
        Setting("read_media", "Read photos, stickers and voice notes", "bool",
                "Off, she only sees plain text and is blind to everything else.", True),
        Setting("reactions", "May react with an emoji", "bool",
                "Lets her answer a message with a reaction instead of writing.", True),
        Setting("transcribe_voice", "Transcribe voice notes", "bool",
                "Runs voice notes through speech-to-text so she can answer them.", True),
        Setting("group_salience", "Group pull", "float",
                "How strongly an ordinary group message pulls at her attention.",
                0.8, minimum=0.0, maximum=1.0),
        INSTRUCTIONS,
    ],
)

SPEAK = Section(
    key="speak", label="Voice", scope="skills", toggleable=True,
    blurb="Whether she talks out loud, and where. Off, she only ever writes.",
    settings=[
        Setting("enabled", "On", "bool", "Whether she has a voice at all.", True),
        Setting("aloud", "Out loud", "bool",
                "From this computer: the speakers, the dashboard, a stream.", True),
        Setting("calls", "In Discord calls", "bool",
                "Whether she may join a voice call and talk there. Off, she never joins one.",
                True),
        Setting("dashboard", "Dashboard replies", "select",
                "Whether what she writes to you in the dashboard chat is also read out loud. "
                "With the voice off, or while she is in a call, it is only written.",
                "voice", options=("voice", "written")),
        INSTRUCTIONS,
    ],
)

DISCORD = Section(
    key="discord", label="Discord", scope="skills", toggleable=True,
    blurb="Voice and text. The one place she has a real voice with other people.",
    settings=[
        Setting("enabled", "On", "bool", "Whether the Discord bot runs at all.", False),
        Setting("token", "Bot token", "secret",
                "From the Discord developer portal. Saved to `.env` as DISCORD_TOKEN.",
                restart=True),
        Setting("admin_id", "Your Discord id", "string",
                "Your numeric id. Admin commands answer to it and nobody else. "
                "Baked into the bot at start, so it needs a restart.",
                restart=True),
        Setting("access_mode", "Who she listens to", "select",
                "Strict: only the whitelist. Boost: everyone, whitelist first. "
                "Open: everyone equally. Read by the bot at start, so it needs a restart.",
                "boost", options=("strict", "boost", "open"), restart=True),
        Setting("talk_over", "Talking over people", "select",
                "How she takes her turn in a call. Polite: waits for a gap and never cuts "
                "in. Natural: in a group she comes in after a moment, and may cut into "
                "somebody who goes on and on. Bold: sooner, and more often.",
                "natural", options=("polite", "natural", "bold")),
        Setting("api_port", "Bot API port", "int",
                "Loopback port the engine talks to the bot on. Change it on a clash.",
                3030, minimum=1024, maximum=65535, restart=True),
        Setting("brain_api_url", "Engine URL", "string",
                "Where the bot calls back into the engine. Leave it at the default "
                "and it follows --host/--port; change it and yours always wins.",
                "http://127.0.0.1:8000", restart=True),
        Setting("duck_threshold_ms", "Lower her voice after", "int",
                "How long someone talks over her before she drops her volume. "
                "A short overlap is a 'yeah' — she keeps going and comes back up.",
                400, minimum=100, maximum=5000),
        Setting("interrupt_threshold_ms", "Interrupt after", "int",
                "How long someone must keep talking before she stops to listen.",
                4000, minimum=200, maximum=10000),
        Setting("finish_lines", "Finish what she is saying", "select",
                "When nobody talking over her can stop a line she has started. Never: she stops "
                "for whoever keeps talking. Group: she finishes when there are several people. "
                "Always: she finishes with one person too.",
                "group", options=("never", "group", "always")),
        Setting("give_way_ms", "Give way at the start", "int",
                "If the person she is answering goes on this soon after she starts, she stops and "
                "lets them finish. A cough does not count. 0 never gives way. "
                "Not used where she finishes what she is saying.",
                700, minimum=0, maximum=3000),
        Setting("group_size", "People in a group", "int",
                "From how many people in the call, without her, she stops waiting for silence "
                "and talks the way people do in a group.",
                3, minimum=2, maximum=50),
        Setting("early_stt_ms", "Start listening early", "int",
                "How far into a pause what someone said starts being transcribed, "
                "while the bot still waits to be sure they are done. 0 waits first; "
                "-1 picks what measured best for your transcriber.",
                -1, minimum=-1, maximum=500, restart=True),
        Setting("think_ahead", "Think during pauses", "bool",
                "She starts thinking as soon as someone goes quiet, and drops it if they go on. "
                "She answers about half a second sooner; a pause in the middle of a sentence can "
                "cost a model call she throws away.",
                True),
        Setting("fill_silences", "Break silences", "bool",
                "Whether she may speak into a quiet call without being asked. "
                "She still decides there is something worth saying.",
                True),
        Setting("silence_seconds", "Silence before she speaks", "float",
                "How long the call stays quiet before the door opens for her. "
                "Low fills every gap; high is a calm presence.",
                6.0, minimum=2.0, maximum=60.0),
        Setting("silence_jitter_seconds", "Silence jitter", "float",
                "Random spread on that wait. A fixed threshold sounds like a timer.",
                2.0, minimum=0.0, maximum=15.0),
        Setting("silence_min_gap_seconds", "Gap between silences", "float",
                "How long after filling one silence before she may fill another.",
                25.0, minimum=0.0, maximum=600.0),
        Setting("unprompted_per_minute", "Unprompted openings a minute", "int",
                "The hard limit on speaking up unasked. One is present and discreet; "
                "three is the loudest person in the room.",
                1, minimum=0, maximum=10),
        Setting("invite_max_age_seconds", "Invite lifetime", "int",
                "How long an invite she sends stays valid. Never unlimited. "
                "Read by the bot at start, so it needs a restart.",
                3600, minimum=60, maximum=604800, restart=True),
        Setting("invite_max_uses", "Invite uses", "int",
                "How many people one invite of hers lets in. "
                "Read by the bot at start, so it needs a restart.",
                1, minimum=1, maximum=100, restart=True),
        Setting("auto_leave_seconds", "Leave an empty call after", "int",
                "Seconds alone in a voice channel before she leaves. 0 to stay.",
                120, minimum=0, maximum=3600),
        INSTRUCTIONS,
    ],
)

TWITCH = Section(
    key="twitch", label="Twitch", scope="skills", toggleable=True,
    blurb="The stream chat. Loud, fast, and mostly texture rather than conversation.",
    settings=[
        Setting("enabled", "On", "bool", "Whether she is reading your chat.", False),
        Setting("channel", "Channel", "string", "The channel to read, without the #.", ""),
        Setting("nick", "Bot nick", "string",
                "The account she writes as. Empty reads anonymously and cannot write.", ""),
        Setting("oauth_token", "OAuth token", "secret",
                "Only needed to write; reading chat needs none. Saved to `.env`.",
                restart=True),
        Setting("say_rate_limit", "Messages per 30s", "int",
                "Twitch times out an account that goes over 20. Stay under it.",
                19, minimum=1, maximum=100),
        Setting("announce_raids", "Notice raids", "bool",
                "A raid reaches her the way a donation does: she always reacts.", True),
        Setting("announce_subs", "Notice subs", "bool",
                "Subs, resubs and gifted subs become something she can thank you for.", True),
        Setting("chatter_salience", "Chat pull", "float",
                "How hard an ordinary chat line pulls. Low keeps a busy chat cheap.",
                0.4, minimum=0.0, maximum=1.0),
        INSTRUCTIONS,
    ],
)

YOUTUBE = Section(
    key="youtube", label="YouTube", scope="skills", toggleable=True,
    blurb="The live chat of your stream. Reading it needs only the channel.",
    settings=[
        Setting("enabled", "On", "bool", "Whether she is reading your live chat.", False),
        Setting("channel", "Channel", "string",
                "Your handle, like @bea, or a link to the channel. She finds the live stream by "
                "herself. An unlisted stream needs its own link.", ""),
        Setting("client_id", "Client ID", "string",
                "Only needed to write; reading the chat needs none. From your Google Cloud "
                "project.", "", restart=True),
        Setting("client_secret", "Client secret", "secret",
                "The other half of the client ID. Saved to `.env`.", restart=True),
        Setting("refresh_token", "Refresh token", "secret",
                "The account she writes as. Saved to `.env`.", restart=True),
        Setting("say_rate_limit", "Messages per 30s", "int",
                "How fast she may write. Google also allows about 500 messages a day.",
                10, minimum=1, maximum=100, restart=True),
        Setting("announce_raids", "Notice raids", "bool",
                "Another channel sending its viewers over reaches her as an event.", True),
        Setting("announce_members", "Notice members", "bool",
                "New members, milestones and gifted memberships become something she can "
                "thank people for.", True),
        Setting("chatter_salience", "Chat pull", "float",
                "How hard an ordinary chat line pulls. Low keeps a busy chat cheap.",
                0.4, minimum=0.0, maximum=1.0),
        INSTRUCTIONS,
    ],
)

MINECRAFT = Section(
    key="minecraft", label="Minecraft", scope="skills", toggleable=True,
    blurb="She plays on a vanilla server.",
    settings=[
        Setting("enabled", "On", "bool", "Whether she is in the game.", False),
        Setting("server_url", "Agent URL", "string",
                "The websocket of the BeaCraft mod in her game.", "ws://127.0.0.1:8080"),
        Setting("idle_nudge_seconds", "Nudge her after", "int",
                "Seconds standing around in the game doing nothing before she is told. 0 never.",
                30, minimum=0, maximum=3600),
        Setting("commentary_seconds", "Say something every", "int",
                "At most one word asked of her this often while a long action runs, and "
                "only when something in it changed. 0 keeps her quiet until it finishes.",
                20, minimum=0, maximum=600),
        Setting("build_scripts", "Build with scripts", "bool",
                "Let her sketch a build as a short program (towers, stairs, domes). "
                "The program only draws; it cannot move her or touch your computer.", True),
        Setting("chat_commands", "Server commands", "bool",
                "Let her type server commands in the chat, like /tpa, /home or /spawn. "
                "She can run whatever the server lets her account run. Takes effect at once.",
                False),
        Setting("vision", "Vision", "bool",
                "Let her see the game through screenshots. It costs more tokens every turn and "
                "needs a model that accepts images; with one that does not, it turns itself off.",
                False),
        Setting("vision_seconds", "Look every", "int",
                "Seconds between two looks at the screen. Only the newest one is ever used.",
                10, minimum=2, maximum=120),
        INSTRUCTIONS,
    ],
)

SCREEN = Section(
    key="screen", label="Screen", scope="skills", toggleable=True,
    blurb="She watches your screen while you play or work. Needs a model that takes images: "
          "what is on it is sent to that model.",
    settings=[
        Setting("enabled", "On", "bool", "Whether she can see your screen.", False),
        Setting("source", "What she looks at", "select",
                "Auto reads the screen of this computer, and asks OBS where that is not "
                "possible: Docker, a server, Wayland.",
                "auto", options=["auto", "screen", "obs"]),
        Setting("monitor", "Monitor", "int",
                "Which one, when there are several. 0 is all of them side by side.",
                1, minimum=0, maximum=16),
        Setting("obs_source", "OBS source", "string",
                "One source by name, like your game capture. Empty is the scene on air.", ""),
        Setting("look_seconds", "Look every", "int",
                "Seconds between two looks. They stay on this computer until a turn needs one.",
                5, minimum=1, maximum=120),
        Setting("comment_seconds", "Say something every", "int",
                "At most this often, and only when the screen has changed. 0 never: she still "
                "sees it when you talk to her.",
                60, minimum=0, maximum=3600),
        INSTRUCTIONS,
    ],
)

DIRECTOR = Section(
    key="director", label="Director", scope="skills", toggleable=True,
    blurb="She runs the stream while she is on it: scenes, polls, predictions and clips.",
    settings=[
        Setting("enabled", "On", "bool", "Whether she may touch the stream at all.", False),
        Setting("switch_scenes", "Switch scenes", "bool",
                "She may put another OBS scene on air.", True),
        Setting("scenes", "Scenes she may use", "list",
                "Only these. With none chosen she cannot change scene at all.", [],
                ui="scenes"),
        Setting("broadcaster_token", "Twitch broadcaster token", "secret",
                "A token of the account that streams, for polls, predictions and clips. The "
                "chat token is another one. Saved to `.env`.", restart=True),
        Setting("polls", "Polls", "bool", "Affiliates and partners only.", True),
        Setting("predictions", "Predictions", "bool",
                "The viewers bet channel points, and she says who won. Affiliates and partners "
                "only.", True),
        Setting("confirm_payouts", "Ask me before paying", "bool",
                "The points of a prediction are paid only when you confirm the winner on this "
                "dashboard. Off, she pays them herself, and a payout cannot be undone.", True),
        Setting("clips", "Clips", "bool",
                "On Twitch, or as a file when OBS has its replay buffer running.", True),
        Setting("auto_clips", "Clip the big moments", "bool",
                "Raids, big gifts, dying in the game and chat going off are kept without "
                "asking her.", True),
        Setting("clip_cooldown", "Gap between those clips", "int",
                "Seconds. Clips she makes herself do not wait.",
                180, minimum=0, maximum=3600),
        INSTRUCTIONS,
    ],
)

DONATIONS = Section(
    key="donations", label="Donations", scope="skills", toggleable=True,
    blurb="Money always earns a reaction.",
    settings=[
        Setting("enabled", "On", "bool", "Whether the donation webhook is live.", False),
        Setting("react_from", "Always reacts from", "int",
                "Below this she still sees it and remembers who gave it, but does not have to "
                "drop everything. 0 makes her react to every one.",
                0, minimum=0, maximum=100000),
        Setting("big_from", "A big one is", "int",
                "From here up she is told to make a moment of it. 0 for no difference.",
                0, minimum=0, maximum=100000),
        Setting("goal", "Goal", "string",
                "What the money is for. A new name starts counting from zero.", ""),
        Setting("goal_amount", "Goal amount", "int",
                "How much it takes. She always knows how far it has come, and hears when it "
                "gets there. 0 for no goal.",
                0, minimum=0, maximum=10000000),
        Setting("goal_currency", "Goal currency", "string",
                "Only donations in this currency count towards it.", "EUR"),
        INSTRUCTIONS,
    ],
)

WEB = Section(
    key="web", label="Web", scope="skills", toggleable=True,
    blurb="Looking things up, and reading what she finds.",
    settings=[
        Setting("enabled", "On", "bool",
                "Whether she can search and read the web. Pages are written by strangers.", False),
        Setting("search_provider", "Search with", "select",
                "Auto uses whatever has a key or URL below, then the free search. The free "
                "search needs no setup but can be rate limited.",
                "auto", options=("auto", "duckduckgo", "brave", "tavily", "searxng")),
        Setting("brave_api_key", "Brave Search key", "secret",
                "Optional. Saved to `.env` as BRAVE_API_KEY, never to config.json."),
        Setting("tavily_api_key", "Tavily key", "secret",
                "Optional. Saved to `.env` as TAVILY_API_KEY, never to config.json."),
        Setting("searxng_url", "SearXNG instance", "string",
                "Optional. Your own instance, with the json format enabled."),
        Setting("safesearch", "Safe search", "select",
                "Filters adult results where the provider supports it.",
                "moderate", options=("strict", "moderate", "off")),
        Setting("max_results", "Results per search", "int",
                "More results cost more of her context on every search.", 5, minimum=1, maximum=10),
        Setting("max_chars", "Page budget", "int",
                "Most characters of a page she is handed. Longer pages are cut, or reduced "
                "to the parts about what she is after.",
                6000, minimum=1000, maximum=30000, advanced=True),
        Setting("long_pages", "Long pages", "select",
                "When she says what she is after: `passages` picks the matching paragraphs, "
                "free and instant. `model` has the background model read the page for her: "
                "better answers, a few seconds and an extra call per page.",
                "passages", options=("passages", "model"), advanced=True),
        Setting("wait_seconds", "Wait in the turn", "float",
                "How long a lookup holds her turn. Faster ones answer in the same turn; "
                "slower ones finish in the background and reach her by themselves.",
                3.0, minimum=0.0, maximum=15.0, advanced=True),
        INSTRUCTIONS,
    ],
)

MONOLOGUE = Section(
    key="monologue", label="Idle thoughts", scope="skills", toggleable=True,
    blurb="What she says out loud when nobody has said anything for a while.",
    settings=[
        Setting("enabled", "On", "bool", "Whether she may break a silence at all.", False),
        Setting("interval_seconds", "Speaks up after", "int",
                "Seconds of quiet before she says something. 0 follows 'Idle after' in the "
                "Context settings.",
                0, minimum=0, maximum=86400),
        Setting("in_a_row", "Thoughts in a row", "int",
                "How many she says to an empty room before she waits for something to happen. "
                "Each one is a call to the model. 0 for no limit.",
                0, minimum=0, maximum=1000),
        Setting("topics", "Things to go on about", "list",
                "Subjects she can start from, comma separated. She never gets the same one "
                "twice in a short while.", []),
        Setting("sparks", "Starts from what she knows", "bool",
                "Hands her something to start from: about herself, a note she kept, a day "
                "from her diary, something that is coming up. Never a secret note.", True),
        INSTRUCTIONS,
    ],
)

SOCIAL_MEMORY = Section(
    key="social_memory", label="People", scope="skills", toggleable=True,
    blurb="Knowing who is who, wherever they write from.",
    settings=[
        Setting("enabled", "On", "bool",
                "Off, everybody she talks to is a stranger every time.", True),
        INSTRUCTIONS,
    ],
)

MEMORY = Section(
    key="memory", label="Memory", scope="skills",
    blurb="What she keeps, and how easily she finds it again.",
    settings=[
        Setting("enabled", "On", "bool", "Turning this off makes her forget everything.", True),
        Setting("embedding_model", "Embedding model", "string",
                "Must be multilingual if her people do not write in English.",
                "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2", restart=True,
                ui="memory_model"),
        Setting("min_similarity", "Recall threshold", "float",
                "How close a memory must be to count. Higher recalls less, but truer.",
                0.35, minimum=0.0, maximum=1.0),
        Setting("recall_limit", "Memories at a time", "int",
                "How many of each kind come back to her on a turn. More is a better memory "
                "and a longer prompt every time.",
                3, minimum=1, maximum=15),
        Setting("notes_shown", "Notes at a time", "int",
                "How many of the notes she kept on purpose come back with them.",
                3, minimum=0, maximum=15),
        Setting("diary_pages", "Diary pages at a time", "int",
                "How many pages of her own diary may come back with them.",
                2, minimum=0, maximum=10),
        Setting("during_day", "Remember during the day", "bool",
                "She goes over the day while it goes on, so what somebody told her in the "
                "morning is still with her in the evening. Off, only the dream does it.", True),
        INSTRUCTIONS,
    ],
)

DREAM = Section(
    key="dream", label="Dreaming", scope="skills", toggleable=True,
    blurb="At night she goes over the day and decides what it meant.",
    settings=[
        Setting("enabled", "On", "bool", "Whether she consolidates at night.", True),
        Setting("hour", "Hour", "int", "Local hour she does it.", 4, minimum=0, maximum=23),
        Setting("catch_up", "Make up for a missed night", "bool",
                "When this computer was off at that hour, she does it the next day once "
                "nobody has spoken for ten minutes. A dream that was cut short is "
                "finished the same way.", True),
        Setting("interrupt", "Talking to her wakes her", "select",
                "\"daytime\" only from a night she makes up by day. \"always\" from any "
                "dream: with a busy chat she will hardly sleep. \"never\" she finishes "
                "first, and does not answer until then. The button to wake her works in "
                "every case.", "daytime", options=("never", "daytime", "always")),
        INSTRUCTIONS,
    ],
)

ATTENTION = Section(
    key="attention", label="Attention", scope="root",
    blurb="What wakes her, and what she merely notices out of the corner of her eye.",
    settings=[
        Setting("enabled", "On", "bool",
                "Off, she reacts to literally everything. Expensive and exhausting.", True),
        Setting("cooldown_seconds", "Cooldown", "int",
                "How long she stays quiet after speaking, unless spoken to.",
                20, minimum=0, maximum=600),
        Setting("voice_cooldown_seconds", "Cooldown in a call", "float",
                "The same pause, in a live call. Twenty seconds of silence reads as "
                "restraint in chat and as absence in a conversation.",
                5.0, minimum=0.0, maximum=120.0),
        Setting("trigger_words", "What she answers to", "list",
                "Saying one of these always reaches her, cooldown or not. Leave it "
                "empty and it follows her name.",
                []),
        Setting("hot_names", "Names she cares about", "list",
                "People and things that pull her into a conversation.", []),
        Setting("quiet_hours", "Stays quiet between", "list",
                "Two hours, start and end. She still answers when spoken to.",
                [3, 9]),
        Setting("followup_enabled", "Hears answers without her name", "bool",
                "When someone she just wrote to answers, she gets it even with no name, "
                "tag or reply. Not when they tag or reply to somebody else. Off, they "
                "have to call her.", True),
        Setting("followup_window_seconds", "A reply still counts for", "int",
                "How long after she spoke an answer is still an answer.",
                180, minimum=10, maximum=3600),
        Setting("followup_max_turns", "Turns in a row", "int",
                "How long she keeps it up before waiting to be called again.",
                3, minimum=1, maximum=10),
        Setting("followup_max_interposed", "Others may speak between", "int",
                "How many unrelated lines may land between her line and the reply "
                "before it stops counting as a reply.",
                3, minimum=0, maximum=20),
        Setting("followup_active_bonus", "Busy room bonus", "int",
                "Extra weight for a reply landing in an already lively conversation.",
                5, minimum=0, maximum=20),
        Setting("followup_lookback", "Turns to look back", "int",
                "How many recent turns of the window the reply check may read.",
                30, minimum=5, maximum=100),
    ],
)

RHYTHM = Section(
    key="rhythm", label="Initiative", scope="root",
    blurb="When she starts something instead of waiting to be spoken to.",
    settings=[
        Setting("enabled", "On", "bool", "Whether she has a rhythm of her own at all.", True),
        Setting("tick_seconds", "Check every", "int",
                "How often she looks around for something worth starting.",
                900, minimum=30, maximum=7200),
        Setting("spontaneous_enabled", "May open a conversation", "bool",
                "Off, she only ever answers.", True),
        Setting("spontaneous_probability", "How often", "float",
                "Even when everything lines up, usually she still doesn't.",
                0.15, minimum=0.0, maximum=1.0),
        Setting("spontaneous_min_silence", "Only after silence of", "int",
                "Seconds she must have been quiet there first.",
                3600, minimum=60, maximum=86400),
        Setting("spontaneous_min_activity", "Only if at least", "int",
                "Messages recently, so she is not talking to a dead room.",
                3, minimum=0, maximum=100),
        Setting("cross_platform", "May follow you elsewhere", "bool",
                "Lets her carry something from one place to another — say, DM you on "
                "Telegram about what happened on Discord.", True),
    ],
)

AFFECT = Section(
    key="affect", label="Mood", scope="root",
    blurb="Whether what happens to her sticks, and for how long.",
    settings=[
        Setting("enabled", "On", "bool",
                "Off, every line starts from neutral and nothing carries over.", True),
        Setting("half_life_minutes", "A mood lasts", "float",
                "Minutes until a mood is half of what it was. Short and she is "
                "unflappable; long and one bad exchange colours the evening.",
                25.0, minimum=1.0, maximum=600.0),
        Setting("person_half_life_hours", "She holds a grudge for", "float",
                "Hours until how she stands with someone is half of what it was. "
                "She remembers what it was over for as long as it shows. "
                "Days, not minutes: being cold with somebody outlasts a mood.",
                60.0, minimum=1.0, maximum=720.0),
    ],
)

MODELS = Section(
    key="models", label="Models", scope="root",
    blurb="Which models she thinks with, and how fast they answer.",
    settings=[
        Setting("mind", "Mind pool", "list",
                "provider:model, comma separated. Every one must support tool calling.",
                [], restart=True),
        Setting("background", "Background pool", "list",
                "Diary, dreamer, person cards. Slow and cheap is fine here.",
                [], restart=True),
        Setting("reasoning", "Thinking", "select",
                "Off is what makes her quick enough for a voice call. Auto leaves each "
                "model's default alone.",
                "off", options=_REASONING, restart=True),
        Setting("openrouter_sort", "OpenRouter host", "select",
                "Which host OpenRouter picks for a model. Latency keeps her slowest "
                "answers short; default is OpenRouter's own choice, by price.",
                "latency", options=_OPENROUTER_SORT, restart=True),
    ],
)

CONSCIOUSNESS = Section(
    key="consciousness", label="Mind", scope="root",
    blurb="The shape of one turn of thought.",
    settings=[
        Setting("context_max_tokens", "Context window", "int",
                "Her memory size, in tokens: how much conversation she "
                "remembers. Drag it up and she keeps more of the evening — "
                "but every reply costs more, and your model needs a context "
                "window at least this big. Past your model's own limit there "
                "is no degrading, only a refused call.",
                WINDOW_MIN_TOKENS, minimum=WINDOW_MIN_TOKENS,
                maximum=WINDOW_MAX_TOKENS, ui="slider", step=WINDOW_STEP_TOKENS,
                derives=(("handoff_trigger_tokens", "recaps at", TRIGGER_RATIO),
                         ("hot_tokens", "keeps word-for-word", HOT_RATIO))),
        Setting("idle_after", "Idle after", "float",
                "Seconds of silence before she notices there is silence.",
                240.0, minimum=10, maximum=3600),
        Setting("window", "Quiet gap, live", "float",
                "How long the senses must stay quiet before she thinks. This is "
                "the one a voice call waits: a second of dead air is a second "
                "she took to answer.",
                0.3, minimum=0.0, maximum=5.0),
        Setting("call_window", "Quiet gap, voice call", "float",
                "How long a line heard in a call waits for another before she "
                "thinks. Zero is right: the call tells her when somebody is still "
                "talking, and she waits for them without it. Every tenth of a "
                "second here is a tenth she takes longer to answer.",
                0.0, minimum=0.0, maximum=5.0, advanced=True),
        Setting("text_window", "Quiet gap, typing", "float",
                "The same for written messages. Longer, because a pause between "
                "two typed lines is somebody still typing — at 0 she answers "
                "each line of a paragraph separately.",
                1.2, minimum=0.0, maximum=10.0),
        Setting("max_window", "Longest batch", "float",
                "Ceiling on one batch however busy it gets, so a chat that never "
                "stops cannot hold a turn open forever.",
                8.0, minimum=1.0, maximum=60.0),
        Setting("burst_steps", "Steps per turn", "int",
                "The most steps one turn may take. She keeps going — talking, "
                "acting, talking again — until she has nothing left to do; this "
                "only stops a turn that would never end.",
                12, minimum=1, maximum=30),
        Setting("handoff_trigger_tokens", "Recap starts at", "int",
                "Manual override: the memory size at which she pauses to "
                "summarize the old past. Leave at 0 and it follows the "
                "slider above. Must stay above 'kept word-for-word'.",
                0, minimum=0, maximum=WINDOW_MAX_TOKENS, advanced=True),
        Setting("hot_tokens", "Kept word-for-word", "int",
                "Manual override: how much of the latest chat survives a "
                "recap exactly as written, never summarized, however old it "
                "is. Leave at 0 and it follows the slider above. Must stay "
                "below 'recap starts at'.",
                0, minimum=0, maximum=WINDOW_MAX_TOKENS, advanced=True),
        Setting("context_handoff", "Memory recap", "bool",
                "On, she periodically summarizes the old past to make room "
                "and keeps talking. Off, the memory only grows until the "
                "size above cuts it.", True),
        Setting("window_persist_after_turn", "Save memory each turn", "bool",
                "On, the memory reaches disk after every turn. Off, it only "
                "saves on shutdown — a crash loses the evening.", True),
        Setting("dynamic_context_timeout", "Waits for memories", "float",
                "Seconds a turn waits for retrieved memories before answering "
                "without them.",
                5.0, minimum=0.0, maximum=30.0),
    ],
)

VOICE = Section(
    key="voice", label="Voice style", scope="root",
    blurb="What makes the voice hers, whichever engine is speaking.",
    settings=[
        Setting("speed", "Speed", "float", "On top of the engine's own pace.",
                1.0, minimum=0.5, maximum=2.0, ui="slider", step=0.01),
        Setting("pitch", "Pitch", "float",
                "In semitones. She keeps her pace: only the voice goes up or down.",
                0.0, minimum=-12.0, maximum=12.0, ui="slider", step=0.5),
        Setting("bass", "Bass", "float", "In dB.",
                0.0, minimum=-12.0, maximum=12.0, ui="slider", step=0.5),
        Setting("treble", "Treble", "float", "In dB.",
                0.0, minimum=-12.0, maximum=12.0, ui="slider", step=0.5),
        Setting("warmth", "Warmth", "float", "A little valve distortion, and softer highs.",
                0.0, minimum=0.0, maximum=1.0, ui="slider", step=0.05),
        Setting("evenness", "Evenness", "float",
                "Brings quiet words up to the loud ones. What radio voices have.",
                0.0, minimum=0.0, maximum=1.0, ui="slider", step=0.05),
        Setting("room", "Room", "float", "How big the place she speaks from is.",
                0.0, minimum=0.0, maximum=1.0, ui="slider", step=0.05),
        Setting("echo", "Echo", "float", "Her words come back.",
                0.0, minimum=0.0, maximum=1.0, ui="slider", step=0.05),
        Setting("chorus", "Chorus", "float", "As if more than one of her were speaking.",
                0.0, minimum=0.0, maximum=1.0, ui="slider", step=0.05),
        Setting("robot", "Robot", "float", "Metallic, all the way to a machine.",
                0.0, minimum=0.0, maximum=1.0, ui="slider", step=0.05),
        Setting("radio", "Radio", "float", "Through a small speaker.",
                0.0, minimum=0.0, maximum=1.0, ui="slider", step=0.05),
        Setting("gain", "Level", "float", "Louder or quieter, in dB, without crackling.",
                0.0, minimum=-12.0, maximum=12.0, ui="slider", step=0.5),
        Setting("mood_pitch", "Mood moves her pitch", "bool",
                "Raises and lowers the voice with her mood, on the engines that cannot do it "
                "themselves.", False),
        Setting("pronunciations", "How to say it", "list",
                "Words an engine gets wrong, as written=said: GG=gi gi. She still writes them "
                "the normal way.", []),
        Setting("languages", "Another voice for a language", "list",
                "Who speaks when she answers in that language, as language=engine/voice: "
                "en=kokoro/af_heart. Each one is loaded ahead, so a local one costs its memory "
                "all the time.", []),
        Setting("backup", "If her voice fails", "select",
                "The engine that speaks when hers cannot: no internet, no credit. A local one "
                "is loaded ahead, so it costs its memory all the time.",
                "off", options=("off", "supertonic", "kokoro", "piper", "edge")),
    ],
)

HEARING = Section(
    key="hearing", label="What she listens for", scope="root",
    blurb="The names she gets right, and who listens when her ears cannot.",
    settings=[
        Setting("vocabulary", "Names and words", "list",
                "People, games, nicknames. Her own name and the names she cares about are "
                "already in.", []),
        Setting("corrections", "Always a mistake", "list",
                "What is heard and what it should have been, as heard=meant: bae=Bea.", []),
        Setting("backup", "If her ears fail", "select",
                "The one that listens when hers cannot: no internet, no credit. It is loaded "
                "ahead, so it costs its memory all the time.",
                "off", options=("off", "tinyasr", "parakeet", "sensevoice", "faster_whisper")),
    ],
)


SECTIONS: List[Section] = [
    SPEAK, VOICE, HEARING, TELEGRAM, DISCORD, TWITCH, YOUTUBE, MINECRAFT, SCREEN, DIRECTOR, DONATIONS,
    WEB, MONOLOGUE, ATTENTION, RHYTHM, AFFECT, MODELS, CONSCIOUSNESS, MEMORY, SOCIAL_MEMORY, DREAM,
]

_BY_KEY = {s.key: s for s in SECTIONS}


def section(key: str) -> Section:
    """The section named `key`. Raises KeyError for anything else."""
    return _BY_KEY[key]


# --- reading and writing ----------------------------------------------------


def _block(config, sec: Section) -> Dict[str, Any]:
    if sec.scope == "skills":
        return config.skills.setdefault(sec.key, {})
    current = getattr(config, sec.key, None)
    if not isinstance(current, dict):
        current = {}
        setattr(config, sec.key, current)
    return current


def describe(config) -> Dict[str, Any]:
    """The whole schema plus current values, safe to hand to a browser."""
    out = []
    for sec in SECTIONS:
        block = _block(config, sec)
        values = {}
        for setting in sec.settings:
            raw = block.get(setting.key, setting.default)
            if setting.secret:
                # what .env holds is not in the block, and an empty box would ask for it again
                env = SECRET_ENV_VARS.get(f"{sec.key}.{setting.key}")
                values[setting.key] = MASK if raw or (env and os.environ.get(env)) else ""
            else:
                values[setting.key] = raw
        out.append({
            "key": sec.key, "label": sec.label, "blurb": sec.blurb,
            "scope": sec.scope, "toggleable": sec.toggleable,
            "settings": [s.describe() for s in sec.settings],
            "values": values,
        })
    return {"sections": out}


def plan_section(config, key: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    """Validates a section payload. Raises ValidationError, writes nothing.

    Separate from writing because a caller may have something of its own that
    can fail in between — the secrets, which go to `.env` — and a save that
    reports failure must not have already moved the running config.
    """
    sec = section(key)

    errors: Dict[str, str] = {}
    staged: Dict[str, Any] = {}

    stored = _block(config, sec)

    for field_key, raw in payload.items():
        setting = sec.get(field_key)
        if setting is None:
            errors[field_key] = "unknown setting"
            continue
        # the ui reads secrets back masked; writing that would replace the real
        # one with asterisks
        if setting.secret and raw == MASK:
            continue
        try:
            staged[field_key] = coerce(setting, as_current(raw, stored.get(field_key)))
        except ValueError as e:
            errors[field_key] = str(e)

    check_values(staged, stored, errors)
    errors.update(_window_shape_errors(config, sec, staged, payload))

    if errors:
        detail = "; ".join(f"{k}: {v}" for k, v in sorted(errors.items()))
        raise ValidationError(detail)

    return staged


_WINDOW_SHAPE_KEYS = ("context_max_tokens", "handoff_trigger_tokens", "hot_tokens")


def _window_shape_errors(config, sec: Section, staged: Dict[str, Any],
                         payload: Dict[str, Any]) -> Dict[str, str]:
    """The window must keep breathing room: trigger above the hot present.

    A handoff keeps the hot present verbatim, so a hot share at or past the
    trigger opens every new window already due for the next recap: a window
    that hands off on every single turn. Refuse that state at the save
    instead: the payload carries one or two of the three numbers, the rest is
    what is already stored, and the effective shape is what both together
    would mean.
    """
    if sec.key != "consciousness":
        return {}
    if not any(key in payload for key in _WINDOW_SHAPE_KEYS):
        return {}
    block = _block(config, sec)

    def effective(key: str, default: Any) -> Any:
        return staged.get(key, block.get(key, default))

    budget, hot = budget_for(
        effective("context_max_tokens", WINDOW_MIN_TOKENS),
        trigger=effective("handoff_trigger_tokens", 0),
        hot=effective("hot_tokens", 0),
    )
    if budget.trigger_tokens > hot:
        return {}
    return {
        "handoff_trigger_tokens":
            f"must stay above kept word-for-word ({hot:,}): "
            "at this size they meet and every turn recaps",
        "hot_tokens":
            f"must stay below recap starts at ({budget.trigger_tokens:,}): "
            "at this size they meet and every turn recaps",
    }


def write_section(config, key: str, staged: Dict[str, Any]) -> None:
    """Writes what `plan_section` validated."""
    _block(config, section(key)).update(staged)


def apply_section(config, key: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    """Validates the whole payload, then writes it. Raises ValidationError.

    All-or-nothing on purpose: a form that half-saves leaves the user unable to
    tell what took effect.
    """
    staged = plan_section(config, key, payload)
    write_section(config, key, staged)
    return staged


def restart_needed(key: str, changed: Dict[str, Any]) -> bool:
    sec = section(key)
    return any((sec.get(k) or Setting(k, k, "string", "")).restart for k in changed)
