"""Trying a voice without giving it to her."""

import asyncio
import io
import time
import wave

import numpy as np
import pytest

from src.core.config import BrainConfig
from src.core.config_write import WriteRejected
from src.interfaces.base_interfaces import TTSInterface
from src.modules.tts.audition import Audition, tried

RATE = 24000


class Engine(TTSInterface):
    rates = (0.5, 2.0)

    def __init__(self, size=RATE, error=""):
        self.size, self.last_error = size, error
        self.heard, self.reloads, self.closed = [], 0, False

    async def generate_audio(self, text, prosody=None):
        self.heard.append((text, prosody))
        return np.full(self.size, 0.5, dtype=np.float32), RATE

    def reload_config(self, config):
        self.reloads += 1

    def close(self):
        self.closed = True


@pytest.fixture
def config(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    return BrainConfig()


def test_what_is_tried_never_reaches_her_own_settings(config):
    before = (config.tts_provider, dict(config.voice))
    after = tried(config, {"tts_provider": "kokoro", "voice": {"speed": 1.3, "backup": "piper"}})
    assert after.tts_provider == "kokoro" and after.voice["speed"] == 1.3
    assert (config.tts_provider, config.voice) == before


def test_a_failure_is_heard_as_one_and_not_covered_by_the_backup(config):
    config.voice = {**config.voice, "backup": "piper"}
    assert tried(config, {}).voice["backup"] == "off"


def test_only_how_she_sounds_can_be_tried(config):
    config.llm_provider = "groq"
    assert tried(config, {"llm_provider": "openai", "server": {"auth": "off"}}).llm_provider == "groq"


def test_a_stored_key_is_not_sent_to_an_address_being_tried(config):
    config.tts_compat_base_url, config.tts_compat_key = "http://mine/v1", "k-secret"
    after = tried(config, {"tts_compat_base_url": "http://elsewhere/v1"})
    assert not after.tts_compat_key
    assert config.tts_compat_key == "k-secret"


def test_a_value_that_could_not_be_saved_cannot_be_tried(config):
    with pytest.raises(WriteRejected):
        tried(config, {"voice": {"speed": "very"}})


def test_a_take_is_a_wav_with_the_line_in_it(config):
    engine = Engine()
    take = asyncio.run(Audition(lambda _: engine).take(config, "ciao", "happy"))
    with wave.open(io.BytesIO(take.wav)) as file:
        assert (file.getframerate(), file.getnframes()) == (RATE, RATE)
    assert take.seconds == 1.0
    text, prosody = engine.heard[0]
    assert text == "ciao" and prosody is not None


def test_the_engine_is_loaded_once_and_changed_only_with_the_provider(config):
    built = []

    def build(_):
        built.append(Engine())
        return built[-1]

    async def session():
        audition = Audition(build)
        config.tts_provider = "kokoro"
        await audition.take(config, "one")
        await audition.take(config, "two")
        config.tts_provider = "piper"
        await audition.take(config, "three")

    asyncio.run(session())
    assert len(built) == 2
    assert built[0].reloads == 1 and built[0].closed and not built[1].closed


def test_an_engine_nobody_is_trying_gives_its_memory_back(config):
    engine = Engine()
    asyncio.run(Audition(lambda _: engine, idle=0.02).take(config, "ciao"))
    deadline = time.monotonic() + 5
    while not engine.closed and time.monotonic() < deadline:
        time.sleep(0.01)
    assert engine.closed


def test_silence_says_why(config):
    with pytest.raises(RuntimeError, match="no credit"):
        asyncio.run(Audition(lambda _: Engine(0, "no credit")).take(config, "ciao"))
