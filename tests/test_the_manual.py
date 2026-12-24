"""The operating manual, and the two copies of it that must not drift.

`data/prompts/operating.md` is a file somebody edits; `BUILTIN_OPERATING` is
what she gets when that file is missing or emptied by a bad save. A section
fixed in one and not the other is a fix that only half the installs get.
"""

import re

from src.core.expression.tags import direction_help
from src.core.mind.operating import BUILTIN_OPERATING, BUILTIN_SPEAKING, missing_tools
from src.utils.prompts import load_text

SHIPPED = load_text("data/prompts/operating.md")
SHIPPED_SPEAKING = load_text("data/prompts/speak.md")


def section(manual: str, name: str) -> str:
    """One `## SECTION` of a manual, without its heading."""
    match = re.search(rf"^## {name}\n(.*?)(?=\n## |\Z)", manual, re.S | re.M)
    assert match, f"no '{name}' section"
    return match.group(1).strip()


# --- the two copies agree ----------------------------------------------------


def test_both_manuals_say_the_same_thing_about_speaking():
    assert section(SHIPPED, "HOW YOU EXPRESS YOURSELF") == \
        section(BUILTIN_OPERATING, "HOW YOU EXPRESS YOURSELF")


def test_both_manuals_say_the_same_thing_about_talking_to_people():
    assert section(SHIPPED, "WHEN PEOPLE TALK TO YOU") == \
        section(BUILTIN_OPERATING, "WHEN PEOPLE TALK TO YOU")


def test_both_copies_of_the_speaking_rules_agree():
    assert section(SHIPPED_SPEAKING, "YOUR VOICE") == section(BUILTIN_SPEAKING, "YOUR VOICE")


def test_the_manual_leaves_the_voice_to_the_rules_that_come_with_it():
    """Somebody who turned her voice off must not read her how to use it."""
    for manual in (SHIPPED, BUILTIN_OPERATING):
        assert "`speak" not in manual


def test_the_direction_section_is_the_one_the_parser_generates():
    """It is generated from the tags this codebase understands, so a tag
    renamed in the parser cannot stay named the old way in the manual."""
    assert section(SHIPPED_SPEAKING, "DIRECTION") == direction_help().strip()
    assert section(BUILTIN_SPEAKING, "DIRECTION") == direction_help().strip()


def test_both_manuals_still_name_the_tools_that_end_a_turn():
    from src.core.consciousness import Consciousness

    terminal = sorted(Consciousness._ANSWER_TOOLS)
    assert missing_tools(SHIPPED + SHIPPED_SPEAKING, terminal) == []
    assert missing_tools(BUILTIN_OPERATING + BUILTIN_SPEAKING, terminal) == []


# --- and what they tell her about plain text ---------------------------------


def test_the_manual_puts_a_price_on_thinking_out_loud():
    """88% of everything she generated was prose nobody heard, written before
    the tool call that said the same thing again."""
    for manual in (SHIPPED, BUILTIN_OPERATING):
        rules = section(manual, "HOW YOU EXPRESS YOURSELF").lower()
        assert "delay" in rules
        assert "never write them twice" in rules


def test_the_manual_says_an_empty_turn_is_not_an_answer():
    for manual in (SHIPPED, BUILTIN_OPERATING):
        rules = section(manual, "HOW YOU EXPRESS YOURSELF").lower()
        assert "nobody heard" in rules
        assert "stay_silent" in rules


def test_the_manual_says_where_a_tag_belongs():
    """She was writing `<do:...>` and an invented `<speak>` in plain text,
    where they mean nothing, and then saying the line again properly."""
    for manual in (SHIPPED_SPEAKING, BUILTIN_SPEAKING):
        assert "<speak>" in manual
        assert "inside" in section(manual, "DIRECTION").lower()


def test_both_manuals_say_a_turn_is_a_loop():
    """"ok, I'll do it" used to be the last thing she did: the manual has to
    say that talking does not end the turn, and that calling nothing does."""
    for manual in (SHIPPED, BUILTIN_OPERATING):
        rules = " ".join(section(manual, "HOW A TURN WORKS").lower().split())
        assert "talking does not end it" in rules
        assert "calling nothing" in rules
        assert "never cancel" in rules
