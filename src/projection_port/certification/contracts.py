"""Release review reports tied to the archived coefficient bytes."""
from dataclasses import dataclass
from ..catalog.service import integer, name


@dataclass(frozen=True)
class ReviewPlan:
    tag: str
    job: str
    artifact: str
    sample_limit: int

    @classmethod
    def read(cls, body):
        if not isinstance(body, dict):
            raise ValueError("review must be an object")
        return cls(
            tag=name(body.get("review"), "review"),
            job=name(body.get("job"), "job"),
            artifact=name(body.get("artifact"), "artifact"),
            sample_limit=integer(body.get("sample_limit", 8), "sample_limit", 1, 32),
        )

    def wire(self):
        return dict(review=self.tag, job=self.job, artifact=self.artifact, sample_limit=self.sample_limit)


@dataclass(frozen=True)
class Review:
    plan: ReviewPlan
    checksum: str
    job_digest: str
    mismatches: int
    witnesses: tuple

    def wire(self):
        return dict(self.plan.wire(), checksum=self.checksum, job_digest=self.job_digest,
                    exact=self.mismatches == 0, mismatches=self.mismatches, witnesses=list(self.witnesses))
