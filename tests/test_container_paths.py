"""Where she writes when the code itself is read-only."""

import asyncio
import os
import subprocess
import sys
from pathlib import Path

import numpy as np

from src.core.update import backup
from src.modules.tts import kokoro_tts_wrapper, orpheus_tts_wrapper

ROOT = Path(__file__).resolve().parents[1]
SHOW = "from src.core import paths; print(paths.CONFIG_FILE); print(paths.ENV_FILE)"


def run(code: str, cwd, **env) -> str:
    # the whole environment is kept: windows cannot start python without it
    inherited = {k: v for k, v in os.environ.items() if not k.startswith("BEA_") and k != "GROQ_API_KEY"}
    result = subprocess.run([sys.executable, "-c", code], cwd=cwd, capture_output=True, text=True,
                            env={**inherited, **env, "PYTHONPATH": str(ROOT)}, check=True)
    return result.stdout.strip()


def test_config_and_env_stay_beside_her_by_default(tmp_path):
    assert run(SHOW, tmp_path).split() == ["config.json", ".env"]


def test_config_and_env_can_be_moved_by_the_environment(tmp_path):
    shown = run(SHOW, tmp_path, BEA_CONFIG_FILE="/state/config.json", BEA_ENV_FILE="/state/.env")

    assert shown.split() == ["/state/config.json", "/state/.env"]


def test_keys_are_loaded_from_the_moved_env_file(tmp_path):
    state = tmp_path / "state"
    state.mkdir()
    (state / ".env").write_text("GROQ_API_KEY=from-the-volume\n")
    code = ("import os; from src.cli import bootstrap; bootstrap();"
            "print(os.environ.get('GROQ_API_KEY'))")

    assert run(code, tmp_path, BEA_ENV_FILE=str(state / ".env")).endswith("from-the-volume")


def test_a_backup_of_a_moved_config_does_not_overwrite_it(tmp_path, monkeypatch):
    moved = tmp_path / "state" / "config.json"
    moved.parent.mkdir()
    moved.write_text('{"language": "it"}')
    monkeypatch.setattr(backup, "EXTRAS", (str(moved),))
    root = tmp_path / "root"

    snapshot = backup.take(root, [], "abc")

    assert (snapshot.directory / "config.json").read_text() == '{"language": "it"}'
    assert snapshot.directory != moved.parent


def test_a_kokoro_file_named_alone_lives_under_data(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)

    assert kokoro_tts_wrapper.placed("voices.json") == "data/models/voices.json"
    assert kokoro_tts_wrapper.placed("elsewhere/voices.json") == "elsewhere/voices.json"


def test_kokoro_files_already_beside_her_are_kept(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "voices.json").write_text("{}")

    assert kokoro_tts_wrapper.placed("voices.json") == "voices.json"


def test_orpheus_audio_is_written_under_the_temp_folder(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    written = []

    def download(self, text, filename):
        written.append(filename)
        with open(filename, "wb") as f:
            f.write(np.zeros(8, dtype="<i2").tobytes())

    wrapper = orpheus_tts_wrapper.OrpheusTTSWrapper
    monkeypatch.setattr(wrapper, "_download_audio_sync", download)
    engine = wrapper.__new__(wrapper)

    samples, rate = asyncio.run(engine.generate_audio("hello"))

    assert written[0].startswith("temp") and len(samples) == 8
    assert list(tmp_path.glob("*.wav")) == [] and list((tmp_path / "temp").iterdir()) == []
