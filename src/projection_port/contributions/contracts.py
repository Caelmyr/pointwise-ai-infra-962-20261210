"""One signed rank-one contribution from a training replica."""
from dataclasses import dataclass

from ..catalog.service import integer, name, vector

MAX_ROWS = 100_000
MAX_FACTOR = 10**9


@dataclass(frozen=True)
class Term:
    key: str
    revision: int
    scale: int
    output: tuple
    input: tuple

    @classmethod
    def read(cls, row, shape):
        if not isinstance(row, dict):
            raise ValueError("contribution must be an object")
        active = row.get("active", True)
        if type(active) is not bool:
            raise ValueError("active must be boolean")
        if not active:
            return None
        return cls(
            name(row.get("key"), "contribution key"),
            integer(row.get("revision"), "revision", 0, 2**31 - 1),
            integer(row.get("scale"), "scale", -MAX_FACTOR, MAX_FACTOR),
            vector(row.get("output"), shape.outputs, "output factor", MAX_FACTOR),
            vector(row.get("input"), shape.inputs, "input factor", MAX_FACTOR),
        )

    def wire(self):
        return dict(key=self.key, revision=self.revision, scale=self.scale,
                    output=self.output, input=self.input)


@dataclass(frozen=True)
class Ledger:
    job: str
    base: str
    terms: tuple
    shards: tuple
    padded: int
    received: int
    digest: str

    def wire(self):
        return dict(job=self.job, base=self.base, used=len(self.terms),
                    shards=list(self.shards), padded=self.padded, received=self.received,
                    digest=self.digest)
