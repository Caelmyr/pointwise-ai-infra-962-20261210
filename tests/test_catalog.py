from support import ProjectionCase
from projection_port.catalog.service import read_base


class TestCatalog(ProjectionCase):
    def test_read_base(self):
        base = read_base(self.db, "decoder-q")
        self.assertEqual(base.shape.wire(), [4, 4])
        self.assertEqual(base.rows[3][3], 5)
        self.assertEqual(len(base.digest), 64)

    def test_idempotent_base(self):
        original = self.call("base", **self.case["base"])
        again = self.call("base", **self.case["base"])
        self.assertEqual(original, again)

    def test_immutable_base(self):
        revised = self.case["base"]
        revised["rows"][0][0] = 23
        with self.assertRaisesRegex(ValueError, "different coefficients"):
            self.call("base", **revised)
        self.assertEqual(read_base(self.db, "decoder-q").rows[0][0], 2)

    def test_disallow_boolean_coefficients(self):
        revised = self.case["base"]
        revised["rows"][0][0] = False
        with self.assertRaisesRegex(ValueError, "invalid coefficients"):
            self.call("base", **revised)

    def test_immutable_lane(self):
        with self.assertRaisesRegex(ValueError, "different kernel"):
            self.call("lane", lane="compat", shape=[4, 4], overlay_slots=1)
        self.assertEqual(self.call("lanes")[0]["overlay_slots"], 0)

    def test_probe_round_trip(self):
        probe = self.call("probe", base="decoder-q", probe="ordinary", values=[1, 3, 1, 0], expected=[2, 9, 4, 0])
        review = self.call("base-review", base="decoder-q")
        self.assertEqual(review["probes"], [probe])
        self.assertEqual(review["nonzero"], 4)

    def test_blob_digest_checked_on_read(self):
        self.db.execute("UPDATE projections SET rows=replace(rows,'[2,','[8,')")
        with self.assertRaisesRegex(ValueError, "digest mismatch"):
            read_base(self.db, "decoder-q")
