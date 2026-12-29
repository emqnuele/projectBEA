"""The dashboard translates what the engine sends by name, so the names must still be there."""

import ast
import json
import re
from pathlib import Path

import pytest

from src.core import onboarding, presets, settings_schema
from src.core.language import LANGUAGES
from src.core.mind.moods import MOODS
from src.modules.STT import providers as ears
from src.modules.tts import providers as voices

ROOT = Path(__file__).resolve().parents[1]
FILES = ROOT / "src/web/frontend/src/i18n"

# English is what the engine sends: only the others have an `engine` part
TRANSLATED = [path for path in sorted(FILES.glob("*.json")) if path.stem != "en"]


@pytest.fixture(params=TRANSLATED, ids=lambda path: path.stem)
def engine(request):
    return json.loads(request.param.read_text(encoding="utf-8"))["engine"]


def test_the_dashboard_speaks_every_language_she_does():
    assert {path.stem for path in FILES.glob("*.json")} == set(LANGUAGES)


def test_every_mood_has_its_word(engine):
    assert set(engine["moods"]) == set(MOODS)


def test_every_setting_has_its_words(engine):
    known, missing = engine["settings"], []
    for section in settings_schema.SECTIONS:
        mine = known.get(section.key, {})
        missing += [f"{section.key}.{name}" for name in ("label", "blurb") if name not in mine]
        for setting in section.settings:
            said = (mine.get("fields", {}).get(setting.key)
                    or known["any"]["fields"].get(setting.key) or {})
            missing += [f"{section.key}.{setting.key}.{name}" for name in ("label", "help")
                        if getattr(setting, name) and name not in said]
    assert not missing


def test_no_words_are_left_for_a_setting_that_is_gone(engine):
    real = {s.key: {field.key for field in s.settings} for s in settings_schema.SECTIONS}
    gone = [f"{key}.{field}" for key, section in engine["settings"].items() if key != "any"
            for field in section["fields"] if field not in real.get(key, ())]
    assert not gone


@pytest.mark.parametrize("part, table", [("voices", voices.PROVIDERS), ("ears", ears.PROVIDERS)])
def test_every_engine_she_can_use_has_its_words(engine, part, table):
    assert set(engine[part]) == set(table)
    for key, provider in table.items():
        assert engine[part][key]["blurb"]
        assert set(engine[part][key].get("knobs", {})) == {
            knob.field for knob in getattr(provider, "knobs", ())}


def test_every_question_and_preset_has_its_words(engine):
    assert set(engine["questions"]) == {q.key for q in onboarding.QUESTIONS}
    assert set(engine["presets"]) == {p.key for p in presets.PRESETS}


def _written(node):
    """A string of the sources, with `{}` wherever something is filled in."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        return "".join(part.value if isinstance(part, ast.Constant) else "{}"
                       for part in node.values)
    return None


def test_every_sentence_translated_is_one_the_engine_still_says(engine):
    said = {_written(node) for path in (ROOT / "src").rglob("*.py")
            if "node_modules" not in path.parts
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))}
    gone = [text for text in engine["said"] if re.sub(r"\{\w+\}", "{}", text) not in said]
    assert not gone
