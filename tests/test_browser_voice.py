"""Her voice in a dashboard page keeps time with what the page says it played.

The page here is a fake socket: it records what it is sent and reports only when
a test tells it to, which is what a locked phone or a closed tab looks like from
this side.
"""

import asyncio
import json
import time

import numpy as np
import pytest

from src.core.events import EventCategory
from src.core.expression.browser import BrowserVoice
from src.core.expression.voice import Expression
from src.core.expression.wire import unframe
from src.core.skills.voice.channel import VoiceChannel
from src.interfaces.base_interfaces import TTSInterface
from src.utils.aio import wait_for
from tests.fakes import FakeAvatar, FakeCaption, RecordingEvents

RATE = 24000


def tone(seconds: float, rate: int = RATE) -> np.ndarray:
    return np.full(int(rate * seconds), 0.5, dtype=np.float32)


class Page:
    def __init__(self):
        self.frames = []
        self.texts = []
        self.closed = None

    async def send_bytes(self, data):
        self.frames.append(unframe(data))

    async def send_text(self, data):
        self.texts.append(json.loads(data))

    async def close(self, code=1000):
        self.closed = code

    def kinds(self):
        return [t["type"] for t in self.texts]


async def sockets_written():
    await asyncio.sleep(0.01)


async def claimed(voice: BrowserVoice) -> Page:
    page = Page()
    voice.attach(page)
    voice.on_message(page, {"type": "claim"})
    await sockets_written()
    return page


def report(voice, page, played_ms, state="playing", utterance_id="u1"):
    voice.on_message(page, {"type": "playback", "utterance_id": utterance_id,
                            "played_ms": played_ms, "state": state})


async def sending(voice, seconds, heard=None, utterance_id="u1", text="hello"):
    """Starts one piece on its way and returns the task waiting for its turn to end."""
    voice.begin(utterance_id, text)
    task = asyncio.create_task(voice.play(tone(seconds), RATE, on_heard=heard))
    await sockets_written()
    return task


async def test_audio_reaches_the_page_as_mono_int16_at_the_engines_rate():
    voice = BrowserVoice()
    page = await claimed(voice)
    stereo = np.stack([np.full(2205, 0.5), np.full(2205, -0.1)], axis=1).astype(np.float32)

    voice.begin("u1")
    await voice.play(stereo, 22050)
    await voice.play(np.full(2205, 16384, dtype=np.int16), 22050)
    await sockets_written()

    (first, pcm), (second, loud) = page.frames
    assert first == {"type": "audio", "utterance_id": "u1", "seq": 0, "sample_rate": 22050}
    assert second["seq"] == 1
    samples = np.frombuffer(pcm, dtype="<i2")
    assert samples.size == 2205
    assert abs(int(samples[0]) - int(0.2 * 32767)) <= 1
    assert abs(int(np.frombuffer(loud, dtype="<i2")[0]) - 16383) <= 1
    voice.close()


async def test_a_piece_leaves_for_the_page_as_soon_as_it_is_played():
    voice = BrowserVoice()
    page = await claimed(voice)
    voice.begin("u1")
    task = asyncio.create_task(voice.play(tone(2.0), RATE))
    # turns of the loop, not time: nothing between her and the page waits on a clock
    for _ in range(20):
        await asyncio.sleep(0)
    assert page.frames
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    voice.close()


async def test_the_next_piece_waits_until_the_page_has_nearly_played_this_one():
    voice = BrowserVoice()
    page = await claimed(voice)
    task = await sending(voice, 1.0)
    assert not task.done()
    report(voice, page, 400)
    await sockets_written()
    assert not task.done()
    report(voice, page, 600)
    await wait_for(task, 1)
    voice.close()


async def test_each_piece_and_mark_fires_when_the_page_reaches_it():
    voice = BrowserVoice()
    page = await claimed(voice)
    fired = []
    voice.begin("u1")
    await voice.play(tone(0.2), RATE, on_heard=lambda: fired.append("first"))
    voice.mark(lambda: fired.append("face"))
    await voice.play(tone(0.2), RATE, on_heard=lambda: fired.append("second"))
    assert fired == []

    report(voice, page, 0)
    assert fired == ["first"]
    report(voice, page, 120)
    assert fired == ["first"]
    report(voice, page, 199)
    assert fired == ["first", "face", "second"]
    voice.close()


async def test_a_line_is_over_only_when_the_page_has_heard_the_end():
    voice = BrowserVoice()
    page = await claimed(voice)
    await (await sending(voice, 0.3))
    voice.end("u1")
    drained = asyncio.create_task(voice.drained())
    report(voice, page, 300)
    await sockets_written()
    assert not drained.done()
    assert page.kinds()[-1] == "end"

    report(voice, page, 300, "done")
    await wait_for(drained, 1)
    voice.close()


async def test_a_done_before_the_line_ended_does_not_drop_the_rest_of_it():
    voice = BrowserVoice()
    page = await claimed(voice)
    await (await sending(voice, 0.3))
    report(voice, page, 300, "done")

    await voice.play(tone(0.3), RATE)
    await sockets_written()

    assert len(page.frames) == 2
    voice.close()


async def test_an_interrupted_line_sends_no_more_audio():
    voice = BrowserVoice()
    page = await claimed(voice)
    task = await sending(voice, 2.0)

    utterance = voice.begin_stop(ramp_ms=100)
    await wait_for(task, 1)
    await voice.play(tone(0.2), RATE)
    voice.flush()
    report(voice, page, 700, "stopped")
    await voice.settle(utterance)
    await sockets_written()

    assert len(page.frames) == 1
    assert [t for t in page.texts if t["type"] == "stop"] == [
        {"type": "stop", "utterance_id": "u1", "ramp_ms": 100}]
    assert (utterance.played_ms, utterance.sent_ms, utterance.complete) == (700, 2000, False)
    voice.close()


async def test_an_interruption_with_no_answer_does_not_claim_the_line_was_heard():
    voice = BrowserVoice()
    page = await claimed(voice)
    task = await sending(voice, 2.0)
    report(voice, page, 100)

    utterance = await voice.stop(timeout=0.05)

    await wait_for(task, 1)
    assert (utterance.played_ms, utterance.complete, utterance.done.is_set()) == (100, False, True)
    voice.close()


async def test_a_page_that_never_reports_does_not_stall_her():
    events = RecordingEvents()
    voice = BrowserVoice(events, report_timeout_s=0.1)
    page = await claimed(voice)
    heard = []
    started = time.monotonic()

    voice.begin("u1")
    await wait_for(voice.play(tone(0.8), RATE, on_heard=lambda: heard.append("mouth")), 3)
    voice.end("u1")
    await wait_for(voice.drained(), 3)
    await sockets_written()

    assert heard == ["mouth"]
    assert time.monotonic() - started < 1.5
    assert not voice.listening
    assert page.kinds()[-1] == "released"
    assert len(events.of_category(EventCategory.ERROR)) == 1
    voice.close()


async def test_a_page_whose_reports_stop_moving_loses_her_voice():
    now = [100.0]
    voice = BrowserVoice(clock=lambda: now[0], report_timeout_s=0.04)
    page = await claimed(voice)
    task = await sending(voice, 0.8)
    for _ in range(3):
        report(voice, page, 200)
        await asyncio.sleep(0.02)
    assert voice.listening

    now[0] += 1.0
    await sockets_written()
    await asyncio.sleep(0.03)

    assert not voice.listening
    await wait_for(task, 2)
    voice.close()


async def test_a_page_that_leaves_mid_line_gets_the_line_finished_on_the_clock():
    events = RecordingEvents()
    voice = BrowserVoice(events)
    page = await claimed(voice)
    heard = []
    task = await sending(voice, 0.6, heard=lambda: heard.append("first"))
    report(voice, page, 0)

    voice.detach(page)
    await wait_for(task, 2)
    await wait_for(voice.play(tone(0.2), RATE, on_heard=lambda: heard.append("second")), 2)
    voice.end("u1")
    await wait_for(voice.drained(), 2)

    assert heard == ["first", "second"]
    assert not voice.listening
    assert len(events.of_category(EventCategory.ERROR)) == 1
    voice.close()


async def test_the_newest_claim_takes_her_voice_and_tells_the_old_page():
    voice = BrowserVoice()
    old = await claimed(voice)
    new = await claimed(voice)

    assert old.kinds() == ["claimed", "released"]
    assert new.kinds() == ["claimed"]
    voice.begin("u2")
    await voice.play(tone(0.1), RATE)
    await sockets_written()
    assert len(new.frames) == 1 and old.frames == []

    voice.release(old)
    voice.detach(old)
    assert voice.listening
    voice.release(new)
    assert not voice.listening
    voice.close()


async def test_a_report_from_another_page_is_ignored():
    voice = BrowserVoice()
    page = await claimed(voice)
    other = Page()
    voice.attach(other)
    task = await sending(voice, 1.0)

    report(voice, other, 1000, "done")
    await sockets_written()

    assert not task.done()
    report(voice, page, 1000)
    await wait_for(task, 1)
    voice.close()


@pytest.mark.parametrize("garbled", [
    None, 5, "claim", [], {}, {"type": 7}, {"type": "playback"},
    {"type": "playback", "utterance_id": "u1", "played_ms": "soon", "state": "playing"},
    {"type": "playback", "utterance_id": "u1", "played_ms": float("inf"), "state": "playing"},
    {"type": "playback", "utterance_id": "u1", "played_ms": [], "state": "done"},
    {"type": "playback", "utterance_id": "u1", "played_ms": 10, "state": "melting"},
    {"type": "playback", "utterance_id": ["u1"], "played_ms": 10, "state": "playing"},
])
async def test_a_garbled_report_changes_nothing(garbled):
    voice = BrowserVoice()
    page = await claimed(voice)
    task = await sending(voice, 1.0)

    voice.on_message(page, garbled)

    assert voice.listening and not task.done()
    report(voice, page, 900)
    await wait_for(task, 1)
    voice.close()


async def test_what_she_said_through_a_page_is_known_to_the_echo_guard():
    voice = BrowserVoice()
    await claimed(voice)
    voice.begin("u1", "first")
    voice.begin("u1", "first line")
    voice.begin("u2", "second")

    assert voice.recent_texts() == ["second", "first line"]
    assert voice.recent_texts(within=-1) == []
    voice.close()


# --- through the rest of her ------------------------------------------------------


class Config:
    text_font_size = 40
    text_line_width = 30
    text_lines = 3
    text_min_font_size = 20
    text_font_step = 2
    typing_delay = 0.0
    text_min_duration = 0.0
    obs_text_source = ""
    obs_source_type = "image"
    audio_device = ""
    audio_device_id = None
    audio_buffer_ms = 100
    audio_idle_close_s = 30.0


class Speech(TTSInterface):
    def __init__(self, seconds=0.3):
        self.seconds = seconds

    async def generate_audio(self, text, prosody=None):
        return tone(self.seconds), RATE

    def reload_config(self, config):
        pass


class Avatar(FakeAvatar):
    def __init__(self):
        super().__init__()
        self.mouths = 0

    def mouth(self, envelope, fps):
        self.mouths += 1

    def faces(self):
        return [mood for mood, _ in self.shown]


class Listener(Page):
    """A page that plays what it is sent, as fast as the test lets it."""

    def __init__(self, voice, *, reports=True):
        super().__init__()
        self.voice = voice
        self.reports = reports
        self.sent_ms = {}

    async def send_bytes(self, data):
        await super().send_bytes(data)
        header, pcm = self.frames[-1]
        uid = header["utterance_id"]
        start = self.sent_ms.get(uid, 0)
        self.sent_ms[uid] = start + round(len(pcm) / 2 * 1000 / header["sample_rate"])
        if self.reports:
            for played in (start, self.sent_ms[uid]):
                self._later(uid, played, "playing")

    async def send_text(self, data):
        await super().send_text(data)
        message = self.texts[-1]
        if self.reports and message["type"] == "end":
            uid = message["utterance_id"]
            self._later(uid, self.sent_ms[uid], "done")

    def _later(self, uid, played, state):
        asyncio.get_running_loop().call_soon(report, self.voice, self, played, state, uid)


def expression(seconds=0.3):
    avatar = Avatar()
    e = Expression(Config(), Speech(seconds), avatar, FakeCaption(), RecordingEvents())
    e.player._sd = None
    return e, avatar


async def listening(e, page=None):
    page = page or Listener(e.browser)
    e.browser.attach(page)
    e.browser.on_message(page, {"type": "claim"})
    await sockets_written()
    return page


LINE = "Prima frase abbastanza lunga. Seconda frase abbastanza lunga."


async def test_a_line_goes_to_the_browser_once_a_page_claims_her_voice(silent_audio):
    e, _ = expression()
    page = await listening(e)

    await wait_for(e.speak("neutral", LINE), 3)

    assert len(page.frames) == 2
    assert page.kinds()[-1] == "end"
    assert silent_audio.streams == []
    e.close()


async def test_a_line_goes_to_the_sound_card_when_no_page_claims_it(silent_audio):
    e, _ = expression(0.1)
    page = Listener(e.browser)
    e.browser.attach(page)

    await wait_for(e.speak("neutral", "Una frase abbastanza lunga."), 3)
    await sockets_written()

    assert page.frames == [] and page.texts == []
    assert silent_audio.streams and silent_audio.streams[0].frames > 0
    e.close()


async def test_a_line_never_changes_output_halfway(silent_audio):
    e, _ = expression(0.1)
    line = e.open_line("neutral")
    line.say("Prima frase abbastanza lunga. ")
    page = await listening(e)
    line.say("Seconda frase abbastanza lunga.")
    await wait_for(line.close(), 3)

    assert page.frames == []

    await wait_for(e.speak("neutral", "Terza frase abbastanza lunga."), 3)
    assert len(page.frames) == 1
    e.close()


async def test_a_live_call_wins_over_the_browser(silent_audio):
    e, _ = expression()
    page = await listening(e)
    channel = VoiceChannel()
    in_room = Page()
    channel.attach(in_room)
    channel.on_message({"type": "joined", "channel_id": "c1", "listeners": 1})
    e.set_call(channel)

    await wait_for(e.speak("neutral", LINE, route="call"), 3)
    await sockets_written()

    assert in_room.frames
    assert page.frames == []
    e.close()


async def test_the_sound_card_stays_closed_while_the_browser_listens(silent_audio):
    e, _ = expression()
    await listening(e)

    e.warm_up()
    await wait_for(e.speak("neutral", LINE), 3)
    await asyncio.sleep(0.05)

    assert silent_audio.streams == []
    e.close()


async def test_the_mouth_moves_when_the_page_says_it_started_playing(silent_audio):
    e, avatar = expression()
    page = await listening(e, Listener(e.browser, reports=False))
    line = e.open_line("neutral")
    line.say("Una frase abbastanza lunga.")
    line.close_input()
    while not page.frames:
        await asyncio.sleep(0.01)
    uid = page.frames[0][0]["utterance_id"]
    assert avatar.mouths == 0

    report(e.browser, page, 0, utterance_id=uid)

    assert avatar.mouths == 1
    report(e.browser, page, 300, "done", utterance_id=uid)
    await wait_for(line.close(), 3)
    e.close()


async def test_direction_inside_a_line_waits_for_the_page_to_reach_it(silent_audio):
    e, avatar = expression()
    page = await listening(e, Listener(e.browser, reports=False))
    line = e.open_line("neutral")
    line.say("Prima frase abbastanza lunga. <mood:happy> Seconda frase abbastanza lunga.")
    line.close_input()
    while len(page.frames) < 2:
        await asyncio.sleep(0.01)
    uid = page.frames[0][0]["utterance_id"]

    report(e.browser, page, 150, utterance_id=uid)
    assert "happy" not in avatar.faces()
    report(e.browser, page, 300, utterance_id=uid)
    assert "happy" in avatar.faces()

    report(e.browser, page, 600, "done", utterance_id=uid)
    await wait_for(line.close(), 3)
    e.close()


async def test_she_stops_speaking_only_when_the_page_has_heard_the_end(silent_audio):
    e, _ = expression()
    page = await listening(e, Listener(e.browser, reports=False))
    speaking = asyncio.create_task(e.speak("neutral", "Una frase abbastanza lunga."))
    while not page.kinds()[-1] == "end":
        await asyncio.sleep(0.01)
    uid = page.frames[0][0]["utterance_id"]
    report(e.browser, page, 200, utterance_id=uid)
    await sockets_written()
    assert e.is_speaking and not speaking.done()

    report(e.browser, page, 300, "done", utterance_id=uid)

    await wait_for(speaking, 3)
    assert not e.is_speaking
    e.close()


async def test_an_interruption_tells_her_how_far_the_page_got(silent_audio):
    e, _ = expression(2.0)
    page = await listening(e, Listener(e.browser, reports=False))
    speaking = asyncio.create_task(e.speak("neutral", "<mood:happy> Una frase abbastanza lunga."))
    while not page.frames:
        await asyncio.sleep(0.01)
    uid = page.frames[0][0]["utterance_id"]
    report(e.browser, page, 500, utterance_id=uid)

    interrupting = asyncio.create_task(e.interrupt(ramp_ms=150))
    await sockets_written()
    assert {"type": "stop", "utterance_id": uid, "ramp_ms": 150} in page.texts
    report(e.browser, page, 700, "stopped", utterance_id=uid)
    await wait_for(interrupting, 3)

    cut = e.interrupted
    assert (cut.id, cut.played_ms, cut.sent_ms, cut.complete) == (uid, 700, 2000, False)
    assert cut.text == "<mood:happy> Una frase abbastanza lunga."
    assert not e.is_speaking
    await asyncio.gather(speaking, return_exceptions=True)
    assert "end" not in page.kinds()
    e.close()


async def test_a_line_dropped_halfway_is_ended_in_the_page(silent_audio):
    e, _ = expression(0.2)
    page = await listening(e)
    line = e.open_line("neutral")
    line.say("Prima frase abbastanza lunga. ")
    while not page.frames:
        await asyncio.sleep(0.01)

    await line.cancel()
    await sockets_written()

    assert "end" in page.kinds()
    e.close()


async def test_a_page_that_leaves_mid_line_is_not_replayed_on_the_speakers(silent_audio):
    e, _ = expression(0.3)
    page = await listening(e, Listener(e.browser, reports=False))
    speaking = asyncio.create_task(e.speak("neutral", LINE))
    while not page.frames:
        await asyncio.sleep(0.01)

    e.browser.detach(page)
    await wait_for(speaking, 3)

    assert silent_audio.streams == []
    await wait_for(e.speak("neutral", "Terza frase abbastanza lunga."), 3)
    assert silent_audio.streams and silent_audio.streams[0].frames > 0
    e.close()
