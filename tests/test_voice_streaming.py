"""Speaking in pieces: the room hears the first sentence while the rest is made.

The cheapest latency win in the whole voice path, and the one with the most ways
to go subtly wrong — a seam in the middle of a number, a piece too small to be
worth a synthesis, a barge-in that keeps paying for words nobody will hear.
"""

import numpy as np
import pytest

from src.core.expression.chunking import SpeechChunker, split_for_speech
from src.core.expression.pcm import CALL_BYTES_PER_MS, duration_ms
from src.core.expression.voice import Expression
from src.core.skills.voice.channel import VoiceChannel, unframe
from src.interfaces.base_interfaces import TTSInterface
from tests.fakes import FakeAvatar, FakeCaption

# --- where a line gets cut ---------------------------------------------------


def test_a_turn_of_several_sentences_is_cut_between_them():
    pieces = split_for_speech(
        "Ma tu guarda questa cosa. Non ci posso credere davvero. "
        "Comunque va bene così, tanto lo sapevo."
    )
    assert pieces == [
        "Ma tu guarda questa cosa.",
        "Non ci posso credere davvero.",
        "Comunque va bene così, tanto lo sapevo.",
    ]


def test_a_decimal_number_is_not_a_sentence_boundary():
    assert split_for_speech("il ping sta a 3.14 ms e non scende mai sotto") == [
        "il ping sta a 3.14 ms e non scende mai sotto"
    ]


def test_a_piece_too_short_to_be_worth_a_round_trip_joins_the_next():
    """'Ok.' on its own costs a whole synthesis and buys nothing."""
    assert split_for_speech("Ok. Allora facciamo come dici tu, tanto è uguale.") == [
        "Ok. Allora facciamo come dici tu, tanto è uguale."
    ]


def test_a_trailing_scrap_joins_the_piece_before_it():
    pieces = split_for_speech("Questa cosa non ha alcun senso per me. Boh.")
    assert pieces == ["Questa cosa non ha alcun senso per me. Boh."]


def test_a_breathless_line_is_cut_at_a_comma_rather_than_never():
    line = ("allora ti spiego per bene come stanno le cose, " * 8).strip()
    pieces = split_for_speech(line)

    assert len(pieces) > 1
    assert all(len(p) <= 240 for p in pieces)
    # the seams land on commas, where a person would breathe
    assert all(p.endswith(",") for p in pieces[:-1])


def test_newlines_are_boundaries_too():
    assert split_for_speech("la prima cosa importante\nla seconda cosa importante") == [
        "la prima cosa importante", "la seconda cosa importante",
    ]


def test_nothing_to_say_produces_nothing_to_synthesise():
    assert split_for_speech("   ") == []


def test_the_pieces_always_add_back_up_to_the_line():
    line = "Guarda che non è vero! Davvero, te lo giuro. Poi fai come vuoi."
    assert " ".join(split_for_speech(line)) == line


def test_a_closing_quote_stays_with_the_sentence_it_closes():
    """A lone `"` stranded on the next piece is how a seam becomes audible."""
    pieces = split_for_speech('Mi ha detto "va bene così." Poi se ne è andato senza salutare.')
    assert pieces == ['Mi ha detto "va bene così."', "Poi se ne è andato senza salutare."]


# --- cutting a line that is still being written ------------------------------


def drip(text: str, size: int = 4) -> list:
    """Feed a line to the chunker the way a model writes it."""
    chunker = SpeechChunker()
    pieces = []
    for start in range(0, len(text), size):
        pieces += chunker.push(text[start:start + size])
    return pieces + chunker.flush()


def test_the_first_sentence_leaves_before_the_rest_of_the_line_exists():
    """The whole reason any of this exists."""
    chunker = SpeechChunker()
    assert chunker.push("Ma tu guarda questa cosa. ") == ["Ma tu guarda questa cosa."]


def test_the_first_piece_goes_earlier_than_the_ones_behind_it():
    """Nothing is waiting on piece four; the room is waiting on piece one."""
    chunker = SpeechChunker()
    assert chunker.push("Ah davvero? ") == ["Ah davvero?"]
    # the same length, later in the line, is not worth a round trip of its own
    assert chunker.push("Ma dai. ") == []


def test_a_line_cut_while_it_arrives_says_the_same_words_as_one_cut_whole():
    line = ("Ma tu guarda questa cosa. Non ci posso credere davvero. "
            "Comunque va bene così, tanto lo sapevo.")
    assert " ".join(drip(line)) == line


def test_a_direction_is_never_cut_in_half():
    chunker = SpeechChunker()
    assert chunker.push("Ma tu guarda questa cosa. <mood:sm") == ["Ma tu guarda questa cosa."]
    assert chunker.push("ug> e adesso che si fa, secondo te?") == []
    assert chunker.flush() == ["<mood:smug> e adesso che si fa, secondo te?"]


def test_direction_does_not_count_towards_being_worth_a_round_trip():
    """Otherwise three tags and two words would go out as their own synthesis."""
    chunker = SpeechChunker()
    assert chunker.push("<mood:extremely pleased with herself><do:shrug>Ok. ") == []


def test_a_breathless_stream_is_cut_at_a_comma_rather_than_never():
    line = ("allora ti spiego per bene come stanno le cose, " * 8).strip()
    pieces = drip(line)

    assert len(pieces) > 1
    assert all(p.endswith(",") for p in pieces[:-1])
    assert " ".join(pieces) == line


def test_the_comma_a_forced_cut_lands_on_is_measured_in_words():
    """A window full of direction is not a longer window.

    The comma a forced cut falls back to has to be far enough in to sound like
    a pause rather than a stumble, and "far enough" is how much would be said —
    counting the tags towards it accepts a comma that is really much too early.
    """
    tags = "<mood:bored>" * 12
    line = f"{tags}si, " + ("e poi continua a parlare senza fermarsi mai " * 6).strip()
    pieces = drip(line)

    assert pieces, "nothing was ever cut"
    assert not pieces[0].endswith("si,"), (
        f"cut after two spoken characters: {pieces[0]!r}")


def test_nothing_arrives_until_there_is_a_whole_thought_to_say():
    chunker = SpeechChunker()
    assert chunker.push("Ma tu guarda") == []
    assert chunker.push(" questa cosa") == []


def test_a_full_stop_at_the_edge_of_the_stream_may_still_be_a_decimal_point():
    """"Il ping sta a 3." is not a sentence; the next delta says so."""
    chunker = SpeechChunker()
    assert chunker.push("Il ping sta a 3.") == []
    assert chunker.push("14 e non scende. ") == ["Il ping sta a 3.14 e non scende."]


# --- the engine contract -----------------------------------------------------


class OneShotTTS(TTSInterface):
    """An engine that only knows how to render a whole line, like most of them."""

    def __init__(self):
        self.rendered = []

    async def generate_audio(self, text, prosody=None):
        self.rendered.append(text)
        return np.zeros(2400, dtype=np.float32), 24000


    def reload_config(self, config):
        pass


class ChunkedTTS(OneShotTTS):
    """An engine whose source is already chunked, the way Orpheus's really is."""

    async def generate_stream(self, text, prosody=None):
        self.rendered.append(text)
        for _ in range(3):
            yield np.full(800, 0.2, dtype=np.float32), 24000


class Events:
    def publish(self, *a, **k):
        pass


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
    audio_device_id = None


def expression(tts) -> Expression:
    e = Expression(Config(), tts, FakeAvatar(), FakeCaption(), Events())
    return e


def live_channel():
    class Socket:
        def __init__(self):
            self.binary = []
            self.text = []

        async def send_bytes(self, data):
            self.binary.append(data)

        async def send_text(self, data):
            self.text.append(data)

    channel, socket = VoiceChannel(), Socket()
    channel.attach(socket)
    channel.on_message({"type": "joined", "channel_id": "c1", "listeners": 1})
    return channel, socket


async def test_an_engine_that_only_renders_whole_lines_still_streams_by_sentence():
    """No engine had to change for this to work."""
    tts = OneShotTTS()
    e = expression(tts)
    channel, socket = live_channel()
    e.set_call(channel)

    await e.speak("neutral", "Prima frase, abbastanza lunga. Seconda frase, altrettanto lunga.",
                  route="call")

    assert tts.rendered == ["Prima frase, abbastanza lunga.", "Seconda frase, altrettanto lunga."]
    # two chunks of audio plus the frame that closes the utterance
    headers = [unframe(f)[0] for f in socket.binary]
    assert [h["seq"] for h in headers] == [0, 1, -1]
    assert [h["last"] for h in headers] == [False, False, True]


async def test_an_engine_with_a_chunked_source_sends_sooner_still():
    tts = ChunkedTTS()
    e = expression(tts)
    channel, socket = live_channel()
    e.set_call(channel)

    await e.speak("neutral", "Una frase sola ma abbastanza lunga da contare.", route="call")

    # three pieces of one sentence, then the close
    assert len(socket.binary) == 4
    assert unframe(socket.binary[-1])[0]["last"] is True


async def test_the_whole_line_is_what_the_room_ends_up_hearing():
    e = expression(OneShotTTS())
    channel, socket = live_channel()
    e.set_call(channel)

    await e.speak("neutral", "Prima frase, abbastanza lunga. Seconda frase, altrettanto lunga.",
                  route="call")

    played = b"".join(unframe(f)[1] for f in socket.binary)
    assert duration_ms(played) == pytest.approx(200, abs=5)


async def test_a_barge_in_stops_her_paying_for_words_nobody_will_hear():
    """Interruption lands while the later sentences are still being synthesised."""

    class Interrupting(OneShotTTS):
        def __init__(self, channel_getter):
            super().__init__()
            self.channel_getter = channel_getter

        async def generate_audio(self, text, prosody=None):
            self.rendered.append(text)
            channel = self.channel_getter()
            # somebody talks over her as soon as the first piece is playing
            if channel.current is not None:
                channel.on_message({"type": "playback", "utterance_id": channel.current.id,
                                    "played_ms": 120, "state": "stopped"})
            return np.zeros(2400, dtype=np.float32), 24000

    holder = {}
    tts = Interrupting(lambda: holder["channel"])
    e = expression(tts)
    channel, _ = live_channel()
    holder["channel"] = channel
    e.set_call(channel)

    await e.speak("neutral", "Prima frase, abbastanza lunga. Seconda frase, altrettanto lunga. "
                            "Terza frase, ancora lunga assai. Quarta frase, la piu lunga di tutte.",
                  route="call")

    # she stopped once the room had moved on, rather than paying to the end
    assert "Quarta frase, la piu lunga di tutte." not in tts.rendered
    assert len(tts.rendered) < 4


async def test_with_no_call_nothing_is_synthesised_for_one():
    tts = OneShotTTS()
    e = expression(tts)
    assert await e.speak("neutral", "ciao a tutti quanti voi", route="call") is None
    assert tts.rendered == []


async def test_the_room_hears_the_start_of_a_piece_before_the_engine_has_finished_it():
    """Gathering every part of a sentence first threw away what a streaming
    engine is for: the first block could have been playing all along."""
    import asyncio

    class Held(OneShotTTS):
        def __init__(self):
            super().__init__()
            self.go_on = asyncio.Event()

        async def generate_stream(self, text, prosody=None):
            self.rendered.append(text)
            yield np.full(800, 0.2, dtype=np.float32), 24000
            await self.go_on.wait()
            yield np.zeros(800, dtype=np.float32), 24000

    tts = Held()
    e = expression(tts)
    channel, socket = live_channel()
    e.set_call(channel)

    line = e.open_line("neutral", route="call")
    line.say("Una frase sola ma abbastanza lunga da contare.")
    line.close_input()
    for _ in range(20):
        await asyncio.sleep(0)

    assert len(socket.binary) == 1, "nothing reached the call until the whole piece existed"

    tts.go_on.set()
    await line.close()
    headers = [unframe(f)[0] for f in socket.binary]
    assert [h["seq"] for h in headers] == [0, 1, -1]
    assert line.spoken == "Una frase sola ma abbastanza lunga da contare."


async def test_a_line_dropped_halfway_is_still_ended_in_the_call():
    import asyncio

    class Held(OneShotTTS):
        def __init__(self):
            super().__init__()
            self.never = asyncio.Event()

        async def generate_audio(self, text, prosody=None):
            self.rendered.append(text)
            if len(self.rendered) > 1:
                await self.never.wait()
            return np.zeros(2400, dtype=np.float32), 24000

    e = expression(Held())
    channel, socket = live_channel()
    e.set_call(channel)

    line = e.open_line("neutral", route="call")
    line.say("Prima frase, abbastanza lunga. Seconda frase, altrettanto lunga.")
    for _ in range(20):
        await asyncio.sleep(0)
    assert len(socket.binary) == 1

    await line.cancel()
    last = unframe(socket.binary[-1])[0]
    assert last["seq"] == -1 and last["last"] is True, "the bot was left holding the utterance"


async def test_a_line_dropped_before_a_sound_sends_nothing():
    e = expression(OneShotTTS())
    channel, socket = live_channel()
    e.set_call(channel)

    line = e.open_line("neutral", route="call")
    await line.cancel()
    assert socket.binary == []


@pytest.mark.parametrize("rate", [16000, 22050, 24000, 44100, 48000])
def test_a_piece_converted_in_parts_is_the_piece_converted_whole(rate):
    from src.core.expression.pcm import CallResampler, to_call_pcm

    rng = np.random.default_rng(rate)
    for _ in range(40):
        audio = (rng.standard_normal(int(rng.integers(1, 5000))) * 0.3).astype(np.float32)
        cuts = sorted(set(rng.integers(0, audio.size, size=int(rng.integers(1, 6)))))
        parts = np.split(audio, cuts)
        resampler = CallResampler()
        out = b"".join(resampler.push(part, rate) for part in parts) + resampler.flush()
        assert out == to_call_pcm(audio, rate), "a seam between two parts can be heard"


def test_a_rate_change_mid_piece_is_said_out_loud(caplog):
    """A new rate inside one piece is a new stream, not a rate the resampler
    was built for. It restarts rather than silently mixing two timebases."""
    from src.core.expression.pcm import CallResampler

    resampler = CallResampler()
    resampler.push(np.zeros(100, dtype=np.float32), 24000)
    with caplog.at_level("WARNING", logger="bea.expression.pcm"):
        resampler.push(np.zeros(100, dtype=np.float32), 48000)

    assert "rate changed" in caplog.text, "the resampler restarted without a word"


async def test_a_stop_the_bot_never_answers_is_not_called_heard():
    """A dead bot is not proof the room heard the line. Assuming it did made a
    cut-off look complete, and she went on referring to words nobody got."""
    channel, _ = live_channel()
    await channel.play(b"\x00" * (300 * CALL_BYTES_PER_MS),
                       utterance_id="u", text="Una frase lunga abbastanza.", last=True)

    utterance = await channel.stop(timeout=0.05)

    assert utterance is not None
    assert utterance.state == "stopped"
    assert not utterance.complete, "no report was read as the whole line being heard"
    assert utterance.played_ms < utterance.sent_ms
    assert utterance.sent_ms == 300
    # a call nobody answers must not keep the floor: the utterance is no longer
    # current, so the next turn is not read as speaking over a dead line
    assert channel.current is None
    assert utterance.done.is_set()


async def test_a_streamed_piece_moves_her_mouth_exactly_like_a_whole_one():
    from src.core.expression.pcm import envelope

    rng = np.random.default_rng(7)
    speech = (rng.standard_normal(24000) * np.linspace(0.05, 0.6, 24000)).astype(np.float32)

    class Parts(OneShotTTS):
        async def generate_stream(self, text, prosody=None):
            for part in np.split(speech, [3000, 9000, 17000]):
                yield part, 24000

    e = expression(Parts())
    channel, socket = live_channel()
    e.set_call(channel)
    line = e.open_line("neutral", route="call")
    line.say("Una frase sola ma abbastanza lunga da contare.")
    line.close_input()
    for task in line._tasks:
        await task

    assert line.state["frames"] == envelope(speech, 24000, e._lipsync_fps)
    await line.close()


async def test_being_talked_over_stops_her_rather_than_letting_the_line_finish():
    """An end frame lets what is queued play out: the stop would then find a
    line that finished, and she would never be told she was cut off."""
    import asyncio
    import json

    class Held(OneShotTTS):
        def __init__(self):
            super().__init__()
            self.never = asyncio.Event()

        async def generate_audio(self, text, prosody=None):
            self.rendered.append(text)
            if len(self.rendered) > 1:
                await self.never.wait()
            return np.zeros(2400, dtype=np.float32), 24000

    e = expression(Held())
    channel, socket = live_channel()
    e.set_call(channel)
    line = e.open_line("neutral", route="call")
    e._line = line
    line.say("Prima frase, abbastanza lunga. Seconda frase, altrettanto lunga.")
    for _ in range(20):
        await asyncio.sleep(0)

    async def answer_the_stop():
        while not socket.text:
            await asyncio.sleep(0)
        channel.on_message({"type": "playback", "utterance_id": line.state["id"],
                            "played_ms": 20, "state": "stopped"})

    asyncio.create_task(answer_the_stop())
    await e.interrupt()

    assert [unframe(f)[0]["seq"] for f in socket.binary] == [0], "an end frame went out"
    assert json.loads(socket.text[0])["type"] == "stop"
    assert e.interrupted is not None and not e.interrupted.complete


async def test_being_talked_over_while_the_mind_waits_on_the_line_still_stops_her():
    """The bot's /interrupt lands while the turn is still in `line.close()`:
    that close used to wake first and send the end frame the stop exists to
    avoid, so what was queued played out and the stop found a finished line."""
    import asyncio
    import json

    class Held(OneShotTTS):
        def __init__(self):
            super().__init__()
            self.never = asyncio.Event()

        async def generate_audio(self, text, prosody=None):
            self.rendered.append(text)
            if len(self.rendered) > 1:
                await self.never.wait()
            return np.zeros(2400, dtype=np.float32), 24000

    e = expression(Held())
    channel, socket = live_channel()
    e.set_call(channel)
    line = e.open_line("neutral", route="call")
    e._line = line
    line.say("Prima frase, abbastanza lunga. Seconda frase, altrettanto lunga.")
    for _ in range(20):
        await asyncio.sleep(0)
    # the turn, waiting for the rest of what it is saying
    closing = asyncio.create_task(line.close())
    for _ in range(5):
        await asyncio.sleep(0)

    async def answer_the_stop():
        while not socket.text:
            await asyncio.sleep(0)
        channel.on_message({"type": "playback", "utterance_id": line.state["id"],
                            "played_ms": 20, "state": "stopped"})

    asyncio.create_task(answer_the_stop())
    await e.interrupt()
    utterance = await closing

    assert [unframe(f)[0]["seq"] for f in socket.binary] == [0], "an end frame went out"
    assert json.loads(socket.text[0])["type"] == "stop"
    assert e.interrupted is not None and not e.interrupted.complete
    assert utterance is e.interrupted


async def test_a_line_dropped_while_its_first_frame_is_on_the_wire_is_still_ended():
    """The channel starts tracking an utterance before the socket has taken its
    first frame. Dropped right there, the line had no sequence number yet and
    was never ended: the brain went on believing she was speaking."""
    import asyncio

    e = expression(OneShotTTS())
    channel, socket = live_channel()
    e.set_call(channel)
    wire = asyncio.Event()
    sent = socket.send_bytes

    async def slow_first(data):
        if not socket.binary and not wire.is_set():
            wire.set()
            await asyncio.Event().wait()
        await sent(data)

    socket.send_bytes = slow_first
    line = e.open_line("neutral", route="call")
    line.say("Prima frase, abbastanza lunga. Seconda frase, altrettanto lunga.")
    await wire.wait()
    assert channel.current is not None and line.state["seq"] == 0

    await line.cancel()
    headers = [unframe(f)[0] for f in socket.binary]
    assert headers and headers[-1]["seq"] == -1 and headers[-1]["last"] is True


@pytest.mark.parametrize("seed", range(12))
async def test_a_piece_pushed_while_it_is_still_arriving_is_the_piece_converted_whole(seed):
    """However the engine's parts and the socket's sends interleave, what the
    call gets is exactly what the finished piece converts to: the tail is never
    padded early, and nothing is sent twice."""
    import asyncio

    from src.core.expression.pcm import to_call_pcm

    rng = np.random.default_rng(seed)
    rate = int(rng.choice([16000, 22050, 24000, 48000]))
    speech = (rng.standard_normal(int(rng.integers(2000, 20000))) * 0.3).astype(np.float32)
    cuts = sorted(set(rng.integers(1, speech.size, size=int(rng.integers(1, 8))).tolist()))
    parts = np.split(speech, cuts)

    async def yields(n):
        for _ in range(n):
            await asyncio.sleep(0)

    class Uneven(OneShotTTS):
        async def generate_stream(self, text, prosody=None):
            for part in parts:
                await yields(int(rng.integers(0, 4)))
                yield part, rate
            await yields(int(rng.integers(0, 4)))

    e = expression(Uneven())
    channel, socket = live_channel()
    sent = socket.send_bytes

    async def uneven_send(data):
        await yields(int(rng.integers(0, 4)))
        await sent(data)

    socket.send_bytes = uneven_send
    e.set_call(channel)
    line = e.open_line("neutral", route="call")
    line.say("Una frase sola ma abbastanza lunga da contare.")
    await line.close()

    frames = [unframe(f) for f in socket.binary]
    assert [h["seq"] for h, _ in frames] == [*range(len(frames) - 1), -1]
    assert b"".join(pcm for _, pcm in frames) == to_call_pcm(speech, rate)


# --- her face after a line she was cut off in ---------------------------------


class HalfSecond(OneShotTTS):
    async def generate_audio(self, text, prosody=None):
        self.rendered.append(text)
        return np.zeros(12000, dtype=np.float32), 24000


async def test_a_line_cut_off_does_not_go_on_miming_itself():
    """The visuals of a line the room was hearing ran their whole length after
    a barge-in, and at the end put her face and caption away — whatever she was
    doing by then."""
    import asyncio

    avatar, caption = FakeAvatar(), FakeCaption()
    e = Expression(Config(), HalfSecond(), avatar, caption, Events())
    channel, socket = live_channel()
    e.set_call(channel)

    utterance = await e.speak("neutral", "Una frase sola ma abbastanza lunga da contare.",
                              route="call")
    assert e._visual_tasks, "no visuals were started for the line"

    async def answer_the_stop():
        while not socket.text:
            await asyncio.sleep(0)
        channel.on_message({"type": "playback", "utterance_id": utterance.id,
                            "played_ms": 100, "state": "stopped"})

    asyncio.create_task(answer_the_stop())
    await e.interrupt()
    clears, shown = caption.clears, len(avatar.shown)
    await asyncio.sleep(0.7)

    assert not e._visual_tasks, "the cut line's visuals outlived the interruption"
    assert caption.clears == clears and len(avatar.shown) == shown, \
        "a line she was cut off in touched her face after the interruption"


async def test_the_next_line_takes_the_stage_from_the_one_before():
    """The older line's visuals must go when the next line starts, or they
    clear the new line's caption when their time runs out."""
    import asyncio

    avatar, caption = FakeAvatar(), FakeCaption()
    e = Expression(Config(), HalfSecond(), avatar, caption, Events())
    channel, _ = live_channel()
    e.set_call(channel)

    await e.speak("neutral", "Prima frase, abbastanza lunga da contare.", route="call")
    await asyncio.sleep(0.2)
    await e.speak("happy", "Seconda frase, abbastanza lunga da contare.", route="call")
    clears = caption.clears
    await asyncio.sleep(0.4)

    # the first line's half second is over; the second's is not
    assert caption.clears == clears, "the older line cleared the newer one's caption"
    assert avatar.shown[-1] == ("happy", "talking")
    assert e.is_speaking
    await asyncio.sleep(0.3)
    assert avatar.shown[-1][1] != "talking"


async def test_the_next_line_waits_for_the_one_the_room_is_still_hearing():
    """The bot drops the line it is playing when a new one starts: half a sentence, then the next."""
    import asyncio

    e = expression(OneShotTTS())
    channel, socket = live_channel()
    e.set_call(channel)

    await e.speak("neutral", "Prima frase, abbastanza lunga da contare.", route="call", line_id="first")
    channel.on_message({"type": "playback", "utterance_id": "first", "played_ms": 20, "state": "playing"})
    sent = len(socket.binary)

    second = asyncio.create_task(
        e.speak("happy", "Seconda frase, abbastanza lunga da contare.", route="call", line_id="second"))
    await asyncio.sleep(0.05)
    assert len(socket.binary) == sent, "the second line went out while the first was still playing"

    channel.on_message({"type": "playback", "utterance_id": "first", "played_ms": 100, "state": "done"})
    await asyncio.wait_for(second, 1.0)
    assert {unframe(f)[0]["utterance_id"] for f in socket.binary[sent:]} == {"second"}


async def test_a_lost_report_does_not_hold_the_next_line_for_ever(monkeypatch):
    import asyncio

    from src.core.skills.voice import channel as channel_module

    monkeypatch.setattr(channel_module, "HEARD_SLACK_S", 0.05)
    e = expression(OneShotTTS())
    channel, socket = live_channel()
    e.set_call(channel)

    await e.speak("neutral", "Prima frase, abbastanza lunga da contare.", route="call", line_id="first")
    # 100 ms of audio and not a word from the bot about it
    await asyncio.wait_for(
        e.speak("happy", "Seconda frase, abbastanza lunga da contare.", route="call", line_id="second"),
        1.0)
    assert unframe(socket.binary[-1])[0]["utterance_id"] == "second"


async def test_her_next_step_waits_until_most_of_the_line_is_heard():
    import asyncio

    from src.core.expression.voice import CALL_PACE_SHARE

    e = expression(OneShotTTS())
    channel, _ = live_channel()
    e.set_call(channel)
    await e.speak("neutral", "Prima frase, abbastanza lunga da contare.", route="call", line_id="first")
    channel.on_message({"type": "playback", "utterance_id": "first", "played_ms": 0, "state": "playing"})

    paced = asyncio.create_task(e.until_mostly_heard("first"))
    await asyncio.sleep(0.02)
    assert not paced.done()

    sent = channel.utterances["first"].sent_ms
    channel.on_message({"type": "playback", "utterance_id": "first",
                        "played_ms": int(sent * CALL_PACE_SHARE), "state": "playing"})
    await asyncio.wait_for(paced, 0.5)
