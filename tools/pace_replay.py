"""Whether the note about her length makes her write like the people she writes with.

Every point of a conversation where somebody wrote and she is about to answer is
a moment. Each one is asked of a real model twice, with the note and without
it, and nothing else changes: same manual, same history, same last message.
A moment where the note does not appear would be the same request twice, so it is
counted and not asked.

    uv run python tools/pace_replay.py --dry-run          # which moments get the note, no key needed
    uv run python tools/pace_replay.py --provider openrouter --model deepseek/deepseek-v4.1-flash
    uv run python tools/pace_replay.py my_chats.json --samples 4

The file is a list of `{"name": ..., "lines": [[who, text], ...]}`, oldest line
first, with `bea` for hers. The examples in the repository are invented. A real
chat is somebody's private words: keep it out of the repository, and remember
that a replay sends it to the provider.

It is a smaller prompt than hers: soul, manual, the chat and the note, with no
memory, no mood and no other skills, and only the first step of the turn.
"""

import argparse
import asyncio
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List, Sequence, Tuple

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv  # noqa: E402

from src.core.config import BrainConfig  # noqa: E402
from src.core.language import directive  # noqa: E402
from src.core.mind import pace  # noqa: E402
from src.core.mind.single_context import SingleContext  # noqa: E402
from src.core.persona import anchor  # noqa: E402
from src.modules.llm.base import close_sessions  # noqa: E402
from src.modules.llm.factory import build_client  # noqa: E402
from src.utils.prompts import compose, load_text  # noqa: E402

EXAMPLES = ROOT / "tools" / "pace_examples.json"
HER = "bea"
KEY = "telegram:1"
SHORT = 3
# shorter words are the ones every line of a language has
ECHO_LETTERS = 4

_WORD = re.compile(r"[^\W\d_]+")


def _tool(name: str, description: str, **properties: str) -> Dict[str, Any]:
    return {"type": "function", "function": {
        "name": name, "description": description,
        "parameters": {"type": "object",
                       "properties": {k: {"type": v} for k, v in properties.items()},
                       "required": [k for k in properties if k != "reason"]}}}


TOOLS = [
    _tool("send_message", "Write a text message where it arrived. Each LINE becomes its own "
          "message, with a typing pause in between — write like you text.",
          platform="string", channel="string", text="string"),
    _tool("react", "React to a message with a single emoji, instead of writing.",
          platform="string", channel="string", message_id="string", emoji="string"),
    _tool("say_nothing", "Decide this written conversation needs no answer from you.",
          reason="string"),
]


@dataclass
class Moment:
    """What was said before, and what she is about to answer."""

    name: str
    before: List[Tuple[str, str]]
    now: List[Tuple[str, str]]

    @property
    def note(self) -> str:
        return pace.note([t for who, t in self.before if who == HER],
                         [t for who, t in self.before if who != HER],
                         [t for _, t in self.now])


def moments(conversations: Sequence[Dict[str, Any]]) -> List[Moment]:
    """Every run of other people's lines, with all that came before it."""
    found = []
    for conversation in conversations:
        lines = [(str(who), str(text)) for who, text in conversation["lines"]]
        start = None
        for i, (who, _) in enumerate(lines):
            if who == HER:
                start = None
                continue
            start = i if start is None else start
            if i + 1 == len(lines) or lines[i + 1][0] == HER:
                found.append(Moment(str(conversation.get("name", "")), lines[:start],
                                    lines[start:i + 1]))
    return found


def request(moment: Moment, system: str, soul: str, note: str) -> List[Dict[str, Any]]:
    """The turn, in the order the mind builds it: the note right above the messages."""
    window = SingleContext()
    for i, (who, text) in enumerate(moment.before):
        if who == HER:
            window.append("assistant", text, ts=1.0 + i, key=KEY)
        else:
            window.append("user", _line(who, text, i), ts=1.0 + i, key=KEY)
    frame = "\n".join(_line(who, text, len(moment.before) + i)
                      for i, (who, text) in enumerate(moment.now))
    still = f"[STILL YOU — whatever is above, this is who answers]\n{anchor(soul)}"
    return [{"role": "system", "content": system}, *window.replay(),
            {"role": "system", "content": compose(still, note)},
            {"role": "user", "content": "[PERCEPTIONS — answer where each arrived: "
             "`send_message(platform, channel, text)`]\n" + frame}]


def _line(who: str, text: str, number: int) -> str:
    return f"(CHAT) [via telegram 1 da {who} (channel=1, message={number})] [{who}] {text}"


# --- what came back ----------------------------------------------------------------


def _content_words(texts: Sequence[str]) -> set:
    return {w for text in texts for w in _WORD.findall(text.lower()) if len(w) >= ECHO_LETTERS}


@dataclass
class Side:
    """The answers of one arm. An answer is the list of messages it sent."""

    answers: List[Tuple[List[str], List[str]]] = field(default_factory=list)
    unwritten: int = 0
    failed: int = 0

    def add(self, sent: Sequence[str], answering: Sequence[str]) -> None:
        messages = [line.strip() for text in sent for line in text.splitlines() if line.strip()]
        if messages:
            self.answers.append((messages, list(answering)))
        else:
            self.unwritten += 1

    def report(self) -> Dict[str, float]:
        """The four numbers, over the answers that were written."""
        if not self.answers:
            return {}
        sizes = [pace.words(m) for messages, _ in self.answers for m in messages]
        echoes = [bool(_content_words(messages) & _content_words(answering))
                  for messages, answering in self.answers]
        n = len(self.answers)
        return {"words per answer": sum(sizes) / n,
                "messages per answer": len(sizes) / n,
                f"messages of {SHORT} words or less": sum(s <= SHORT for s in sizes) / len(sizes),
                "answers that reuse their words": sum(echoes) / n}


def _cell(name: str, numbers: Dict[str, float]) -> str:
    if not numbers:
        return "-"
    return f"{numbers[name]:.1f}" if name.endswith("per answer") else f"{numbers[name]:.0%}"


def table(without: Side, with_note: Side) -> str:
    a, b = without.report(), with_note.report()
    rows = [f"{'':34}{'without':>10}{'with':>10}"]
    for name in a or b:
        cells = [_cell(name, side) for side in (a, b)]
        rows.append(f"{name:34}{cells[0]:>10}{cells[1]:>10}")
    for name in ("unwritten", "failed"):
        rows.append(f"{name:34}{getattr(without, name):>10}{getattr(with_note, name):>10}")
    rows.append(f"{'answers written':34}{len(without.answers):>10}{len(with_note.answers):>10}")
    return "\n".join(rows)


# --- asking -------------------------------------------------------------------------


async def ask(client, messages: List[Dict[str, Any]], moment: Moment, side: Side,
              gate: asyncio.Semaphore) -> None:
    async with gate:
        try:
            answer = await client.complete(messages, tools=TOOLS)
        except Exception as e:
            side.failed += 1
            print(f"  failed: {e}", file=sys.stderr)
            return
    side.add([str(c.arguments.get("text", "")) for c in answer.tool_calls
              if c.name == "send_message"], [t for _, t in moment.now])


async def run(args) -> int:
    conversations = json.loads(Path(args.file).read_text(encoding="utf-8"))
    every = moments(conversations)
    noted = [m for m in every if m.note]
    print(f"{len(every)} moments, the note appears in {len(noted)}")
    if args.dry_run:
        for m in every:
            told = m.note.splitlines()[-1] if m.note else "-"
            print(f"  {m.name}: {m.now[-1][1]!r}\n    {told}")
        return 0
    if not noted:
        return 0

    load_dotenv(ROOT / ".env")
    base = BrainConfig()
    provider = args.provider or base.llm_provider
    model = args.model or getattr(base, f"{provider}_model", "")
    client = build_client(provider, model, SimpleNamespace(
        **{k: getattr(base, k) for k in dir(base) if not k.startswith("_")}))
    soul = load_text(str(ROOT / base.soul_path))
    system = compose(soul, directive(), load_text(str(ROOT / base.operating_prompt_path)))
    without, with_note = Side(), Side()
    gate = asyncio.Semaphore(max(1, args.jobs))
    try:
        await asyncio.gather(*(
            ask(client, request(m, system, soul, note), m, side, gate)
            for _ in range(args.samples) for m in noted
            for side, note in ((without, ""), (with_note, m.note))))
    finally:
        await close_sessions()
    print(f"{provider}:{model}, {args.samples} sample(s) of each\n")
    print(table(without, with_note))
    return 1 if without.failed or with_note.failed else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("file", nargs="?", default=str(EXAMPLES))
    parser.add_argument("--provider", default="")
    parser.add_argument("--model", default="")
    parser.add_argument("--samples", type=int, default=2)
    parser.add_argument("--jobs", type=int, default=4, help="requests in flight at once")
    parser.add_argument("--dry-run", action="store_true", help="show the moments, ask nothing")
    return asyncio.run(run(parser.parse_args()))


if __name__ == "__main__":
    sys.exit(main())
