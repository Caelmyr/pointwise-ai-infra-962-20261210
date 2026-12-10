"""Canonical projection coefficients and immutable base identities."""
from hashlib import sha256
import json

from .contracts import Base, Lane, MAX_INPUT_WORD, Shape, integer, name


def encode(data):
    return json.dumps(data, ensure_ascii=True, allow_nan=False, sort_keys=True, separators=(",", ":"))


def digest(data):
    return sha256(encode(data).encode("ascii")).hexdigest()


def vector(values, width, field, bound=MAX_INPUT_WORD):
    if not isinstance(values, (list, tuple)) or len(values) != width:
        raise ValueError(f"invalid width for {field}")
    return tuple(integer(word, field, -bound, bound) for word in values)


def matrix(rows, shape, field="coefficients", bound=MAX_INPUT_WORD):
    if not isinstance(rows, (list, tuple)) or len(rows) != shape.outputs:
        raise ValueError(f"invalid row count for {field}")
    return tuple(vector(row, shape.inputs, field, bound) for row in rows)


def base_from(document):
    tag = name(document.get("base"), "base")
    shape = Shape.read(document.get("shape"))
    rows = matrix(document.get("rows"), shape)
    return Base(tag, shape, rows, digest([shape.wire(), rows]))


def lane_from(document):
    return Lane(
        name(document.get("lane"), "lane"),
        Shape.read(document.get("shape")),
        integer(document.get("overlay_slots"), "overlay_slots", 0, 64),
    )


def zero(shape):
    return tuple((0,) * shape.inputs for _ in range(shape.outputs))
