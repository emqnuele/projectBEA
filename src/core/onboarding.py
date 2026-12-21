"""A few open questions, and somebody at the end of them.

The CLI wizard sets up the plumbing and never asks who she is, so the shipped
personality is what most people end up running forever. This is the other half.

Nothing is chosen in advance: every question is an empty box, every one but
her name can be left empty, and what is written in them outranks anything the
model comes up with. The model fills in what was left out, as one particular
person rather than a list of adjectives. It answers in JSON and the markdown is
assembled here, because free-form markdown has a different shape every time.
"""

import re
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

from src.core.mind.moods import MOODS
from src.utils.logger import get_logger

logger = get_logger("bea.onboarding")

# a persona is a page or two, not a book: it goes out with every turn
MAX_LINE_CHARS = 420
MAX_LINES_PER_SECTION = 8
MAX_ANSWER_CHARS = 6_000
MAX_INSTRUCTION_CHARS = 2_000

# a persona shorter than this came back broken, whatever it says
MIN_SOUL_CHARS = 200


@dataclass(frozen=True)
class Question:
    key: str
    label: str
    help: str
    type: str = "textarea"
    placeholder: str = ""
    default: str = ""
    required: bool = False

    def describe(self) -> Dict[str, Any]:
        return {
            "key": self.key, "label": self.label, "help": self.help,
            "type": self.type, "placeholder": self.placeholder,
            "options": [], "default": self.default, "required": self.required,
        }


QUESTIONS: List[Question] = [
    Question(
        "name", "What is the name?",
        "What they answer to, and how their messages are signed. You can change it later.",
        type="text", placeholder="A name", required=True,
    ),
    Question(
        "idea", "Who is this?",
        "Write as much or as little as you like: a backstory, a job, an age, a world they come "
        "from, a character you have had in mind for years, three loose words. What you write "
        "here wins over anything invented for you.",
        placeholder="Used to run a lighthouse, knows too much about shipwrecks…",
    ),
    Question(
        "voice", "How do they talk?",
        "Describe it, or better, paste a few lines they would say. Slang, dialect, swearing, "
        "long or short: the examples teach more than the description.",
        placeholder="\"nah. absolutely not. ok maybe.\"",
    ),
    Question(
        "opinions", "What do they love, and what can they not stand?",
        "The more specific the better: a band, a food, a kind of person, a hill to die on.",
        placeholder="Loves trains and being right. Hates voice notes.",
    ),
    Question(
        "flaws", "What is wrong with them?",
        "Weak spots, contradictions, something they would deny. This is what makes somebody "
        "feel real.",
        placeholder="Says they don't care, checks if you replied.",
    ),
    Question(
        "people", "Who are you to them, and how do they treat everybody else?",
        "You, friends, strangers, somebody being rude.",
        placeholder="We grew up together. Shy with strangers for ten minutes, then unstoppable.",
    ),
    Question(
        "never", "Anything off limits?",
        "Subjects, words, behaviour. Leave it empty if there is nothing.",
        placeholder="Never jokes about my job.",
    ),
    Question(
        "owner", "What should they call you?",
        "So they know who is writing from this dashboard.",
        type="text", placeholder="Your name or a nickname",
    ),
]

_TITLE = "# SOUL — Who {name} Is"

# the sections a soul has, in the order it has them: (key in the draft, heading)
SECTIONS: List[Tuple[str, str]] = [
    ("story", "Where you come from"),
    ("wants", "What you want"),
    ("opinions", "What you think"),
    ("flaws", "What is wrong with you"),
    ("voice", "How you talk"),
    ("lines", "How you sound"),
    ("moods", "What moves you"),
    ("people", "People"),
    ("never", "Never"),
    ("always", "Always"),
]

_LINES_NOTE = "Examples of the sound, not a script: never say one of these word for word."

SYSTEM = """You are a novelist inventing ONE person, for an AI that will be that person in calls,
chats and games. The owner's notes are below. Some are empty.

How to work:
- What the owner wrote is law: keep all of it, in its own words where the words are good,
  and never contradict it.
- Where they wrote nothing, invent. Not at random: ask who the person in the notes would
  have to be, and commit to it.
- Particular beats general, always. "Curious" is nothing; "reads the terms and conditions
  and brings them up at dinner" is a person. Every line should be false about most people.
- People are inconsistent. Give a want that fights with a fear, and a tenderness that is
  badly hidden, in whatever shape fits THIS person.
- No stock characters, unless the owner asked for one: no sassy diva, no chaotic gremlin,
  no cheerful helper, no "sarcastic but secretly kind" by default.
- How they talk has to be usable: sentence length, words they reach for, words they never
  use, what they do when they have nothing to say, how they are when they are serious.
- They are talked to for hours. Nothing in here may be a catchphrase, a running gag or a
  single subject they would go back to every time.

Write in the second person ("You are...", "You talk..."). Write the name only as {name},
exactly like that, because it can change. Write in the language of the owner's notes.

Reply with JSON only:
{
  "portrait": "3 to 5 sentences, starting with You are {name}: who you are, plainly",
  "story": ["2 to 4 facts about your life so far, that you could bring up"],
  "wants": ["2 or 3: what you are after, today and in general"],
  "opinions": ["4 to 6 strong, specific tastes and positions, for and against"],
  "flaws": ["2 to 4 weak spots and contradictions"],
  "voice": ["4 to 6 rules about how you talk"],
  "lines": [{"when": "the situation, in a few words", "says": "what you say, 1 or 2 short lines"}],
  "moods": {"happy": "", "sad": "", "angry": "", "surprised": "", "disgusted": "", "bored": ""},
  "people": ["2 to 4: the owner, friends, strangers, rude people"],
  "never": ["0 to 4: only what the owner asked for, or what would break this person"],
  "always": ["exactly 3 short lines: the core, what is still true at the end of a long night"]
}
`lines` has 6 to 8 entries, all in different situations and different moods, and no two
with the same shape. In `moods`, each value says what sets that mood off in you and what
it looks like, in one line.

Before you answer, check three things: every sentence about the person says "you", never
"he", "she" or "they"; it is all in the language of the owner's notes; ages, years and
dates add up with each other."""

REFINE = """You edit the character sheet of an AI persona. You are given the sheet and what the
owner wants changed.

- Do what they ask everywhere it matters: a change of character changes how they talk and
  the example lines too, not only one sentence.
- Leave everything else exactly as it is, word for word, headings and order included.
- Keep the second person, the language of the sheet, and {name} written exactly like that.

Reply with JSON only: {"soul": "the whole sheet, as markdown"}"""


@dataclass(frozen=True)
class Draft:
    """A persona to look at, and what went wrong if it is not the model's."""

    soul: str
    problem: str = ""


def _line(value: Any) -> str:
    # a heading the model snuck in would give us two of the same section
    return " ".join(str(value or "").replace("#", "").split()).strip(" -*")[:MAX_LINE_CHARS]


def _clean(value: Any) -> List[str]:
    """Whatever the model gave for a section, as a list of usable lines."""
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, (list, tuple)):
        return []
    return [text for text in map(_line, value[:MAX_LINES_PER_SECTION]) if text]


def _spoken(value: Any) -> List[str]:
    out = []
    for item in value[:MAX_LINES_PER_SECTION] if isinstance(value, list) else []:
        if isinstance(item, dict):
            when, says = _line(item.get("when")), _line(item.get("says")).strip('"“”')
            if says:
                out.append(f"{when}: “{says}”" if when else f"“{says}”")
        elif _line(item):
            out.append(f"“{_line(item).strip(chr(34))}”")
    return out


def _moods(value: Any) -> List[str]:
    if not isinstance(value, dict):
        return []
    return [f"**{mood}:** {_line(value[mood])}" for mood in MOODS if _line(value.get(mood))]


def _answer(answers: Dict[str, Any], key: str) -> str:
    return str((answers or {}).get(key) or "").strip()[:MAX_ANSWER_CHARS]


def _as_written(text: str) -> List[str]:
    """An answer in the owner's own lines."""
    return [line for line in (" ".join(raw.split()).strip("-* ") for raw in text.splitlines()) if line]


def _from_answers(answers: Dict[str, Any]) -> Dict[str, List[str]]:
    """What the owner wrote, under the headings it belongs to."""
    always = ["You are {name}, in a chat, in a call or thinking out loud. You are not an assistant."]
    return {key: _as_written(_answer(answers, key))
            for key in ("opinions", "flaws", "voice", "people", "never")} | {"always": always}


def _assemble(portrait: str, sections: Dict[str, List[str]]) -> str:
    blocks = [_TITLE, portrait]
    for key, heading in SECTIONS:
        lines = sections.get(key) or []
        if lines:
            note = f"{_LINES_NOTE}\n" if key == "lines" else ""
            blocks.append(f"## {heading}\n{note}" + "\n".join(f"- {line}" for line in lines))
    return "\n\n".join(blocks)


def _named(text: str, name: str) -> str:
    """Her name back to the placeholder, wherever the model wrote it out."""
    name = (name or "").strip()
    return re.sub(rf"(?<!\w){re.escape(name)}(?!\w)", "{name}", text) if len(name) > 1 else text


def build_soul(answers: Dict[str, Any]) -> str:
    """A persona from the owner's words alone, for when there is no model to ask."""
    idea = " ".join(_as_written(_answer(answers, "idea")))
    portrait = "You are {name}." + (f" {idea}" if idea else "")
    return _named(_assemble(portrait, _from_answers(answers)), _answer(answers, "name"))


def parse_draft(draft: Any, answers: Dict[str, Any]) -> Optional[str]:
    """The model's JSON as a soul, or None when there is no person in it."""
    if not isinstance(draft, dict):
        return None
    portrait = " ".join(str(draft.get("portrait") or "").replace("#", "").split())
    sections = {key: _clean(draft.get(key)) for key, _ in SECTIONS if key not in ("lines", "moods")}
    sections["lines"] = _spoken(draft.get("lines"))
    sections["moods"] = _moods(draft.get("moods"))
    if not portrait or not sections["voice"]:
        return None
    # a section the model skipped still has whatever the owner said about it
    for key, lines in _from_answers(answers).items():
        sections[key] = sections.get(key) or lines
    if "{name}" not in _named(portrait, _answer(answers, "name")):
        portrait = "You are {name}. " + portrait
    return _named(_assemble(portrait, sections), _answer(answers, "name"))


async def draft_soul(llm, answers: Dict[str, Any]) -> Draft:
    """Asks the model for a persona. Always returns one, and says when it is not the model's."""
    notes = "\n\n".join(
        f"## {q.label}\n{_answer(answers, q.key) or '(left empty: up to you)'}" for q in QUESTIONS)
    problem = ""
    # a model that broke its json once usually does not twice
    for _ in range(2):
        try:
            soul = parse_draft(await llm.complete_json(notes, SYSTEM), answers)
        except Exception as e:
            problem = f"The model could not be asked: {type(e).__name__}: {e}"
            logger.warning(f"Could not draft a persona ({type(e).__name__}: {e}).")
            break
        if soul:
            return Draft(soul)
        problem = "The model answered with something that is not a character."
        logger.warning("A persona draft came back unusable.")
    return Draft(build_soul(answers), problem[:300])


async def refine_soul(llm, soul: str, instruction: str, name: str = "") -> Optional[str]:
    """The same persona with one thing changed, or None when the model broke it."""
    answer = await llm.complete_json(
        f"THE SHEET:\n{soul}\n\nWHAT TO CHANGE:\n{instruction[:MAX_INSTRUCTION_CHARS]}", REFINE)
    revised = str(answer.get("soul") or "").strip() if isinstance(answer, dict) else ""
    # a sheet that lost most of itself is a model that stopped half way
    if len(revised) < min(MIN_SOUL_CHARS, len(soul) // 2) or len(revised) < len(soul) // 3:
        return None
    return _named(revised, name)


def needed(*, customised: bool, completed: bool) -> bool:
    """Only when the soul is still the shipped one and nobody has said no.

    "Does soul.md exist" is not the question — it always does, we ship it.
    """
    return not customised and not completed
