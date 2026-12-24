"""What a start does not need is not read by it."""

import subprocess
import sys

import pytest

from src.utils.late import exports, late

fractions = late("fractions")


def test_the_library_takes_its_own_place_at_the_first_use():
    import fractions as real

    assert fractions.Fraction(1, 2) == real.Fraction(1, 2)
    assert globals()["fractions"] is real


def test_what_is_changed_through_it_is_changed_in_the_library(monkeypatch):
    import colorsys

    waiting = late("colorsys")
    monkeypatch.setattr(waiting, "ONE_THIRD", 7)
    assert colorsys.ONE_THIRD == 7
    monkeypatch.undo()
    assert colorsys.ONE_THIRD == pytest.approx(1 / 3)


def test_a_package_says_no_to_a_name_it_does_not_have():
    find = exports("tests", {"thing": "tests.nowhere"})
    with pytest.raises(AttributeError, match="no attribute 'other'"):
        find("other")


def loaded_by(code):
    out = subprocess.run([sys.executable, "-c", f"import sys; {code}; print(*sys.modules)"],
                         capture_output=True, text=True, check=True)
    return set(out.stdout.split())


def test_a_command_does_not_read_the_engine():
    loaded = loaded_by("from src import cli, commands; commands.build_parser()")
    assert not {"numpy", "aiohttp", "requests", "asyncio", "src.core.brain", "fastapi"} & loaded


def test_the_engine_is_built_without_what_only_some_skills_use():
    loaded = loaded_by("import src.core.brain")
    assert not {"numpy", "aiohttp", "PIL", "psutil", "groq", "fastembed", "telegram"} & loaded
