"""The first five minutes: a few open questions and a persona.

The CLI wizard covers the plumbing — provider, key, voice, which platforms.
What it never asks is who she is, so the shipped persona is what almost
everyone ends up running forever.

The model helps, but it does not get to decide the shape: it answers in JSON
and the markdown is assembled here. A model writing free-form markdown produces
a different structure every time, which is how the operating manual became
unmaintainable in the first place.
"""

import pytest

from src.core.onboarding import (
    QUESTIONS,
    build_soul,
    draft_soul,
    needed,
    parse_draft,
    refine_soul,
)
from src.core.persona import anchor
from tests.fakes import FakeLLMClient

ANSWERS = {
    "name": "Luna",
    "idea": "gestisce un cinema di provincia, sarcastica",
    "opinions": "ama i gatti e vincere\nodia chi spiega le cose ovvie",
    "voice": "frasi corte",
    "owner": "Marco",
}

DRAFT = {
    "portrait": "Luna runs a cinema nobody goes to. Luna likes it that way.",
    "story": ["You inherited the cinema."],
    "voice": ["Short and dry."],
    "lines": [{"when": "somebody is late", "says": "\"film's over.\""}],
    "moods": {"angry": "Phones in the dark.", "invented": "x"},
    "always": ["You notice everything."],
}


# --- the questions -----------------------------------------------------------


def test_there_are_few_enough_questions_that_someone_finishes_them():
    assert 4 <= len(QUESTIONS) <= 8


def test_nothing_is_chosen_for_you_and_only_the_name_is_needed():
    assert [q.key for q in QUESTIONS if q.required] == ["name"]
    assert QUESTIONS[0].key == "name"
    for q in QUESTIONS:
        assert q.describe()["options"] == [] and q.describe()["default"] == ""
        assert q.label and q.placeholder and q.type in {"text", "textarea"}


# --- the owner's words alone ---------------------------------------------------


def test_what_was_written_is_all_in_there_and_nothing_else_is_made_up():
    soul = build_soul(ANSWERS)
    for theirs in ("cinema di provincia", "- ama i gatti e vincere", "- odia chi spiega",
                   "- frasi corte"):
        assert theirs in soul
    assert "{name}" in soul and "streamer" not in soul


def test_it_survives_no_answers_at_all():
    assert "You are {name}." in build_soul({})


# --- what the model is allowed to give back ----------------------------------


def test_a_good_draft_becomes_a_soul_with_a_shape():
    soul = parse_draft(DRAFT, ANSWERS)
    assert soul.startswith("# SOUL — Who {name} Is\n\n")
    assert "- somebody is late: “film's over.”" in soul
    assert "- **angry:** Phones in the dark." in soul and "invented" not in soul
    # the name follows a rename, wherever the model wrote it out
    assert "Luna" not in soul
    assert anchor(soul) == "- You notice everything."


def test_a_section_the_model_skipped_keeps_the_owners_words():
    assert "- odia chi spiega le cose ovvie" in parse_draft(DRAFT, ANSWERS)


@pytest.mark.parametrize("draft", [
    None, "nonsense", {}, {"portrait": "x"}, {"portrait": "", "voice": ["y"]},
    {"portrait": "x", "voice": ["", " "]},
])
def test_a_draft_with_nobody_in_it_is_refused(draft):
    assert parse_draft(draft, ANSWERS) is None


def test_a_runaway_draft_is_cut_and_its_headings_do_not_break_ours():
    soul = parse_draft({**DRAFT, "story": ["## Voice " + "x" * 5000] * 20}, ANSWERS)
    assert len(soul) < 6_000
    assert soul.count("\n## How you talk") == 1 and "## Voice" not in soul


# --- asking the model --------------------------------------------------------


async def test_the_answers_reach_the_model_and_its_person_comes_back():
    llm = FakeLLMClient(json_script=[DRAFT])
    draft = await draft_soul(llm, ANSWERS)
    assert "cinema di provincia" in llm.json_calls[0]
    assert "runs a cinema nobody goes to" in draft.soul and not draft.problem


async def test_a_broken_answer_is_asked_for_once_more():
    draft = await draft_soul(FakeLLMClient(json_script=[{}, DRAFT]), ANSWERS)
    assert "nobody goes to" in draft.soul and not draft.problem


async def test_a_model_that_fails_gives_your_words_back_and_says_so():
    """It used to hand over the template as if the model had written it."""

    class Broken(FakeLLMClient):
        async def complete_json(self, *a, **k):
            raise RuntimeError("the model is having a day")

    draft = await draft_soul(Broken(), ANSWERS)
    assert "sarcastica" in draft.soul
    assert "having a day" in draft.problem


async def test_changing_one_thing_never_loses_the_rest():
    soul = parse_draft(DRAFT, ANSWERS)
    revised = soul.replace("Short and dry.", "Luna shouts.")
    llm = FakeLLMClient(json_script=[{"soul": revised}, {"soul": "# SOUL"}, []])
    assert "{name} shouts." in await refine_soul(llm, soul, "louder", "Luna")
    assert "louder" in llm.json_calls[0]
    assert await refine_soul(llm, soul, "louder") is None
    assert await refine_soul(llm, soul, "louder") is None


# --- is it needed? -----------------------------------------------------------


def test_it_is_needed_when_the_soul_is_still_the_one_we_ship():
    assert needed(customised=False, completed=False) is True


def test_it_is_not_needed_once_the_soul_has_been_written():
    assert needed(customised=True, completed=False) is False


def test_it_is_not_needed_once_it_has_been_skipped():
    assert needed(customised=False, completed=True) is False


@pytest.mark.parametrize("customised,completed", [(True, True), (False, True), (True, False)])
def test_it_is_only_needed_in_the_one_case(customised, completed):
    assert needed(customised=customised, completed=completed) is False
