"""The dashboard's account of where a call answer's time goes."""

from src.core.skills.voice.latency import VoiceTurn
from src.core.skills.voice.speed import WINDOW, Engine, summary


def turn(**stages: float) -> VoiceTurn:
    t = VoiceTurn(speaker="guest", started=0.0)
    now = 0.0
    for stage, ms in stages.items():
        now += ms / 1000.0
        t.mark(stage, now)
    return t


FAST = dict(heard=300, stt=200, gather=0, context=20, mind=650, tts=200, transport=10)
WHISPER_ON_CPU = Engine(stt_provider="faster_whisper", stt_model="small", stt_device="cpu",
                        gpu_whisper_here=True, llm_provider="openrouter",
                        model="deepseek/deepseek-v4-flash", openrouter_sort="latency",
                        tts_provider="edge")


def test_no_call_yet_is_nothing_to_say():
    assert summary([], WHISPER_ON_CPU) == {"turns": 0}


def test_a_fast_call_names_nothing_slow():
    said = summary([turn(**FAST) for _ in range(3)], WHISPER_ON_CPU)

    assert said["turns"] == 3
    assert said["first_sound_ms"] == 1380
    assert said["slow"] == []
    assert [s["stage"] for s in said["stages"]] == list(FAST)


def test_small_whisper_on_the_cpu_of_a_mac_with_a_gpu_is_told_the_model_that_hears_better_there():
    said = summary([turn(**{**FAST, "stt": 1150})], WHISPER_ON_CPU)

    assert [s["stage"] for s in said["slow"]] == ["stt"]
    assert "large-v3-turbo" in said["slow"][0]["advice"]


def test_a_model_the_gpu_hears_as_well_is_told_to_move_there():
    engine = Engine(stt_provider="faster_whisper", stt_model="large-v3-turbo", stt_device="cpu",
                    gpu_whisper_here=True)
    said = summary([turn(**{**FAST, "stt": 2400})], engine)

    assert "Apple GPU" in said["slow"][0]["advice"]


def test_a_slow_model_with_reasoning_on_says_to_turn_it_off():
    engine = Engine(llm_provider="openrouter", model="m", reasoning="medium",
                    openrouter_sort="latency", tts_provider="edge")
    said = summary([turn(**{**FAST, "mind": 2400})], engine)

    assert said["slow"][0]["stage"] == "mind"
    assert "off" in said["slow"][0]["advice"]


def test_openrouter_picking_by_price_is_named():
    engine = Engine(llm_provider="openrouter", model="m", openrouter_sort="price")
    said = summary([turn(**{**FAST, "mind": 1600})], engine)

    assert "Latency" in said["slow"][0]["advice"]


def test_a_slow_voice_is_blamed_on_the_service_not_the_machine():
    said = summary([turn(**{**FAST, "tts": 1100})], WHISPER_ON_CPU)

    assert said["slow"][0]["stage"] == "tts"
    assert "service" in said["slow"][0]["advice"]


def test_the_median_is_read_so_one_bad_turn_does_not_condemn_a_provider():
    turns = [turn(**FAST), turn(**FAST), turn(**{**FAST, "tts": 3000})]

    assert summary(turns, WHISPER_ON_CPU)["slow"] == []


def test_only_the_latest_turns_count():
    old = [turn(**{**FAST, "stt": 2000}) for _ in range(WINDOW)]
    new = [turn(**FAST) for _ in range(WINDOW)]

    assert summary(old + new, WHISPER_ON_CPU)["slow"] == []


def test_the_home_screen_gets_the_calls_speed(monkeypatch):
    from types import SimpleNamespace

    from src.core.skills.voice.latency import VoiceLatency
    from src.modules.STT import mlx_engine
    from src.web.routers.status import overview
    from tests.test_overview_dream import brain

    her = brain()
    latency = VoiceLatency()
    latency.recent.append(turn(**{**FAST, "stt": 1150}))
    voice = SimpleNamespace(latency=latency)
    her.skill_registry = SimpleNamespace(
        get=lambda name: voice if name == "voice:discord" else None, toggleable=lambda: [])
    her.config.stt_provider, her.config.stt_model = "faster_whisper", "small"
    her.config.models = {"reasoning": "off", "openrouter_sort": "latency"}
    her.stt = SimpleNamespace(status=lambda: {"model": "small", "device": "cpu"})
    monkeypatch.setattr(mlx_engine, "available", lambda: True)

    speed = overview(her)["call_speed"]

    assert speed["turns"] == 1
    assert [s["stage"] for s in speed["slow"]] == ["stt"]
    assert "large-v3-turbo" in speed["slow"][0]["advice"]


def test_no_call_skill_is_no_call_speed():
    from src.web.routers.status import overview
    from tests.test_overview_dream import brain

    assert overview(brain())["call_speed"] == {"turns": 0}
