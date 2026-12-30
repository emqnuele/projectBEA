"""What she sees: the newest look at the game, shown for one turn and kept nowhere."""

import asyncio
import json
import time

import pytest

from src.core.consciousness import looks_like_no_eyes, with_pictures, without_pictures
from src.core.perception.types import Perception, PerceptionKind
from src.core.settings_schema import MINECRAFT
from src.core.skills.base import Picture
from src.core.skills.minecraft.client import MinecraftClient
from src.core.usage import parts_of
from src.modules.llm.anthropic import _to_messages
from src.modules.llm.responses import _to_items
from tests.test_acting_in_the_background import DONE, Hands, chat, game, mind, says, turn
from tests.test_minecraft_playing import make

JPEG = "/9j/4AAQ"


def seeing(**over):
    s = make(vision=True, vision_seconds=10, **over)
    s._look = (time.time(), JPEG)
    return s


# --- when she looks ------------------------------------------------------------------


def test_she_does_not_see_until_the_owner_says_so():
    s = make()
    s._look = (time.time(), JPEG)
    assert s.picture([chat()]) is None
    defaults = {x.key: x.default for x in MINECRAFT.settings}
    assert defaults["vision"] is False and defaults["vision_seconds"] == 10


def test_a_turn_in_the_game_carries_the_newest_look():
    seen = seeing().picture([chat()])
    assert seen.url == f"data:image/jpeg;base64,{JPEG}"
    assert "What you see in Minecraft" in seen.caption


def test_an_old_jar_sends_a_png():
    s = seeing()
    s._look = (time.time(), "iVBORw0KGgo")
    assert s.picture([chat()]).url.startswith("data:image/png;")


def test_a_look_at_a_place_she_has_left_is_not_shown():
    s = seeing()
    s._look = (time.time() - 60, JPEG)
    assert s.picture([chat()]) is None


def test_the_owner_asking_from_the_dashboard_gets_what_she_sees():
    asked = Perception(PerceptionKind.CHAT, "chat:ui", "cosa vedi?",
                       meta={"conversation_key": "dashboard:owner"})
    assert seeing().picture([asked]) is not None


def test_a_message_from_elsewhere_does_not_pay_for_a_picture():
    telegram = Perception(PerceptionKind.CHAT, "chat:telegram", "ciao",
                          meta={"conversation_key": "telegram:5"})
    assert seeing().picture([telegram]) is None


async def test_looking_wakes_nobody():
    s = make(vision=True, vision_seconds=2)

    async def screenshot():
        return JPEG
    s.client.screenshot = screenshot
    task = asyncio.create_task(s._look_loop())
    await asyncio.sleep(0.05)
    task.cancel()
    assert s._look[1] == JPEG
    assert s.bus.items == []


async def test_a_look_that_fails_does_not_end_the_looking():
    s = make(vision=True)

    async def screenshot():
        raise RuntimeError("no")
    s.client.screenshot = screenshot
    task = asyncio.create_task(s._look_loop())
    await asyncio.sleep(0.05)
    assert not task.done()
    task.cancel()


# --- the mod's answer ------------------------------------------------------------------


def client_for(loop):
    c = MinecraftClient("ws://x", loop)
    c.protocol = 2
    c.sent = []
    c._send = lambda data: c.sent.append(data) or True
    return c


async def test_a_screenshot_is_the_image_the_mod_took():
    c = client_for(asyncio.get_running_loop())
    task = asyncio.create_task(c.screenshot())
    await asyncio.sleep(0)
    c._handle({"status": "FINISHED", "id": c.sent[0]["id"], "result": "SUCCESS",
               "details": {"data": JPEG}})
    assert await task == JPEG


async def test_no_frame_is_no_picture():
    c = client_for(asyncio.get_running_loop())
    task = asyncio.create_task(c.screenshot())
    await asyncio.sleep(0)
    c._handle({"status": "FINISHED", "id": c.sent[0]["id"], "result": "FAILURE_NO_FRAME"})
    assert await task is None


async def test_a_screenshot_never_answers_for_an_action():
    c = client_for(asyncio.get_running_loop())
    c.is_connected = True
    walk = asyncio.create_task(c.execute("move_to", {}))
    shot = asyncio.create_task(c.screenshot())
    await asyncio.sleep(0)
    c._handle({"status": "FINISHED", "id": c.sent[1]["id"], "details": {"data": JPEG}})
    assert await shot == JPEG
    assert not walk.done()
    c._handle({"status": "FINISHED", "id": c.sent[0]["id"], "result": "SUCCESS"})
    assert await walk == "SUCCESS"


async def test_a_mod_that_never_answers_is_not_waited_for_forever():
    c = client_for(asyncio.get_running_loop())
    assert await c.screenshot(timeout=0.01) is None
    assert c._shots == {}


# --- shown for one turn, kept nowhere ----------------------------------------------------


class Eyes(Hands):
    blind = False

    def picture(self, batch):
        return None if self.blind else Picture("[what you see]", f"data:image/jpeg;base64,{JPEG}")

    def went_blind(self):
        self.blind = True


async def test_the_picture_is_in_the_request_and_not_in_the_window():
    m, _ = mind(says("bella"), DONE, hands=Eyes(None, None, None))
    await turn(m, game())
    shown = [x["content"] for x in m.llm.calls[0] if isinstance(x.get("content"), list)]
    assert shown and shown[0][-1]["image_url"]["url"].endswith(JPEG)
    assert JPEG not in json.dumps(m.sliding_window.replay())


async def test_a_model_that_cannot_see_still_answers():
    eyes = Eyes(None, None, None)
    m, _ = mind(says("eccomi"), DONE, hands=eyes)
    real = m.llm.complete

    async def complete(messages, tools=None, response_format=None):
        if any(isinstance(x.get("content"), list) for x in messages):
            raise RuntimeError("HTTP 404: No endpoints found that support image input")
        return await real(messages, tools, response_format)
    m.llm.complete = complete
    await turn(m, chat())
    assert m.expression.spoken[-1][1] == "eccomi"
    assert eyes.blind
    assert any("cannot see images" in str(e) for e in m.events.events)


async def test_another_failure_is_not_blamed_on_the_picture():
    eyes = Eyes(None, None, None)
    m, _ = mind(hands=eyes)

    async def complete(*a, **k):
        raise RuntimeError("HTTP 503: overloaded")
    m.llm.complete = complete
    with pytest.raises(RuntimeError):
        await m._turn([chat()])
    assert not eyes.blind


def test_blind_she_stops_looking():
    s = seeing()
    s.went_blind()
    assert s.picture([chat()]) is None


def test_what_a_refusal_looks_like():
    for text in ("No endpoints found that support image input",
                 "unknown variant `image_url`, expected `text`",
                 "this model is not multimodal"):
        assert looks_like_no_eyes(RuntimeError(text))
    assert not looks_like_no_eyes(RuntimeError("HTTP 429: rate limited"))


# --- every transport --------------------------------------------------------------------


FRAME = with_pictures({"role": "user", "content": "ciao"},
                      [Picture("[what you see]", f"data:image/jpeg;base64,{JPEG}")])


def test_claude_is_shown_the_picture():
    _, messages = _to_messages([FRAME])
    blocks = messages[0]["content"]
    assert [b["type"] for b in blocks] == ["text", "text", "image"]
    assert blocks[2]["source"] == {"type": "base64", "media_type": "image/jpeg", "data": JPEG}


def test_the_responses_api_is_shown_the_picture():
    _, items = _to_items([FRAME])
    parts = items[0]["content"]
    assert [p["type"] for p in parts] == ["input_text", "input_text", "input_image"]
    assert parts[2]["image_url"].endswith(JPEG)


def test_the_picture_does_not_drown_the_token_split():
    """Counted by its bytes, one screenshot was most of every turn."""
    big = with_pictures({"role": "user", "content": "ciao"},
                        [Picture("x", "data:image/jpeg;base64," + "A" * 100_000)])
    split = parts_of(1000, [{"role": "system", "content": "s" * 8_000}, big])
    assert split.instructions > 700


def test_taking_the_picture_out_leaves_the_words():
    messages = [{"role": "system", "content": "x"}, dict(FRAME)]
    assert without_pictures(messages)
    assert messages[1]["content"] == "ciao"
    assert not without_pictures(messages)


def test_with_nothing_to_see_the_frame_is_untouched():
    frame = {"role": "user", "content": "ciao"}
    assert with_pictures(frame, []) is frame
