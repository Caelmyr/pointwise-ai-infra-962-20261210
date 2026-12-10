"""Public business operations for assembling and executing projection layers."""
from ..assembly import service as assembly
from ..catalog import service as catalog
from ..certification import service as certification
from ..contributions import service as contributions
from ..depot import service as depot
from ..release import service as release
from ..runner import service as runner
from ..sessions import service as sessions
from .contracts import transaction


def add_base(db, payload):
    base = catalog.register_base(db, payload)
    response = base.wire()
    if "checkpoint" in payload:
        response["checkpoint"] = depot.persist(db, assembly.from_base(db, base.tag, payload["checkpoint"])).wire()
    return response


def add_lane(db, payload):
    lane = catalog.register_lane(db, payload)
    response = lane.wire()
    if "artifact" in payload:
        response["mount"] = depot.mount(db, lane.tag, payload["artifact"]).wire()
    return response


def store_overlay(db, payload):
    return depot.persist(db, assembly.supplied_overlay(db, payload)).wire()


def deploy(db, payload):
    return depot.mount(db, payload.get("lane"), payload.get("artifact"), payload.get("expected")).wire()


def detach(db, payload):
    lane = payload.get("lane")
    mount, archived, base = depot.resolve(db, lane)
    if archived.candidate.format != "overlay":
        raise ValueError("only an attached overlay can be detached")
    resident = depot.persist(db, assembly.resident_base(db, base.tag, payload.get("tag")))
    return depot.mount(db, lane, resident.candidate.tag, mount.generation).wire()


def start(db, payload):
    return sessions.open_request(db, payload.get("request"), payload.get("lane")).wire()


def add_chunk(db, payload):
    return sessions.append(db, payload.get("request"), payload.get("start"), payload.get("values")).wire()


def export(db, payload):
    candidate = assembly.from_job(db, payload.get("job"), payload.get("tag"))
    return depot.persist(db, candidate).wire()


OPERATIONS = {
    "base": add_base,
    "probe": lambda db, p: catalog.put_probe(db, p).wire(),
    "base-review": lambda db, p: catalog.review_base(db, p.get("base")),
    "lane": add_lane,
    "ingest": lambda db, p: contributions.ingest(db, p).wire(),
    "contribution": lambda db, p: contributions.inspect_term(db, p.get("job"), p.get("key")),
    "shards": lambda db, p: contributions.shard_report(db, p.get("job")),
    "preview": contributions.preview,
    "inspect": lambda db, p: assembly.inspect_job(db, p.get("job")),
    "export": export,
    "publish": release.publish,
    "release": lambda db, p: release.read_release(db, p),
    "releases": lambda db, p: release.list_releases(db, p),
    "supplied-overlay": store_overlay,
    "artifact": lambda db, p: depot.fetch(db, p.get("tag")).wire(),
    "download": lambda db, p: depot.download(db, p.get("tag")),
    "archives": lambda db, p: depot.archives_for_base(db, catalog.read_base(db, p.get("base")).tag),
    "tile": lambda db, p: assembly.describe_tile(db, depot.fetch(db, p.get("tag")).candidate, p.get("bounds")),
    "coefficient-diff": lambda db, p: assembly.coefficient_diff(
        db, depot.fetch(db, p.get("previous")).candidate, depot.fetch(db, p.get("current")).candidate,
        p.get("limit", 8),
    ),
    "deployment-inventory": lambda db, p: depot.deployment_inventory(db, p.get("tag")),
    "compare": lambda db, p: assembly.compare_candidate(db, p.get("job"), depot.fetch(db, p.get("tag")).candidate),
    "availability": lambda db, p: depot.availability(db, p.get("tag")),
    "mount": deploy,
    "restore": lambda db, p: depot.restore(db, p.get("lane"), p.get("generation"), p.get("expected")).wire(),
    "detach": detach,
    "history": lambda db, p: depot.lane_history(db, p.get("lane")),
    "infer": lambda db, p: runner.evaluate(db, p).wire(),
    "conservation": runner.conservation,
    "infer-batch": lambda db, p: runner.batch(db, p.get("lane"), p.get("rows")),
    "batch-delta": lambda db, p: runner.batch_delta(db, p.get("first"), p.get("second"), p.get("rows")),
    "run-probe": lambda db, p: runner.run_probe(db, p.get("lane"), p.get("probe")),
    "compare-lanes": lambda db, p: runner.compare_lanes(db, p.get("values"), p.get("first"), p.get("second")),
    "column": lambda db, p: runner.column(db, p.get("lane"), p.get("index")),
    "review": certification.issue,
    "review-status": lambda db, p: certification.status(db, p.get("review")),
    "review-compare": lambda db, p: certification.compare_reviews(db, p.get("first"), p.get("second")),
    "artifact-reviews": lambda db, p: certification.by_artifact(db, p.get("artifact")),
    "review-list": lambda db, p: certification.inventory(db, p.get("job")),
    "review-candidates": lambda db, p: certification.release_candidates(db, p.get("job")),
    "review-repeat": lambda db, p: certification.rerun(db, p.get("review"), p.get("next")),
    "open": start,
    "chunk": add_chunk,
    "request": lambda db, p: sessions.load(db, p.get("request")).wire(),
    "recheck": lambda db, p: sessions.recheck(db, p.get("request")),
    "queue": lambda db, p: sessions.reopenable(db, p.get("lane")),
    "request-counts": lambda db, p: sessions.progress_counts(db, p.get("lane")),
    "fragment": lambda db, p: sessions.locate_fragment(db, p.get("request"), p.get("coordinate")),
    "response": lambda db, p: sessions.response(db, p.get("request")),
    "lanes": lambda db, p: catalog.list_lanes(db),
}


def dispatch(db, operation, payload):
    if operation not in OPERATIONS:
        raise KeyError(f"unknown operation {operation}")
    if not isinstance(payload, dict):
        raise ValueError("operation payload must be an object")
    with transaction(db):
        return OPERATIONS[operation](db, payload)
