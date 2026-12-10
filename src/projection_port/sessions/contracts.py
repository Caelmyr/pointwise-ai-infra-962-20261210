"""Durable receipts for requests delivered in input-column windows."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Chunk:
    lo: int
    hi: int
    values: tuple
    sums: tuple
    generation: int
    artifact: str

    def wire(self):
        return dict(start=self.lo, stop=self.hi, values=list(self.values), partial=list(self.sums),
                    generation=self.generation, artifact=self.artifact)


@dataclass(frozen=True)
class Request:
    tag: str
    lane: str
    width: int
    admitted: int
    chunks: tuple

    @property
    def progress(self):
        return self.chunks[-1].hi if self.chunks else 0

    @property
    def complete(self):
        return self.progress == self.width

    def wire(self):
        result = None
        if self.complete:
            result = [sum(row) for row in zip(*(part.sums for part in self.chunks), strict=True)]
        return dict(request=self.tag, lane=self.lane, width=self.width, progress=self.progress,
                    admitted=self.admitted, complete=self.complete, result=result,
                    chunks=[part.wire() for part in self.chunks])
