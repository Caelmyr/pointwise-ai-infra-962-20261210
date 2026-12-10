"""Keep immutable review results and identify which ones remain applicable."""
import json

from ..catalog.service import encode, name
from ..contributions.service import read_job
from ..depot.service import fetch
from .contracts import Review, ReviewPlan
from .review import check


def init(db):
    db.execute("""
        CREATE TABLE IF NOT EXISTS release_reviews (
            tag TEXT PRIMARY KEY,
            job TEXT NOT NULL REFERENCES projection_jobs(job),
            artifact TEXT NOT NULL REFERENCES layer_artifacts(tag),
            checksum TEXT NOT NULL,
            job_digest TEXT NOT NULL,
            sample_limit INTEGER NOT NULL,
            mismatches INTEGER NOT NULL,
            witnesses TEXT NOT NULL
        )
    """)


def read(db, tag):
    name(tag, "review")
    row = db.execute("SELECT job,artifact,checksum,job_digest,sample_limit,mismatches,witnesses "
                     "FROM release_reviews WHERE tag=?", (tag,)).fetchone()
    if row is None:
        raise KeyError(f"unknown review {tag}")
    job, artifact, checksum, job_digest, limit, mismatches, witnesses = row
    plan = ReviewPlan(tag, job, artifact, limit)
    return Review(plan, checksum, job_digest, mismatches, tuple(json.loads(witnesses)))


def issue(db, body):
    plan = ReviewPlan.read(body)
    old = db.execute("SELECT tag FROM release_reviews WHERE tag=?", (plan.tag,)).fetchone()
    if old:
        current = read(db, plan.tag)
        if current.plan != plan:
            raise ValueError("review tag names a different review plan")
        return current.wire()
    fresh = check(db, plan)
    db.execute("INSERT INTO release_reviews VALUES(?,?,?,?,?,?,?,?)", (
        plan.tag, plan.job, plan.artifact, fresh.checksum, fresh.job_digest,
        plan.sample_limit, fresh.mismatches, encode(fresh.witnesses),
    ))
    return fresh.wire()


def status(db, tag):
    report = read(db, tag)
    live_job = read_job(db, report.plan.job)
    live_package = fetch(db, report.plan.artifact)
    reasons = []
    if live_job.digest != report.job_digest:
        reasons.append("effective contribution set changed")
    if live_package.checksum != report.checksum:
        reasons.append("archived coefficients changed")
    return dict(report.wire(), current=not reasons, stale_reasons=reasons)


def inventory(db, job):
    read_job(db, job)
    rows = db.execute("SELECT tag FROM release_reviews WHERE job=? ORDER BY tag", (job,))
    return [status(db, tag) for (tag,) in rows]


def rerun(db, old_tag, new_tag):
    report = read(db, old_tag)
    if new_tag == old_tag:
        raise ValueError("repeat review needs a fresh tag")
    updated = dict(report.plan.wire(), review=new_tag)
    fresh = issue(db, updated)
    return dict(fresh, earlier=old_tag, earlier_job_digest=report.job_digest)


def compare_reviews(db, first, second):
    """Explain when two recorded observations can compare candidate artifacts."""
    before = read(db, first)
    after = read(db, second)
    if before.plan.job != after.plan.job:
        raise ValueError("review comparison needs the same training job")
    same_basis = before.job_digest == after.job_digest
    return dict(first=before.wire(), second=after.wire(), comparable=same_basis,
                mismatch_change=after.mismatches - before.mismatches if same_basis else None)


def by_artifact(db, artifact):
    recorded = fetch(db, artifact)
    keys = db.execute("SELECT tag FROM release_reviews WHERE artifact=? ORDER BY tag", (artifact,))
    attached = [status(db, tag) for (tag,) in keys]
    return dict(artifact=artifact, checksum=recorded.checksum, count=len(attached),
                applicable_passes=sum(row["current"] and row["exact"] for row in attached), reviews=attached)


def release_candidates(db, job):
    """List the verified artifacts on the active basis once per checksum."""
    seen = set()
    ready = []
    for report in inventory(db, job):
        if report["exact"] and report["current"] and report["checksum"] not in seen:
            seen.add(report["checksum"])
            ready.append(dict(artifact=report["artifact"], checksum=report["checksum"],
                              review=report["review"], job_digest=report["job_digest"]))
    return dict(job=job, candidates=ready)
