"""She types in the game chat the way she writes on telegram.

One line, one chat message, typed out one after the other; nothing the server
kicks for; and somebody writing to her before she is done stops the lines she
has not typed yet, which she is then told about in the same turn.
"""

import asyncio
import types

import pytest

from src.core.attention.rules import is_addressed
from src.core.perception.bus import PerceptionBus
from src.core.perception.types import Perception, PerceptionKind
from src.core.skills.minecraft.chat import CHAT_LIMIT, GameChat, clean_line, player_name
from src.core.skills.minecraft.surface import MinecraftSurface
from src.core.skills.minecraft.tools import build_minecraft_tools

MARCO = "6ba7b810-9dad-11d1-80b4-00c04fd430c8"
LUCA = "7ca7b810-9dad-11d1-80b4-00c04fd430c8"
BEA = "11111111-2222-3333-4444-555555555555"


class Mod:
    """The mod's chat action: records each line, answers like the real one."""

    def __init__(self, answers=None):
        self.lines = []
        self.answers = answers or {}
        self.out = asyncio.Event()

    async def send(self, line):
        self.lines.append(line)
        self.out.set()
        return self.answers.get(line, f"SUCCESS: said in chat: {line}")


async def beat(_):
    await asyncio.sleep(0.02)


def typist(mod=None):
    mod = mod or Mod()
    return GameChat(mod.send, sleep=beat), mod


async def settled(chat):
    while chat.backlog():
        await asyncio.sleep(0.01)
    await asyncio.sleep(0.03)


# --- what an answer becomes ---------------------------------------------------


def test_each_line_is_its_own_chat_message():
    chat, _ = typist()
    assert chat.split("ciao\n\n come va?  \nio sto minando") == [
        "ciao", "come va?", "io sto minando"]


def test_nothing_the_server_kicks_for_goes_out():
    assert clean_line("§cciao\tmondo\x07") == "cciao mondo"


def test_no_line_is_longer_than_the_chat_takes():
    chat, _ = typist()
    lines = chat.split("parola " * 120)
    assert len(lines) > 1
    assert all(len(line) <= CHAT_LIMIT for line in lines)


def test_a_whisper_fits_its_command_inside_the_limit():
    chat, _ = typist()
    lines = chat.split("x" * 400, prefix="/msg Marco ")
    assert all(line.startswith("/msg Marco ") and len(line) <= CHAT_LIMIT for line in lines)


def test_only_an_account_name_can_be_whispered_to():
    assert player_name("@Marco_99") == "Marco_99"
    assert player_name("Marco Rossi") == ""
    assert player_name("") == ""


# --- typing ------------------------------------------------------------------


async def test_the_first_line_goes_out_at_once_and_the_rest_follow_in_order():
    chat, mod = typist()
    answer = await chat.say("eccomi\nsto arrivando\naspetta")
    assert answer.startswith("SUCCESS: said in chat: eccomi")
    assert "2 more line(s)" in answer
    assert mod.lines == ["eccomi"]
    await settled(chat)
    assert mod.lines == ["eccomi", "sto arrivando", "aspetta"]


async def test_a_refused_first_line_comes_back_and_takes_the_rest_with_it():
    chat, mod = typist(Mod({"#goto 0 0": "FAILURE_BARITONE_PREFIX: say it plainly"}))
    answer = await chat.say("#goto 0 0\npoi arrivo")
    assert answer.startswith("FAILURE_BARITONE_PREFIX")
    await settled(chat)
    assert mod.lines == ["#goto 0 0"]


async def test_a_second_answer_waits_behind_the_first_and_she_is_told():
    chat, mod = typist()
    await chat.say("uno\ndue\ntre")
    answer = await chat.say("quattro")
    assert "behind 2 line(s)" in answer
    await settled(chat)
    assert mod.lines == ["uno", "due", "tre", "quattro"]


async def test_stopping_drops_what_is_not_typed_yet():
    chat, mod = typist()
    await chat.say("uno\ndue\ntre")
    await chat.say("quattro")
    assert chat.stop() == ["due", "tre", "quattro"]
    await settled(chat)
    assert mod.lines == ["uno"]


async def test_whispering_is_a_msg_to_that_player():
    chat, mod = typist()
    await chat.say("vieni\nqui", to="Marco")
    await settled(chat)
    assert mod.lines == ["/msg Marco vieni", "/msg Marco qui"]


async def test_a_whisper_to_nobody_sends_nothing():
    chat, mod = typist()
    assert (await chat.say("ciao", to="due parole")).startswith("ERROR")
    assert mod.lines == []


# --- the tool ------------------------------------------------------------------


class Client:
    def __init__(self):
        self.calls = []
        self.latest_state = {}

    async def execute(self, action, params, timeout=None):
        self.calls.append((action, params))
        return "SUCCESS"


def tool(registry, name):
    return next(t for t in registry.tools() if t.name == name)


async def test_the_tool_types_through_the_chat():
    chat, mod = typist()
    registry = build_minecraft_tools(Client(), chat=chat)
    await tool(registry, "mc_chat").handler(message="ciao\na tutti")
    await settled(chat)
    assert mod.lines == ["ciao", "a tutti"]


async def test_a_slash_on_any_line_is_still_a_command():
    chat, mod = typist()
    registry = build_minecraft_tools(Client(), chat=chat, commands=lambda: False)
    answer = await tool(registry, "mc_chat").handler(message="ok\n/tpa Steve")
    assert answer.startswith("ERROR") and mod.lines == []


async def test_a_whisper_is_talking_not_a_command():
    chat, mod = typist()
    registry = build_minecraft_tools(Client(), chat=chat, commands=lambda: False)
    await tool(registry, "mc_chat").handler(message="segreto", to="Marco")
    await settled(chat)
    assert mod.lines == ["/msg Marco segreto"]


# --- the surface: who stops her -----------------------------------------------


class Bus:
    def __init__(self):
        self.items = []

    def put(self, perception):
        self.items.append(perception)


def surface(chat):
    config = types.SimpleNamespace(skills={"minecraft": {"enabled": True}},
                                   attention={"trigger_words": ["bea"]})
    s = MinecraftSurface(config, bus=Bus(), expression=None,
                         context=types.SimpleNamespace(memory=None))
    s.initialize()
    s.active = True
    s.client = types.SimpleNamespace(
        latest_state={"player": {"uuid": BEA, "name": "BeaBot"}})
    s.chat = chat
    return s


def line(text, uuid=MARCO, name="Marco", distance=None, **extra):
    packet = {"type": "chat", "kind": "player", "text": text,
              "author": {"uuid": uuid, "name": name}, **extra}
    if distance is not None:
        packet["distance"] = distance
    return packet


async def typing_three_lines(chat, mod):
    await chat.say("prima\nseconda\nterza")
    assert mod.lines == ["prima"]


async def test_a_line_meant_for_her_stops_her_and_she_is_told_what_never_went_out():
    chat, mod = typist()
    s = surface(chat)
    await typing_three_lines(chat, mod)
    s._on_chat(line("bea aspetta"))
    p = s.bus.items[-1]
    assert p.meta["unsent"] == ["seconda", "terza"]
    await settled(chat)
    assert mod.lines == ["prima"]


async def test_two_players_talking_between_themselves_do_not_stop_her():
    chat, mod = typist()
    s = surface(chat)
    await typing_three_lines(chat, mod)
    s._on_chat(line("luca hai del ferro?", distance=80.0))
    assert "unsent" not in s.bus.items[-1].meta
    await settled(chat)
    assert mod.lines == ["prima", "seconda", "terza"]


async def test_somebody_going_on_with_her_stops_her_without_naming_her():
    """The game has no reply button: talking on is how a player answers her."""
    chat, mod = typist()
    s = surface(chat)
    s._on_chat(line("bea vieni"))
    await typing_three_lines(chat, mod)
    s._on_chat(line("no lascia stare", distance=80.0))
    assert s.bus.items[-1].meta["unsent"] == ["seconda", "terza"]


async def test_somebody_else_going_on_with_their_own_talk_does_not():
    chat, mod = typist()
    s = surface(chat)
    s._on_chat(line("bea vieni"))
    await typing_three_lines(chat, mod)
    s._on_chat(line("ok", uuid=LUCA, name="Luca", distance=80.0))
    assert "unsent" not in s.bus.items[-1].meta


async def test_her_account_name_is_her_name_too():
    chat, _ = typist()
    s = surface(chat)
    s._on_chat(line("@BeaBot vieni qua", distance=80.0))
    p = s.bus.items[-1]
    assert p.meta["mentions_self"] is True
    assert is_addressed(p, trigger_words=["bea"]) == "addressed:mention"


# --- whispers ------------------------------------------------------------------


@pytest.mark.parametrize("text", ["Marco whispers to you: vieni da solo",
                                  "Marco ti sussurra: vieni da solo"])
async def test_a_whisper_is_read_without_its_frame(text):
    chat, _ = typist()
    s = surface(chat)
    s._on_chat(line(text))
    p = s.bus.items[-1]
    assert p.meta["whisper"] is True
    assert p.content == "[Marco] (whispering to you, in game): vieni da solo"


async def test_the_mod_can_say_it_was_a_whisper_in_any_language():
    chat, _ = typist()
    s = surface(chat)
    s._on_chat(line("vieni", whisper=True))
    assert s.bus.items[-1].meta["whisper"] is True


# --- a game going on does not cut a typist short -------------------------------


async def test_a_game_event_does_not_close_the_batch_on_somebody_still_typing():
    bus = PerceptionBus(window=0.05, text_window=0.3)

    def chat_line(text):
        return Perception(PerceptionKind.CHAT, "chat:mc", text)

    async def talk():
        await asyncio.sleep(0.01)
        bus.put(Perception(PerceptionKind.GAME, "game:mc", "Luca joined the server.",
                           meta={"patient": True}))
        await asyncio.sleep(0.15)
        bus.put(chat_line("come stai?"))

    bus.put(chat_line("hey"))
    asyncio.create_task(talk())
    batch = await bus.drain()
    assert [p.content for p in batch if p.kind is PerceptionKind.CHAT] == ["hey", "come stai?"]


async def test_an_urgent_game_event_still_sets_the_pace():
    bus = PerceptionBus(window=0.05, text_window=0.3)
    bus.put(Perception(PerceptionKind.CHAT, "chat:mc", "hey"))
    bus.put(Perception(PerceptionKind.GAME, "game:mc", "Marco just hit you."))

    async def later():
        await asyncio.sleep(0.15)
        bus.put(Perception(PerceptionKind.CHAT, "chat:mc", "scusa"))

    asyncio.create_task(later())
    batch = await bus.drain()
    assert "scusa" not in [p.content for p in batch]


# --- a line lost after the tool has answered ----------------------------------


async def test_a_later_line_the_game_refuses_comes_back_to_her():
    s = surface(None)
    chat = GameChat(Mod({"seconda": "FAILED: not connected"}).send,
                    on_lost=s._chat_lost, sleep=beat)
    assert (await chat.say("prima\nseconda\nterza")).startswith("SUCCESS")
    await settled(chat)

    [news] = s.bus.items
    assert news.kind is PerceptionKind.ACTION
    assert "FAILED: not connected" in news.content and '"seconda / terza"' in news.content


async def test_an_answer_that_waited_its_turn_and_was_refused_comes_back_too():
    s = surface(None)
    chat = GameChat(Mod({"dopo": "FAILED: no"}).send, on_lost=s._chat_lost, sleep=beat)
    await chat.say("prima\nseconda")
    assert "behind 1 line(s)" in await chat.say("dopo")
    await settled(chat)
    assert '"dopo"' in s.bus.items[0].content


async def test_a_first_line_refused_is_told_once_by_the_tool_itself():
    s = surface(None)
    chat = GameChat(Mod({"prima": "FAILED: no"}).send, on_lost=s._chat_lost, sleep=beat)
    assert (await chat.say("prima\nseconda")).startswith("FAILED")
    await settled(chat)
    assert s.bus.items == []
