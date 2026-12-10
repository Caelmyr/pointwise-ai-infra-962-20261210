"""Repeatable end-to-end replay of the publish + cross-generation session chain.

The chain is the acceptance scenario from the task brief:

1. Load ``examples/replicas.json`` (base + two lanes, both on the base
   checkpoint) and record a *completed* base-weight receipt on the
   ``resident`` lane before any upgrade.
2. Publish the training job's single exact overlay release; verify through
   real mount and inference receipts that ``resident`` (one factor slot)
   serves ``[5,15,4,-3]`` while ``compat`` (zero slots) stays on the base
   with ``[2,9,4,0]``; the archived factors compare exactly and a unit-vector
   review reports zero mismatches.
3. Open a segmented request on ``resident`` and execute the first two input
   columns under the new weights; detach the lane back to the catalog base;
   close and reopen the database; submit the last two columns.  The request
   is continued under its acceptance-time generation and the delivered full
   result is ``[5,15,4,-3]``; the legal resend of the first fragment does not
   duplicate anything.
4. A new request on the switched lane really executes the base and returns
   ``[2,9,4,0]``; the pre-upgrade completed receipt is reclaimed unchanged
   through the same consumer entry and replays on its original generation.
5. A rank-two update against a one-slot lane is truthfully deferred: that
   worker keeps its existing version while a four-slot lane adopts the exact
   rank-two artifact.  The release ledger survives the reopen.

``replay_chain`` opens the database in separate connections between phases so
the restart is real.  It returns a report whose ``ok`` flag is true only when
every check passed; the CLI ``replay`` subcommand prints it and exits non-zero
on failure.
"""
from ..experiments import read_case, setup
from ..gateway.contracts import connect
from ..gateway.service import dispatch

EXPECTED_UPDATED = [5, 15, 4, -3]
EXPECTED_BASE = [2, 9, 4, 0]
FIRST_WINDOW_PARTIAL_UPDATED = [3, 11, 0, -1]
SECOND_WINDOW_PARTIAL_UPDATED = [2, 4, 4, -2]
NAIVE_MIXED_RESULT = [3, 11, 4, -1]


def _check(report, name, condition, detail=None):
    ok = bool(condition)
    report["checks"].append(dict(name=name, ok=ok, detail=detail))
    return ok


def _infer(db, lane, values):
    return dispatch(db, "infer", dict(lane=lane, values=list(values)))


def replay_chain(db_path, case=None, run_id=None):
    case = case or read_case()
    activation = list(case.get("activation", EXPECTED_BASE))
    job_name = case["job"]["job"]
    run_id = run_id or "run" + str(__import__("time").time_ns())
    report = dict(run_id=run_id, db=str(db_path), ok=False, checks=[], receipts={})
    checks = report["checks"]

    legacy_tag = f"legacy-base-{run_id}"
    segment_tag = f"segment-{run_id}"
    after_tag = f"after-switch-{run_id}"
    review_tag = f"publish-review-{run_id}"
    detach_tag = f"replay-resident-base-{run_id}"

    # ---- Phase 1: bootstrap, pre-upgrade receipt, publish, first fragment ----
    with connect(db_path) as db:
        setup(db, case)
        dispatch(db, "ingest", case["job"])
        lane_names = [lane["lane"] for lane in case["lanes"]]
        resident = next(name for name in lane_names if name == "resident")
        compat = next(name for name in lane_names if name == "compat")

        dispatch(db, "open", dict(request=legacy_tag, lane=resident))
        dispatch(db, "chunk", dict(request=legacy_tag, start=0, values=activation))
        legacy_before = dispatch(db, "response", dict(request=legacy_tag))
        _check(report, "pre-upgrade completed receipt uses base weights",
               legacy_before["result"] == EXPECTED_BASE, legacy_before["result"])

        published = dispatch(db, "publish", dict(job=job_name))
        artifact_tag = published["artifact"]["tag"]
        report["receipts"]["publish"] = dict(
            release=published["release"], artifact=published["artifact"],
            principle=published["principle"], rank=published["update"]["rank"],
            scope=published["scope"], deferred=published["deferred"],
        )
        _check(report, "release chooses the single exact-overlay principle",
               published["principle"] == "single-exact-overlay"
               and published["format"] == "overlay" and published["zero"] is False
               and published["update"]["rank"] == 1,
               dict(principle=published["principle"], rank=published["update"]["rank"]))
        _check(report, "one overlay artifact carries the rank-one update",
               published["artifact"]["format"] == "overlay"
               and published["artifact"]["overlay_rank"] == 1
               and published["artifact"]["coefficient_words"] == 8,
               published["artifact"])
        _check(report, "only the one-slot resident lane is in the adoption scope",
               published["scope"] == [resident], published["scope"])
        compat_outcome = next(lane for lane in published["lanes"] if lane["lane"] == compat)
        _check(report, "zero-slot compat is deferred with the slot reason",
               compat_outcome["eligible"] is False and compat_outcome["adopted"] is False
               and "overlay rank" in (compat_outcome["reason"] or ""), compat_outcome)

        comparison = dispatch(db, "compare", dict(job=job_name, tag=artifact_tag))
        _check(report, "published factors replay the training job coefficient-by-coefficient",
               comparison["exact"] is True and comparison["differing_coefficients"] == 0,
               comparison)
        review = dispatch(db, "review", dict(review=review_tag, job=job_name,
                                              artifact=artifact_tag, sample_limit=32))
        _check(report, "independent unit-vector review finds zero deviations",
               review["exact"] is True and review["mismatches"] == 0, review)

        compat_infer = _infer(db, compat, activation)
        resident_infer = _infer(db, resident, activation)
        report["receipts"]["post_publish_inference"] = {
            compat: dict(result=compat_infer["result"], artifact=compat_infer["artifact"],
                         generation=compat_infer["generation"], format=compat_infer["format"]),
            resident: dict(result=resident_infer["result"], artifact=resident_infer["artifact"],
                           generation=resident_infer["generation"], format=resident_infer["format"]),
        }
        _check(report, "compat actually executes the original base [2,9,4,0]",
               compat_infer["result"] == EXPECTED_BASE
               and compat_infer["artifact"] == "decoder-q-base"
               and compat_infer["format"] == "dense", compat_infer)
        _check(report, "resident really loads the published overlay and returns [5,15,4,-3]",
               resident_infer["result"] == EXPECTED_UPDATED
               and resident_infer["artifact"] == artifact_tag
               and resident_infer["format"] == "overlay"
               and resident_infer["generation"] == 2, resident_infer)

        # Segmented request: first two input columns while the new weights live.
        dispatch(db, "open", dict(request=segment_tag, lane=resident))
        first = dispatch(db, "chunk", dict(request=segment_tag, start=0, values=activation[:2]))
        first_partial = first["chunks"][0]["partial"]
        _check(report, "first window partial under new weights is [3,11,0,-1]",
               first_partial == FIRST_WINDOW_PARTIAL_UPDATED, first_partial)
        _check(report, "first fragment receipt is pinned to the overlay generation",
               first["chunks"][0]["generation"] == 2 and first["chunks"][0]["artifact"] == artifact_tag,
               first["chunks"][0])

        # Operator rolls the worker back to the resident base pointer.
        detached = dispatch(db, "detach", dict(lane=resident, tag=detach_tag))
        _check(report, "detach switches resident to a resident-base generation",
               detached["artifact"] == detach_tag and detached["generation"] == 3, detached)

    # ---- Phase 2: brand-new connection (process restart), finish the chain ----
    with connect(db_path) as db:
        readback = dispatch(db, "release", dict(release=published["release"]))
        _check(report, "release choice/artifact/scope/reasons survive database reopen",
               readback["artifact"] and readback["artifact"]["tag"] == artifact_tag
               and readback["scope"] == [resident]
               and {lane["lane"]: lane["reason"] for lane in readback["lanes"] if lane["lane"] == compat},
               readback)
        resident_live = next(lane for lane in readback["lanes"] if lane["lane"] == resident)
        _check(report, "read-back merges live mount state after detach",
               resident_live["active"] is False and resident_live["current"]["artifact"] == detach_tag,
               resident_live)

        pending = dispatch(db, "request", dict(request=segment_tag))
        _check(report, "open request resumes at coordinate 2 with the acceptance commitment",
               pending["progress"] == 2 and pending["commitment"]["generation"] == 2
               and pending["commitment"]["artifact"] == artifact_tag, pending["commitment"])

        second = dispatch(db, "chunk", dict(request=segment_tag, start=2, values=activation[2:]))
        second_partial = second["chunks"][-1]["partial"]
        _check(report, "last window is continued under the accepted overlay, not the current base",
               second_partial == SECOND_WINDOW_PARTIAL_UPDATED, second_partial)

        final = dispatch(db, "response", dict(request=segment_tag))
        report["receipts"]["segmented_response"] = final
        _check(report, "segmented request delivers the acceptance-time result [5,15,4,-3]",
               final["result"] == EXPECTED_UPDATED and final["commitment"]["generation"] == 2
               and final["result"] != NAIVE_MIXED_RESULT, final)

        replayed = dispatch(db, "recheck", dict(request=segment_tag))
        _check(report, "actual replay of both fragments matches their receipts on generation 2",
               replayed["matches"] is True
               and all(fragment["generation"] == 2 and fragment["matches"]
                       for fragment in replayed["fragments"]), replayed)

        resent = dispatch(db, "chunk", dict(request=segment_tag, start=0, values=activation[:2]))
        after_resend = dispatch(db, "response", dict(request=segment_tag))
        _check(report, "legal resend of the first fragment is idempotent and never doubles sums",
               len(resent["chunks"]) == 2 and resent["chunks"][0]["partial"] == FIRST_WINDOW_PARTIAL_UPDATED
               and after_resend["result"] == EXPECTED_UPDATED,
               dict(chunks=len(resent["chunks"]), result=after_resend["result"]))

        # A brand-new request after the switch must really execute the base.
        dispatch(db, "open", dict(request=after_tag, lane=resident))
        dispatch(db, "chunk", dict(request=after_tag, start=0, values=activation))
        after_response = dispatch(db, "response", dict(request=after_tag))
        after_infer = _infer(db, resident, activation)
        report["receipts"]["post_switch_new_request"] = dict(
            response=after_response["result"], infer=after_infer)
        _check(report, "new request after switch executes the base and returns [2,9,4,0]",
               after_response["result"] == EXPECTED_BASE
               and after_infer["result"] == EXPECTED_BASE
               and after_infer["format"] == "resident-base"
               and after_infer["artifact"] == detach_tag,
               dict(response=after_response, infer=after_infer))

        # The pre-upgrade fully-written receipt is reclaimed under its own commitment.
        old_response = dispatch(db, "response", dict(request=legacy_tag))
        old_recheck = dispatch(db, "recheck", dict(request=legacy_tag))
        report["receipts"]["legacy_reclaim"] = dict(response=old_response, recheck=old_recheck)
        _check(report, "pre-upgrade same-weight history is read back unchanged [2,9,4,0]",
               old_response["result"] == EXPECTED_BASE
               and old_response["commitment"]["generation"] == 1
               and old_recheck["matches"] is True
               and all(fragment["generation"] == 1 for fragment in old_recheck["fragments"]),
               old_response)

        # ---- Rank-two update vs a one-slot worker: truthful over-slot delivery ----
        dispatch(db, "lane", dict(lane="narrow", shape=[4, 4], overlay_slots=1,
                                   artifact="decoder-q-base"))
        dispatch(db, "lane", dict(lane="wide", shape=[4, 4], overlay_slots=4,
                                   artifact="decoder-q-base"))
        rank_two_job = dict(job="day-two", base="decoder-q", shards=[dict(shard="pair", rows=[
            dict(key="axis-u", revision=0, scale=1, output=[1, 0, 0, 0], input=[1, 0, 0, 0]),
            dict(key="axis-v", revision=0, scale=1, output=[0, 1, 0, 0], input=[0, 1, 0, 0]),
        ])])
        dispatch(db, "ingest", rank_two_job)
        published_two = dispatch(db, "publish", dict(job="day-two"))
        report["receipts"]["rank_two_publish"] = dict(
            release=published_two["release"], rank=published_two["update"]["rank"],
            artifact=published_two["artifact"]["tag"], scope=published_two["scope"],
            deferred=published_two["deferred"])
        narrow = _infer(db, "narrow", activation)
        wide = _infer(db, "wide", activation)
        narrow_release = next(lane for lane in published_two["lanes"] if lane["lane"] == "narrow")
        wide_release = next(lane for lane in published_two["lanes"] if lane["lane"] == "wide")
        _check(report, "rank-two release has exactly two factor columns",
               published_two["update"]["rank"] == 2
               and published_two["artifact"]["overlay_rank"] == 2)
        _check(report, "one-slot narrow lane is deferred for exceeding slots and keeps base delivery",
               narrow_release["eligible"] is False
               and "overlay rank" in (narrow_release["reason"] or "")
               and narrow["result"] == EXPECTED_BASE
               and narrow["artifact"] == "decoder-q-base", narrow)
        _check(report, "four-slot wide lane adopts the exact rank-two update [3,12,4,0]",
               wide_release["adopted"] is True and wide["result"] == [3, 12, 4, 0]
               and wide["artifact"] == published_two["artifact"]["tag"]
               and wide["format"] == "overlay", wide)
        compare_two = dispatch(db, "compare", dict(job="day-two", tag=published_two["artifact"]["tag"]))
        _check(report, "rank-two overlay is coefficient-by-coefficient exact",
               compare_two["exact"] is True and compare_two["differing_coefficients"] == 0,
               compare_two)

        releases = dispatch(db, "releases", dict())
        _check(report, "both publications are listed from the reopened ledger",
               {item["job"] for item in releases["releases"]} == {job_name, "day-two"},
               [item["release"] for item in releases["releases"]])

    report["ok"] = all(item["ok"] for item in checks)
    return report
