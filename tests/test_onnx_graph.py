"""A quantized model said another way: the same answers, for less work."""

import numpy as np
import onnxruntime as ort
import pytest

from src.utils import onnx_graph
from src.utils.onnx_graph import Graph, Node, Unreadable, in_whole_numbers, whole_numbers

FLOATS = 1


def run(model: bytes) -> np.ndarray:
    options = ort.SessionOptions()
    options.log_severity_level = 3
    return ort.InferenceSession(model, options, providers=["CPUExecutionProvider"]).run(None, {})[0]


def quantized(wide: int, settings=None, each=True, zero=0, channels=48, out=32, bias=True) -> bytes:
    """One convolution over a fixed sound, with its weights kept in whole numbers."""
    rng = np.random.default_rng(3)
    graph = Graph(b"")
    graph.hold("sound", rng.standard_normal((2, channels, 20)).astype(np.float32))
    groups = Node("Conv", [], [], settings=settings or {}).ints("group") or [1]
    graph.hold("small", rng.integers(-127, 128, (out, channels // groups[0], wide)).astype(np.int8))
    scales = (rng.random(out if each else 1) / 500 + 0.001).astype(np.float32)
    graph.hold("scale", scales if each else scales.reshape(()))
    graph.hold("zero", np.full(scales.shape if each else (), zero, dtype=np.int8))
    graph.hold("bias", rng.standard_normal(out).astype(np.float32))
    graph.nodes = [
        Node("DequantizeLinear", ["small", "scale", "zero"], ["weight"], settings=whole_number("axis", 0) if each else {}),
        Node("Conv", ["sound", "weight", *(["bias"] if bias else [])], ["heard"], settings=settings or {}),
    ]
    return graph.alone("heard", FLOATS)


def whole_number(name: str, value: int):
    # one whole number, which is not a list of one
    return {name: b"\x0a" + bytes([len(name)]) + name.encode() + b"\x18" + bytes([value]) + b"\xa0\x01\x02"}


def ops(model: bytes) -> list:
    return [node.op for node in Graph(model).nodes]


def off_by(model: bytes, other: bytes) -> float:
    a, b = run(model), run(other)
    assert a.shape == b.shape
    return float(np.abs(a - b).max() / np.abs(a).max())


# what this processor says of itself, and the careful way every processor can take
@pytest.mark.parametrize("careful", [False, True])
@pytest.mark.parametrize("each", [True, False])
@pytest.mark.parametrize("bias", [True, False])
def test_a_convolution_one_sample_wide_becomes_a_product(monkeypatch, careful, each, bias):
    if careful:
        monkeypatch.setattr(onnx_graph, "products_are_exact", lambda: False)
    model = quantized(1, each=each, bias=bias)
    quick = in_whole_numbers(model)
    assert ops(quick) == ["Transpose", "DynamicQuantizeMatMul", "Transpose"]
    assert off_by(model, quick) < 0.02


@pytest.mark.parametrize("wide, settings", [
    (5, None),
    (1, whole_numbers("strides", [2])),
    (1, whole_numbers("pads", [1, 1])),
    (1, whole_number("group", 2)),
])
def test_any_other_gives_the_very_same_samples(wide, settings):
    model = quantized(wide, settings)
    quick = in_whole_numbers(model)
    assert ops(quick) == ["Conv"]
    assert np.array_equal(run(model), run(quick))


def test_weights_that_are_not_centred_are_left_alone():
    model = quantized(1, zero=3)
    assert ops(in_whole_numbers(model)) == ["DequantizeLinear", "Conv"]
    assert np.array_equal(run(model), run(in_whole_numbers(model)))


def test_reading_and_writing_changes_nothing():
    model = quantized(5)
    assert Graph(Graph(model).write()).write() == Graph(model).write()
    assert np.array_equal(run(model), run(Graph(model).write()))


def test_a_graph_inside_a_node_is_refused_and_not_broken():
    inside = b"\x0a\x04then" + b"\x32\x00"
    graph = Graph(b"")
    graph.nodes = [Node("If", ["yes"], ["out"], settings={"then": inside})]
    with pytest.raises(Unreadable):
        in_whole_numbers(graph.alone("out", FLOATS))


def test_the_largest_products_tell_whether_sums_are_cut_short():
    onnx_graph.products_are_exact.cache_clear()
    assert isinstance(onnx_graph.products_are_exact(), bool)


@pytest.mark.parametrize("size, hop", [(20, 5), (15, 4)])
def test_a_short_spectrum_is_a_convolution_with_the_same_answer(size, hop):
    sound = np.random.default_rng(5).standard_normal((1, 400)).astype(np.float32)
    window = np.hanning(size + 1)[:-1].astype(np.float32)
    graph = Graph(b"")
    graph.hold("sound", sound)
    graph.hold("hop", np.array(hop))
    graph.hold("window", window)
    graph.hold("size", np.array(size))
    graph.nodes = [Node("STFT", ["sound", "hop", "window", "size"], ["seen"])]
    model = graph.alone("seen", FLOATS)
    quick = onnx_graph.short_spectra(model)
    assert "STFT" not in ops(quick)
    before, after = run(model), run(quick)
    assert before.shape == after.shape and np.abs(before - after).max() < 1e-4
    frames = np.lib.stride_tricks.sliding_window_view(sound[0], size)[::hop]
    right = np.fft.rfft(frames * window)
    assert np.abs(after[0, :, :, 0] + 1j * after[0, :, :, 1] - right).max() < 1e-5
    # the phase of a real number: half a turn or none, never minus half
    assert (after[0, :, 0, 1] > 0).all()


def test_a_long_spectrum_keeps_the_transform_made_for_it():
    graph = Graph(b"")
    graph.hold("sound", np.zeros((1, 4096), dtype=np.float32))
    graph.hold("hop", np.array(256))
    graph.hold("window", np.ones(1024, dtype=np.float32))
    graph.nodes = [Node("STFT", ["sound", "hop", "window"], ["seen"])]
    assert ops(onnx_graph.short_spectra(graph.alone("seen", FLOATS))) == ["STFT"]
