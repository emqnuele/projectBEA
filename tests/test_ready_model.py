"""A model is laid out for this processor once, and read off the disk after."""

import os
from pathlib import Path

import onnxruntime
import pytest

from src.utils import onnx_model, ready_model


class Session:
    """onnxruntime at its boundary: it saves what it is asked to, and remembers what it read."""

    read: list = []
    broken: set = set()

    def __init__(self, path, options, providers):
        if path in Session.broken or "prepared-badly" in Path(path).read_text():
            raise RuntimeError("not a model")
        Session.read.append(path)
        self.path = path
        if options.optimized_model_filepath:
            place = Path(options.optimized_model_filepath)
            place.write_text("graph")
            (place.parent / "weights.bin").write_text("weights")


@pytest.fixture
def model(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("BEA_PERF", "on")
    monkeypatch.setattr(onnxruntime, "InferenceSession", Session)
    monkeypatch.setattr(ready_model, "WORTH_IT", 4)
    Session.read, Session.broken = [], set()
    path = tmp_path / "ears.onnx"
    path.write_text("a model")
    return str(path)


def copies():
    return sorted(str(path) for path in Path(ready_model.READY_DIR).glob("*/*"))


def test_the_copy_is_made_once_and_read_from_then_on(model):
    first = onnx_model.session(model, 2)
    again = onnx_model.session(model, 2)
    assert first.path == again.path != model
    assert Session.read == [model, first.path, first.path]
    assert (Path(first.path).parent / "weights.bin").is_file()


def test_a_model_or_a_processor_that_changed_gets_a_new_copy_and_the_old_one_goes(model, monkeypatch):
    onnx_model.session(model, 2)
    before = copies()
    Path(model).write_text("a newer model")
    onnx_model.session(model, 2)
    after = copies()
    assert len(after) == 1 and after != before
    monkeypatch.setattr(ready_model, "processor", lambda: "another one")
    onnx_model.session(model, 2)
    assert len(copies()) == 1 and copies() != after


def test_a_model_that_cannot_be_prepared_is_used_as_it_is_and_leaves_nothing_behind(model, monkeypatch):
    def fail(*_):
        raise OSError("read-only disk")
    monkeypatch.setattr(ready_model.os, "replace", fail)
    assert onnx_model.session(model, 2).path == model
    assert copies() == []


def test_a_copy_that_would_not_load_is_dropped(model):
    copy = onnx_model.session(model, 2).path
    Path(copy).write_text("prepared-badly")
    assert onnx_model.session(model, 2).path == model
    assert copies() == []


def test_a_full_disk_is_left_alone(model, monkeypatch):
    usage = type("Usage", (), {"free": 10})
    monkeypatch.setattr(ready_model.shutil, "disk_usage", lambda _: usage)
    assert onnx_model.session(model, 2).path == model and copies() == []


def test_no_copy_when_it_is_small_or_was_not_wanted(model, monkeypatch):
    assert onnx_model.session(model, 2, prepared=False).path == model
    monkeypatch.setattr(ready_model, "WORTH_IT", os.path.getsize(model) + 1)
    assert onnx_model.session(model, 2).path == model
    monkeypatch.setattr(ready_model, "WORTH_IT", 4)
    monkeypatch.setenv("BEA_PERF", "off")
    assert onnx_model.session(model, 2).path == model
    assert copies() == []


def test_the_files_read_beside_a_model_are_beside_its_copy(model, tmp_path):
    words = tmp_path / "tokenizer.json"
    words.write_text("{}")
    copy = ready_model.ready(model, onnxruntime.SessionOptions, [str(words)])
    assert copy and (Path(copy).parent / "tokenizer.json").read_text() == "{}"


def test_a_big_model_hands_the_memory_of_a_run_back_and_a_small_one_keeps_it(model, monkeypatch):
    asked = []

    def run(self, names, feed, run_options=None):
        asked.append(run_options)
    monkeypatch.setattr(Session, "run", run, raising=False)
    mine = onnxruntime.RunOptions()
    big = onnx_model.session(model, 2)
    big.run(None, {})
    big.run(None, {}, mine)
    monkeypatch.setattr(ready_model, "WORTH_IT", os.path.getsize(model) + 1)
    onnx_model.session(model, 2).run(None, {})
    shrinks = asked[0].get_run_config_entry("memory.enable_memory_arena_shrinkage")
    assert shrinks == "cpu:0" and asked[1] is mine and asked[2] is None


def test_a_folder_that_moved_keeps_its_copies(model, tmp_path, monkeypatch):
    first = tmp_path / "bea"
    first.mkdir()
    (first / "ears.onnx").write_text("a model")
    monkeypatch.chdir(first)
    onnx_model.session("ears.onnx", 2)
    made = copies()
    monkeypatch.chdir(tmp_path)
    first.rename(tmp_path / "bea-new")
    monkeypatch.chdir(tmp_path / "bea-new")
    onnx_model.session("ears.onnx", 2)
    assert copies() == made


def test_a_copy_named_after_the_whole_path_is_taken_over(model):
    onnx_model.session(model, 2)
    home = next(Path(ready_model.READY_DIR).iterdir())
    old = home.with_name(f"ears-{ready_model._short(os.path.abspath(model))}")
    home.rename(old)
    Session.read.clear()
    onnx_model.session(model, 2)
    assert model not in Session.read and not old.exists() and home.is_dir()


def test_a_rewritten_model_is_the_one_that_is_kept(model, monkeypatch):
    given = []

    class Rewritten(Session):
        def __init__(self, path, options, providers):
            if isinstance(path, bytes):
                given.append(path)
                path = model
            super().__init__(path, options, providers)

    monkeypatch.setattr(onnxruntime, "InferenceSession", Rewritten)

    def louder(data: bytes) -> bytes:
        return data.upper()

    onnx_model.session(model, 2)
    plain = copies()
    kept = onnx_model.session(model, 2, rewrite=louder)
    assert given == [b"A MODEL"] and kept.path != model and copies() != plain
    onnx_model.session(model, 2, rewrite=louder)
    assert given == [b"A MODEL"]


def test_a_model_that_cannot_be_rewritten_runs_as_it_came(model):
    def refuses(data: bytes) -> bytes:
        raise ValueError("something new in it")

    assert onnx_model.session(model, 2, rewrite=refuses).path == model


def test_with_the_old_paths_nothing_is_rewritten(model, monkeypatch):
    monkeypatch.setenv("BEA_PERF", "off")
    assert onnx_model.session(model, 2, rewrite=lambda data: 1 / 0).path == model
