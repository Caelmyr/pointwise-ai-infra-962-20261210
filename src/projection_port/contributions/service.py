"""Persist immutable replica shards under a named projection job."""
import json

from ..catalog.service import encode, name, read_base
from .contracts import Term
from .reduce import effective, parse


def init(db):
    db.execute("""
        CREATE TABLE IF NOT EXISTS projection_jobs (
            job TEXT PRIMARY KEY,
            base TEXT NOT NULL REFERENCES projections(tag)
        )
    """)
    db.execute("""
        CREATE TABLE IF NOT EXISTS replica_shards (
            job TEXT NOT NULL REFERENCES projection_jobs(job),
            shard TEXT NOT NULL,
            rows TEXT NOT NULL,
            padding INTEGER NOT NULL,
            PRIMARY KEY(job,shard)
        )
    """)


def ingest(db, doc):
    job = name(doc.get("job"), "job")
    base = read_base(db, doc.get("base"))
    shards = doc.get("shards")
    if not isinstance(shards, list) or not shards:
        raise ValueError("job must contain at least one shard")
    db.execute("INSERT OR IGNORE INTO projection_jobs VALUES(?,?)", (job, base.tag))
    if db.execute("SELECT base FROM projection_jobs WHERE job=?", (job,)).fetchone() != (base.tag,):
        raise ValueError("job belongs to a different base")
    for shard in shards:
        identity, terms, padding = parse(shard, base.shape)
        payload = encode([term.wire() for term in terms])
        db.execute("INSERT OR IGNORE INTO replica_shards VALUES(?,?,?,?)", (job, identity, payload, padding))
        stored = db.execute("SELECT rows,padding FROM replica_shards WHERE job=? AND shard=?", (
            job, identity,
        )).fetchone()
        if stored != (payload, padding):
            raise ValueError(f"replica shard {identity} already has different content")
    return read_job(db, job)


def read_job(db, job):
    name(job, "job")
    match = db.execute("SELECT base FROM projection_jobs WHERE job=?", (job,)).fetchone()
    if match is None:
        raise KeyError(f"unknown job {job}")
    base = read_base(db, match[0])
    records = [
        (shard, [Term.read(row, base.shape) for row in json.loads(raw)], padding)
        for shard, raw, padding in db.execute("SELECT shard,rows,padding FROM replica_shards WHERE job=?", (job,))
    ]
    return effective(job, base.tag, records)


def shard_report(db, job):
    """Explain which workers supplied the surviving logical contributions."""
    ledger = read_job(db, job)
    base = read_base(db, ledger.base)
    selected = {(term.key, term.revision) for term in ledger.terms}
    order = db.execute("SELECT shard,rows,padding FROM replica_shards WHERE job=? ORDER BY shard", (job,))
    ownership = {term.key: [] for term in ledger.terms}
    summary = []
    for shard, raw, padded in order:
        terms = [Term.read(row, base.shape) for row in json.loads(raw)]
        current = {term.key for term in terms if (term.key, term.revision) in selected}
        summary.append(dict(shard=shard, rows=len(terms) + padded, padded=padded,
                            effective_keys=sorted(current), shadowed_rows=sum(
                                (term.key, term.revision) not in selected for term in terms)))
        for key in current:
            ownership[key].append(shard)
    return dict(ledger.wire(), replicas=summary, sources=ownership)


def preview(db, doc):
    """Validate a candidate submission against the stored job without committing it."""
    db.execute("SAVEPOINT contribution_preview")
    try:
        return ingest(db, doc).wire()
    finally:
        db.execute("ROLLBACK TO contribution_preview")
        db.execute("RELEASE contribution_preview")


def inspect_term(db, job, term_key):
    name(term_key, "contribution key")
    ledger = read_job(db, job)
    base = read_base(db, ledger.base)
    found = next((term for term in ledger.terms if term.key == term_key), None)
    if found is None:
        raise KeyError(f"unknown contribution {term_key} for job {job}")
    revisions = {}
    for shard, raw in db.execute("SELECT shard,rows FROM replica_shards WHERE job=? ORDER BY shard", (job,)):
        for row in json.loads(raw):
            term = Term.read(row, base.shape)
            if term.key == term_key:
                revisions.setdefault(term.revision, set()).add(shard)
    return dict(job=job, contribution=found.wire(), revisions=[
        dict(revision=revision, shards=sorted(sources), effective=revision == found.revision)
        for revision, sources in sorted(revisions.items())
    ])
