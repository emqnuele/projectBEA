"""She types server commands (/tpa, /home) only while the owner lets her.

A command is a chat line that starts with a slash: the mod sends it the way it
sends anything she says, so the switch lives in the brain. Off, she is not
offered `mc_command` and `mc_chat` will not type a slash line for her either,
or the switch would be one tool name away from meaning nothing.
"""

import asyncio

from src.core.skills.minecraft.tools import build_minecraft_tools
from tests.test_minecraft_playing import make


def armed(chat_commands):
    s = make(chat_commands=chat_commands)
    s._registry = build_minecraft_tools(s.client, commands=s._commands_allowed)
    return s


def tool(s, name):
    return next((t for t in s.tools() if t.name == name), None)


def test_off_by_default_she_is_not_offered_it():
    s = make()
    s._registry = build_minecraft_tools(s.client, commands=s._commands_allowed)
    assert tool(s, "mc_command") is None
    assert tool(s, "mc_chat") is not None


def test_on_she_types_the_command_as_a_chat_line():
    s = armed(True)
    asyncio.run(tool(s, "mc_command").handler(command="tpa Steve"))
    assert s.client.calls == [("chat", {"message": "/tpa Steve"})]


def test_the_slash_is_hers_to_give_or_leave_out():
    s = armed(True)
    asyncio.run(tool(s, "mc_command").handler(command="  /home\n base "))
    assert s.client.calls == [("chat", {"message": "/home base"})]


def test_an_empty_command_sends_nothing():
    s = armed(True)
    answer = asyncio.run(tool(s, "mc_command").handler(command=" / "))
    assert answer.startswith("ERROR") and s.client.calls == []


def test_the_dashboard_switch_takes_effect_without_a_restart():
    s = armed(True)
    handler = tool(s, "mc_command").handler
    s.skill_config["chat_commands"] = False
    assert tool(s, "mc_command") is None
    # a call already in flight when it was turned off is refused, not sent
    assert asyncio.run(handler(command="spawn")).startswith("ERROR")
    s.skill_config["chat_commands"] = True
    assert tool(s, "mc_command") is not None
    assert s.client.calls == []


def test_off_mc_chat_will_not_type_a_command_for_her():
    s = armed(False)
    answer = asyncio.run(tool(s, "mc_chat").handler(message=" /tpa Steve"))
    assert answer.startswith("ERROR") and s.client.calls == []
    # ordinary talk still goes through, a slash inside a line included
    asyncio.run(tool(s, "mc_chat").handler(message="half/half?"))
    assert s.client.calls == [("chat", {"message": "half/half?"})]


def test_on_mc_chat_lets_a_command_through_too():
    s = armed(True)
    asyncio.run(tool(s, "mc_chat").handler(message="/spawn"))
    assert s.client.calls == [("chat", {"message": "/spawn"})]
