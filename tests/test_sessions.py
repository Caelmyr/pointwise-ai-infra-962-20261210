from pathlib import Path
from tempfile import TemporaryDirectory

from support import ProjectionCase
from projection_port.experiments import setup
from projection_port.gateway.contracts import connect
from projection_port.gateway.service import dispatch


class TestSessions(ProjectionCase):
    def test_static_release_contiguous_request(self):
        self.call("open", request="q1", lane="compat")
        first = self.call("chunk", request="q1", start=0, values=[1,3])
        self.assertEqual(first["progress"], 2)
        self.assertIsNone(first["result"])
        self.call("chunk", request="q1", start=2, values=[1,0])
        final = self.call("response", request="q1")
        self.assertEqual(final["coverage"], [[0,2], [2,4]])
        self.assertEqual(final["result"], [2,9,4,0])

    def test_fragment_retry_does_not_reapply(self):
        self.call("open", request="q1", lane="compat")
        first = self.call("chunk", request="q1", start=0, values=[1,3])
        self.assertEqual(first, self.call("chunk", request="q1", start=0, values=[1,3]))
        self.assertEqual(len(first["chunks"]), 1)

    def test_crossing_committed_boundary_rejected(self):
        self.call("open", request="q1", lane="compat")
        self.call("chunk", request="q1", start=0, values=[1,3])
        with self.assertRaisesRegex(ValueError, "overlaps"):
            self.call("chunk", request="q1", start=1, values=[3,1])
        self.assertEqual(self.call("request", request="q1")["progress"], 2)

    def test_partial_response_unavailable(self):
        self.call("open", request="q1", lane="compat")
        with self.assertRaisesRegex(ValueError, "awaits activation"):
            self.call("response", request="q1")

    def test_resume_after_reopen(self):
        with TemporaryDirectory() as temp:
            path = Path(temp) / "inference.db"
            with connect(path) as db:
                setup(db, self.case)
                dispatch(db, "open", dict(request="refresh", lane="compat"))
                dispatch(db, "chunk", dict(request="refresh", start=0, values=[1,3,1]))
            with connect(path) as db:
                queue = dispatch(db, "queue", dict(lane="compat"))
                self.assertEqual(queue["requests"][0]["progress"], 3)
                dispatch(db, "chunk", dict(request="refresh", start=3, values=[0]))
                self.assertEqual(dispatch(db, "response", dict(request="refresh"))["result"], [2,9,4,0])

    def test_request_accounting(self):
        for tag in ("wait", "done"):
            self.call("open", request=tag, lane="compat")
        self.call("chunk", request="done", start=0, values=[1,3,1,0])
        self.assertEqual(self.call("request-counts", lane="compat"),
                         dict(lane="compat", admitted=2, complete=1, waiting=1))

    def test_recheck_reexecutes_original_receipt(self):
        self.call("open", request="active", lane="compat")
        self.call("chunk", request="active", start=0, values=[2])
        self.prepare()
        self.call("mount", lane="compat", artifact="day")
        report = self.call("recheck", request="active")
        self.assertTrue(report["matches"])
        self.assertEqual(report["fragments"][0]["replayed"], [4,0,0,0])

    def test_fragment_lookup_has_half_open_coordinates(self):
        self.call("open", request="q1", lane="compat")
        self.call("chunk", request="q1", start=0, values=[1,3])
        observation = self.call("fragment", request="q1", coordinate=1)
        self.assertTrue(observation["committed"])
        self.assertEqual(observation["activation"], 3)
        self.assertEqual(observation["fragment"]["partial"], [2,9,0,0])
        tail = self.call("fragment", request="q1", coordinate=2)
        self.assertFalse(tail["committed"])
        self.assertEqual(tail["progress"], 2)
