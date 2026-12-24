"""The voice engines are options; the language policy is one thing above them.

Each engine used to carry its own idea of a language — EdgeTTS inferred one
from the voice id, Kokoro had a separate `kokoro_lang` nobody kept in step,
Orpheus had none — so switching engine threw the language away and nothing
could answer "can this setup say this".
"""

from src.core.config import BrainConfig
from src.modules.tts import providers
from src.modules.tts.factory import BUILDERS, backend_name, kokoro_language


def config(**overrides) -> BrainConfig:
    settings = BrainConfig()
    for key, value in overrides.items():
        setattr(settings, key, value)
    return settings


# --- the table is the truth -------------------------------------------------


def test_every_engine_has_a_builder_and_every_builder_an_engine():
    """A row without a builder is a menu entry that explodes when picked."""
    assert set(providers.PROVIDERS) == set(BUILDERS)


def test_every_engine_names_a_real_config_field():
    settings = BrainConfig()
    for provider in providers.PROVIDERS.values():
        assert hasattr(settings, provider.voice_field), provider.id
        if provider.language_field:
            assert hasattr(settings, provider.language_field), provider.id
        if provider.key_field:
            assert hasattr(settings, provider.key_field), provider.id


def test_every_voice_declares_a_language_we_know():
    from src.core.language import LANGUAGES
    for provider in providers.PROVIDERS.values():
        for voice in provider.voices:
            if provider.multilingual:
                # the line decides, so the engine says what it can and not the voice
                assert voice.language == providers.AUTO, f"{provider.id}/{voice.id}"
            else:
                assert voice.language in LANGUAGES, f"{provider.id}/{voice.id}"
        assert set(provider.multilingual) <= set(LANGUAGES), provider.id


# --- what an engine can say -------------------------------------------------


def test_edge_speaks_the_three_that_matter():
    edge = providers.PROVIDERS["edge"]
    for code in ("en", "it", "ja"):
        assert providers.speaks(edge, code)


def test_kokoro_offers_only_the_languages_it_was_heard_to_say():
    """The pack has Japanese and Chinese voices too, and espeak cannot read for them."""
    kokoro = providers.PROVIDERS["kokoro"]
    assert set(providers.languages(kokoro)) == {"en", "it", "es", "fr", "pt"}
    assert not providers.speaks(kokoro, "ja")
    assert not providers.speaks(kokoro, "zh")


def test_every_voice_of_the_old_kokoro_pack_is_still_there():
    """Nobody's configured voice may disappear with the move to v1.0."""
    ids = {v.id for v in providers.PROVIDERS["kokoro"].voices}
    assert {"af_bella", "af_nicole", "af_sarah", "af_sky", "am_adam", "am_michael",
            "bf_emma", "bf_isabella", "bm_george", "bm_lewis"} <= ids


def test_orpheus_is_honest_about_being_english_only():
    assert providers.languages(providers.PROVIDERS["orpheus"]) == ("en",)


def test_an_unset_language_rules_nothing_out():
    for provider in providers.PROVIDERS.values():
        assert providers.speaks(provider, "auto")
        assert providers.speaks(provider, "")


def test_the_wizard_is_offered_only_engines_that_can_speak_it():
    assert {p.id for p in providers.for_language("it")} == set(providers.PROVIDERS) - {"orpheus"}
    assert {p.id for p in providers.for_language("ja")} == \
        set(providers.PROVIDERS) - {"orpheus", "kokoro", "piper"}
    assert {p.id for p in providers.for_language("en")} == set(providers.PROVIDERS)
    assert {p.id for p in providers.for_language("auto")} == set(providers.PROVIDERS)


# --- reading a voice --------------------------------------------------------


def test_a_listed_voice_reports_its_language():
    edge = providers.PROVIDERS["edge"]
    assert providers.language_of(edge, "it-IT-IsabellaNeural") == "it"
    assert providers.language_of(edge, "ja-JP-NanamiNeural") == "ja"


def test_an_unlisted_edge_voice_still_answers_from_its_own_locale():
    """EdgeTTS has thousands; a pasted id must not become a mystery."""
    edge = providers.PROVIDERS["edge"]
    assert providers.language_of(edge, "it-IT-GiuseppeMultilingualNeural") == "it"


def test_a_closed_catalogue_does_not_invent_a_language():
    kokoro = providers.PROVIDERS["kokoro"]
    assert providers.language_of(kokoro, "made_up") == providers.AUTO


# --- what a config means ----------------------------------------------------


def test_the_configured_voice_is_the_one_that_gets_used():
    assert providers.voice_for(config(tts_voice="ja-JP-KeitaNeural")).id == \
        "ja-JP-KeitaNeural"


def test_a_chosen_voice_is_never_swapped_for_the_language():
    """An owner who set an Italian voice under `language: en` meant it."""
    settings = config(language="en", tts_voice="it-IT-IsabellaNeural")
    assert providers.voice_for(settings).id == "it-IT-IsabellaNeural"


def test_an_empty_voice_falls_back_to_one_that_speaks_the_language():
    assert providers.voice_for(config(language="ja", tts_voice="")).id == \
        "ja-JP-NanamiNeural"


def test_an_unknown_engine_is_built_as_the_default_one():
    assert backend_name(config(tts_provider="nonsense")) == providers.DEFAULT_PROVIDER
    assert providers.for_config(config(tts_provider="nonsense")).id == "edge"


# --- moving a setup to a language -------------------------------------------


def test_a_plan_names_the_voice_the_language_needs():
    settings = config(tts_provider="edge", tts_voice="en-US-AvaNeural")
    assert providers.plan_for_language(settings, "it") == \
        {"tts_voice": "it-IT-IsabellaNeural"}


def test_a_plan_leaves_a_voice_that_already_speaks_it_alone():
    settings = config(tts_provider="edge", tts_voice="it-IT-DiegoNeural")
    assert providers.plan_for_language(settings, "it") == {}


def test_a_plan_for_an_engine_that_cannot_speak_it_changes_nothing():
    settings = config(tts_provider="kokoro", kokoro_voice="af_bella")
    assert providers.plan_for_language(settings, "ja") == {}


def test_a_plan_also_moves_the_phonemiser_for_engines_that_have_one():
    """A `kokoro_lang` left behind by an earlier language has to come back."""
    settings = config(tts_provider="kokoro", kokoro_voice="af_bella",
                      kokoro_lang="ja")
    assert providers.plan_for_language(settings, "en")["kokoro_lang"] == "en-us"


# --- kokoro's phonemiser ----------------------------------------------------


def test_kokoro_phonemises_in_the_language_of_its_voice():
    """`af_bella` is English whatever a stale `kokoro_lang` says."""
    settings = config(tts_provider="kokoro", kokoro_voice="af_bella",
                      kokoro_lang="ja")
    assert kokoro_language(settings) == "en-us"


def test_kokoro_falls_back_to_the_configured_language():
    settings = config(tts_provider="kokoro", kokoro_voice="", language="en")
    assert kokoro_language(settings) == "en-us"


def test_kokoro_keeps_a_voice_it_has_rather_than_phonemising_a_language_it_cannot_say():
    """An English voice read with a Japanese phonemiser is noise, not Japanese.

    The honest answer is the voice it actually has, plus the warning that says
    out loud she will not be answering in Japanese with this engine.
    """
    settings = config(tts_provider="kokoro", kokoro_voice="", language="ja")
    assert kokoro_language(settings) == "en-us"
    assert providers.warnings(settings)


def test_espeaks_own_spelling_is_used_rather_than_ours():
    kokoro = providers.PROVIDERS["kokoro"]
    assert providers.engine_language(kokoro, "en") == "en-us"
    assert providers.engine_language(kokoro, "pt") == "pt-br"


def test_a_british_voice_is_read_with_british_phonemes():
    settings = config(tts_provider="kokoro", kokoro_voice="bf_emma")
    assert kokoro_language(settings) == "en-gb"


def test_an_italian_kokoro_voice_is_read_in_italian():
    """Whatever language she opens in, the voice says how it is to be read."""
    settings = config(tts_provider="kokoro", kokoro_voice="if_sara", language="en")
    assert kokoro_language(settings) == "it"


# --- what it says is wrong --------------------------------------------------


def test_an_engine_that_cannot_speak_the_language_is_called_out():
    warnings = providers.warnings(config(tts_provider="kokoro", language="ja"))
    assert any("Kokoro" in w and "silent" in w for w in warnings)


def test_a_voice_in_the_wrong_language_is_called_out():
    warnings = providers.warnings(
        config(tts_provider="edge", language="ja", tts_voice="en-US-AvaNeural"))
    assert any("en-US-AvaNeural" in w for w in warnings)


def test_a_matching_setup_says_nothing():
    assert providers.warnings(
        config(tts_provider="edge", language="ja",
               tts_voice="ja-JP-NanamiNeural")) == ()


def test_detection_never_complains_about_a_mismatch():
    """Nothing has been asked for, so nothing can be wrong yet."""
    assert providers.warnings(
        config(tts_provider="kokoro", language="auto", kokoro_voice="af_bella")) == ()


def test_a_missing_key_is_named():
    warnings = providers.warnings(
        config(tts_provider="orpheus", orpheus_key=None, orpheus_voice="zoe"))
    assert any("orpheus_key" in w for w in warnings)


# --- kokoro's files ---------------------------------------------------------


def test_a_config_from_the_old_kokoro_is_read_as_the_new_one():
    """The library cannot open the v0.19 files: naming them would leave her mute."""
    from src.modules.tts.kokoro_tts_wrapper import (
        MODEL,
        VOICES,
        normalize_model_file,
        normalize_voices_file,
    )

    assert normalize_model_file("kokoro-v0_19.onnx") == MODEL
    assert normalize_model_file("C:\\bea\\Kokoro-v0_19.onnx") == f"C:\\bea\\{MODEL}"
    for old in ("voices.json", "voices.bin", ""):
        assert normalize_voices_file(old) == VOICES
    assert normalize_voices_file("data/models/voices.json") == f"data/models/{VOICES}"


def test_files_of_somebodys_own_are_left_alone():
    from src.modules.tts.kokoro_tts_wrapper import normalize_model_file, normalize_voices_file

    assert normalize_model_file("/somewhere/mine.onnx") == "/somewhere/mine.onnx"
    assert normalize_voices_file("/somewhere/mine.bin") == "/somewhere/mine.bin"


def test_a_fresh_config_asks_for_the_files_the_engine_downloads():
    from src.modules.tts.kokoro_tts_wrapper import MODEL, VOICES

    assert (BrainConfig().kokoro_model, BrainConfig().kokoro_voices_file) == (MODEL, VOICES)


def test_each_file_is_fetched_under_its_own_name(monkeypatch, tmp_path):
    """The url used to be a constant, so every path got `voices.bin` content."""
    from src.modules.tts import kokoro_tts_wrapper

    asked = []
    monkeypatch.setattr(kokoro_tts_wrapper.KokoroTTSWrapper, "_download_file",
                        lambda self, url, filename: asked.append((url, filename)))
    monkeypatch.setattr(kokoro_tts_wrapper.KokoroTTSWrapper, "_initialize_model",
                        lambda self: None)

    kokoro_tts_wrapper.KokoroTTSWrapper(model_path="kokoro-v1.0.onnx",
                                        voices_path="voices-v1.0.bin")

    assert [url.rsplit("/", 1)[-1] for url, _ in asked] == \
        ["kokoro-v1.0.onnx", "voices-v1.0.bin"]


def test_a_download_that_dies_half_way_leaves_nothing_behind(monkeypatch, tmp_path):
    """A truncated file passed `os.path.exists` and was never fetched again."""
    import pytest
    import requests

    from src.modules.tts import kokoro_tts_wrapper

    target = tmp_path / "voices-v1.0.bin"

    class Dying:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def raise_for_status(self):
            pass

        def iter_content(self, chunk_size=None):
            yield b"half a file"
            raise OSError("connection reset")

    monkeypatch.setattr(requests, "get", lambda *a, **k: Dying())
    wrapper = kokoro_tts_wrapper.KokoroTTSWrapper.__new__(
        kokoro_tts_wrapper.KokoroTTSWrapper)

    with pytest.raises(OSError):
        wrapper._download_file("https://example/voices-v1.0.bin", str(target))

    assert not target.exists()
    assert not (tmp_path / "voices-v1.0.bin.part").exists()


def test_an_error_page_saved_as_the_voice_pack_is_thrown_away(tmp_path):
    """It passes `os.path.exists` for ever and leaves her mute."""
    from src.modules.tts.kokoro_tts_wrapper import discard_unreadable_voices

    target = tmp_path / "voices-v1.0.bin"
    target.write_bytes(b"<html>404</html>")

    discard_unreadable_voices(str(target))

    assert not target.exists()


def test_a_voice_pack_that_reads_is_kept(tmp_path):
    """Downloading it again is not free."""
    from src.modules.tts.kokoro_tts_wrapper import discard_unreadable_voices

    target = tmp_path / "voices-v1.0.bin"
    target.write_bytes(b"PK\x03\x04 the rest of it")

    discard_unreadable_voices(str(target))

    assert target.exists()


def test_an_empty_voice_pack_is_thrown_away_too(tmp_path):
    """A download killed before the `.part` rename existed left one of these."""
    from src.modules.tts.kokoro_tts_wrapper import discard_unreadable_voices

    target = tmp_path / "voices-v1.0.bin"
    target.write_bytes(b"")

    discard_unreadable_voices(str(target))

    assert not target.exists()


def test_a_pack_of_somebodys_own_is_never_deleted(tmp_path):
    """Only the file this engine downloaded is its to remove."""
    from src.modules.tts.kokoro_tts_wrapper import discard_unreadable_voices

    target = tmp_path / "mine.bin"
    target.write_bytes(b"\x08\x07onnx")

    discard_unreadable_voices(str(target))

    assert target.exists()


def test_a_corrupt_pack_is_fetched_again_on_startup(monkeypatch, tmp_path):
    """The whole point: the engine has to recover without anyone deleting a file."""
    from src.modules.tts import kokoro_tts_wrapper

    target = tmp_path / "voices-v1.0.bin"
    target.write_bytes(b"<html>404</html>")

    asked = []
    monkeypatch.setattr(kokoro_tts_wrapper.KokoroTTSWrapper, "_download_file",
                        lambda self, url, filename: asked.append(filename))
    monkeypatch.setattr(kokoro_tts_wrapper.KokoroTTSWrapper, "_initialize_model",
                        lambda self: None)

    kokoro_tts_wrapper.KokoroTTSWrapper(model_path=str(tmp_path / "kokoro-v1.0.onnx"),
                                        voices_path=str(target))

    assert not target.exists()
    assert str(target) in asked


async def test_a_piece_with_nothing_to_pronounce_is_silence_not_a_crash():
    """`...` has no phonemes, and the library raises on it."""
    from src.modules.tts.kokoro_tts_wrapper import KokoroTTSWrapper

    class Nothing:
        def create(self, *args):
            raise ValueError("produced no phonemes")

    engine = KokoroTTSWrapper.__new__(KokoroTTSWrapper)
    engine.kokoro, engine.voice, engine.speed, engine.lang = Nothing(), "af_bella", 1.0, "en-us"
    samples, rate = await engine.generate_audio("...")
    assert len(samples) == 0 and rate == 24000


async def test_a_mood_cannot_push_kokoro_past_the_speed_it_accepts():
    from types import SimpleNamespace

    import numpy as np

    from src.modules.tts.kokoro_tts_wrapper import KokoroTTSWrapper

    asked = []

    class Speaking:
        def create(self, text, voice, speed, lang):
            asked.append(speed)
            return np.zeros(10, dtype=np.float32), 24000

    engine = KokoroTTSWrapper.__new__(KokoroTTSWrapper)
    engine.kokoro, engine.voice, engine.speed, engine.lang = Speaking(), "af_bella", 1.9, "en-us"
    await engine.generate_audio("hi", SimpleNamespace(rate=1.2, volume=1.0))
    assert asked == [2.0]
