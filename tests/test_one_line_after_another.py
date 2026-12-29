"""Out loud, one line comes after another.

She writes three messages in the time it takes to say one. On this machine and
in a dashboard page each of them used to cut off the one before it halfway.
The page here plays in real time, only faster.
"""

import asyncio

import pytest

from src.core.agent.types import AssistantMessage
from src.core.consciousness import UNSAID_NEWS, UNSAID_STOPPED
from src.core.expression.browser import BrowserVoice
from src.utils.aio import wait_for
from tests.fakes import StreamingLLMClient, speaks
from tests.test_browser_voice import Page, expression, report, sockets_written
from tests.test_speaking_early import build, said_to
from tests.test_talk_stream import talked

FIRST = "Aspetta, hai pianificato tutto?"
SECOND = "Sembra una di quelle uscite da film."
THIRD = "Allora dimmi quando partiamo."
LONG = "Prima frase abbastanza lunga. Seconda frase abbastanza lunga. Terza frase abbastanza lunga."


class Room(Page):
    """A page that takes as long to play a line as the line is long."""

    def __init__(self, voice: BrowserVoice):
        super().__init__()
        self.voice = voice
        self.order = []
        self.played = {}
        self.stopped = set()
        self.done = []
        self._ended = set()
        self._queue = asyncio.Queue()
        self._task = asyncio.create_task(self._play())

    async def send_bytes(self, data):
        await super().send_bytes(data)
        header, pcm = self.frames[-1]
        uid = header["utterance_id"]
        if uid not in self.order:
            self.order.append(uid)
        self._queue.put_nowait((uid, len(pcm) / 2 / header["sample_rate"]))

    async def send_text(self, data):
        await super().send_text(data)
        message = self.texts[-1]
        uid = message.get("utterance_id")
        if message["type"] == "end":
            self._queue.put_nowait((uid, None))
        elif message["type"] == "stop":
            self.stopped.add(uid)
            report(self.voice, self, round(self.played.get(uid, 0) * 1000), "stopped", uid)

    async def _play(self):
        while True:
            uid, seconds = await self._queue.get()
            if uid in self.stopped:
                continue
            if seconds is None:
                report(self.voice, self, round(self.played.get(uid, 0) * 1000), "done", uid)
                self.done.append(uid)
                continue
            report(self.voice, self, round(self.played.get(uid, 0) * 1000), "playing", uid)
            left = seconds
            while left > 0 and uid not in self.stopped:
                await asyncio.sleep(0.02)
                left -= 0.02
                self.played[uid] = self.played.get(uid, 0) + 0.02
                report(self.voice, self, round(self.played[uid] * 1000), "playing", uid)

    def heard(self, e):
        return [e.browser._lines[uid].record.text for uid in self.done]


async def talking(seconds=0.8):
    e, avatar = expression(seconds)
    page = Room(e.browser)
    e.browser.attach(page)
    e.browser.on_message(page, {"type": "claim"})
    await sockets_written()
    return e, page, avatar


async def until(check, timeout=5.0):
    async def poll():
        while not check():
            await asyncio.sleep(0.005)
    await wait_for(poll(), timeout)


@pytest.fixture
async def alive():
    """Runs a mind over a real voice, and puts both away."""
    running = []

    async def start(script, seconds=0.8, **settings):
        e, page, _ = await talking(seconds)
        mind, bus = build(StreamingLLMClient(script), **{"burst_steps": 6, **settings})
        mind.expression = e
        e.event_manager = mind.events
        mind.alive = True
        running.append((asyncio.create_task(mind.run()), page, e))
        return mind, bus, e, page

    yield start
    for task, page, e in running:
        task.cancel()
        page._task.cancel()
        await asyncio.gather(task, page._task, return_exceptions=True)
        e.close()


# --- the voice ----------------------------------------------------------------


async def test_a_line_opened_while_another_is_heard_waits_for_its_end(silent_audio):
    e, page, _ = await talking(0.6)

    first = asyncio.create_task(e.speak("neutral", FIRST))
    await until(lambda: page.frames)
    await wait_for(asyncio.gather(first, e.speak("neutral", SECOND), e.speak("neutral", THIRD)), 6)

    assert page.heard(e) == [FIRST, SECOND, THIRD]
    assert page.stopped == set()
    assert not e.is_speaking
    e.close()


async def test_on_the_sound_card_a_line_waits_for_the_one_before_too(silent_audio):
    e, _ = expression(0.2)
    heard = []
    play = e.player.play

    async def played(audio, rate, on_heard=None):
        heard.append(e._line.caption)
        await play(audio, rate, on_heard=on_heard)
    e.player.play = played
    flushed = e.player._generation

    await wait_for(asyncio.gather(e.speak("neutral", FIRST), e.speak("neutral", SECOND)), 5)

    assert heard == [FIRST, SECOND]
    assert e.player._generation == flushed, "something of hers was thrown away"
    e.close()


async def test_the_next_line_is_made_while_the_one_before_is_heard(silent_audio):
    """Waiting its turn must not add the time the engine takes to the silence between them."""
    e, page, _ = await talking(0.6)
    made = []
    generate = e.tts.generate_audio

    async def recorded(text, prosody=None):
        made.append((text, list(page.done)))
        return await generate(text, prosody)
    e.tts.generate_audio = recorded

    await wait_for(asyncio.gather(e.speak("neutral", FIRST), e.speak("neutral", SECOND)), 5)

    assert made == [(FIRST, []), (SECOND, [])]
    e.close()


async def test_the_face_of_a_waiting_line_waits_with_it(silent_audio):
    e, page, avatar = await talking(0.6)
    first = asyncio.create_task(e.speak("happy", FIRST))
    await until(lambda: page.frames)
    second = asyncio.create_task(e.speak("angry", SECOND))
    await asyncio.sleep(0.1)

    assert "angry" not in avatar.faces()

    await wait_for(asyncio.gather(first, second), 5)
    assert "angry" in avatar.faces()
    # and nothing put her face away between the two
    assert [state for _, state in avatar.shown] == ["talking", "talking", "idle"]
    e.close()


async def test_stopping_her_stops_the_lines_still_waiting(silent_audio):
    e, page, _ = await talking(0.8)
    lines = [asyncio.create_task(e.speak("neutral", text)) for text in (FIRST, SECOND, THIRD)]
    await until(lambda: page.frames)

    await wait_for(e.interrupt(), 3)
    await wait_for(asyncio.gather(*lines), 3)
    await asyncio.sleep(0.1)

    assert len(page.order) == 1, "a line that was waiting was said after she was stopped"
    assert not e.is_speaking and e.is_free()
    e.close()


async def test_stopping_her_at_the_very_end_of_a_line_stops_the_next_one(silent_audio):
    e, page, _ = await talking(0.4)
    lines = [asyncio.create_task(e.speak("neutral", text)) for text in (FIRST, SECOND)]
    # all of the first is handed over, and its last moments are still being heard
    await until(lambda: "end" in page.kinds())

    await wait_for(e.interrupt(), 3)
    await wait_for(asyncio.gather(*lines), 3)
    await asyncio.sleep(0.1)

    assert len(page.order) == 1
    assert not e.is_speaking
    e.close()


async def test_a_waiting_line_dropped_leaves_the_one_being_heard_alone(silent_audio):
    e, page, _ = await talking(0.6)
    first = asyncio.create_task(e.speak("neutral", FIRST))
    await until(lambda: page.frames)
    second = e.open_line("neutral")
    second.say(SECOND)
    await asyncio.sleep(0.05)

    await second.cancel()

    assert e.is_speaking
    await wait_for(first, 3)
    assert page.heard(e) == [FIRST]
    assert not e.is_speaking
    e.close()


async def test_told_to_finish_her_sentence_she_leaves_the_rest_unsaid(silent_audio):
    e, page, _ = await talking(0.8)
    speaking = asyncio.create_task(e.speak("neutral", LONG))
    await until(lambda: page.frames)

    e.finish_sentence()
    await wait_for(speaking, 5)

    (uid,) = page.order
    assert len(page.frames) == 1 and page.stopped == set()
    assert page.played[uid] == pytest.approx(0.8, abs=0.05), "the sentence itself was cut"
    assert talked(e.event_manager, "cut") == [
        {"phase": "cut", "line_id": uid, "heard": "Prima frase abbastanza lunga."}]
    assert not e.interrupted.complete
    e.close()


# --- the mind -----------------------------------------------------------------


async def test_several_messages_in_a_row_are_all_heard_to_the_end(silent_audio, alive):
    mind, bus, e, page = await alive([
        speaks(FIRST), speaks(SECOND), speaks(THIRD), AssistantMessage(content="")])
    bus.put(said_to(mind))

    await until(lambda: len(page.done) == 3, 8)

    assert page.heard(e) == [FIRST, SECOND, THIRD]
    assert page.stopped == set()
    assert [s["text"] for s in talked(mind.events, "said")] == [FIRST, SECOND, THIRD]


async def test_what_she_writes_next_appears_when_her_voice_gets_to_it(silent_audio, alive):
    mind, bus, e, page = await alive([speaks(FIRST), speaks(SECOND), AssistantMessage(content="")])
    bus.put(said_to(mind))
    await until(lambda: page.frames and len(mind.llm.calls) == 2)
    await asyncio.sleep(0.1)

    shown = {w["line_id"] for w in talked(mind.events, "writing")}
    assert shown == {page.order[0]}
    assert [s["text"] for s in talked(mind.events, "said")] == [FIRST]

    await until(lambda: len(talked(mind.events, "said")) == 2)


async def test_what_was_waiting_is_dropped_when_the_owner_writes(silent_audio, alive):
    mind, bus, e, page = await alive([
        speaks(FIRST), speaks(SECOND), speaks(THIRD), AssistantMessage(content="")], seconds=1.5)
    bus.put(said_to(mind))
    await until(lambda: page.frames and len(mind.llm.calls) == 2)
    await asyncio.sleep(0.05)

    bus.put(said_to(mind))
    # read at once, not when the line being heard is over
    await until(lambda: len(mind.llm.calls) == 3)
    assert page.done == []

    await until(lambda: len(page.done) == 2, 8)
    assert page.heard(e) == [FIRST, THIRD]
    assert [s["text"] for s in talked(mind.events, "said")] == [FIRST, THIRD]
    assert UNSAID_NEWS in str(mind.llm.calls[2])


async def test_an_answer_waits_for_a_sentence_and_not_for_the_whole_speech(silent_audio, alive):
    mind, bus, e, page = await alive([speaks(LONG), AssistantMessage(content=""),
                                      speaks(SECOND), AssistantMessage(content="")], seconds=0.8)
    bus.put(said_to(mind))
    await until(lambda: page.frames and len(mind.llm.calls) == 2 and mind._turn_task is None)

    bus.put(said_to(mind))
    await until(lambda: len(page.done) == 2, 8)

    first, second = page.order
    assert page.stopped == set()
    assert len([1 for header, _ in page.frames if header["utterance_id"] == first]) < 3
    assert talked(mind.events, "cut")[0]["line_id"] == first


async def test_stopped_she_does_not_go_on_to_the_next_message(silent_audio, alive):
    mind, bus, e, page = await alive([
        speaks(FIRST), speaks(SECOND), speaks(THIRD), AssistantMessage(content="")], seconds=1.0)
    bus.put(said_to(mind))
    await until(lambda: page.frames and len(mind.llm.calls) == 2)
    await asyncio.sleep(0.05)

    await wait_for(e.interrupt(), 3)
    await until(lambda: mind._turn_task is None)

    assert [s["text"] for s in talked(mind.events, "said")] == [FIRST]
    assert len(mind.llm.calls) == 2 and len(page.order) == 1
    assert UNSAID_STOPPED in str(mind._acted)


async def test_stopped_while_she_thinks_of_the_next_message_she_does_not_say_it(silent_audio, alive):
    mind, bus, e, page = await alive([
        speaks(FIRST), speaks(SECOND), speaks(THIRD), AssistantMessage(content="")], seconds=1.0)
    thinking, thought = asyncio.Event(), asyncio.Event()
    complete = mind.llm.complete

    async def slow(messages, tools=None, **kwargs):
        if mind.llm.calls:
            thinking.set()
            await thought.wait()
        return await complete(messages, tools=tools, **kwargs)

    mind.llm.complete = slow
    bus.put(said_to(mind))
    await until(lambda: page.frames and thinking.is_set())

    await wait_for(e.interrupt(), 3)
    thought.set()
    await until(lambda: mind._turn_task is None)

    assert [s["text"] for s in talked(mind.events, "said")] == [FIRST]
    assert len(page.order) == 1, "she went on to the next message after being stopped"
    assert UNSAID_STOPPED in str(mind._acted)


async def test_a_message_is_not_kept_waiting_when_she_is_quiet(silent_audio, alive):
    mind, bus, e, page = await alive([speaks(FIRST), AssistantMessage(content="")])
    loop = asyncio.get_running_loop()
    asked = loop.time()
    bus.put(said_to(mind))

    await until(lambda: page.frames)

    assert loop.time() - asked < 1.5
