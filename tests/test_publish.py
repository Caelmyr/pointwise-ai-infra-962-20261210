"""Training-job publication: exact reduction, canonical factors and slot adoption."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from support import ProjectionCase
from projection_port.experiments import setup
from projection_port.gateway.contracts import connect
from projection_port.gateway.http import route
from projection_port.gateway.service import dispatch


def publish_case_db(path, case, job=None, release=None, tag=None):
    """Build a file-backed work library with the sample case and publish it."""
    with connect(path) as db:
        setup(db, case)
        dispatch(db, "ingest", job or case["job"])
        payload = dict(job=(job or case["job"])["job"])
        if release is not None:
            payload["release"] = release
        if tag is not None:
            payload["tag"] = tag
        return dispatch(db, "publish", payload)


class TestPublishSample(ProjectionCase):
    def test_sample_release_mixes_adoption_by_real_slots(self):
        self.call("ingest", **self.case["job"])
        published = self.call("publish", job="day-shards")

        self.assertEqual(published["principle"], "single-exact-overlay")
        self.assertEqual(published["format"], "overlay")
        self.assertFalse(published["zero"])
        self.assertEqual(published["update"]["rank"], 1)
        self.assertEqual(published["artifact"]["format"], "overlay")
        self.assertEqual(published["artifact"]["overlay_rank"], 1)
        self.assertEqual(published["artifact"]["coefficient_words"], 8)
        self.assertEqual(published["scope"], ["resident"])

        by_lane = {lane["lane"]: lane for lane in published["lanes"]}
        self.assertFalse(by_lane["compat"]["eligible"])
        self.assertFalse(by_lane["compat"]["adopted"])
        self.assertEqual(by_lane["compat"]["action"], "deferred")
        self.assertIn("overlay rank", by_lane["compat"]["reason"])
        self.assertTrue(by_lane["resident"]["eligible"])
        self.assertTrue(by_lane["resident"]["adopted"])
        self.assertEqual(by_lane["resident"]["generation"], 2)

        compat = self.call("infer", lane="compat", values=[1, 3, 1, 0])
        resident = self.call("infer", lane="resident", values=[1, 3, 1, 0])
        self.assertEqual(compat["result"], [2, 9, 4, 0])
        self.assertEqual(compat["artifact"], "decoder-q-base")
        self.assertEqual(compat["generation"], 1)
        self.assertEqual(resident["result"], [5, 15, 4, -3])
        self.assertEqual(resident["artifact"], published["artifact"]["tag"])
        self.assertEqual(resident["format"], "overlay")
        self.assertEqual(resident["generation"], 2)

        readback = self.call("release", release=published["release"])
        self.assertEqual(readback["artifact"]["tag"], published["artifact"]["tag"])
        self.assertEqual(readback["scope"], ["resident"])
        self.assertEqual({item["lane"]: item["active"] for item in readback["lanes"]},
                         {"compat": False, "resident": True})
        listed = self.call("releases", job="day-shards")["releases"]
        self.assertEqual([item["release"] for item in listed], [published["release"]])

    def test_published_factors_are_itemwise_equivalent_to_folded_reference(self):
        self.prepare()  # ingest + dense export tag "day"
        published = self.call("publish", job="day-shards")
        tag = published["artifact"]["tag"]

        compare = self.call("compare", job="day-shards", tag=tag)
        self.assertTrue(compare["exact"])
        self.assertEqual(compare["differing_coefficients"], 0)

        review = self.call("review", review="publish-review", job="day-shards",
                           artifact=tag, sample_limit=32)
        self.assertTrue(review["exact"])
        self.assertEqual(review["mismatches"], 0)

        downloaded = self.call("download", tag=tag)["payload"]
        left = downloaded["left"]
        right = downloaded["right"]
        base = self.case["base"]["rows"]
        dense = self.call("download", tag="day")["payload"]["dense"]
        for i in range(4):
            for j in range(4):
                factor_value = sum(left[i][k] * right[k][j] for k in range(len(right)))
                self.assertEqual(base[i][j] + factor_value, dense[i][j])
        # The canonical rank-one factors match the known logical correction.
        self.assertEqual([list(row) for row in left], [[1], [2], [0], [-1]])
        self.assertEqual([list(row) for row in right], [[1, 0, 2, -1]])

    def test_republish_is_idempotent_and_keeps_one_artifact(self):
        self.call("ingest", **self.case["job"])
        first = self.call("publish", job="day-shards")
        second = self.call("publish", job="day-shards")
        self.assertEqual(first["release"], second["release"])
        self.assertEqual(first["artifact"]["tag"], second["artifact"]["tag"])
        self.assertEqual(second["lanes"][1]["action"], "already-current")
        history = self.call("history", lane="resident")
        self.assertEqual([mount["generation"] for mount in history], [1, 2])
        inventory = self.call("deployment-inventory", tag=first["artifact"]["tag"])
        resident = next(lane for lane in inventory["lanes"] if lane["lane"] == "resident")
        self.assertEqual(resident["generations"], [2])
        self.assertTrue(resident["active"])

    def test_release_tag_cannot_name_a_different_basis(self):
        self.call("ingest", **self.case["job"])
        self.call("publish", job="day-shards", release="fixed-release")
        self.call("ingest", job="late", base="decoder-q", shards=[dict(shard="late", rows=[
            dict(key="correction", revision=2, scale=2, output=[1, 2, 0, -1],
                 input=[1, 0, 2, -1]),
        ])])
        with self.assertRaisesRegex(ValueError, "different effective job basis"):
            self.call("publish", job="late", release="fixed-release")

    def test_zero_update_keeps_the_catalog_base(self):
        # Echo and compensate are the same rank-one contribution with opposite
        # scales delivered by different shards; their net update is exactly 0.
        job = dict(job="cancelled", base="decoder-q", shards=[
            dict(shard="west", rows=[
                dict(key="echo", revision=0, scale=1, output=[0, 1, 1, 0],
                     input=[2, 1, 0, 1]),
            ]),
            dict(shard="north", rows=[
                dict(key="compensate", revision=0, scale=-1, output=[0, 1, 1, 0],
                     input=[2, 1, 0, 1]),
            ]),
        ])
        self.call("ingest", **job)
        published = self.call("publish", job="cancelled")
        self.assertTrue(published["zero"])
        self.assertEqual(published["format"], "zero-base")
        self.assertIsNone(published["artifact"])
        self.assertEqual(published["update"]["rank"], 0)
        self.assertEqual(published["scope"], [])
        self.assertEqual(set(published["retained"]), {"compat", "resident"})
        for lane in ("compat", "resident"):
            receipt = self.call("infer", lane=lane, values=[1, 3, 1, 0])
            self.assertEqual(receipt["result"], [2, 9, 4, 0])
            self.assertEqual(receipt["artifact"], "decoder-q-base")
        readback = self.call("release", job="cancelled")
        self.assertTrue(readback["zero"])

    def test_rank_two_update_is_deferred_by_one_slot_and_adopted_by_four(self):
        self.call("lane", lane="narrow", shape=[4, 4], overlay_slots=1, artifact="decoder-q-base")
        self.call("lane", lane="wide", shape=[4, 4], overlay_slots=4, artifact="decoder-q-base")
        job = dict(job="day-two", base="decoder-q", shards=[dict(shard="pair", rows=[
            dict(key="axis-u", revision=0, scale=1, output=[1, 0, 0, 0], input=[1, 0, 0, 0]),
            dict(key="axis-v", revision=0, scale=1, output=[0, 1, 0, 0], input=[0, 1, 0, 0]),
        ])])
        self.call("ingest", **job)
        published = self.call("publish", job="day-two")
        self.assertEqual(published["update"]["rank"], 2)
        self.assertEqual(published["scope"], ["wide"])
        outcomes = {lane["lane"]: lane for lane in published["lanes"]}
        for lane in ("compat", "resident", "narrow"):
            self.assertFalse(outcomes[lane]["eligible"], lane)
            self.assertIn("overlay rank", outcomes[lane]["reason"])
        self.assertTrue(outcomes["wide"]["adopted"])

        narrow = self.call("infer", lane="narrow", values=[1, 3, 1, 0])
        wide = self.call("infer", lane="wide", values=[1, 3, 1, 0])
        self.assertEqual(narrow["result"], [2, 9, 4, 0])
        self.assertEqual(narrow["artifact"], "decoder-q-base")
        self.assertEqual(wide["result"], [3, 12, 4, 0])
        self.assertEqual(wide["artifact"], published["artifact"]["tag"])
        self.assertTrue(self.call("compare", job="day-two",
                                  tag=published["artifact"]["tag"])["exact"])

    def test_reorder_repartition_resend_give_same_judgment_and_scope(self):
        from copy import deepcopy

        original_job = self.case["job"]
        with TemporaryDirectory() as temp:
            path = Path(temp) / "a.db"
            first = publish_case_db(path, self.case, job=original_job)
            repacked = deepcopy(original_job)
            rows = [row for shard in reversed(repacked["shards"]) for row in reversed(shard["rows"])]
            repacked["shards"] = [dict(shard="repacked", rows=rows)]
            path_b = Path(temp) / "b.db"
            second = publish_case_db(path_b, self.case, job=repacked)

        self.assertEqual(first["release"], second["release"])
        self.assertEqual(first["job_digest"], second["job_digest"])
        self.assertEqual(first["artifact"]["tag"], second["artifact"]["tag"])
        self.assertEqual(first["artifact"]["checksum"], second["artifact"]["checksum"])
        self.assertEqual(first["scope"], ["resident"])
        self.assertEqual(second["scope"], ["resident"])
        self.assertEqual(
            [(lane["lane"], lane["eligible"], lane["required_rank"], lane["reason"])
             for lane in first["lanes"]],
            [(lane["lane"], lane["eligible"], lane["required_rank"], lane["reason"])
             for lane in second["lanes"]],
        )
        self.assertEqual(first["lanes"][1]["generation"], second["lanes"][1]["generation"])

    def test_release_ledger_survives_database_reopen(self):
        with TemporaryDirectory() as temp:
            path = Path(temp) / "reopen.db"
            published = publish_case_db(path, self.case)
            with connect(path) as db:
                back = dispatch(db, "release", dict(release=published["release"]))
                self.assertEqual(back["artifact"]["tag"], published["artifact"]["tag"])
                self.assertEqual(back["scope"], ["resident"])
                self.assertEqual(len(back["lanes"]), 2)

    def test_cli_publish_subcommand_prints_real_inference_receipts(self):
        import io
        from contextlib import redirect_stdout

        from projection_port.__main__ import main

        with TemporaryDirectory() as temp:
            path = Path(temp) / "cli-publish.db"
            buffer = io.StringIO()
            with redirect_stdout(buffer):
                exit_code = main(["--db", str(path), "publish", "--case",
                                  str(Path(__file__).resolve().parents[1] / "examples" / "replicas.json")])
            self.assertEqual(exit_code, 0)
            report = json.loads(buffer.getvalue())
            self.assertEqual(report["scope"], ["resident"])
            self.assertEqual(report["inference"]["compat"]["result"], [2, 9, 4, 0])
            self.assertEqual(report["inference"]["resident"]["result"], [5, 15, 4, -3])

    def test_http_publish_and_release_routes(self):
        with TemporaryDirectory() as temp:
            path = Path(temp) / "http.db"
            with connect(path) as db:
                setup(db, self.case)
                dispatch(db, "ingest", self.case["job"])
            status, payload = route(path, "POST", "/api/publish",
                                     json.dumps(dict(job="day-shards")).encode())
            self.assertEqual(status, 200, payload)
            self.assertEqual(payload["scope"], ["resident"])
            status, payload = route(path, "POST", "/api/infer",
                                     json.dumps(dict(lane="resident",
                                                     values=[1, 3, 1, 0])).encode())
            self.assertEqual(status, 200)
            self.assertEqual(payload["result"], [5, 15, 4, -3])
            status, payload = route(path, "POST", "/api/release",
                                     json.dumps(dict(job="day-shards")).encode())
            self.assertEqual(status, 200)
            self.assertEqual(payload["using_release"], ["resident"])
