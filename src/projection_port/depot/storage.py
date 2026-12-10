"""Immutable candidate payloads and append-only mount history."""
import json

from ..assembly.service import unpack
from ..catalog.service import digest, encode, name
from .contracts import Archive, Mount


def init(db):
    db.execute("""
        CREATE TABLE IF NOT EXISTS layer_artifacts (
            tag TEXT PRIMARY KEY,
            header TEXT NOT NULL,
            payload BLOB NOT NULL,
            checksum TEXT NOT NULL
        )
    """)
    db.execute("""
        CREATE TABLE IF NOT EXISTS layer_mounts (
            lane TEXT NOT NULL REFERENCES worker_lanes(tag),
            generation INTEGER NOT NULL,
            artifact TEXT NOT NULL REFERENCES layer_artifacts(tag),
            checksum TEXT NOT NULL,
            PRIMARY KEY(lane,generation)
        )
    """)


def persist(db, candidate):
    header = candidate.identity()
    body = candidate.payload()
    raw = encode(body).encode("ascii")
    checksum = digest([header, body])
    db.execute("INSERT OR IGNORE INTO layer_artifacts VALUES(?,?,?,?)", (
        candidate.tag, encode(header), raw, checksum,
    ))
    result = fetch(db, candidate.tag)
    if result.checksum != checksum:
        raise ValueError("artifact tag already identifies a different payload")
    return result


def fetch(db, tag):
    name(tag, "artifact")
    row = db.execute("SELECT header,payload,checksum FROM layer_artifacts WHERE tag=?", (tag,)).fetchone()
    if row is None:
        raise KeyError(f"unknown artifact {tag}")
    header, body = json.loads(row[0]), json.loads(row[1])
    if header.get("tag") != tag or digest([header, body]) != row[2]:
        raise ValueError("artifact bytes failed verification")
    return Archive(unpack(header, body), row[2], len(row[1]))


def recall(db, lane, generation=None):
    condition = "lane=?"
    args = (lane,)
    if generation is not None:
        condition += " AND generation=?"
        args += (generation,)
    statement = (
        "SELECT lane,generation,artifact,checksum FROM layer_mounts WHERE " + condition
        + " ORDER BY generation DESC LIMIT 1"
    )
    row = db.execute(statement, args).fetchone()
    return None if row is None else Mount(*row)


def history(db, lane):
    return [Mount(*row).wire() for row in db.execute(
        "SELECT lane,generation,artifact,checksum FROM layer_mounts WHERE lane=? ORDER BY generation", (lane,),
    )]


def archives_for_base(db, base):
    """List shipment metadata under one base without returning full coefficients."""
    candidates = db.execute("SELECT tag,header FROM layer_artifacts ORDER BY tag")
    return [fetch(db, tag).wire() for tag, header in candidates if json.loads(header)["base"] == base]


def download(db, tag):
    stored = fetch(db, tag)
    return dict(stored.wire(), payload=stored.candidate.payload())
