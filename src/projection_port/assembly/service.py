"""Build a checkpoint from a ledger or validate a supplied package."""
from ..catalog.service import integer, name, read_base
from ..contributions.service import read_job
from .contracts import Candidate
from .numeric import accumulate, changes, fold, materialize, unpack


def from_job(db, job, tag):
    ledger = read_job(db, job)
    base = read_base(db, ledger.base)
    delta = accumulate(base.shape, ledger.terms)
    candidate = Candidate(name(tag, "artifact"), base.tag, base.digest, base.shape,
                          ledger.digest, "dense", dense=fold(base, delta))
    return unpack(candidate.identity(), candidate.payload())


def from_base(db, base_tag, tag):
    base = read_base(db, base_tag)
    return Candidate(name(tag, "artifact"), base.tag, base.digest, base.shape,
                     base.digest, "dense", dense=base.rows)


def supplied_overlay(db, document):
    base = read_base(db, document.get("base"))
    description = dict(tag=document.get("tag"), base=base.tag, base_digest=base.digest,
                       shape=base.shape.wire(), source=document.get("source"), format="overlay")
    return unpack(description, document)


def inspect_job(db, job):
    ledger = read_job(db, job)
    base = read_base(db, ledger.base)
    delta = accumulate(base.shape, ledger.terms)
    nonzero = sum(value != 0 for row in delta for value in row)
    return dict(ledger.wire(), shape=base.shape.wire(), nonzero_coefficients=nonzero,
                row_totals=[sum(row) for row in delta], column_totals=[sum(col) for col in zip(*delta)],
                base_digest=base.digest)


def resident_base(db, base_tag, tag):
    base = read_base(db, base_tag)
    return Candidate(name(tag, "artifact"), base.tag, base.digest, base.shape,
                     base.digest, "resident-base")


def describe_tile(db, candidate, bounds):
    """Expose changed coefficients in a bounded tile for release review."""
    base = read_base(db, candidate.base)
    if candidate.base_digest != base.digest or candidate.shape != base.shape:
        raise ValueError("checkpoint is not a descendant of the requested base")
    if not isinstance(bounds, (list, tuple)) or len(bounds) != 4:
        raise ValueError("bounds must be [first_row,last_row,first_column,last_column]")
    row_start = integer(bounds[0], "first output", 0, base.shape.outputs - 1)
    row_stop = integer(bounds[1], "output stop", row_start + 1, base.shape.outputs)
    col_start = integer(bounds[2], "first input", 0, base.shape.inputs - 1)
    col_stop = integer(bounds[3], "input stop", col_start + 1, base.shape.inputs)
    grid = materialize(candidate, base)
    return dict(candidate.summary(), bounds=list(bounds),
                changes=changes(base.rows, grid, row_start, row_stop, col_start, col_stop))


def compare_candidate(db, job, candidate):
    """Check a supplied artifact against the mounted base and a training job."""
    expected = from_job(db, job, candidate.tag)
    if (candidate.base, candidate.base_digest) != (expected.base, expected.base_digest):
        raise ValueError("candidate and job must use the same base")
    base = read_base(db, candidate.base)
    observed = materialize(candidate, base)
    failures = sum(a != b for row, reference in zip(observed, expected.dense, strict=True)
                   for a, b in zip(row, reference, strict=True))
    return dict(candidate.summary(), job=job, job_digest=expected.source,
                differing_coefficients=failures, exact=(failures == 0))


def coefficient_diff(db, previous, current, limit):
    """Quantify a candidate revision change independently from its storage layout."""
    limit = integer(limit, "witness limit", 1, 64)
    if (previous.base, previous.base_digest, previous.shape) != (current.base, current.base_digest, current.shape):
        raise ValueError("revision comparison requires the same base")
    base = read_base(db, current.base)
    old = materialize(previous, base)
    new = materialize(current, base)
    differences = 0
    max_delta = 0
    examples = []
    for i, (old_row, new_row) in enumerate(zip(old, new, strict=True)):
        for j, (before, after) in enumerate(zip(old_row, new_row, strict=True)):
            if before == after:
                continue
            differences += 1
            max_delta = max(max_delta, abs(after - before))
            if len(examples) < limit:
                examples.append(dict(output=i, input=j, before=before, after=after))
    return dict(previous=previous.tag, current=current.tag, mismatches=differences,
                maximum_change=max_delta, examples=examples)
