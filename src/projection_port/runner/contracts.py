"""Input windows and actual execution receipts."""
from dataclasses import dataclass

from ..catalog.service import integer, vector


@dataclass(frozen=True)
class Window:
    start: int
    stop: int
    values: tuple

    @classmethod
    def read(cls, start, values, width):
        integer(start, "first input column", 0, width - 1)
        if not isinstance(values, (list, tuple)) or not 1 <= len(values) <= width - start:
            raise ValueError("activation window outside input width")
        return cls(start, start + len(values), vector(values, len(values), "activation"))

    def wire(self):
        return dict(start=self.start, stop=self.stop, values=self.values)


@dataclass(frozen=True)
class Execution:
    mount: object
    window: Window
    result: tuple
    format: str
    coefficient_words: int
    base: str
    base_digest: str

    def wire(self):
        return dict(self.mount.wire(), window=[self.window.start, self.window.stop],
                    result=list(self.result), format=self.format, coefficient_words=self.coefficient_words,
                    base=self.base, base_digest=self.base_digest)


def compare(left, right):
    if left.window != right.window:
        raise ValueError("execution windows do not match")
    if len(left.result) != len(right.result):
        raise ValueError("output signatures do not match")
    return [a - b for a, b in zip(left.result, right.result, strict=True)]
