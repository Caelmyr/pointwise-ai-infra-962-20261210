"""Durable ledger for training-job publications and per-lane decisions."""
import json

from ..catalog.service import encode


def init(db):
    db.execute("""
        CREATE TABLE IF NOT EXISTS training_releases (
            seq INTEGER PRIMARY KEY AUTOINCREMENT,
            release TEXT NOT NULL UNIQUE,
            job TEXT NOT NULL REFERENCES projection_jobs(job),
            base TEXT NOT NULL,
            base_digest TEXT NOT NULL,
            job_digest TEXT NOT NULL,
            principle TEXT NOT NULL,
            format TEXT NOT NULL,
            artifact TEXT REFERENCES layer_artifacts(tag),
            checksum TEXT,
            rank INTEGER NOT NULL,
            zero INTEGER NOT NULL,
            nonzero INTEGER NOT NULL,
            delta_digest TEXT NOT NULL,
            scope TEXT NOT NULL
        )
    """)
    db.execute("""
        CREATE TABLE IF NOT EXISTS release_lane_outcomes (
            release TEXT NOT NULL REFERENCES training_releases(release) ON DELETE CASCADE,
            lane TEXT NOT NULL REFERENCES worker_lanes(tag),
            shape TEXT NOT NULL,
            slots INTEGER NOT NULL,
            required_rank INTEGER NOT NULL,
            eligible INTEGER NOT NULL,
            adopted INTEGER NOT NULL,
            action TEXT NOT NULL,
            generation INTEGER,
            artifact TEXT REFERENCES layer_artifacts(tag),
            checksum TEXT,
            reason TEXT,
            current_generation INTEGER,
            current_artifact TEXT,
            current_checksum TEXT,
            PRIMARY KEY(release,lane)
        )
    """)


def upsert_release(db, record, outcomes):
    """Replace the decision snapshot for one release identity.

    Mount history in ``layer_mounts`` is append-only and remains the audit
    trail of what workers actually loaded; this table records the publication
    decision and its latest evaluated scope.
    """
    db.execute("DELETE FROM release_lane_outcomes WHERE release=?", (record["release"],))
    db.execute("""
        INSERT OR REPLACE INTO training_releases
            (release,job,base,base_digest,job_digest,principle,format,artifact,checksum,
             rank,zero,nonzero,delta_digest,scope)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
    """, (
        record["release"], record["job"], record["base"], record["base_digest"],
        record["job_digest"], record["principle"], record["format"], record["artifact"],
        record["checksum"], record["rank"], 1 if record["zero"] else 0, record["nonzero"],
        record["delta_digest"], encode(record["scope"]),
    ))
    for item in outcomes:
        db.execute("""
            INSERT INTO release_lane_outcomes
                (release,lane,shape,slots,required_rank,eligible,adopted,action,
                 generation,artifact,checksum,reason,current_generation,current_artifact,
                 current_checksum)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        """, (
            record["release"], item["lane"], encode(item["shape"]), item["overlay_slots"],
            item["required_rank"], 1 if item["eligible"] else 0, 1 if item["adopted"] else 0,
            item["action"], item.get("generation"), item.get("artifact"), item.get("checksum"),
            item.get("reason"), item.get("current_generation"), item.get("current_artifact"),
            item.get("current_checksum"),
        ))


def get_release_row(db, release):
    return db.execute("""
        SELECT release,job,base,base_digest,job_digest,principle,format,artifact,checksum,
               rank,zero,nonzero,delta_digest,scope
        FROM training_releases WHERE release=?
    """, (release,)).fetchone()


def latest_release_for_job(db, job):
    return db.execute("""
        SELECT release,job,base,base_digest,job_digest,principle,format,artifact,checksum,
               rank,zero,nonzero,delta_digest,scope
        FROM training_releases WHERE job=? ORDER BY seq DESC LIMIT 1
    """, (job,)).fetchone()


def list_release_rows(db, job=None):
    if job is None:
        return db.execute("""
            SELECT release,job,base,base_digest,job_digest,principle,format,artifact,checksum,
                   rank,zero,nonzero,delta_digest,scope
            FROM training_releases ORDER BY seq
        """).fetchall()
    return db.execute("""
        SELECT release,job,base,base_digest,job_digest,principle,format,artifact,checksum,
               rank,zero,nonzero,delta_digest,scope
        FROM training_releases WHERE job=? ORDER BY seq
    """, (job,)).fetchall()


def outcome_rows(db, release):
    return db.execute("""
        SELECT lane,shape,slots,required_rank,eligible,adopted,action,generation,artifact,
               checksum,reason,current_generation,current_artifact,current_checksum
        FROM release_lane_outcomes WHERE release=? ORDER BY lane
    """, (release,)).fetchall()
