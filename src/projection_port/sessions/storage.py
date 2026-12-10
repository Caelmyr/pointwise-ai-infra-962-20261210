"""Commit each accepted request fragment and its executed values atomically."""
import json

from ..catalog.service import encode, name
from .contracts import Chunk, Request


def init(db):
    db.execute("""
        CREATE TABLE IF NOT EXISTS inference_requests (
            tag TEXT PRIMARY KEY,
            lane TEXT NOT NULL REFERENCES worker_lanes(tag),
            width INTEGER NOT NULL,
            admitted INTEGER NOT NULL,
            admitted_artifact TEXT,
            admitted_checksum TEXT
        )
    """)
    db.execute("""
        CREATE TABLE IF NOT EXISTS activation_chunks (
            request TEXT NOT NULL REFERENCES inference_requests(tag),
            lo INTEGER NOT NULL,
            hi INTEGER NOT NULL,
            activation TEXT NOT NULL,
            output TEXT NOT NULL,
            generation INTEGER NOT NULL,
            artifact TEXT NOT NULL REFERENCES layer_artifacts(tag),
            PRIMARY KEY(request,lo)
        )
    """)
    # Databases created by earlier versions only recorded the admitted generation.
    columns = {row[1] for row in db.execute("PRAGMA table_info(inference_requests)")}
    if "admitted_artifact" not in columns:
        db.execute("ALTER TABLE inference_requests ADD COLUMN admitted_artifact TEXT")
    if "admitted_checksum" not in columns:
        db.execute("ALTER TABLE inference_requests ADD COLUMN admitted_checksum TEXT")


def load(db, tag):
    name(tag, "request")
    head = db.execute(
        "SELECT tag,lane,width,admitted,admitted_artifact,admitted_checksum "
        "FROM inference_requests WHERE tag=?", (tag,),
    ).fetchone()
    if head is None:
        raise KeyError(f"unknown inference request {tag}")
    chunks = []
    for lo, hi, values, sums, generation, artifact in db.execute(
        "SELECT lo,hi,activation,output,generation,artifact FROM activation_chunks "
        "WHERE request=? ORDER BY lo", (tag,),
    ):
        chunks.append(Chunk(lo, hi, tuple(json.loads(values)), tuple(json.loads(sums)), generation, artifact))
    return Request(head[0], head[1], head[2], head[3], tuple(chunks), head[4], head[5])


def insert(db, tag, execution):
    window = execution.window
    db.execute("INSERT INTO activation_chunks VALUES(?,?,?,?,?,?,?)", (
        tag, window.start, window.stop, encode(window.values), encode(execution.result),
        execution.mount.generation, execution.mount.artifact,
    ))


def list_open(db, lane):
    """Find resumable requests with their current contiguous input positions."""
    rows = db.execute("""
        SELECT r.tag,r.width,r.admitted,COALESCE(MAX(c.hi),0) AS progress
        FROM inference_requests r LEFT JOIN activation_chunks c ON c.request=r.tag
        WHERE r.lane=? GROUP BY r.tag HAVING progress < r.width ORDER BY r.tag
    """, (lane,))
    return [dict(request=tag, width=width, admitted=admitted, progress=progress)
            for tag, width, admitted, progress in rows]


def request_counts(db, lane):
    row = db.execute("""
        SELECT COUNT(*),COALESCE(SUM(CASE WHEN progress=width THEN 1 ELSE 0 END),0)
        FROM (
            SELECT r.width,COALESCE(MAX(c.hi),0) AS progress
            FROM inference_requests r LEFT JOIN activation_chunks c ON c.request=r.tag
            WHERE r.lane=? GROUP BY r.tag
        )
    """, (lane,)).fetchone()
    return dict(lane=lane, admitted=row[0], complete=row[1], waiting=row[0] - row[1])
