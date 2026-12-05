"""Local whisper on the gpu of an Apple Silicon Mac.

The device is chosen by `auto` the way cuda is; everything else about local
whisper (the model asked for, the language memory, the fall back to the cpu)
stays the engine's own. Nothing here loads a model or touches the network.
"""

import sys
import wave

import numpy as np
import pytest

from src.core.config import BrainConfig
from src.modules.STT import faster_whisper_stt as stt_module
from src.modules.STT import mlx_engine
from src.modules.STT.faster_whisper_stt import FasterWhisperSTT, weights_downloader


def config(tmp_path, monkeypatch, **overrides) -> BrainConfig:
    monkeypatch.chdir(tmp_path)
    settings = BrainConfig()
    for key, value in overrides.items():
        setattr(settings, key, value)
    return settings


@pytest.fixture
def gpu(monkeypatch):
    """A mac whose gpu can run whisper, and a record of the models built on it."""
    monkeypatch.delenv("BEA_PERF", raising=False)
    monkeypatch.setattr(mlx_engine, "available", lambda: True)
    monkeypatch.setattr(stt_module, "_cuda_count", lambda: 0)
    built = []

    class FakeMlxModel:
        def __init__(self, model, download_root=None):
            built.append({"model": model, "download_root": download_root})

        def transcribe(self, audio, language=None, temperature=0.0, vad_filter=False, **kwargs):
            built.append({"transcribed": len(audio), "language": language, "vad": vad_filter})
            return [mlx_engine.Segment(" ciao")], mlx_engine.Info(language=language or "it")

    monkeypatch.setattr(mlx_engine, "MlxWhisperModel", FakeMlxModel)
    # nothing is downloaded: the weights count as already there
    monkeypatch.setattr(mlx_engine, "download", lambda *a, **k: "/weights")
    return built


def test_auto_means_the_gpu_when_the_mac_has_one(tmp_path, monkeypatch, gpu):
    stt = FasterWhisperSTT(config(tmp_path, monkeypatch, stt_model="large-v3-turbo"))

    assert (stt.device, stt.compute_type) == ("mlx", "float16")
    assert gpu[0] == {"model": "large-v3-turbo", "download_root": "data/models/whisper"}


def test_auto_leaves_a_model_that_hears_worse_on_the_gpu_on_the_cpu(tmp_path, monkeypatch, gpu):
    """No beam search there: small on the gpu misheard what small on the cpu did not."""
    for model in ("tiny", "base", "small"):
        settings = config(tmp_path, monkeypatch, stt_model=model)
        assert stt_module._resolve_device(settings)[0] == "cpu", model


def test_the_gpu_asked_for_by_hand_runs_a_small_model_too(tmp_path, monkeypatch, gpu):
    settings = config(tmp_path, monkeypatch, stt_model="small", faster_whisper_device="mlx")

    assert stt_module._resolve_device(settings) == ("mlx", "float16")


def test_the_model_asked_for_is_the_one_the_gpu_runs(tmp_path, monkeypatch, gpu):
    FasterWhisperSTT(config(tmp_path, monkeypatch, stt_model="openai/whisper-large-v3-turbo"))

    assert gpu[0]["model"] == "large-v3-turbo"


def test_cuda_still_wins_where_there_is_one(tmp_path, monkeypatch, gpu):
    monkeypatch.setattr(stt_module, "_cuda_count", lambda: 1)
    import faster_whisper

    class FakeModel:
        def __init__(self, *a, **k):
            pass

        def transcribe(self, *a, **k):
            return [], None

    monkeypatch.setattr(faster_whisper, "WhisperModel", FakeModel)
    stt = FasterWhisperSTT(config(tmp_path, monkeypatch))

    assert stt.device == "cuda"


def test_a_chosen_cpu_precision_keeps_the_cpu(tmp_path, monkeypatch, gpu):
    """int8 to save memory is a ctranslate2 choice: the gpu cannot honour it."""
    settings = config(tmp_path, monkeypatch, faster_whisper_compute_type="int8")

    assert stt_module._resolve_device(settings) == ("cpu", "int8")


def test_a_model_with_no_gpu_weights_runs_on_the_cpu(tmp_path, monkeypatch, gpu):
    settings = config(tmp_path, monkeypatch, stt_model="someone/whisper-italian-ct2")

    assert stt_module._resolve_device(settings)[0] == "cpu"


def test_the_gpu_asked_for_where_there_is_none_is_the_cpu_and_says_so(tmp_path, monkeypatch, caplog):
    monkeypatch.delenv("BEA_PERF", raising=False)
    monkeypatch.setattr(mlx_engine, "available", lambda: False)
    settings = config(tmp_path, monkeypatch, faster_whisper_device="mlx")

    with caplog.at_level("WARNING", logger="bea.stt.faster_whisper"):
        device, _ = stt_module._resolve_device(settings)

    assert device == "cpu"
    assert "gpu" in caplog.text


def test_perf_off_never_picks_the_gpu(tmp_path, monkeypatch, gpu):
    monkeypatch.setenv("BEA_PERF", "off")

    assert stt_module._resolve_device(config(tmp_path, monkeypatch))[0] == "auto"


def test_a_turn_on_the_gpu_is_heard_like_one_on_the_cpu(tmp_path, monkeypatch, gpu):
    stt = FasterWhisperSTT(config(tmp_path, monkeypatch, stt_language="it",
                                  faster_whisper_device="mlx"))
    clip = tmp_path / "turn.wav"
    with wave.open(str(clip), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(np.zeros(16000, dtype="<i2").tobytes())

    assert stt.transcribe(str(clip)) == "ciao"
    assert gpu[-1] == {"transcribed": 16000, "language": "it", "vad": True}


def test_a_gpu_that_will_not_build_falls_back_to_the_cpu(tmp_path, monkeypatch, gpu):
    def broken(model, download_root=None):
        raise RuntimeError("metal said no")

    monkeypatch.setattr(mlx_engine, "MlxWhisperModel", broken)
    import faster_whisper

    class FakeModel:
        def __init__(self, *a, **k):
            pass

        def transcribe(self, *a, **k):
            return [], None

    monkeypatch.setattr(faster_whisper, "WhisperModel", FakeModel)
    stt = FasterWhisperSTT(config(tmp_path, monkeypatch, stt_model="large-v3-turbo"))

    assert stt.model is not None and stt.device == "cpu"


def test_the_gpu_weights_are_fetched_by_their_own_downloader():
    assert weights_downloader("mlx") is mlx_engine.download
    assert weights_downloader("cpu") is None


def test_every_model_the_wizard_offers_has_gpu_weights():
    for model in stt_module.WEIGHTS_MB:
        assert mlx_engine.repo_for(model), model


# --- the engine ----------------------------------------------------------------------


def test_silence_is_not_sent_to_the_gpu(monkeypatch):
    model = object.__new__(mlx_engine.MlxWhisperModel)
    monkeypatch.setattr(mlx_engine, "_speech_only", lambda audio: np.zeros(10, dtype=np.float32))
    monkeypatch.setitem(sys.modules, "mlx_whisper", None)

    segments, info = model.transcribe(np.zeros(16000, dtype=np.float32), language="it",
                                      vad_filter=True)

    assert list(segments) == [] and info.language == "it"


def test_the_engine_answers_like_faster_whisper(monkeypatch):
    calls = []

    class FakeMlxWhisper:
        @staticmethod
        def transcribe(audio, **kwargs):
            calls.append(kwargs)
            return {"text": " uno due", "language": "it",
                    "segments": [{"text": " uno"}, {"text": " due"}]}

    import threading
    model = object.__new__(mlx_engine.MlxWhisperModel)
    model.path, model._lock = "/weights", threading.Lock()
    monkeypatch.setitem(sys.modules, "mlx_whisper", FakeMlxWhisper)

    segments, info = model.transcribe(np.zeros(16000, dtype=np.float32), language=None,
                                      temperature=(0.0, 0.2), vad_filter=False)

    assert "".join(s.text for s in segments) == " uno due"
    assert info.language == "it" and info.language_probability == 1.0
    assert calls[0]["path_or_hf_repo"] == "/weights"
    assert calls[0]["temperature"] == (0.0, 0.2)


@pytest.mark.skipif(not (sys.platform == "darwin"), reason="mlx only exists on macs")
def test_mlx_whisper_still_imports_where_it_is_installed():
    """It declares torch but must not need it to transcribe: an upgrade that did would show here."""
    pytest.importorskip("mlx.core")
    import importlib

    module = importlib.import_module("mlx_whisper")
    assert callable(module.transcribe)
