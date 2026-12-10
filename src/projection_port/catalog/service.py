"""Catalog records survive a restart and cannot silently change meaning."""
import json

from .contracts import Base, Calibration, Lane, MAX_INPUT_WORD, Shape, integer, name
from .model import base_from, digest, encode, lane_from, matrix, vector, zero


def init(db):
    db.execute("""
        CREATE TABLE IF NOT EXISTS projections (
            tag TEXT PRIMARY KEY,
            outputs INTEGER NOT NULL,
            inputs INTEGER NOT NULL,
            rows TEXT NOT NULL,
            digest TEXT NOT NULL
        )
    """)
    db.execute("""
        CREATE TABLE IF NOT EXISTS worker_lanes (
            tag TEXT PRIMARY KEY,
            outputs INTEGER NOT NULL,
            inputs INTEGER NOT NULL,
            slots INTEGER NOT NULL
        )
    """)

    db.execute("""
        CREATE TABLE IF NOT EXISTS projection_probes (
            base TEXT NOT NULL REFERENCES projections(tag),
            tag TEXT NOT NULL,
            activation TEXT NOT NULL,
            expected TEXT NOT NULL,
            PRIMARY KEY(base,tag)
        )
    """)


def read_base(db, tag):
    name(tag, "base")
    row = db.execute("SELECT * FROM projections WHERE tag=?", (tag,)).fetchone()
    if row is None:
        raise KeyError(f"unknown base {tag}")
    shape = Shape(row[1], row[2])
    decoded = matrix(json.loads(row[3]), shape)
    if digest([shape.wire(), decoded]) != row[4]:
        raise ValueError("base coefficient digest mismatch")
    return Base(tag, shape, decoded, row[4])


def register_base(db, document):
    base = base_from(document)
    db.execute("INSERT OR IGNORE INTO projections VALUES(?,?,?,?,?)", (
        base.tag, base.shape.outputs, base.shape.inputs, encode(base.rows), base.digest,
    ))
    current = read_base(db, base.tag)
    if current != base:
        raise ValueError("base tag already names different coefficients")
    return current


def read_lane(db, tag):
    name(tag, "lane")
    row = db.execute("SELECT * FROM worker_lanes WHERE tag=?", (tag,)).fetchone()
    if row is None:
        raise KeyError(f"unknown lane {tag}")
    return Lane(row[0], Shape(row[1], row[2]), row[3])


def register_lane(db, document):
    lane = lane_from(document)
    db.execute("INSERT OR IGNORE INTO worker_lanes VALUES(?,?,?,?)", (
        lane.tag, lane.shape.outputs, lane.shape.inputs, lane.overlay_slots,
    ))
    current = read_lane(db, lane.tag)
    if current != lane:
        raise ValueError("lane tag already names a different kernel profile")
    return current


def list_lanes(db):
    tags = db.execute("SELECT tag FROM worker_lanes ORDER BY tag").fetchall()
    return [read_lane(db, tag).wire() for (tag,) in tags]


def put_probe(db, document):
    """Keep ordinary input/output calibration fixtures with the base catalog."""
    base = read_base(db, document.get("base"))
    tag = name(document.get("probe"), "probe")
    actual = vector(document.get("values"), base.shape.inputs, "probe activation")
    expected = vector(document.get("expected"), base.shape.outputs, "expected probe",
                      MAX_INPUT_WORD**2 * base.shape.inputs)
    probe = Calibration(base.tag, tag, actual, expected)
    db.execute("INSERT OR IGNORE INTO projection_probes VALUES(?,?,?,?)", (
        base.tag, tag, encode(actual), encode(expected),
    ))
    if read_probe(db, base.tag, tag) != probe:
        raise ValueError("probe tag already identifies a different input/output pair")
    return probe


def read_probe(db, base_tag, tag):
    name(base_tag, "base")
    name(tag, "probe")
    shape = db.execute("SELECT activation,expected FROM projection_probes WHERE base=? AND tag=?", (
        base_tag, tag,
    )).fetchone()
    if shape is None:
        raise KeyError(f"unknown probe {tag} for base {base_tag}")
    return Calibration(base_tag, tag, tuple(json.loads(shape[0])), tuple(json.loads(shape[1])))


def review_base(db, tag):
    base = read_base(db, tag)
    rows = db.execute("SELECT tag FROM projection_probes WHERE base=? ORDER BY tag", (tag,))
    return dict(base.wire(), probes=[read_probe(db, tag, probe).wire() for (probe,) in rows],
                nonzero=sum(word != 0 for row in base.rows for word in row))
