"""Shard validation and deterministic reduction of effective row revisions."""
from ..catalog.service import digest, name
from .contracts import Ledger, MAX_ROWS, Term


def parse(shard, shape):
    if not isinstance(shard, dict):
        raise ValueError("shard must be an object")
    identity = name(shard.get("shard"), "shard")
    rows = shard.get("rows")
    if not isinstance(rows, list) or len(rows) > MAX_ROWS:
        raise ValueError("invalid shard rows")
    terms = []
    padding = 0
    for row in rows:
        term = Term.read(row, shape)
        if term is None:
            padding += 1
        else:
            terms.append(term)
    terms.sort(key=lambda row: (row.key, row.revision, row.scale, row.output, row.input))
    return identity, terms, padding


def effective(job, base, records):
    revisions = {}
    shard_ids = []
    padded, received = 0, 0
    for shard, terms, padding in records:
        shard_ids.append(shard)
        padded += padding
        received += padding + len(terms)
        if received > MAX_ROWS:
            raise ValueError("too many rows in projection job")
        for term in terms:
            key = (term.key, term.revision)
            existing = revisions.setdefault(key, term)
            if term != existing:
                raise ValueError(f"conflicting contribution {term.key} revision {term.revision}")
    newest = {}
    for (key, revision), term in sorted(revisions.items()):
        newest[key] = term
    chosen = tuple(newest.values())
    return Ledger(job, base, chosen, tuple(sorted(shard_ids)), padded, received,
                  digest([job, base, [term.wire() for term in chosen]]))
