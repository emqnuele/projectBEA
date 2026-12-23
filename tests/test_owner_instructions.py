"""The owner's own words about one skill, and what they may change in it."""

from src.core.config import BrainConfig
from src.core.settings_schema import SECTIONS, apply_section, describe
from src.core.skills.base import OWNER_RULES_CHARS, Skill, SkillRegistry
from src.core.skills.idle import IdleSurface
from tests.test_broken_context import _mind


class Chat(Skill):
    name = "chat:twitch"
    skill_name = "twitch"

    @property
    def context_section(self):
        return "## TWITCH\nthe rules it ships with"


def chat(config, active=True) -> Chat:
    s = Chat(config, bus=None, expression=None)
    s.active = active
    return s


def test_what_the_owner_wrote_reaches_her_after_the_rules_it_changes():
    config = BrainConfig()
    apply_section(config, "twitch", {"instructions": "saluta sempre i mod"})
    prompt = _mind(chat(config))._system_message()["content"]
    assert prompt.index("the rules it ships with") < prompt.index("saluta sempre i mod")


def test_it_is_only_there_while_that_skill_is_on():
    config = BrainConfig()
    config.skills["twitch"]["instructions"] = "saluta sempre i mod"
    registry = SkillRegistry()
    registry.register(chat(config, active=False))
    assert registry.owner_rules() == ""


def test_nothing_written_adds_nothing():
    assert "YOUR OWNER ASKED" not in _mind(chat(BrainConfig()))._system_message()["content"]


def test_a_very_long_one_does_not_take_over_the_prompt():
    config = BrainConfig()
    config.skills["twitch"]["instructions"] = "x" * 9000
    assert len(chat(config).owner_rules) == OWNER_RULES_CHARS


def test_what_is_asked_of_her_idle_thoughts_is_only_said_on_an_idle_turn():
    config = BrainConfig()
    config.skills["monologue"]["instructions"] = "parla di piccioni"
    s = IdleSurface(config, bus=None, expression=None)
    s.initialize()
    mind = _mind(s)
    assert "piccioni" not in mind._system_message()["content"]
    assert "piccioni" in mind._briefing([], is_idle=True)["content"]


def test_the_owner_naming_a_tool_she_does_not_have_is_not_a_broken_skill(monkeypatch):
    from src.core import consciousness as module

    config = BrainConfig()
    config.skills["twitch"]["instructions"] = "usa `twitch_say` solo per i mod"
    errors = []
    monkeypatch.setattr(module.logger, "error", lambda *a, **k: errors.append(a))
    _mind(chat(config))._system_message()
    assert errors == []


def test_every_skill_with_a_switch_takes_instructions():
    skills = [s for s in SECTIONS if s.scope == "skills"]
    assert {s.key for s in skills} == set(BrainConfig().skills)
    assert all(s.get("instructions") for s in skills)


def test_the_defaults_on_screen_are_the_ones_she_runs_on():
    config = BrainConfig()
    for section in describe(config)["sections"]:
        if section["key"] not in ("monologue", "donations", "memory"):
            continue
        for setting in section["settings"]:
            stored = config.skills[section["key"]].get(setting["key"], setting["default"])
            assert stored == setting["default"], f"{section['key']}.{setting['key']}"

