"""Identities for stored bytes and deployments."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Archive:
    candidate: object
    checksum: str
    byte_length: int

    def wire(self):
        return dict(self.candidate.summary(), checksum=self.checksum, bytes=self.byte_length)


@dataclass(frozen=True)
class Mount:
    lane: str
    generation: int
    artifact: str
    checksum: str

    def wire(self):
        return dict(lane=self.lane, generation=self.generation, artifact=self.artifact,
                    checksum=self.checksum)
