"""An onnx file as nodes and weights that can be moved around, and written back.

Rewriting a model is a few lines; the library that usually reads one is another install
as big as the runtime. An onnx file is a protobuf message, and these are the handful of
its fields a rewrite touches: everything else is carried over as the bytes it came in.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from functools import lru_cache
from typing import TYPE_CHECKING, Dict, Iterator, List, Optional, Tuple, Union

from src.utils.late import late

if TYPE_CHECKING:
    import numpy as np
else:
    np = late("numpy")

Value = Union[int, bytes]

_VARINT, _FIXED64, _BYTES, _FIXED32 = 0, 1, 2, 5

# the numbers of the fields, as `onnx.proto` gives them
_MODEL_GRAPH, _MODEL_OPSETS = 7, 8
_GRAPH_NODE, _GRAPH_WEIGHT, _GRAPH_OUTPUT = 1, 5, 12
_NODE_IN, _NODE_OUT, _NODE_OP, _NODE_SETTING, _NODE_DOMAIN = 1, 2, 4, 5, 7
_TENSOR_DIMS, _TENSOR_TYPE, _TENSOR_NAME, _TENSOR_RAW = 1, 2, 8, 9
_SETTING_NAME, _SETTING_INT, _SETTING_TENSOR, _SETTING_GRAPH, _SETTING_INTS, _SETTING_TYPE = 1, 3, 5, 6, 8, 20

_TYPES = {1: "<f4", 2: "u1", 3: "i1", 6: "<i4", 7: "<i8"}
_NUMBER = {kind: number for number, kind in _TYPES.items()}


class Unreadable(ValueError):
    """A model with something in it this does not know how to carry."""


def _varint(data: memoryview, at: int) -> Tuple[int, int]:
    value = shift = 0
    while True:
        byte = data[at]
        at += 1
        value |= (byte & 0x7F) << shift
        if byte < 0x80:
            return value, at
        shift += 7


def _fields(data: memoryview) -> Iterator[Tuple[int, int, Union[int, memoryview]]]:
    at, end = 0, len(data)
    while at < end:
        key, at = _varint(data, at)
        number, kind = key >> 3, key & 7
        if kind == _VARINT:
            value, at = _varint(data, at)
            yield number, kind, value
            continue
        if kind == _BYTES:
            size, at = _varint(data, at)
        elif kind in (_FIXED64, _FIXED32):
            size = 8 if kind == _FIXED64 else 4
        else:
            raise Unreadable(f"a field of kind {kind}")
        yield number, kind, data[at:at + size]
        at += size


def _number(value: int) -> bytes:
    value &= 0xFFFFFFFFFFFFFFFF
    out = bytearray()
    while value > 0x7F:
        out.append(value & 0x7F | 0x80)
        value >>= 7
    out.append(value)
    return bytes(out)


def _put(out: List[Union[bytes, memoryview]], number: int, value: Union[int, str, bytes, memoryview],
         kind: Optional[int] = None) -> None:
    if isinstance(value, int):
        out.append(_number(number << 3 | _VARINT) + _number(value))
        return
    if isinstance(value, str):
        value = value.encode()
    kind = _BYTES if kind is None else kind
    out.append(_number(number << 3 | kind) + (_number(len(value)) if kind == _BYTES else b""))
    out.append(value)


@dataclass
class Node:
    op: str
    inputs: List[str]
    outputs: List[str]
    domain: str = ""
    # name -> the whole setting, as it was
    settings: Dict[str, bytes] = field(default_factory=dict)

    @classmethod
    def read(cls, data: memoryview) -> "Node":
        node = cls("", [], [])
        for number, _, value in _fields(data):
            if isinstance(value, int):
                continue
            if number == _NODE_IN:
                node.inputs.append(str(value, "utf-8"))
            elif number == _NODE_OUT:
                node.outputs.append(str(value, "utf-8"))
            elif number == _NODE_OP:
                node.op = str(value, "utf-8")
            elif number == _NODE_DOMAIN:
                node.domain = str(value, "utf-8")
            elif number == _NODE_SETTING:
                inside = {n: v for n, _, v in _fields(value)}
                if _SETTING_GRAPH in inside:
                    # a graph within a node can read any name of this one
                    raise Unreadable(f"{node.op} holds another graph")
                name = inside[_SETTING_NAME]
                assert not isinstance(name, int)
                node.settings[str(name, "utf-8")] = bytes(value)
        return node

    def ints(self, name: str) -> Optional[List[int]]:
        """A setting that is a whole number, or several."""
        if name not in self.settings:
            return None
        out: List[int] = []
        for number, kind, value in _fields(memoryview(self.settings[name])):
            if number == _SETTING_INT or number == _SETTING_INTS and kind == _VARINT:
                assert isinstance(value, int)
                out.append(value)
            elif number == _SETTING_INTS and not isinstance(value, int):
                at = 0
                while at < len(value):
                    one, at = _varint(value, at)
                    out.append(one)
        return out

    def tensor(self, name: str) -> Optional[memoryview]:
        for number, _, value in _fields(memoryview(self.settings.get(name, b""))):
            if number == _SETTING_TENSOR and not isinstance(value, int):
                return value
        return None

    def write(self) -> bytes:
        out: List[Union[bytes, memoryview]] = []
        for name in self.inputs:
            _put(out, _NODE_IN, name)
        for name in self.outputs:
            _put(out, _NODE_OUT, name)
        _put(out, _NODE_OP, self.op)
        for setting in self.settings.values():
            _put(out, _NODE_SETTING, setting)
        if self.domain:
            _put(out, _NODE_DOMAIN, self.domain)
        return b"".join(out)


def whole_numbers(name: str, values: List[int]) -> Dict[str, bytes]:
    """A setting made of whole numbers, to give a new node."""
    out: List[Union[bytes, memoryview]] = []
    _put(out, _SETTING_NAME, name)
    for value in values:
        _put(out, _SETTING_INTS, value)
    _put(out, _SETTING_TYPE, 7)
    return {name: b"".join(out)}


def _tensor(data: memoryview) -> Tuple[str, Optional[np.ndarray]]:
    """A weight's name and what it holds, or None when it is kept in a way this does not read."""
    dims: List[int] = []
    name, kind, raw = "", 0, None
    for number, _, value in _fields(data):
        if number == _TENSOR_DIMS:
            if isinstance(value, int):
                dims.append(value)
            else:
                at = 0
                while at < len(value):
                    one, at = _varint(value, at)
                    dims.append(one)
        elif number == _TENSOR_TYPE and isinstance(value, int):
            kind = value
        elif number == _TENSOR_NAME and not isinstance(value, int):
            name = str(value, "utf-8")
        elif number == _TENSOR_RAW and not isinstance(value, int):
            raw = value
    if raw is None or kind not in _TYPES:
        return name, None
    return name, np.frombuffer(raw, dtype=_TYPES[kind]).reshape(dims)


class Graph:
    """The nodes of a model in the order they run, and its weights by name."""

    def __init__(self, data: bytes):
        self.nodes: List[Node] = []
        self._weights: Dict[str, memoryview] = {}
        self._outputs: List[str] = []
        self._around: List[Tuple[int, int, Union[int, memoryview]]] = []
        self._rest: List[Tuple[int, int, Union[int, memoryview]]] = []
        self._domains = set()
        for number, kind, value in _fields(memoryview(data)):
            if number == _MODEL_GRAPH and not isinstance(value, int):
                self._read(value)
                continue
            self._around.append((number, kind, value))
            if number == _MODEL_OPSETS and not isinstance(value, int):
                named = [v for n, _, v in _fields(value) if n == 1 and not isinstance(v, int)]
                self._domains.add(str(named[0], "utf-8") if named else "")

    def _read(self, data: memoryview) -> None:
        for number, kind, value in _fields(data):
            if number == _GRAPH_NODE and not isinstance(value, int):
                self.nodes.append(Node.read(value))
            elif number == _GRAPH_WEIGHT and not isinstance(value, int):
                name = next(v for n, _, v in _fields(value) if n == _TENSOR_NAME)
                assert not isinstance(name, int)
                self._weights[str(name, "utf-8")] = value
            else:
                self._rest.append((number, kind, value))
                if number == _GRAPH_OUTPUT and not isinstance(value, int):
                    name = next(v for n, _, v in _fields(value) if n == 1)
                    assert not isinstance(name, int)
                    self._outputs.append(str(name, "utf-8"))

    def makers(self) -> Dict[str, Node]:
        """Which node each value comes out of."""
        return {name: node for node in self.nodes for name in node.outputs}

    def fixed(self, name: str, makers: Dict[str, Node]) -> Optional[np.ndarray]:
        """What `name` holds when it is the same at every run, or None."""
        if name in self._weights:
            return _tensor(self._weights[name])[1]
        maker = makers.get(name)
        held = maker.tensor("value") if maker is not None and maker.op == "Constant" else None
        return _tensor(held)[1] if held is not None else None

    def hold(self, name: str, array: np.ndarray) -> str:
        """Adds a weight, and gives its name back."""
        array = np.ascontiguousarray(array).reshape(array.shape)
        out: List[Union[bytes, memoryview]] = []
        for dim in array.shape:
            _put(out, _TENSOR_DIMS, int(dim))
        _put(out, _TENSOR_TYPE, _NUMBER[array.dtype.newbyteorder("<").str.replace("|", "")])
        _put(out, _TENSOR_NAME, name)
        _put(out, _TENSOR_RAW, array.astype(array.dtype.newbyteorder("<")).tobytes())
        self._weights[name] = memoryview(b"".join(out))
        return name

    def drop_unused(self) -> None:
        """What nothing reads any more. The runtime would go on working it out at every run."""
        wanted = set(self._outputs)
        kept: List[Node] = []
        for node in reversed(self.nodes):
            if wanted.intersection(node.outputs):
                wanted.update(node.inputs)
                kept.append(node)
        self.nodes = kept[::-1]
        self._weights = {name: data for name, data in self._weights.items() if name in wanted}

    def alone(self, output: str, kind: int) -> bytes:
        """A model of its own out of nodes put together here, with one output of that kind."""
        def message(*fields: Tuple[int, Union[int, str, bytes]]) -> bytes:
            out: List[Union[bytes, memoryview]] = []
            for number, value in fields:
                _put(out, number, value)
            return b"".join(out)

        made = message((1, output), (2, message((1, message((1, kind))))))
        self._rest = [(2, _BYTES, memoryview(b"made here")), (_GRAPH_OUTPUT, _BYTES, memoryview(made))]
        # ir 8, opset 17: what every runtime she accepts can read
        self._around = [(1, _VARINT, 8), (_MODEL_OPSETS, _BYTES, memoryview(message((2, 17))))]
        return self.write()

    def write(self) -> bytes:
        graph: List[Union[bytes, memoryview]] = []
        for node in self.nodes:
            _put(graph, _GRAPH_NODE, node.write())
        for data in self._weights.values():
            _put(graph, _GRAPH_WEIGHT, data)
        for number, kind, value in self._rest:
            _put(graph, number, value, None if isinstance(value, int) else kind)
        model: List[Union[bytes, memoryview]] = []
        for number, kind, value in self._around:
            _put(model, number, value, None if isinstance(value, int) else kind)
        for domain in sorted({node.domain for node in self.nodes} - self._domains - {"", "ai.onnx"}):
            opset: List[Union[bytes, memoryview]] = []
            _put(opset, 1, domain)
            _put(opset, 2, 1)
            _put(model, _MODEL_OPSETS, b"".join(opset))
        _put(model, _MODEL_GRAPH, b"".join(graph))
        return b"".join(model)


def in_whole_numbers(data: bytes) -> bytes:
    """The same model, multiplying the whole numbers its weights are kept in.

    A quantized model keeps its weights as int8 and says to turn them back into floats in
    front of every convolution that uses them, which the runtime then does at every run,
    before multiplying floats. A convolution one sample wide is a matrix product, and
    every processor of the last years multiplies int8 matrices several times quicker: so
    that is what it becomes. The others get their weights turned back once, here.
    """
    exact = products_are_exact()
    graph = Graph(data)
    makers = graph.makers()
    nodes: List[Node] = []
    for node in graph.nodes:
        source = makers.get(node.inputs[1]) if node.op == "Conv" else None
        if source is None or source.op != "DequantizeLinear":
            nodes.append(node)
            continue
        weight, scale = (graph.fixed(name, makers) for name in source.inputs[:2])
        zero = graph.fixed(source.inputs[2], makers) if len(source.inputs) > 2 else np.zeros(1)
        if (weight is None or scale is None or zero is None or weight.dtype != np.int8 or zero.any()
                or scale.size not in (1, weight.shape[0]) or scale.size > 1 and source.ints("axis") != [0]):
            nodes.append(node)
            continue
        name = node.outputs[0]
        if _is_a_product(node, weight):
            each = scale.reshape(-1) if scale.size > 1 else scale.reshape(())
            if not exact:
                # one bit less of weight, and a sum of two products always fits
                weight, each = np.rint(weight / 2).astype(np.int8), each * 2
            product = [f"{name}/turned", graph.hold(f"{name}/weight", weight[:, :, 0].T),
                       graph.hold(f"{name}/scale", each),
                       graph.hold(f"{name}/zero", np.zeros(each.shape, dtype=np.int8)), *node.inputs[2:3]]
            turn = whole_numbers("perm", [0, 2, 1])
            nodes += [Node("Transpose", [node.inputs[0]], [f"{name}/turned"], settings=turn),
                      Node("DynamicQuantizeMatMul", product, [f"{name}/product"], domain="com.microsoft"),
                      Node("Transpose", [f"{name}/product"], [name], settings=turn)]
            continue
        each = scale.reshape(-1, *[1] * (weight.ndim - 1)) if scale.size > 1 else scale
        node.inputs[1] = graph.hold(f"{name}/weight", (weight * each).astype(np.float32))
        nodes.append(node)
    graph.nodes = nodes
    graph.drop_unused()
    return graph.write()


@lru_cache(maxsize=1)
def products_are_exact() -> bool:
    """Whether this processor multiplies any two int8 matrices without cutting a sum short.

    An x86 one with no instruction made for it adds pairs of products in 16 bits, where the
    largest do not fit. The runtime does not say which it is using, so it is asked for the
    largest there are.
    """
    import onnxruntime as ort

    size = 64
    graph = Graph(b"")
    graph.nodes = [Node("MatMulInteger", ["left", "right"], ["product"])]
    graph.hold("left", np.full((1, size), 255, dtype=np.uint8))
    graph.hold("right", np.full((size, size), 127, dtype=np.int8))
    options = ort.SessionOptions()
    options.graph_optimization_level = ort.GraphOptimizationLevel.ORT_DISABLE_ALL
    options.intra_op_num_threads, options.log_severity_level = 1, 3
    session = ort.InferenceSession(graph.alone("product", 6), options,
                                   providers=["CPUExecutionProvider"])
    return bool(np.all(session.run(None, {})[0] == 255 * 127 * size))


def short_spectra(data: bytes) -> bytes:
    """The same model, taking the spectrum of a few samples at a time with a convolution.

    The runtime does it frame by frame, on one thread, with a transform made for long
    ones: over twenty samples a convolution is two hundred times quicker.
    """
    graph = Graph(data)
    makers = graph.makers()
    nodes: List[Node] = []
    for node in graph.nodes:
        if node.op == "STFT":
            nodes += _spectrum(graph, node, makers)
        else:
            nodes.append(node)
    graph.nodes = nodes
    graph.drop_unused()
    return graph.write()


def _spectrum(graph: Graph, node: Node, makers: Dict[str, Node]) -> List[Node]:
    hop, window = (graph.fixed(name, makers) for name in node.inputs[1:3])
    if hop is None or window is None or node.ints("onesided") == [0] or window.size > 64:
        return [node]
    size, name = window.size, node.outputs[0]
    bands = size // 2 + 1
    turns = 2 * np.pi * np.outer(np.arange(bands), np.arange(size)) / size
    sines = -np.sin(turns) * window
    # these two are nothing by definition, and noise around nothing turns a phase over
    sines[0] = 0
    if size % 2 == 0:
        sines[-1] = 0
    filters = np.concatenate([np.cos(turns) * window, sines]).astype(np.float32)[:, None, :]
    # a hair above zero, where the phase of a real number is the one everybody gives it
    above = np.concatenate([np.zeros(bands), np.full(bands, 1e-20)]).astype(np.float32)
    return [
        Node("Reshape", [node.inputs[0], graph.hold(f"{name}/one", np.array([0, 1, -1]))], [f"{name}/sound"]),
        Node("Conv", [f"{name}/sound", graph.hold(f"{name}/filters", filters),
                      graph.hold(f"{name}/above", above)], [f"{name}/heard"],
             settings=whole_numbers("strides", [int(hop)])),
        Node("Reshape", [f"{name}/heard", graph.hold(f"{name}/two", np.array([0, 2, bands, -1]))],
             [f"{name}/parts"]),
        Node("Transpose", [f"{name}/parts"], [name], settings=whole_numbers("perm", [0, 3, 2, 1])),
    ]


def _is_a_product(node: Node, weight: np.ndarray) -> bool:
    return (weight.ndim == 3 and weight.shape[2] == 1 and node.ints("group") in (None, [1])
            and node.ints("strides") in (None, [1]) and not any(node.ints("pads") or ()))
