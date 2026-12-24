import asyncio
import copy
import os
import threading
import time
from typing import Optional

import numpy as np
import requests
from kokoro_onnx import Kokoro
from kokoro_onnx.session import resolve_providers

from src.core.ahead import in_hand
from src.core.perf import perf_enabled, physical_cores
from src.interfaces.base_interfaces import TTSInterface
from src.modules.tts import blend
from src.utils.logger import get_logger
from src.utils.onnx_graph import short_spectra
from src.utils.onnx_model import session

logger = get_logger("bea.tts.kokoro")

# every file this engine needs lives in the same release, under its own name,
# so the url is the name rather than a second thing to keep in step
RELEASE = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0"

# half precision: the same speech as the full model at half the download, and
# the fastest of the three on a cpu that has the instructions for it
MODEL = "kokoro-v1.0.fp16.onnx"
VOICES = "voices-v1.0.bin"

# the files of the english-only v0.19 pack, which this library no longer reads.
# A config.json written before v1.0 still names them; every voice in that pack
# is in this one under the same id, so reading them as the new pair changes
# nothing she was asked for
LEGACY_MODELS = ("kokoro-v0_19.onnx", "kokoro-v0_19.int8.onnx", "kokoro-v0_19.fp16.onnx")
LEGACY_VOICES = ("voices.json", "voices.bin")

SAMPLE_RATE = 24000
# what the library accepts; anything outside raises instead of speaking
MIN_SPEED, MAX_SPEED = 0.5, 2.0

# where a model file named without a folder is kept
MODELS_DIR = "data/models"


def _split(path: str) -> tuple[str, str]:
    """(folder with its separator, name), whichever separator the config used."""
    cut = max(path.rfind("/"), path.rfind("\\")) + 1
    return path[:cut], path[cut:]


def normalize_model_file(path: str) -> str:
    """The model, or the v1.0 one when the config still names the v0.19 one."""
    path = (path or "").strip() or MODEL
    folder, name = _split(path)
    # the filesystems of macos and windows do not tell `Voices.bin` from
    # `voices.bin`, so names are matched the same way here
    if name.lower() not in LEGACY_MODELS:
        return path
    logger.warning(f"{name} is the old english-only Kokoro; using {MODEL} instead.")
    return folder + MODEL


def normalize_voices_file(path: str) -> str:
    """The voice pack, under a name the library can actually read."""
    path = (path or "").strip() or VOICES
    folder, name = _split(path)
    if name.lower() not in LEGACY_VOICES and not name.lower().endswith(".json"):
        return path
    logger.warning(f"{name} is not a voice pack this Kokoro can read; using {VOICES} instead.")
    return folder + VOICES


def placed(path: str) -> str:
    """`path`, or its place under data/ when it is a bare name nothing holds yet.

    An install that already downloaded the files beside the engine keeps them.
    """
    if os.path.dirname(path) or os.path.exists(path):
        return path
    return f"{MODELS_DIR}/{path}"


def discard_unreadable_voices(path: str) -> None:
    """Delete a downloaded voice pack that is not one.

    An error page or a truncated file saved under the right name passes
    `os.path.exists` forever, and she stays mute. The pack is a zip of numpy
    arrays, so its first two bytes tell. Only a file with the pack's own name
    is touched: anything else is somebody's own.
    """
    if _split(path)[1].lower() != VOICES or not os.path.exists(path):
        return
    try:
        with open(path, "rb") as f:
            head = f.read(2)
    except OSError as e:
        logger.warning(f"could not read {path}: {e}")
        return
    if head == b"PK":
        return
    logger.warning(f"{path} is not a voice pack; removing it so it can be fetched again.")
    try:
        os.remove(path)
    except OSError as e:
        logger.error(f"could not remove {path}: {e}")


# with this many cores or fewer, half of them could not keep up with her
FEW_CORES = 3
# seconds a piece made at ease must be ready before it is missed
SLACK_S = 0.3
# seconds of work for one of speech on half the cores, and of speech for one letter,
# until she has made some of her own
AT_EASE = 0.4
A_LETTER = 0.075


def _load(model_path: str, voices_path: str) -> Kokoro:
    # a build for a graphics card loads the original, the way the library does it
    if resolve_providers() != ["CPUExecutionProvider"]:
        return Kokoro(model_path, voices_path)
    return Kokoro.from_session(_session(model_path, physical_cores()), voices_path)


def _session(model_path: str, threads: int):
    return session(model_path, threads, rewrite=short_spectra,
                   # it turns a third of the convolutions the slow way round
                   without=("NhwcTransformer",))


class KokoroTTSWrapper(TTSInterface):
    rates = (MIN_SPEED, MAX_SPEED)

    # the same model on half the cores, for what nobody is waiting for yet
    _easy: Optional[Kokoro] = None
    _easing = False
    _work, _letter = AT_EASE, A_LETTER

    def __init__(self, model_path: str, voices_path: str, voice: str = "af_bella", speed: float = 1.0, lang: str = "en-us"):
        self.model_path = placed(normalize_model_file(model_path))
        self.voices_path = placed(normalize_voices_file(voices_path))
        self.voice = voice
        self.speed = speed
        self.lang = lang
        self.kokoro = None
        self._blended: Optional[tuple[str, np.ndarray]] = None

        self._ensure_models_exist()
        self._initialize_model()

    def _ensure_models_exist(self):
        """Downloads model files if they are missing."""
        discard_unreadable_voices(self.voices_path)
        for path in (self.model_path, self.voices_path):
            # split on both separators so posix and windows behave the same
            name = path.replace("\\", "/").split("/")[-1]
            self._download_file(f"{RELEASE}/{name}", path)

    def _download_file(self, url, filename):
        if os.path.exists(filename):
            return
        logger.info(f"downloading {filename}...")
        # written beside the target and moved into place: a download killed
        # half way used to leave a truncated file that `os.path.exists` then
        # accepted forever, which is the same silent muteness by another route
        partial = f"{filename}.part"
        os.makedirs(os.path.dirname(filename) or ".", exist_ok=True)
        try:
            with requests.get(url, stream=True) as r:
                r.raise_for_status()
                with open(partial, 'wb') as f:
                    for chunk in r.iter_content(chunk_size=8192):
                        f.write(chunk)
            os.replace(partial, filename)
            logger.info(f"{filename} downloaded!")
        except Exception as e:
            logger.error(f"error downloading {filename}: {e}")
            if os.path.exists(partial):
                os.remove(partial)
            raise

    def _initialize_model(self):
        try:
            logger.info(f"initializing with model={self.model_path}, voices={self.voices_path}")
            self.kokoro = _load(self.model_path, self.voices_path)
            logger.info("initialized successfully.")
        except Exception as e:
            logger.error(f"initialization failed: {e}")
            self.kokoro = None

    def _engine_for(self, text: str) -> Kokoro:
        """All the cores for a piece somebody waits for, half of them for one that has time."""
        assert self.kokoro is not None
        needed = SLACK_S + 1.25 * self._work * self._letter * len(text)
        if in_hand.get() < needed:
            # a machine that was busy is asked again little by little
            self._work += (AT_EASE - self._work) * 0.1
            return self.kokoro
        if self._easy is None:
            self._make_easy()
            return self.kokoro
        return self._easy

    def _make_easy(self) -> None:
        """Loads the second session aside: it is some 45 MB, and only long lines want it."""
        if self._easing or not perf_enabled() or physical_cores() <= FEW_CORES \
                or resolve_providers() != ["CPUExecutionProvider"]:
            return
        self._easing = True

        def load() -> None:
            try:
                easy = copy.copy(self.kokoro)
                assert easy is not None
                easy.sess = _session(self.model_path, min(4, physical_cores() // 2))
                self._easy = easy
            except Exception as e:
                logger.debug(f"every piece goes on taking all the cores: {e}")

        threading.Thread(target=load, daemon=True, name="kokoro-at-ease").start()

    def _learn(self, engine: Kokoro, letters: int, spoken: float, took: float) -> None:
        if spoken <= 0:
            return
        self._letter += (spoken / letters - self._letter) * 0.3
        if engine is self._easy:
            self._work += (took / spoken - self._work) * 0.5

    def _style(self):
        """What the library is handed: a voice id, or the vectors of a blend."""
        if not blend.is_blend(self.voice):
            return self.voice.partition(":")[0].strip()
        if self._blended is None or self._blended[0] != self.voice:
            assert self.kokoro is not None
            try:
                self._blended = (self.voice, blend.mix(self.voice, self.kokoro.get_voice_style))
            except (KeyError, AssertionError, ValueError) as e:
                logger.error(f"{self.voice!r} names a voice Kokoro does not have ({e}).")
                return blend.main_voice(self.voice)
        return self._blended[1]

    def reload_config(self, config) -> None:
        # the voice and the language it is phonemised in are one decision, and
        # it is made in `tts/providers.py` for every engine rather than here
        from src.modules.tts.factory import kokoro_language
        from src.modules.tts.providers import PROVIDERS, voice_for_provider

        chosen = voice_for_provider(config, PROVIDERS["kokoro"]).id
        if chosen and chosen != self.voice:
            logger.info(f"voice updated to {chosen}")
            self.voice = chosen

        if config.kokoro_speed != self.speed:
            logger.info(f"speed updated to {config.kokoro_speed}")
            self.speed = config.kokoro_speed

        lang = kokoro_language(config)
        if lang and lang != self.lang:
            logger.info(f"language updated to {lang}")
            self.lang = lang

    async def generate_audio(self, text: str, prosody=None) -> tuple[np.ndarray, int]:
        if not text or not self.kokoro:
            return np.zeros(0, dtype=np.float32), SAMPLE_RATE

        # rate is the only knob kokoro has; volume is applied to the samples, pitch is lost
        speed = self.speed if prosody is None else self.speed * prosody.rate
        speed = min(MAX_SPEED, max(MIN_SPEED, speed))

        style = self._style()

        # run generation in thread to avoid blocking loop
        loop = asyncio.get_running_loop()
        engine = self._engine_for(text)
        started = time.perf_counter()
        try:
            samples, sample_rate = await loop.run_in_executor(
                None,
                engine.create,
                text,
                style,
                speed,
                self.lang
            )
        except ValueError as e:
            # a piece with nothing to pronounce ("...", an emoji) is not a failure
            logger.debug(f"nothing to say in {text!r}: {e}")
            return np.zeros(0, dtype=np.float32), SAMPLE_RATE

        self._learn(engine, len(text), len(samples) / sample_rate, time.perf_counter() - started)

        # Ensure format
        if not isinstance(samples, np.ndarray):
            samples = np.array(samples, dtype=np.float32)
        if samples.dtype != np.float32:
            samples = samples.astype(np.float32)
        if prosody is not None and prosody.volume != 1.0:
            samples = np.clip(samples * prosody.volume, -1.0, 1.0).astype(np.float32)

        return samples, sample_rate
