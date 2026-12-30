"""The wizard writes the two files everything else depends on: it may not
clobber a hand-edited `.env`, and it may not leave a skill armed that the user
did not ask for."""

from pathlib import Path

import pytest

from src.core.config import BrainConfig
from src.modules.STT.faster_whisper_stt import fetch_weights, weights_here
from src.setup import wizard as setup_wizard
from src.setup.config_plan import apply_answers, env_updates
from src.setup.env_file import merge_env, parse_env
from src.setup.prefetch import embedder_here, embedder_mb, fetch_embedder
from src.setup.wizard import disk_size
from src.utils.huggingface import directory_bytes, download_hint, watched


def config(tmp_path, monkeypatch) -> BrainConfig:
    monkeypatch.chdir(tmp_path)
    return BrainConfig()


def base_answers(**overrides) -> dict:
    answers = {
        "llm_provider": "openrouter",
        "llm_key": "sk-or-live",
        "llm_model": "deepseek/deepseek-v4-flash",
        "skills": {},
    }
    answers.update(overrides)
    return answers


# --- .env ------------------------------------------------------------------


def test_parse_env_strips_quotes_and_ignores_comments():
    parsed = parse_env('# a note\nA="one"\nB=two\n\nexport C=\'three\'\n')
    assert parsed == {"A": "one", "B": "two", "C": "three"}


def test_merge_env_rewrites_a_key_where_it_already_sits():
    original = "# providers\nOPENROUTER_API_KEY=old\nOBS_PORT=4455\n"
    merged = merge_env(original, {"OPENROUTER_API_KEY": "new"})
    assert merged.splitlines() == ["# providers", "OPENROUTER_API_KEY=new", "OBS_PORT=4455"]


def test_merge_env_appends_keys_that_were_not_there():
    merged = merge_env("A=1\n", {"B": "2"})
    assert parse_env(merged) == {"A": "1", "B": "2"}


def test_merge_env_leaves_untouched_keys_alone():
    original = "DISCORD_TOKEN=hand-written\n"
    assert parse_env(merge_env(original, {"GROQ_API_KEY": "gsk"}))["DISCORD_TOKEN"] == "hand-written"


def test_merge_env_drops_empty_values_rather_than_blanking_a_key():
    merged = merge_env("GROQ_API_KEY=gsk-real\n", {"GROQ_API_KEY": ""})
    assert parse_env(merged)["GROQ_API_KEY"] == "gsk-real"


def test_merge_env_quotes_a_value_with_spaces():
    merged = merge_env("", {"OBS_PASSWORD": "two words"})
    assert parse_env(merged)["OBS_PASSWORD"] == "two words"


def test_merge_env_survives_a_round_trip_through_an_empty_file():
    merged = merge_env("", {"A": "1", "B": "2"})
    assert parse_env(merged) == {"A": "1", "B": "2"}


# --- config.json -----------------------------------------------------------


def test_apply_answers_sets_the_provider_and_its_own_model_field(tmp_path, monkeypatch):
    cfg = apply_answers(config(tmp_path, monkeypatch),
                        base_answers(llm_provider="groq", llm_model="openai/gpt-oss-120b"))
    assert cfg.llm_provider == "groq"
    assert cfg.groq_model == "openai/gpt-oss-120b"


def test_apply_answers_falls_back_to_a_known_model_when_none_is_given(tmp_path, monkeypatch):
    answers = base_answers()
    answers["llm_model"] = ""
    cfg = apply_answers(config(tmp_path, monkeypatch), answers)
    assert cfg.openrouter_model == "deepseek/deepseek-v4-flash"


def test_apply_answers_arms_only_the_chosen_skills(tmp_path, monkeypatch):
    cfg = config(tmp_path, monkeypatch)
    cfg.skills["minecraft"]["enabled"] = True  # left on by an earlier run
    cfg = apply_answers(cfg, base_answers(skills={"twitch": {"channel": "bea", "nick": "bea"}}))

    assert cfg.skills["twitch"]["enabled"] is True
    assert cfg.skills["twitch"]["channel"] == "bea"
    assert cfg.skills["minecraft"]["enabled"] is False
    assert cfg.skills["discord"]["enabled"] is False


def test_apply_answers_never_writes_a_skill_token_into_the_config(tmp_path, monkeypatch):
    cfg = apply_answers(config(tmp_path, monkeypatch),
                        base_answers(skills={"discord": {"token": "bot-token", "admin_id": "7"}}))
    assert "token" not in cfg.skills["discord"]
    assert cfg.skills["discord"]["admin_id"] == "7"


def test_apply_answers_leaves_obs_defaults_when_obs_was_declined(tmp_path, monkeypatch):
    cfg = apply_answers(config(tmp_path, monkeypatch), base_answers())
    assert cfg.obs_avatar_source == "BeaPNG"


def test_apply_answers_applies_obs_when_it_was_accepted(tmp_path, monkeypatch):
    cfg = apply_answers(config(tmp_path, monkeypatch),
                        base_answers(obs={"host": "10.0.0.2", "port": 4466,
                                          "avatar_source": "Avatar"}))
    assert (cfg.obs_host, cfg.obs_port, cfg.obs_avatar_source) == ("10.0.0.2", 4466, "Avatar")


# --- how she appears -------------------------------------------------------


def test_apply_answers_leaves_the_stage_alone_when_it_was_not_asked(tmp_path, monkeypatch):
    cfg = apply_answers(config(tmp_path, monkeypatch), base_answers())
    assert cfg.stage["avatar_backend"] == "png"
    assert cfg.stage["caption_backend"] == "obs"


def test_apply_answers_takes_the_two_choices_the_wizard_offers(tmp_path, monkeypatch):
    cfg = apply_answers(config(tmp_path, monkeypatch), base_answers(
        stage={"avatar_backend": "model", "caption_backend": "stage",
               "model_path": "data/models/bea.vrm"}))

    assert cfg.stage["avatar_backend"] == "model"
    assert cfg.stage["caption_backend"] == "stage"
    assert cfg.stage["model_path"] == "data/models/bea.vrm"


def test_the_wizard_never_has_to_ask_about_every_key_in_the_block(tmp_path, monkeypatch):
    """It asks two questions; the rest of the block keeps its defaults."""
    cfg = apply_answers(config(tmp_path, monkeypatch),
                        base_answers(stage={"avatar_backend": "vtube_studio"}))

    assert cfg.stage["avatar_backend"] == "vtube_studio"
    assert cfg.stage["lipsync_fps"] == 30
    assert cfg.stage["vts_mouth_param"] == "MouthOpen"


def ask_stage(monkeypatch, avatar: str, caption: str, connect_obs: bool = True):
    """Runs the wizard's stage question with the answers already decided."""
    from src.setup import wizard

    printed: list = []

    class Recorder:
        def print(self, *args, **kwargs):
            printed.append(" ".join(str(a) for a in args))

        def rule(self, *args, **kwargs):
            pass

    picked = iter([avatar, caption])
    monkeypatch.setattr(wizard, "_choose", lambda *a, **k: next(picked))
    monkeypatch.setattr(wizard, "_confirm", lambda *a, **k: connect_obs)
    monkeypatch.setattr(wizard.Prompt, "ask", lambda *a, **k: "whatever")
    monkeypatch.setattr(wizard.IntPrompt, "ask", lambda *a, **k: 4455)

    answers: dict = {}
    wizard._ask_stage(Recorder(), answers)
    return answers, "\n".join(printed)


def test_the_setup_explains_the_browser_source_even_when_obs_is_also_needed(monkeypatch):
    """Images in OBS with her words in the browser needs both, and used to get one.

    The two questions were an if/elif, so this pairing — the one the wizard
    itself offers by default — never heard about the page it depends on.
    """
    answers, printed = ask_stage(monkeypatch, "png", "stage")

    assert "obs" in answers, "the images still live in an OBS source"
    assert "/stage" in printed, "nothing told her where the caption is drawn"


def test_the_setup_explains_the_browser_source_after_declining_obs(monkeypatch):
    answers, printed = ask_stage(monkeypatch, "model", "obs", connect_obs=False)

    assert "obs" not in answers
    assert "/stage" in printed


def test_the_setup_leaves_obs_out_when_nothing_goes_through_it(monkeypatch):
    answers, printed = ask_stage(monkeypatch, "model", "stage")

    assert "obs" not in answers
    assert "WebSocket Server Settings" not in printed
    assert "/stage" in printed


def test_the_setup_asks_for_a_page_exactly_when_the_engine_needs_one():
    """The wizard's rule and the factories' must not drift apart."""
    from src.modules.avatar.factory import BUILDERS as AVATARS
    from src.modules.avatar.factory import NEEDS_PUBLISHER as AVATAR_NEEDS_PAGE
    from src.modules.caption.factory import BUILDERS as CAPTIONS
    from src.modules.caption.factory import NEEDS_PUBLISHER as CAPTION_NEEDS_PAGE
    from src.setup.wizard import needs_browser_source

    for avatar in AVATARS:
        for caption in CAPTIONS:
            needs_page = avatar in AVATAR_NEEDS_PAGE or caption in CAPTION_NEEDS_PAGE
            assert needs_browser_source(avatar, caption) is needs_page, (avatar, caption)


def test_every_backend_the_wizard_offers_is_one_the_engine_can_build():
    """A wizard that offers a name the factory has never heard of is a dead end."""
    from src.modules.avatar.factory import BUILDERS as AVATARS
    from src.modules.caption.factory import BUILDERS as CAPTIONS
    from src.modules.STT.factory import BUILDERS as TRANSCRIBERS
    from src.modules.STT.providers import PROVIDERS as OFFERED_TRANSCRIBERS
    from src.modules.tts import providers
    from src.modules.tts.factory import BUILDERS as VOICES
    from src.setup.wizard import AVATARS as OFFERED_AVATARS
    from src.setup.wizard import CAPTIONS as OFFERED_CAPTIONS

    assert {a[0] for a in OFFERED_AVATARS} <= set(AVATARS)
    assert {c[0] for c in OFFERED_CAPTIONS} <= set(CAPTIONS)
    assert set(OFFERED_TRANSCRIBERS) == set(TRANSCRIBERS)
    # the voice menu is derived from the engine table now, per language
    assert {p.id for p in providers.PROVIDERS.values()} <= set(VOICES)


def test_saved_config_carries_no_secret(tmp_path, monkeypatch):
    cfg = apply_answers(config(tmp_path, monkeypatch), base_answers())
    cfg.save_to_file()
    assert "sk-or-live" not in (tmp_path / "config.json").read_text(encoding="utf-8")


# --- the split between the two files ---------------------------------------


def test_env_updates_carries_the_llm_key_under_the_var_the_engine_reads():
    assert env_updates(base_answers())["OPENROUTER_API_KEY"] == "sk-or-live"


def test_env_updates_does_not_re_ask_for_a_key_the_mind_already_uses():
    updates = env_updates(base_answers(stt_provider="openrouter"))
    assert list(updates) == ["OPENROUTER_API_KEY"]


def test_env_updates_carries_a_separate_stt_key_when_the_provider_differs():
    updates = env_updates(base_answers(stt_provider="groq", stt_key="gsk-live"))
    assert updates["GROQ_API_KEY"] == "gsk-live"
    assert updates["OPENROUTER_API_KEY"] == "sk-or-live"


def test_a_local_transcriber_writes_no_secret_of_its_own():
    """It has no account, so nothing about it belongs in `.env`."""
    updates = env_updates(base_answers(stt_provider="faster_whisper", stt_model="small"))
    assert list(updates) == ["OPENROUTER_API_KEY"]


def test_the_chosen_whisper_size_lands_in_the_config():
    cfg = apply_answers(BrainConfig(), base_answers(stt_provider="faster_whisper",
                                                    stt_model="small"))
    assert (cfg.stt_provider, cfg.stt_model) == ("faster_whisper", "small")


def test_env_updates_carries_every_skill_token():
    updates = env_updates(base_answers(skills={
        "discord": {"token": "discord-token"},
        "telegram": {"token": "telegram-token"},
        "twitch": {"channel": "bea"},
    }))
    assert updates["DISCORD_TOKEN"] == "discord-token"
    assert updates["TELEGRAM_TOKEN"] == "telegram-token"
    assert "TWITCH_OAUTH_TOKEN" not in updates


# --- the models she downloads ----------------------------------------------


def writing(payload: bytes, name: str = "model.onnx"):
    """A download that puts a file where the real one would."""

    def download(model, root, local_files_only=False):
        path = Path(root) / name
        path.write_bytes(payload)
        return str(path)

    return download


def test_directory_bytes_counts_what_is_already_down(tmp_path):
    (tmp_path / "nested").mkdir()
    (tmp_path / "nested" / "model.bin").write_bytes(b"x" * 40)
    (tmp_path / "config.json").write_bytes(b"y" * 2)
    assert directory_bytes(str(tmp_path)) == 42


def test_directory_bytes_of_a_folder_that_is_not_there_is_zero(tmp_path):
    assert directory_bytes(str(tmp_path / "gone")) == 0


def test_progress_ignores_the_models_already_in_the_shared_cache(tmp_path):
    (tmp_path / "old-model.bin").write_bytes(b"x" * 500)
    seen = []

    def work():
        (tmp_path / "new-model.bin").write_bytes(b"y" * 30)

    assert watched(work, str(tmp_path), seen.append, tick=0.01) is None
    assert seen[-1] == 30


def test_a_finished_download_reports_no_error_and_leaves_the_weights(tmp_path):
    root = tmp_path / "whisper"
    assert fetch_weights("small", str(root), downloader=writing(b"weights"), tick=0) is None
    assert (root / "model.onnx").read_bytes() == b"weights"


def test_the_progress_of_a_download_is_reported(tmp_path):
    seen = []
    fetch_weights("small", str(tmp_path), downloader=writing(b"x" * 9), tick=0,
                  on_progress=seen.append)
    assert seen and seen[-1] == 9


def test_a_download_that_failed_comes_back_as_the_error(tmp_path):
    """Setup must survive it: the engine downloads them again on first use."""

    def explode(model, root, local_files_only=False):
        raise OSError("429 Too Many Requests")

    error = fetch_weights("small", str(tmp_path), downloader=explode, tick=0)
    assert isinstance(error, OSError)
    assert download_hint(error) is not None


def test_the_model_id_is_normalised_before_anything_is_fetched(tmp_path):
    """A hosted spelling left in config.json is not a repo huggingface serves."""
    asked = []

    def record(model, root, local_files_only=False):
        asked.append(model)

    fetch_weights("openai/whisper-large-v3-turbo", str(tmp_path), downloader=record, tick=0)
    assert asked == ["large-v3-turbo"]


def test_weights_already_on_disk_are_not_downloaded_again(tmp_path):
    def local_only(model, root, local_files_only=False):
        if not local_files_only:
            raise AssertionError("asked the network for something already here")
        return str(tmp_path)

    assert weights_here("small", str(tmp_path), downloader=local_only)


def test_weights_that_are_missing_are_reported_as_missing(tmp_path):
    def missing(model, root, local_files_only=False):
        raise OSError("not cached")

    assert not weights_here("small", str(tmp_path), downloader=missing)


def test_an_embedder_already_cached_is_not_fetched_again(tmp_path):
    """Her memory downloads one too, the first time she remembers anything."""
    assert not embedder_here(str(tmp_path))
    (tmp_path / "models--x").mkdir()
    (tmp_path / "models--x" / "model.onnx").write_bytes(b"onnx")
    assert embedder_here(str(tmp_path))


def test_an_embedder_that_will_not_load_is_a_warning_not_a_crash(tmp_path):
    def explode():
        raise RuntimeError("no wheel for this platform")

    assert isinstance(fetch_embedder(loader=explode, cache_dir=str(tmp_path), tick=0),
                      RuntimeError)


def test_the_embedder_size_comes_from_fastembeds_own_catalogue():
    """Hardcoding it here would mean a bar that lies after any model change."""
    assert 100 < embedder_mb(None) < 1000


def test_a_size_is_shown_in_the_unit_a_person_would_say_it_in():
    assert disk_size(75) == "~75 MB"
    assert disk_size(1600) == "~1.6 GB"
    assert disk_size(0) == ""


# --- what this machine is still missing ------------------------------------


def planned(tmp_path, monkeypatch, answers=None, **overrides):
    """`plan`, run in an empty directory so nothing is ever already cached."""
    from src.setup.prefetch import plan

    settings = config(tmp_path, monkeypatch)
    for key, value in overrides.items():
        setattr(settings, key, value)
    return plan(settings, answers)


def test_a_local_transcriber_that_is_not_downloaded_yet_is_a_job(tmp_path, monkeypatch):
    jobs = planned(tmp_path, monkeypatch,
                   {"stt_provider": "faster_whisper", "stt_model": "small"})
    assert [job.label for job in jobs] == ["whisper small", "her memory's embedder"]
    assert jobs[0].megabytes == 480


@pytest.mark.parametrize("language, pack", [("it", "en-es-it-pt"), ("auto", "en-es-it-pt"),
                                            ("ja", "ja"), ("de", "fr-de")])
def test_the_ears_she_comes_with_are_a_job_in_the_language_she_speaks(
        tmp_path, monkeypatch, language, pack):
    fetched = []
    monkeypatch.setattr("src.utils.onnx_model.ModelFiles.fetch", lambda files: fetched.extend(files.files))
    jobs = planned(tmp_path, monkeypatch, {"language": language})
    assert jobs[0].label == "her ears (tinyasr)" and jobs[0].megabytes < 50
    jobs[0].fetch(lambda done: None)
    assert f"models/{pack}.tzf.gz" in fetched


def test_a_hosted_transcriber_downloads_nothing_of_its_own(tmp_path, monkeypatch):
    jobs = planned(tmp_path, monkeypatch, {"stt_provider": "groq", "stt_model": "whisper-1"})
    assert [job.label for job in jobs] == ["her memory's embedder"]


def test_the_model_id_in_the_job_is_the_one_whisper_knows(tmp_path, monkeypatch):
    """config.json ships a hosted spelling, and it must not become a repo name."""
    jobs = planned(tmp_path, monkeypatch,
                   {"stt_provider": "faster_whisper", "stt_model": "whisper-large-v3-turbo"})
    assert jobs[0].label == "whisper large-v3-turbo"


def test_the_embedder_is_planned_even_when_nothing_else_was_armed(tmp_path, monkeypatch):
    """Her memory needs it whether or not she was given ears."""
    jobs = planned(tmp_path, monkeypatch, {}, stt_provider="")
    assert [job.label for job in jobs] == ["her memory's embedder"]


def test_memory_that_is_switched_off_downloads_no_embedder(tmp_path, monkeypatch):
    settings = config(tmp_path, monkeypatch)
    settings.skills["memory"]["enabled"], settings.stt_provider = False, ""

    from src.setup.prefetch import plan

    assert plan(settings, {}) == []


def test_an_embedder_already_on_disk_is_not_planned_again(tmp_path, monkeypatch):
    settings = config(tmp_path, monkeypatch)
    settings.stt_provider = ""
    cache = Path(settings.skills["memory"]["embedding_cache_dir"])
    (cache / "models--x").mkdir(parents=True)
    (cache / "models--x" / "model.onnx").write_bytes(b"onnx")

    from src.setup.prefetch import plan

    assert plan(settings, {}) == []


def test_the_wizard_reads_the_provider_from_the_config_when_it_did_not_ask(tmp_path,
                                                                          monkeypatch):
    """`--setup` re-run on an existing install still knows she hears locally."""
    jobs = planned(tmp_path, monkeypatch, {}, stt_provider="faster_whisper",
                   stt_model="tiny")
    assert jobs[0].label == "whisper tiny"


# --- a key, tried before it is kept -------------------------------------------


def ask_key(monkeypatch, typed, verdicts, again=True):
    """Runs the key question: what is typed each time, and what the service answers."""
    from src.modules.llm import keycheck
    from src.setup import wizard

    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    typed, verdicts, tried, printed = iter(typed), iter(verdicts), [], []
    monkeypatch.setattr(wizard.Prompt, "ask", lambda *a, **k: next(typed))
    monkeypatch.setattr(wizard, "_confirm", lambda console, question, default=True: again)

    async def check(config, provider, key="", model="", base_url=""):
        tried.append(key)
        return next(verdicts)

    monkeypatch.setattr(wizard.keycheck, "check", check)

    class Recorder:
        def print(self, *args, **kwargs):
            printed.append(" ".join(str(a) for a in args))

        def status(self, *_):
            import contextlib
            return contextlib.nullcontext()

    assert keycheck is wizard.keycheck
    key = wizard._ask_working_key(Recorder(), "openrouter", "API key", "a/model")
    return key, tried, "\n".join(printed)


def test_a_wrong_key_is_asked_for_again_instead_of_being_kept(monkeypatch):
    from src.modules.llm.keycheck import OK, WRONG_KEY, Verdict

    key, tried, printed = ask_key(monkeypatch, ["sk-or-wrong", "sk-or-right"],
                                  [Verdict(WRONG_KEY, "does not know this key"), Verdict(OK)])
    assert key == "sk-or-right" and tried == ["sk-or-wrong", "sk-or-right"]
    assert "does not know this key" in printed


def test_a_pasted_key_is_acknowledged_without_being_shown(monkeypatch):
    from src.modules.llm.keycheck import OK, Verdict

    _, _, printed = ask_key(monkeypatch, ["sk-or-v1-abcdefgh"], [Verdict(OK)])
    assert "17 characters" in printed and "abcdefgh" not in printed


def test_an_account_with_no_credit_keeps_its_key(monkeypatch):
    from src.modules.llm.keycheck import NO_CREDIT, Verdict

    key, tried, printed = ask_key(monkeypatch, ["sk-or-poor"], [Verdict(NO_CREDIT, "no credit on it")])
    assert key == "sk-or-poor" and len(tried) == 1 and "no credit" in printed


# --- what she is for -----------------------------------------------------------


def asked(monkeypatch, profile, voice=None):
    """Runs the questions of one profile; returns which were asked and the answers."""
    from src.core import presets

    seen = []

    def step(name):
        def ask(console, answers, *rest):
            seen.append(name)
            if name == "llm":
                answers["llm_provider"] = "openrouter"
            if name == "language":
                answers["language"] = "it"
        return ask

    for name in ("llm", "language", "voice", "ears", "stage", "skills"):
        monkeypatch.setattr(setup_wizard, f"_ask_{name}", step(name))
    monkeypatch.setattr(setup_wizard, "_ask_surface", lambda console, name: seen.append(name) or {})
    preset = presets.find(profile)
    pick = voice or (preset.voices[0] if preset else "aloud")
    monkeypatch.setattr(setup_wizard, "_choose", lambda *a, **k: pick)

    class Quiet:
        def print(self, *a, **k):
            pass

        rule = print

    answers = {"skills": {}}
    setup_wizard._ask_everything(Quiet(), profile, answers)
    return seen, answers


def test_somebody_who_never_wants_her_to_talk_is_not_asked_about_her_voice(monkeypatch):
    seen, answers = asked(monkeypatch, "player")
    assert seen == ["llm", "language", "minecraft"]
    assert answers["voice"] == "none"


def test_a_streamer_is_asked_about_the_voice_the_stage_and_the_stream(monkeypatch):
    seen, _ = asked(monkeypatch, "streamer")
    assert seen == ["llm", "language", "voice", "ears", "stage", "twitch", "donations"]


def test_the_default_still_asks_for_one_key_and_a_voice(monkeypatch):
    seen, _ = asked(monkeypatch, "companion")
    assert seen == ["llm", "language", "voice", "ears"]


def test_something_else_is_walked_through_every_choice(monkeypatch):
    seen, _ = asked(monkeypatch, setup_wizard.CUSTOM)
    assert seen == ["llm", "language", "voice", "ears", "stage", "skills"]


def test_the_profile_ends_up_in_the_config(monkeypatch):
    from src.core.expression import outlets

    _, answers = asked(monkeypatch, "discord", "calls")
    config = apply_answers(BrainConfig(), answers)

    assert config.skills["discord"]["enabled"]
    assert outlets.in_calls(config) and not outlets.aloud(config)
    assert config.persona["role"]
