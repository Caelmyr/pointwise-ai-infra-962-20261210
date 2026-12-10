from support import ProjectionCase


class TestRunner(ProjectionCase):
    def test_projection_uses_mounted_payload(self):
        self.prepare()
        self.call("mount", lane="compat", artifact="day")
        response = self.call("infer", lane="compat", values=[1,3,1,0])
        self.assertEqual(response["result"], [5,15,4,-3])
        self.assertEqual(response["artifact"], "day")

    def test_nondivisible_tail(self):
        self.prepare()
        self.call("mount", lane="compat", artifact="day")
        observed = self.call("conservation", lane="compat", cuts=[3,4], values=[1,3,1,0])
        self.assertEqual(observed["divided"]["windows"][-1]["window"], [3,4])
        self.assertEqual(observed["divided"]["result"], [5,15,4,-3])
        self.assertTrue(observed["exact"])

    def test_overlay_compute_and_detach(self):
        self.overlay()
        self.call("mount", lane="resident", artifact="overlay")
        active = self.call("infer", lane="resident", values=[1,3,1,0])
        self.call("detach", lane="resident", tag="bare")
        quiet = self.call("infer", lane="resident", values=[1,3,1,0])
        self.assertEqual((active["format"], active["coefficient_words"], active["result"]),
                         ("overlay", 8, [5,15,4,-3]))
        self.assertEqual((quiet["format"], quiet["coefficient_words"], quiet["result"]),
                         ("resident-base", 0, [2,9,4,0]))

    def test_microbatch_has_no_cross_example_memory(self):
        rows = [[0,0,0,0], [1,3,1,0], [-1,-3,-1,0], [1,3,1,0]]
        expected = [[0,0,0,0], [2,9,4,0], [-2,-9,-4,0], [2,9,4,0]]
        self.assertEqual(self.call("infer-batch", lane="compat", rows=rows)["result"], expected)

    def test_read_unit_column(self):
        self.prepare()
        self.call("mount", lane="compat", artifact="day")
        self.assertEqual(self.call("column", lane="compat", index=2)["result"], [2,4,4,-2])

    def test_incomplete_conservation_rejected(self):
        with self.assertRaisesRegex(ValueError, "cover the input width"):
            self.call("conservation", lane="compat", cuts=[1,3], values=[1,3,1,0])

    def test_calibration_uses_active_kernel(self):
        self.call("probe", base="decoder-q", probe="site", values=[1,3,1,0], expected=[2,9,4,0])
        self.assertTrue(self.call("run-probe", lane="compat", probe="site")["matches"])
        self.prepare()
        self.call("mount", lane="compat", artifact="day")
        probe = self.call("run-probe", lane="compat", probe="site")
        self.assertFalse(probe["matches"])
        self.assertEqual(probe["offsets"][0], dict(output=0, observed=5, expected=2))

    def test_batch_deltas_preserve_input_positions(self):
        self.prepare()
        self.call("mount", lane="resident", artifact="day")
        check = self.call("batch-delta", first="compat", second="resident",
                          rows=[[0,0,0,0], self.case["activation"]])
        self.assertEqual(check["examples"], 2)
        self.assertEqual(check["first"]["generation"], 1)
        self.assertEqual(check["second"]["generation"], 2)
        self.assertEqual(check["differences"], [dict(index=1, first=[2,9,4,0], second=[5,15,4,-3])])
