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
    admitted_artifact: str | None = None
    admitted_checksum: str | None = None

    @property
    def progress(self):
        return self.chunks[-1].hi if self.chunks else 0

    @property
    def complete(self):
        return self.progress == self.width

    def commitment(self):
        """The weight semantics promised at acceptance for every fragment."""
        return dict(generation=self.admitted, artifact=self.admitted_artifact,
                    checksum=self.admitted_checksum)

    def wire(self):
        result = None
        if self.complete:
            result = [sum(row) for row in zip(*(part.sums for part in self.chunks), strict=True)]
        return dict(request=self.tag, lane=self.lane, width=self.width, progress=self.progress,
                    admitted=self.admitted, commitment=self.commitment(),
                    complete=self.complete, result=result,
                    chunks=[part.wire() for part in self.chunks])
