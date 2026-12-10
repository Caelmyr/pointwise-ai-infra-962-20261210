from support import ProjectionCase


class TestCertification(ProjectionCase):
    def review(self, artifact="day", tag="r1", sample_limit=8):
        return self.call("review", review=tag, job="day-shards", artifact=artifact, sample_limit=sample_limit)

    def add_revision(self):
        self.call("ingest", job="day-shards", base="decoder-q", shards=[dict(shard="late", rows=[
            dict(key="correction", revision=2, scale=2, output=[1,2,0,-1], input=[1,0,2,-1]),
        ])])

    def test_folded_revision_basis(self):
        archived = self.prepare()
        issued = self.review()
        self.assertEqual(issued["checksum"], archived["checksum"])
        self.assertEqual(issued["job_digest"], archived["source"])
        self.assertEqual(issued["witnesses"], [])
        self.assertEqual(issued["mismatches"], 0)
        self.assertTrue(issued["exact"])

    def test_overlay_review_without_mounting(self):
        self.prepare()
        self.overlay()
        received = self.review("overlay")
        self.assertTrue(received["exact"])
        for worker in ("compat", "resident"):
            run = self.call("infer", lane=worker, values=self.case["activation"])
            self.assertEqual(run["artifact"], "decoder-q-base")
            self.assertEqual(run["result"], [2,9,4,0])

    def test_witness_count_independent_of_sample_limit(self):
        self.prepare()
        recorded = self.review("decoder-q-base", sample_limit=1)
        self.assertFalse(recorded["exact"])
        self.assertEqual(recorded["mismatches"], 9)
        self.assertEqual(recorded["witnesses"], [dict(input=0, output=0, observed=2, expected=3)])
        expanded = self.review("decoder-q-base", tag="r2", sample_limit=32)
        self.assertEqual(expanded["mismatches"], len(expanded["witnesses"]))

    def test_new_effective_revision_invalidates_old_review(self):
        self.prepare()
        old = self.review()
        self.assertTrue(self.call("review-status", review="r1")["current"])
        self.add_revision()
        live = self.call("review-status", review="r1")
        self.assertFalse(live["current"])
        self.assertEqual(live["stale_reasons"], ["effective contribution set changed"])
        self.assertEqual(live["job_digest"], old["job_digest"])

    def test_replay_retains_review_history(self):
        self.prepare()
        original = self.review()
        self.add_revision()
        self.assertEqual(self.review(), original)
        second = self.call("review-repeat", review="r1", next="r2")
        self.assertEqual(second["earlier_job_digest"], original["job_digest"])
        self.assertEqual(second["mismatches"], 9)
        self.assertFalse(second["exact"])
        inventory = self.call("review-list", job="day-shards")
        self.assertEqual([item["current"] for item in inventory], [False, True])

    def test_review_name_cannot_be_repurposed(self):
        self.prepare()
        self.review()
        with self.assertRaisesRegex(ValueError, "different review plan"):
            self.review("decoder-q-base")
        with self.assertRaisesRegex(ValueError, "fresh tag"):
            self.call("review-repeat", review="r1", next="r1")
        self.assertEqual(len(self.call("review-list", job="day-shards")), 1)

    def test_review_wrong_base_avoids_false_success(self):
        self.prepare()
        self.call("base", base="different", shape=[4,4], rows=[[0]*4]*4, checkpoint="unrelated")
        with self.assertRaisesRegex(ValueError, "have different bases"):
            self.review("unrelated")
        self.assertEqual(self.call("review-list", job="day-shards"), [])

    def test_archive_review_report_excludes_old_exact_vouches(self):
        self.prepare()
        self.review()
        self.assertEqual(self.call("artifact-reviews", artifact="day")["applicable_passes"], 1)
        self.add_revision()
        self.review(tag="r2")
        report = self.call("artifact-reviews", artifact="day")
        self.assertEqual(report["count"], 2)
        self.assertEqual(report["applicable_passes"], 0)
        result = self.call("review-compare", first="r1", second="r2")
        self.assertFalse(result["comparable"])
        self.assertIsNone(result["mismatch_change"])

    def test_candidate_inventory_deduplicates_reviewed_bytes(self):
        artifact = self.prepare()
        self.review()
        self.review(tag="r2")
        self.review("decoder-q-base", tag="r3")
        candidates = self.call("review-candidates", job="day-shards")["candidates"]
        self.assertEqual(candidates, [dict(artifact="day", checksum=artifact["checksum"],
                                           review="r1", job_digest=artifact["source"])])
        self.add_revision()
        self.assertEqual(self.call("review-candidates", job="day-shards")["candidates"], [])
