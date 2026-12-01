"""Her face while the owner holds the microphone button on the dashboard."""

import asyncio

from src.core.expression import voice
from src.core.expression.voice import Expression
from tests.test_avatar_port import Config, Events, FakeAvatar, FakeCaption, SilentTTS


def _expression():
    avatar = FakeAvatar()
    return Expression(Config(), SilentTTS(), avatar, FakeCaption(), Events()), avatar


async def test_she_looks_like_she_is_listening_while_the_button_is_held():
    e, avatar = _expression()

    e.show_listening(True)
    e.show_listening(False)

    assert avatar.states == ["listening", "idle"]


async def test_letting_go_never_takes_away_her_thinking_face():
    e, avatar = _expression()

    e.show_listening(True)
    e.show_thinking(True)
    e.show_listening(False)

    assert avatar.states == ["listening", "thinking"]


async def test_listening_does_not_take_her_talking_face():
    e, avatar = _expression()
    e.is_speaking = True

    e.show_listening(True)
    e.show_listening(False)

    assert avatar.states == []


async def test_listening_does_not_wake_her():
    e, avatar = _expression()
    e.set_state("sleeping")

    e.show_listening(True)

    assert avatar.states == ["sleeping"]


async def test_a_page_that_never_lets_go_does_not_leave_her_listening(monkeypatch):
    monkeypatch.setattr(voice, "LISTENING_HOLD_S", 0.01)
    e, avatar = _expression()

    e.show_listening(True)
    await asyncio.sleep(0.05)

    assert avatar.states == ["listening", "idle"]
