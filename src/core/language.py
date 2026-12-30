"""The one place that knows what language she is working in.

`config.language` used to reach exactly three files — the STT providers — while
the dashboard promised it also decided "how she answers". It did not: every
prompt, every voice and every trigger word was English regardless. This module
is the missing middle. Everything that needs to know a language asks here, and
nothing else parses a language code by hand.

Two things are deliberately kept apart, because they are not the same question:

- **What she hears.** `whisper_code` turns `config.stt_language` into a pin
  for the transcriber, and `AUTO` means "work it out yourself". A right pin
  beats detection, which misplaces short turns; a *wrong* pin is catastrophic —
  Italian speech pinned to `ja` comes back as invented Japanese — so `AUTO` is
  the default and pinning is left to someone who knows the call's language.
- **What she says.** She always answers in the language she was addressed in;
  that is `MIRROR`, and it is in every prompt. `config.language` only decides
  what she reaches for when she speaks *first* and there is no one to mirror:
  the idle monologue, a spontaneous line, narrating Minecraft to an empty room.

That split is what makes one turn able to answer Telegram in Italian and Twitch
in English, which is a thing she really does — perceptions from every surface
arrive in one frame and are answered in one turn.
"""

import re
from dataclasses import dataclass
from typing import Dict, FrozenSet, Optional, Tuple

# no pin: let the transcriber detect, and let her mirror whoever is talking
AUTO = "auto"


@dataclass(frozen=True)
class Language:
    """A language this engine can be set to, and the names it goes by."""

    code: str           # the primary subtag, which is also the whisper code
    endonym: str        # what it calls itself, for prompts and for menus
    english_name: str   # what to call it in English-language logs and docs


# The nine the dashboard and the setup wizard already offered between them.
# English, Italian and Japanese are the ones with tests; the rest ride the same
# code paths and are no worse off than they were.
LANGUAGES: Dict[str, Language] = {
    "en": Language("en", "English", "English"),
    "it": Language("it", "Italiano", "Italian"),
    "ja": Language("ja", "日本語", "Japanese"),
    "es": Language("es", "Español", "Spanish"),
    "fr": Language("fr", "Français", "French"),
    "de": Language("de", "Deutsch", "German"),
    "pt": Language("pt", "Português", "Portuguese"),
    "zh": Language("zh", "中文", "Chinese"),
    "ko": Language("ko", "한국어", "Korean"),
}

# Everything that has ever been written into a config.json or picked from a
# menu, mapped onto the code above. `jp` is the dashboard's own spelling of
# Japanese and whisper refuses it outright; the endonyms are what the setup
# wizard's voice menu is keyed by.
ALIASES: Dict[str, str] = {
    # three letters are what some transcribers answer with
    "eng": "en", "ita": "it", "spa": "es", "fra": "fr", "deu": "de", "por": "pt",
    "zho": "zh", "cmn": "zh", "kor": "ko",
    "jp": "ja", "jpn": "ja", "japanese": "ja", "日本語": "ja",
    "cn": "zh", "chinese": "zh", "中文": "zh", "zh-cn": "zh", "zh-tw": "zh",
    "kr": "ko", "korean": "ko", "한국어": "ko",
    "english": "en", "english (us)": "en", "english (uk)": "en",
    "italian": "it", "italiano": "it",
    "spanish": "es", "español": "es", "espanol": "es",
    "french": "fr", "français": "fr", "francais": "fr",
    "german": "de", "deutsch": "de",
    "portuguese": "pt", "português": "pt", "portugues": "pt",
    "português (br)": "pt", "portuguese (br)": "pt",
}


def resolve(raw: Optional[str]) -> str:
    """A code this engine knows, or `AUTO`.

    Takes whatever is in the config or came back from a menu: a bare code, a
    regional tag (`it-IT`), an endonym (`Italiano`), an old spelling (`jp`).
    Anything it cannot place becomes `AUTO` rather than an error — a typo in
    config.json must cost detection, never her voice.
    """
    text = (raw or "").strip().lower().replace("_", "-")
    if not text or text == AUTO:
        return AUTO
    if text in LANGUAGES:
        return text
    if text in ALIASES:
        return ALIASES[text]
    # a regional tag: `it-IT`, `pt-BR`, and the voice ids that carry one
    primary = text.split("-", 1)[0]
    if primary in LANGUAGES:
        return primary
    return ALIASES.get(primary, AUTO)


def named(raw: Optional[str]) -> Optional[Language]:
    """The `Language` behind a code, or None when it resolves to `AUTO`."""
    code = resolve(raw)
    return LANGUAGES.get(code)


def endonym(raw: Optional[str]) -> str:
    """What the language calls itself, for a prompt or a menu."""
    language = named(raw)
    return language.endonym if language else ""


def whisper_code(raw: Optional[str]) -> Optional[str]:
    """What to pin the transcriber to, or None to let it detect.

    None rather than `"auto"`: every transcriber we drive — faster-whisper,
    groq, openrouter — reads a missing language as "detect it", and each of
    them rejects the literal string.
    """
    code = resolve(raw)
    return None if code == AUTO else code


def options() -> Tuple[Tuple[str, str], ...]:
    """`(code, endonym)` for every language, `AUTO` first. For menus."""
    return ((AUTO, "Detect automatically"),
            *((code, language.endonym) for code, language in LANGUAGES.items()))


# --- which language a line is in ----------------------------------------------

# The words a language cannot say much without. Short lines are the rule here,
# so the lists are the most frequent ones rather than long, and a word two
# languages share is in both: it says "one of these" and the rest of the line
# settles which.
_COMMON_WORDS: Dict[str, FrozenSet[str]] = {code: frozenset(words.split()) for code, words in {
    "en": "the and you i it is to of that what this in for not are was have be do don't it's i'm "
          "sure thing right with my your me he she they we but so just know like can all no yes well hey how why "
          "who where there here about would will on at if or as an a really hello thanks day",
    "it": "il lo la i gli le e è di che non un una sono ho hai ha mi ti si ci per con ma come cosa "
          "perché se io tu lui lei noi questo questa quello anche più bene ciao sì no dai allora "
          "ecco beh del della al alla nel nella da in ne poi già tutto così grazie certo davvero "
          "adesso oggi sto stai sta fai fa va",
    "es": "el la los las y es de que no un una son he has ha me te se nos por para con pero como "
          "qué porque si yo tú él ella esto esta eso también más bien hola sí del al en ya todo "
          "así gracias claro ahora hoy muy estoy estás está lo le hay vale pues mi tu su a o",
    "fr": "le la les et est de que ne pas un une des je tu il elle nous vous on ce cette ça c'est "
          "j'ai qui quoi pour avec mais comme si oui non bien bonjour salut merci alors du au aux "
          "en dans y a plus tout très suis es sont ai as mon ton son moi toi sur",
    "de": "der die das und ist nicht ich du er sie es wir ihr ein eine einen zu den dem mit auf für "
          "von was wie wer wo warum ja nein aber auch so noch nur schon mir mich dir dich hallo "
          "danke gut sehr hier da im am bin bist sind habe hast hat war kann mal doch wenn dass",
    "pt": "o os as e é de que não um uma uns são eu você ele ela nós isso isto esse essa por para "
          "com mas como se sim também mais bem olá oi obrigado obrigada do da dos das no na em ao "
          "já tudo assim agora hoje muito estou está tem tenho me te lhe meu minha seu sua foi a",
}.items()}


def common_words() -> FrozenSet[str]:
    """The words of every language here that say nothing about what a line is about."""
    return frozenset().union(*_COMMON_WORDS.values())


# letters that all but settle it by themselves
_TELLING_LETTERS: Dict[str, str] = {
    "es": "ñ¿¡", "pt": "ãõ", "de": "äöüß", "fr": "çêëîïœûÿ", "it": "ìò",
}

_WORD = re.compile(r"[^\W\d_]+(?:['’][^\W\d_]+)?")
_ELISION = re.compile(r"['’]")


def _by_script(text: str) -> Optional[str]:
    """The language a writing system gives away, or None for the latin alphabet."""
    kana = hangul = han = letters = 0
    for char in text:
        point = ord(char)
        if 0x3040 <= point <= 0x30FF:
            kana += 1
        elif 0xAC00 <= point <= 0xD7A3 or 0x1100 <= point <= 0x11FF:
            hangul += 1
        elif 0x4E00 <= point <= 0x9FFF:
            han += 1
        elif char.isalpha():
            letters += 1
    if kana + hangul + han <= letters * 0.3:
        return None
    if hangul > kana + han:
        return "ko"
    # chinese has no kana at all, and japanese hardly a line without
    return "ja" if kana else "zh"


def detect(text: str, fallback: Optional[str] = None) -> str:
    """The language a line is written in, or `fallback` when it does not say.

    For an engine that has to be told, once per spoken piece: a few set lookups
    rather than a model. A name, an "ahah" or a tie is not evidence, and keeps
    whatever was being spoken.
    """
    otherwise = resolve(fallback)
    script = _by_script(text or "")
    if script is not None:
        return script

    lowered = (text or "").lower()
    scores = dict.fromkeys(_COMMON_WORDS, 0.0)
    for found in _WORD.findall(lowered):
        word = found.replace("’", "'")
        # `l'altro`, `c'est`: the article in front of the apostrophe is a word too
        parts = {word, *(p for p in _ELISION.split(word) if len(p) > 1)}
        for code, words in _COMMON_WORDS.items():
            if parts & words:
                scores[code] += 1.0
    for code, letters in _TELLING_LETTERS.items():
        scores[code] += 1.5 * sum(1 for letter in letters if letter in lowered)

    best = max(scores.values())
    if best < 1.0:
        return otherwise
    winners = [code for code, score in scores.items() if score == best]
    if otherwise in winners:
        return otherwise
    return winners[0] if len(winners) == 1 else otherwise


# --- what goes in the prompt -------------------------------------------------

# Measured against the real prompt stack, n=8 per cell: without this block a
# Japanese message came back in English 5 times out of 8, because ~16k
# characters of English instructions outweigh one Japanese line. With it,
# Italian, English and Japanese were all 8/8, and a batch carrying all three
# at once was answered correctly in each conversation.
_MIRROR = (
    "## LANGUAGE\n"
    "Always answer in the language you were addressed in. Each conversation "
    "keeps its own language: a message in Italian is answered in Italian even "
    "when the line above it was English."
)

# Scoped hard, and with the mirror restated after it. Left as one loose sentence
# it bled into the answering case: a pinned language had her replying to English
# in it, which is the exact failure the mirror exists to prevent.
_SPEAKS_FIRST = "[LANGUAGE] Nobody has written to you. Speak {endonym}."


def directive(_raw: Optional[str] = None) -> str:
    """The `## LANGUAGE` block for the system prompt.

    The configured language is taken and ignored, and the underscore says so:
    the block is the same whatever it is, which is the point: the only rule
    that belongs in a cached, always-present prompt is the one that is always
    true. Naming a fallback language here too is what made her answer
    English in Italian roughly one turn in eight — the model has to decide each
    turn which of the two sentences it is in, and sometimes it decides wrong.

    It belongs in the cached half of the prompt rather than in the per-turn
    briefing: it is true for the whole session, and a volatile line at the top
    of a request costs the entire prompt cache on every single turn.
    """
    return _MIRROR


def speaks_first(raw: Optional[str]) -> str:
    """The line for a turn where there is nobody to mirror, or "".

    Injected per turn, because whether anyone has written to her is something
    the loop knows for certain and the model would only be inferring. The same
    reasoning as `[WHERE YOU ARE]`: deterministic facts about this moment come
    from code, not from asking prose to work them out.
    """
    language = named(raw)
    return "" if language is None else _SPEAKS_FIRST.format(endonym=language.endonym)


def write_in(raw: Optional[str]) -> str:
    """One line telling a background pass which language to write its output in.

    The diary, the dreamer and the person profiler all read a conversation and
    write facts back into memory. Those facts are injected into her context
    every turn, so a pass that always wrote English quietly pulled an Italian
    conversation back towards English — the drift was coming out of her own
    memory, not out of the model.
    """
    language = named(raw)
    if language is None:
        return ("Write your output in the language the conversation is in. "
                "If it is in several, use the one most of it is in.")
    return (f"Write your output in {language.english_name}, whatever language "
            f"the conversation itself is in.")
