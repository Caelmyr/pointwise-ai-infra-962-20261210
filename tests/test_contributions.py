from copy import deepcopy

from support import ProjectionCase
from projection_port.gateway.contracts import connect
from projection_port.experiments import setup
from projection_port.gateway.service import dispatch


class TestContributions(ProjectionCase):
    def test_mask_precedes_revision(self):
        got = self.call("ingest", **self.case["job"])
        result = self.call("inspect", job=got["job"])
        self.assertEqual((got["received"], got["padded"], got["used"]), (6, 1, 3))
        self.assertEqual(result["row_totals"], [2, 4, 0, -2])

    def test_permutation_and_repartition(self):
        original = self.call("ingest", **self.case["job"])
        other = deepcopy(self.case["job"])
        rows = [item for shard in reversed(other["shards"]) for item in reversed(shard["rows"])]
        other["shards"] = [{"shard": "repacked", "rows": rows}]
        with connect(":memory:") as db:
            setup(db, self.case)
            repacked = dispatch(db, "ingest", other)
        self.assertEqual(original["digest"], repacked["digest"])
        self.assertNotEqual(original["shards"], repacked["shards"])

    def test_duplicate_replica_delivery(self):
        original = self.call("ingest", **self.case["job"])
        self.assertEqual(original, self.call("ingest", **self.case["job"]))
        origins = self.call("shards", job=original["job"])
        self.assertEqual(origins["sources"]["correction"], ["east", "north"])

    def test_all_padding_keeps_base(self):
        self.call("ingest", job="padding", base="decoder-q", shards=[dict(shard="tail", rows=[dict(active=False)])])
        job = self.call("inspect", job="padding")
        self.assertEqual(job["used"], 0)
        self.assertEqual(job["row_totals"], [0, 0, 0, 0])
        self.call("export", job="padding", tag="padding")
        self.call("mount", lane="compat", artifact="padding")
        self.assertEqual(self.call("infer", lane="compat", values=[1, 3, 1, 0])["result"], [2, 9, 4, 0])

    def test_conflicting_equal_revision_rolls_back(self):
        self.call("ingest", **self.case["job"])
        bad = deepcopy(self.case["job"]["shards"][0])
        bad["shard"] = "bad"
        bad["rows"][0]["scale"] = 3
        with self.assertRaisesRegex(ValueError, "conflicting contribution"):
            self.call("ingest", job="day-shards", base="decoder-q", shards=[bad])
        self.assertNotIn("bad", self.call("inspect", job="day-shards")["shards"])

    def test_original_worker_rewrite_rejected(self):
        self.call("ingest", **self.case["job"])
        bad = deepcopy(self.case["job"])
        bad["shards"][0]["rows"] = []
        with self.assertRaisesRegex(ValueError, "different content"):
            self.call("ingest", **bad)

    def test_preview_is_read_only(self):
        preview = self.call("preview", **self.case["job"])
        self.assertEqual(preview["used"], 3)
        with self.assertRaises(KeyError):
            self.call("inspect", job="day-shards")

    def test_term_diagnostic_tracks_only_valid_revisions(self):
        self.call("ingest", **self.case["job"])
        observation = self.call("contribution", job="day-shards", key="correction")
        self.assertEqual(observation["contribution"]["revision"], 1)
        self.assertEqual(observation["revisions"], [
            dict(revision=0, shards=["east"], effective=False),
            dict(revision=1, shards=["east", "north"], effective=True),
        ])
