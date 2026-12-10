from support import ProjectionCase


class TestAssembly(ProjectionCase):
    def test_exact_cancellation(self):
        artifact = self.prepare()
        payload = self.call("download", tag=artifact["tag"])["payload"]
        self.assertEqual(payload["dense"], ((3, 0, 2, -1), (2, 3, 4, -2), (0, 0, 4, 0), (-1, 0, -2, 6)))
        self.assertEqual(artifact["coefficient_words"], 16)

    def test_supplied_overlay_matches_exactly(self):
        self.prepare()
        artifact = self.overlay()
        self.assertEqual(artifact["coefficient_words"], 8)
        result = self.call("compare", tag=artifact["tag"], job="day-shards")
        self.assertTrue(result["exact"])
        self.assertEqual(result["differing_coefficients"], 0)

    def test_supplied_semantic_difference(self):
        self.prepare()
        self.call("supplied-overlay", base="decoder-q", tag="zero", source="manual", left=[[0]]*4, right=[[1,0,2,-1]])
        result = self.call("compare", tag="zero", job="day-shards")
        self.assertFalse(result["exact"])
        self.assertEqual(result["differing_coefficients"], 9)

    def test_factor_contract(self):
        with self.assertRaisesRegex(ValueError, "invalid width"):
            self.call("supplied-overlay", tag="bad", base="decoder-q", source="manual",
                      left=[[1]]*4, right=[[5, 6]])

    def test_tile_coordinates(self):
        self.prepare()
        changes = self.call("tile", tag="day", bounds=[0, 2, 2, 3])["changes"]
        self.assertEqual(changes, [dict(output=0, input=2, before=0, after=2),
                                   dict(output=1, input=2, before=0, after=4)])

    def test_arbitrary_precision_keeps_small_residual(self):
        def signed(key, scale, word):
            return dict(key=key, scale=scale, revision=0, output=[word,0,0,0], input=[word,0,0,0])
        rows = [signed("first", 10**9, 10**9), signed("little", 1, 1), signed("tail", -10**9, 10**9)]
        self.call("ingest", job="precision", base="decoder-q", shards=[dict(shard="rows", rows=rows)])
        self.call("export", job="precision", tag="precise")
        self.assertEqual(self.call("download", tag="precise")["payload"]["dense"][0][0], 3)

    def test_shape_is_rectangular(self):
        self.call("base", base="rectangle", shape=[2, 3], rows=[[0, 1, 0], [1, 0, 1]], checkpoint="rectangle")
        self.call("lane", lane="rect", shape=[2, 3], overlay_slots=0, artifact="rectangle")
        result = self.call("infer", lane="rect", values=[2, 3, 4])
        self.assertEqual(result["result"], [3, 6])

    def test_revision_comparison_keeps_exact_witnesses(self):
        self.prepare()
        observed = self.call("coefficient-diff", previous="decoder-q-base", current="day", limit=2)
        self.assertEqual(observed["mismatches"], 9)
        self.assertEqual(observed["maximum_change"], 4)
        self.assertEqual(observed["examples"], [
            dict(output=0, input=0, before=2, after=3),
            dict(output=0, input=2, before=0, after=2),
        ])
