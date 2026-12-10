"""Wire types for the projection catalog."""
from dataclasses import dataclass
import re

MAX_WIDTH = 64
MAX_INPUT_WORD = 10**12
_IDENTIFIER = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,79}\Z")


def name(value, field):
    if not isinstance(value, str) or not _IDENTIFIER.fullmatch(value):
        raise ValueError(f"invalid {field}")
    return value


def integer(value, field, least, most):
    if type(value) is not int or not least <= value <= most:
        raise ValueError(f"invalid {field}")
    return value


@dataclass(frozen=True)
class Shape:
    outputs: int
    inputs: int

    @classmethod
    def read(cls, dimensions):
        if not isinstance(dimensions, (list, tuple)) or len(dimensions) != 2:
            raise ValueError("shape must contain output and input dimensions")
        return cls(*(integer(size, "dimension", 1, MAX_WIDTH) for size in dimensions))

    def wire(self):
        return [self.outputs, self.inputs]


@dataclass(frozen=True)
class Base:
    tag: str
    shape: Shape
    rows: tuple
    digest: str

    def wire(self):
        return {"base": self.tag, "shape": self.shape.wire(), "digest": self.digest}


@dataclass(frozen=True)
class Lane:
    tag: str
    shape: Shape
    overlay_slots: int

    def wire(self):
        return {"lane": self.tag, "shape": self.shape.wire(), "overlay_slots": self.overlay_slots}


@dataclass(frozen=True)
class Calibration:
    base: str
    tag: str
    activation: tuple
    expected: tuple

    def wire(self):
        return dict(base=self.base, probe=self.tag, values=list(self.activation),
                    expected=list(self.expected))
