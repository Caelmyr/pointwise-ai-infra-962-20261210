"""Training-job publication: one exact update artifact, slot-aware adoption.

Principle
---------
A training job defines one precise signed-integer update ``Delta`` as the sum
of its *effective* contributions:

* each logical ``(key, revision)`` keeps only its highest revision;
* identical ``(key, revision, content)`` delivered by several replicas is
  one contribution;
* every surviving term is summed as an exact outer product, so positive and
  negative updates cancel across shards.

A release ships exactly **one** distribution artifact for that update: a
canonical minimum-rank integer overlay encoding ``Delta`` losslessly.  The
artifact is archived through the same byte/checksum ledger as every other
package.  Each registered worker lane is then checked against its *real*
kernel profile (shape, base digest and ``overlay_slots`` against the exact
factor rank); eligible lanes load the archived artifact through the normal
mount path and receive a new mount generation when they drift, while
ineligible lanes keep their current payload and the reason is persisted.

There is no operator-facing format switch and no per-lane variant: dense
folded checkpoints (``export``) and manually supplied factor packages
(``supplied-overlay``) remain available as independent operations, and
``detach``/``restore`` provide rollback to the resident base or any prior
generation.  An all-zero update needs no factor columns: the release records
the catalog base as the weight identity and every lane keeps its base
semantics.
"""
import json

from ..assembly.numeric import accumulate
from ..catalog.service import digest, list_lanes, name, read_base, read_lane
from ..contributions.service import read_job
from ..depot.service import compatible, mount
from ..depot.storage import fetch, persist, recall
from . import storage
from .factor import build_overlay_candidate

init = storage.init

PRINCIPLE = "single-exact-overlay"
PRINCIPLE_DETAIL = (
    "One release carries one artifact: the net effective update encoded as a "
    "canonical exact minimum-rank integer overlay. Lanes load it only when their "
    "actual shape/base and overlay slot count admit the precise factor rank; "
    "other lanes retain their current version with a persisted deferral reason. "
    "Dense folded export and external factor packages stay separate operations; "
    "detach/restore rolls a lane back."
)


def _lane_outcome(lane, required_rank, eligible, adopted, action, mounted,
                  reason, current):
    return dict(
        lane=lane.tag,
        shape=lane.shape.wire(),
        overlay_slots=lane.overlay_slots,
        required_rank=required_rank,
        eligible=eligible,
        adopted=adopted,
        action=action,
        generation=mounted.generation if mounted is not None else None,
        artifact=mounted.artifact if mounted is not None else None,
        checksum=mounted.checksum if mounted is not None else None,
        reason=reason,
        current_generation=current.generation if current is not None else None,
        current_artifact=current.artifact if current is not None else None,
        current_checksum=current.checksum if current is not None else None,
    )


def publish(db, document):
    if not isinstance(document, dict):
        raise ValueError("publish payload must be an object")
    job_name = name(document.get("job"), "job")
    ledger = read_job(db, job_name)
    base = read_base(db, ledger.base)
    delta = accumulate(base.shape, ledger.terms)
    nonzero = sum(value != 0 for row in delta for value in row)
    delta_digest = digest([base.shape.wire(), [list(row) for row in delta]])
    zero = nonzero == 0

    release_id = name(document.get("release") or f"rel-{ledger.digest}", "release")
    existing = storage.get_release_row(db, release_id)
    if existing is not None and existing[4] != ledger.digest:
        raise ValueError(f"release {release_id!r} already records a different effective job basis")

    if zero:
        record = dict(
            release=release_id, job=job_name, base=base.tag, base_digest=base.digest,
            job_digest=ledger.digest, principle=PRINCIPLE, format="zero-base",
            artifact=None, checksum=None, rank=0, zero=True, nonzero=0,
            delta_digest=delta_digest, scope=[],
        )
        outcomes = []
        for profile in list_lanes(db):
            lane = read_lane(db, profile["lane"])
            current = recall(db, lane.tag)
            if lane.shape != base.shape:
                outcomes.append(_lane_outcome(
                    lane, 0, False, False, "deferred", None,
                    f"lane shape {lane.shape.wire()} differs from job base shape {base.shape.wire()}",
                    current))
            else:
                outcomes.append(_lane_outcome(
                    lane, 0, True, False, "retained-base", None,
                    "exact update is zero; the catalog base already carries the committed weights",
                    current))
        storage.upsert_release(db, record, outcomes)
        return read_release(db, {"release": release_id})

    artifact_tag = name(document.get("tag") or f"pub-{ledger.digest}", "artifact")
    candidate = build_overlay_candidate(artifact_tag, base, ledger.digest, delta)
    archive = persist(db, candidate)
    required_rank = archive.candidate.rank

    outcomes = []
    scope = []
    for profile in list_lanes(db):
        lane = read_lane(db, profile["lane"])
        current = recall(db, lane.tag)
        try:
            compatible(db, lane, archive)
        except ValueError as exc:
            outcomes.append(_lane_outcome(
                lane, required_rank, False, False, "deferred", None, str(exc), current))
            continue
        before = current
        mounted = mount(db, lane.tag, archive.candidate.tag)
        action = "already-current" if before is not None and before.checksum == archive.checksum else "mounted"
        outcomes.append(_lane_outcome(
            lane, required_rank, True, True, action, mounted, None, mounted))
        scope.append(lane.tag)

    record = dict(
        release=release_id, job=job_name, base=base.tag, base_digest=base.digest,
        job_digest=ledger.digest, principle=PRINCIPLE, format="overlay",
        artifact=archive.candidate.tag, checksum=archive.checksum,
        rank=required_rank, zero=False, nonzero=nonzero, delta_digest=delta_digest,
        scope=scope,
    )
    storage.upsert_release(db, record, outcomes)
    return read_release(db, {"release": release_id})


def _enrich(db, wire, row):
    wire["update"]["shape"] = read_base(db, row[2]).shape.wire()
    if wire["artifact"] is not None:
        wire["artifact"] = fetch(db, wire["artifact"]).wire()
    # Merge the live mount state so review/consumption entries can see whether
    # the release artifact is still the worker's current payload (the outcome
    # columns above stay the publication-time adoption receipt).
    using = []
    for lane in wire["lanes"]:
        live = recall(db, lane["lane"])
        lane["current"] = _mount_dict(live)
        if wire["checksum"] is not None:
            lane["active"] = live is not None and live.checksum == wire["checksum"]
            if lane["active"]:
                using.append(lane["lane"])
        else:
            lane["active"] = None
    wire["using_release"] = using
    wire["deferred"] = [
        dict(lane=item["lane"], reason=item["reason"], current=item["current"])
        for item in wire["lanes"] if not item["eligible"]
    ]
    return wire


def _mount_dict(current):
    if current is None:
        return None
    return dict(generation=current.generation, artifact=current.artifact,
                checksum=current.checksum)


def _release_wire(row, outcome_rows):
    (release, job, base, base_digest, job_digest, principle, fmt, artifact,
     checksum, rank, zero, nonzero, delta_digest, scope_raw) = row
    lanes = []
    using_release = []
    for (lane, shape_raw, slots, required_rank, eligible, adopted, action,
         generation, art_tag, chk, reason, cur_gen, cur_art, cur_chk) in outcome_rows:
        current = dict(generation=cur_gen, artifact=cur_art, checksum=cur_chk) if cur_gen is not None else None
        active = None
        if checksum is not None:
            active = cur_chk == checksum
            if active:
                using_release.append(lane)
        lanes.append(dict(
            lane=lane, shape=json.loads(shape_raw), overlay_slots=slots,
            required_rank=required_rank, eligible=bool(eligible), adopted=bool(adopted),
            action=action, generation=generation, artifact=art_tag, checksum=chk,
            reason=reason, current=current, active=active,
        ))
    scope = json.loads(scope_raw)
    return dict(
        release=release, job=job, base=base, base_digest=base_digest,
        job_digest=job_digest, principle=principle, principle_detail=PRINCIPLE_DETAIL,
        format=fmt, zero=bool(zero), artifact=artifact, artifact_tag=artifact,
        checksum=checksum,
        update=dict(shape=None, rank=rank, nonzero_coefficients=nonzero, digest=delta_digest),
        scope=scope, adopted_lanes=list(scope), using_release=using_release,
        lanes=lanes,
        deferred=[dict(lane=item["lane"], reason=item["reason"], current=item["current"])
                  for item in lanes if not item["eligible"]],
        deferred_lanes=[item["lane"] for item in lanes if not item["eligible"]],
        retained=[item["lane"] for item in lanes if item["action"] == "retained-base"],
    )


def read_release(db, document):
    if not isinstance(document, dict):
        raise ValueError("release lookup payload must be an object")
    release_id = document.get("release")
    if release_id is not None:
        name(release_id, "release")
        row = storage.get_release_row(db, release_id)
        if row is None:
            raise KeyError(f"unknown release {release_id}")
    else:
        job_name = name(document.get("job"), "job")
        row = storage.latest_release_for_job(db, job_name)
        if row is None:
            raise KeyError(f"no published release for job {job_name}")
    wire = _release_wire(row, storage.outcome_rows(db, row[0]))
    return _enrich(db, wire, row)


def list_releases(db, document):
    job = document.get("job") if isinstance(document, dict) else None
    if job is not None:
        name(job, "job")
    rows = storage.list_release_rows(db, job)
    return dict(releases=[
        _enrich(db, _release_wire(row, storage.outcome_rows(db, row[0])), row)
        for row in rows
    ])
