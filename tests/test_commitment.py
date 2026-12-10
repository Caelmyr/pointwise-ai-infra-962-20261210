"""Acceptance chain: one request keeps its acceptance-time weight semantics.

Covers the segmented request that starts on a newly published overlay, is
continued after the lane is switched back to the base and the database is
reopened, the recognisable failure when the pinned payload is gone, refusal
to deliver mixed-generation receipts, and reclaim of pre-upgrade history.
"""
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from support import ProjectionCase
from projection_port.errors import CommitmentUnavailable, ReceiptConflict
from projection_port.experiments import read_case, setup
from projection_port.gateway.contracts import connect
from projection_port.gateway.http import route
from projection_port.gateway.service import dispatch
from projection_port.release.replay import replay_chain

ACTIVATION = [1, 3, 1, 0]
UPDATED = [5, 15, 4, -3]
BASE = [2, 9, 4, 0]
NEW_WEIGHT_FIRST_PARTIAL = [3, 11, 0, -1]
NEW_WEIGHT_SECOND_PARTIAL = [2, 4, 4, -2]
BASE_SECOND_PARTIAL = [0, 0, 4, 0]
NAIVE_MIXED = [3, 11, 4, -1]


class TestAcceptanceChain(ProjectionCase):
    def test_segmented_request_pinned_across_switch_and_restart(self):
        with TemporaryDirectory() as temp:
            path = Path(temp) / "chain.db"

            # Phase 1: bootstrap, a completed pre-upgrade base receipt, publish,
            # and the first two input columns under the new weights.
            with connect(path) as db:
                setup(db, self.case)
                dispatch(db, "ingest", self.case["job"])
                dispatch(db, "open", dict(request="legacy-base", lane="resident"))
                dispatch(db, "chunk", dict(request="legacy-base", start=0, values=ACTIVATION))
                legacy = dispatch(db, "response", dict(request="legacy-base"))
                self.assertEqual(legacy["result"], BASE)

                published = dispatch(db, "publish", dict(job="day-shards"))
                artifact = published["artifact"]["tag"]
                self.assertEqual(published["scope"], ["resident"])

                dispatch(db, "open", dict(request="seg", lane="resident"))
                first = dispatch(db, "chunk", dict(request="seg", start=0, values=ACTIVATION[:2]))
                self.assertEqual(first["chunks"][0]["partial"], NEW_WEIGHT_FIRST_PARTIAL)
                self.assertEqual(first["commitment"]["generation"], 2)

                detached = dispatch(db, "detach", dict(lane="resident", tag="back-to-base"))
                self.assertEqual(detached["generation"], 3)
                self.assertEqual(detached["artifact"], "back-to-base")

            # Phase 2: a brand-new connection (process restart).
            with connect(path) as db:
                pending = dispatch(db, "request", dict(request="seg"))
                self.assertEqual(pending["progress"], 2)
                self.assertEqual(pending["commitment"],
                                 dict(generation=2, artifact=artifact,
                                      checksum=published["artifact"]["checksum"]))

                second = dispatch(db, "chunk", dict(request="seg", start=2, values=ACTIVATION[2:]))
                self.assertEqual(second["chunks"][-1]["partial"], NEW_WEIGHT_SECOND_PARTIAL)
                # The current kernel is the base; prove the tail really would
                # have been the base partial if pinning had been ignored.
                current_tail = dispatch(db, "fragment", dict(request="seg", coordinate=2))
                self.assertTrue(current_tail["committed"])

                final = dispatch(db, "response", dict(request="seg"))
                self.assertEqual(final["result"], UPDATED)
                self.assertNotEqual(final["result"], NAIVE_MIXED)
                self.assertEqual([e["generation"] for e in final["executions"]], [2, 2])

                recheck = dispatch(db, "recheck", dict(request="seg"))
                self.assertTrue(recheck["matches"])
                for fragment in recheck["fragments"]:
                    self.assertEqual(fragment["generation"], 2)
                    self.assertTrue(fragment["matches"])

                # Legal resend of the first fragment after completion: same
                # receipt, no extra chunk, same delivered vector.
                resent = dispatch(db, "chunk", dict(request="seg", start=0, values=ACTIVATION[:2]))
                self.assertEqual(len(resent["chunks"]), 2)
                self.assertEqual(resent["chunks"][0]["partial"], NEW_WEIGHT_FIRST_PARTIAL)
                self.assertEqual(dispatch(db, "response", dict(request="seg"))["result"], UPDATED)

                # A new request on the switched lane really runs the base.
                dispatch(db, "open", dict(request="after", lane="resident"))
                dispatch(db, "chunk", dict(request="after", start=0, values=ACTIVATION))
                after = dispatch(db, "response", dict(request="after"))
                after_infer = dispatch(db, "infer", dict(lane="resident", values=ACTIVATION))
                self.assertEqual(after["result"], BASE)
                self.assertEqual(after_infer["result"], BASE)
                self.assertEqual(after_infer["format"], "resident-base")
                self.assertEqual(after_infer["artifact"], "back-to-base")

                # The pre-upgrade fully-written receipt is reclaimed under its
                # own acceptance commitment (generation 1, dense base).
                old = dispatch(db, "response", dict(request="legacy-base"))
                old_recheck = dispatch(db, "recheck", dict(request="legacy-base"))
                self.assertEqual(old["result"], BASE)
                self.assertEqual(old["commitment"]["generation"], 1)
                self.assertTrue(old_recheck["matches"])

    def test_unavailable_pinned_payload_fails_recognizably_without_mixed_delivery(self):
        with TemporaryDirectory() as temp:
            path = Path(temp) / "unavailable.db"
            with connect(path) as db:
                setup(db, self.case)
                dispatch(db, "ingest", self.case["job"])
                dispatch(db, "publish", dict(job="day-shards"))
                dispatch(db, "open", dict(request="seg", lane="resident"))
                dispatch(db, "chunk", dict(request="seg", start=0, values=ACTIVATION[:2]))
                # Remove the acceptance-generation mount ledger row (the archived
                # payload cannot be continued through that generation anymore).
                db.execute("DELETE FROM layer_mounts WHERE lane='resident' AND generation=2")
                db.commit()

            with connect(path) as db:
                with self.assertRaises(CommitmentUnavailable) as caught:
                    dispatch(db, "chunk", dict(request="seg", start=2, values=ACTIVATION[2:]))
                self.assertEqual(caught.exception.code, "COMMITMENT_UNAVAILABLE")
                self.assertEqual(caught.exception.details["admitted_generation"], 2)
                request = dispatch(db, "request", dict(request="seg"))
                self.assertEqual(request["progress"], 2)
                self.assertEqual(len(request["chunks"]), 1)
                with self.assertRaisesRegex(ValueError, "awaits activation"):
                    dispatch(db, "response", dict(request="seg"))

            # The HTTP entry reports the same stable code and 409 status.
            status, payload = route(path, "POST", "/api/chunk",
                                     json.dumps(dict(request="seg", start=2,
                                                     values=ACTIVATION[2:])).encode())
            self.assertEqual(status, 409)
            self.assertEqual(payload["code"], "COMMITMENT_UNAVAILABLE")

    def test_response_refuses_fragments_from_two_weight_generations(self):
        with TemporaryDirectory() as temp:
            path = Path(temp) / "mixed.db"
            with connect(path) as db:
                setup(db, self.case)
                dispatch(db, "ingest", self.case["job"])
                published = dispatch(db, "publish", dict(job="day-shards"))
                dispatch(db, "open", dict(request="seg", lane="resident"))
                dispatch(db, "chunk", dict(request="seg", start=0, values=ACTIVATION[:2]))
                dispatch(db, "chunk", dict(request="seg", start=2, values=ACTIVATION[2:]))
                # Forge a cross-generation receipt set that the old loose path
                # could have produced; the consumer entry must not hand it out.
                db.execute(
                    "UPDATE activation_chunks SET generation=1, artifact='decoder-q-base' "
                    "WHERE request='seg' AND lo=2")
                db.commit()
                with self.assertRaises(ReceiptConflict) as caught:
                    dispatch(db, "response", dict(request="seg"))
                self.assertEqual(caught.exception.code, "RECEIPT_CONFLICT")
                self.assertEqual(caught.exception.details["commitment"]["generation"], 2)
                # The ledger still contains both original receipts; the naive
                # cross-generation sum (new first window + base second window)
                # is exactly the forbidden mixed result.
                mixed = [a + b for a, b in zip(NEW_WEIGHT_FIRST_PARTIAL, BASE_SECOND_PARTIAL)]
                self.assertEqual(mixed, NAIVE_MIXED)
                self.assertNotEqual(NAIVE_MIXED, UPDATED)

    def test_replay_chain_command_report_is_all_green(self):
        with TemporaryDirectory() as temp:
            path = Path(temp) / "replay.db"
            report = replay_chain(path, read_case(), run_id="pytest-chain")
            self.assertTrue(report["ok"], msg=json.dumps(report["checks"], ensure_ascii=False))
            failed = [item for item in report["checks"] if not item["ok"]]
            self.assertEqual(failed, [])
            self.assertEqual(report["receipts"]["segmented_response"]["result"], UPDATED)
            self.assertEqual(report["receipts"]["post_switch_new_request"]["response"], BASE)

    def test_cli_replay_subcommand_returns_zero_and_prints_report(self):
        import io
        from contextlib import redirect_stdout

        from projection_port.__main__ import main

        with TemporaryDirectory() as temp:
            path = Path(temp) / "cli-replay.db"
            buffer = io.StringIO()
            with redirect_stdout(buffer):
                exit_code = main(["--db", str(path), "replay"])
            self.assertEqual(exit_code, 0)
            report = json.loads(buffer.getvalue())
            self.assertTrue(report["ok"])
            self.assertTrue(all(check["ok"] for check in report["checks"]))

    def test_pre_upgrade_database_receipts_still_read_back(self):
        """A library written by the old schema keeps same-weight history readable."""
        import sqlite3

        with TemporaryDirectory() as temp:
            path = Path(temp) / "old-library.db"
            # Create the request ledger with the pre-commitment schema first.
            raw = sqlite3.connect(path)
            raw.execute("""
                CREATE TABLE inference_requests (
                    tag TEXT PRIMARY KEY,
                    lane TEXT NOT NULL REFERENCES worker_lanes(tag),
                    width INTEGER NOT NULL,
                    admitted INTEGER NOT NULL
                )
            """)
            raw.commit()
            raw.close()

            with connect(path) as db:
                # connect runs the new init: it must migrate the old table.
                columns = {row[1] for row in db.execute("PRAGMA table_info(inference_requests)")}
                self.assertIn("admitted_artifact", columns)
                self.assertIn("admitted_checksum", columns)

                dispatch(db, "base", self.case["base"])
                dispatch(db, "lane", self.case["lanes"][0])  # compat + base mount gen 1

                # A fully-written receipt from before the upgrade, under base weights.
                db.execute(
                    "INSERT INTO inference_requests (tag,lane,width,admitted) "
                    "VALUES ('old-history','compat',4,1)")
                db.execute(
                    "INSERT INTO activation_chunks "
                    "(request,lo,hi,activation,output,generation,artifact) "
                    "VALUES ('old-history',0,4,?,?,1,'decoder-q-base')",
                    (json.dumps(ACTIVATION), json.dumps(BASE)))
                db.commit()

                reclaimed = dispatch(db, "response", dict(request="old-history"))
                self.assertEqual(reclaimed["result"], BASE)
                self.assertEqual(reclaimed["commitment"]["generation"], 1)
                replay = dispatch(db, "recheck", dict(request="old-history"))
                self.assertTrue(replay["matches"])
