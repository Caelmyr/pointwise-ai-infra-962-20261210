"""Repeatable end-to-end replay, load measurements, and repartition tests."""
from copy import deepcopy
import json
from pathlib import Path
import random
import time
import tracemalloc

from .gateway.contracts import connect
from .gateway.service import dispatch

FIXTURE = Path(__file__).resolve().parents[2] / "examples" / "replicas.json"


def read_case(path=FIXTURE):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def setup(db, case):
    base = dispatch(db, "base", case["base"])
    for lane in case["lanes"]:
        dispatch(db, "lane", lane)
    return base


def demo(db, case):
    base = setup(db, case)
    job = dispatch(db, "ingest", case["job"])
    tag = case["checkpoint"]
    package = dispatch(db, "export", dict(job=job["job"], tag=tag))
    initial = []
    for lane in case["lanes"]:
        dispatch(db, "mount", dict(lane=lane["lane"], artifact=tag))
        initial.append(dispatch(db, "infer", dict(lane=lane["lane"], values=case["activation"])))
    return dict(base=base, job=job, package=package, inference=initial)


def bench(rounds, count, case):
    if not 1 <= count <= 2048 or not 1 <= rounds <= 300:
        raise ValueError("benchmark rounds or microbatch outside bounds")
    with connect(":memory:") as db:
        demo(db, case)
        lane = case["lanes"][0]["lane"]
        request = dict(lane=lane, rows=[case["activation"]] * count)
        timings = []
        tracemalloc.start()
        try:
            for _ in range(rounds):
                start = time.perf_counter()
                receipt = dispatch(db, "infer-batch", request)
                timings.append(time.perf_counter() - start)
            peak = tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()
    p95 = sorted(timings)[(95 * len(timings) + 99) // 100 - 1]
    return dict(activations=rounds * count, rounds=rounds, p95_ms=p95 * 1000,
                throughput_per_second=rounds * count / sum(timings), peak_bytes=peak,
                checked_output=receipt["result"][-1])


def fuzz(rounds, seed, case):
    if not 1 <= rounds <= 5000:
        raise ValueError("fuzz rounds outside bounds")
    rng = random.Random(seed)
    with connect(":memory:") as db:
        canonical = demo(db, case)
    lane = case["lanes"][0]["lane"]
    incoming = case["job"]
    rows = [row for shard in incoming["shards"] for row in shard["rows"]]
    activation = case["activation"]
    for iteration in range(rounds):
        shards = []
        pending = deepcopy(rows)
        rng.shuffle(pending)
        while pending:
            count = rng.randint(1, len(pending))
            prefix, pending = pending[:count], pending[count:]
            shards.append(dict(shard=f"r{iteration}-{len(shards)}", rows=prefix))
        repacked = dict(case, job=dict(incoming, shards=shards))
        with connect(":memory:") as db:
            observed = demo(db, repacked)
            if observed["package"]["checksum"] != canonical["package"]["checksum"]:
                raise RuntimeError("equivalent replica repartition changed folded checkpoint")
            cuts = [i for i in range(1, len(activation)) if rng.randrange(2)] + [len(activation)]
            check = dispatch(db, "conservation", dict(lane=lane, values=activation, cuts=cuts))
            if not check["exact"]:
                raise RuntimeError("projected output changed after activation repartition")
    return dict(seed=seed, rounds=rounds, equivalent=rounds,
                checked_output=canonical["inference"][0]["result"])
