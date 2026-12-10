"""An assembled tensor can be shipped as a checkpoint or as an overlay."""
from dataclasses import dataclass

from ..catalog.service import Shape

MAX_COEFFICIENT = 10**36
MAX_OVERLAY_RANK = 64


@dataclass(frozen=True)
class Candidate:
    tag: str
    base: str
    base_digest: str
    shape: Shape
    source: str
    format: str
    dense: tuple = ()
    left: tuple = ()
    right: tuple = ()

    @property
    def words(self):
        if self.format == "dense":
            return self.shape.outputs * self.shape.inputs
        return len(self.right) * (self.shape.outputs + self.shape.inputs)

    @property
    def rank(self):
        return len(self.right) if self.format == "overlay" else None

    def payload(self):
        if self.format == "dense":
            return {"dense": self.dense}
        if self.format == "resident-base":
            return {}
        return {"left": self.left, "right": self.right}

    def identity(self):
        return dict(tag=self.tag, base=self.base, base_digest=self.base_digest,
                    shape=self.shape.wire(), source=self.source, format=self.format)

    def summary(self):
        return dict(self.identity(), coefficient_words=self.words, overlay_rank=self.rank)
