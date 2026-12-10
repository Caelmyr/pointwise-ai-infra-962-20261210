from support import ProjectionCase


class TestDepot(ProjectionCase):
    def test_live_compatibility(self):
        overlay = self.overlay()
        lanes = self.call("availability", tag=overlay["tag"])["lanes"]
        self.assertEqual([lane["eligible"] for lane in lanes], [False, True])
        with self.assertRaisesRegex(ValueError, "cannot load"):
            self.call("mount", lane="compat", artifact=overlay["tag"])
        self.assertEqual(len(self.call("history", lane="compat")), 1)

    def test_mount_replay_is_idempotent(self):
        checkpoint = self.prepare()
        first = self.call("mount", lane="compat", artifact=checkpoint["tag"], expected=1)
        again = self.call("mount", lane="compat", artifact=checkpoint["tag"])
        self.assertEqual(first, again)
        self.assertEqual(len(self.call("history", lane="compat")), 2)

    def test_compare_and_set(self):
        self.prepare()
        with self.assertRaisesRegex(ValueError, "has changed"):
            self.call("mount", lane="compat", artifact="day", expected=0)
        self.assertEqual(len(self.call("history", lane="compat")), 1)

    def test_restore_appends_history(self):
        self.prepare()
        self.call("mount", lane="compat", artifact="day")
        restored = self.call("restore", lane="compat", generation=1, expected=2)
        self.assertEqual((restored["artifact"], restored["generation"]), ("decoder-q-base", 3))
        self.assertEqual(len(self.call("history", lane="compat")), 3)

    def test_replays_preserve_base_after_overlay_detach(self):
        self.overlay()
        self.call("mount", lane="resident", artifact="overlay")
        self.call("detach", lane="resident", tag="resident-base")
        older = self.call("restore", lane="resident", generation=2)
        self.assertEqual(older["artifact"], "overlay")
        self.assertEqual(self.call("infer", lane="compat", values=[1,3,1,0])["result"], [2,9,4,0])

    def test_payload_digest_checked(self):
        self.prepare()
        self.db.execute("UPDATE layer_artifacts SET payload=? WHERE tag=?", (b'{"dense":[]}', "day"))
        self.db.commit()
        with self.assertRaisesRegex(ValueError, "failed verification"):
            self.call("artifact", tag="day")

    def test_archive_list_scoped_to_base(self):
        self.prepare()
        self.call("base", base="independent", shape=[1, 1], rows=[[3]], checkpoint="independent-checkpoint")
        found = self.call("archives", base="decoder-q")
        self.assertEqual([x["tag"] for x in found], ["day", "decoder-q-base"])

    def test_deployment_inventory_separates_live_and_historical(self):
        self.prepare()
        for lane in ("compat", "resident"):
            self.call("mount", lane=lane, artifact="day")
        self.call("restore", lane="resident", generation=1)
        observed = self.call("deployment-inventory", tag="day")
        self.assertEqual(observed["lanes"], [
            dict(lane="compat", generations=[2], active=True),
            dict(lane="resident", generations=[2], active=False),
        ])
