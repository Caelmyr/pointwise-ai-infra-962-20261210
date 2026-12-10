"""Check an imported package against independently observable unit inputs."""
from ..assembly.service import from_job
from ..catalog.service import read_base
from ..depot.service import Mount, fetch
from ..runner.service import calibration_columns
from .contracts import Review


def check(db, plan):
    archive = fetch(db, plan.artifact)
    candidate = archive.candidate
    folded = from_job(db, plan.job, plan.artifact)
    if (candidate.base, candidate.base_digest, candidate.shape) != (folded.base, folded.base_digest, folded.shape):
        raise ValueError("review job and package have different bases")
    base = read_base(db, candidate.base)
    target = tuple(zip(*folded.dense, strict=True))
    # Use the same kernel as a worker without changing any deployment.
    context = Mount("review", 0, candidate.tag, archive.checksum)
    columns = calibration_columns(context, candidate, base)
    mismatches = 0
    witnesses = []
    for i, (actual, expected) in enumerate(zip(columns, target, strict=True)):
        for j, (observed, required) in enumerate(zip(actual, expected, strict=True)):
            if observed == required:
                continue
            mismatches += 1
            if len(witnesses) < plan.sample_limit:
                witnesses.append(dict(input=i, output=j, observed=observed, expected=required))
    return Review(plan, archive.checksum, folded.source, mismatches, tuple(witnesses))
