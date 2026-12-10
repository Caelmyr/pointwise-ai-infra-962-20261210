import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from projection_port.__main__ import main
from projection_port.experiments import demo, fuzz, read_case
from projection_port.gateway.contracts import connect
from projection_port.gateway.http import route


class TestGateway(TestCase):
    def test_health_and_routes(self):
        self.assertEqual(route(":memory:", "GET", "/healthz"), (200, {"status": "ok"}))
        status, routes = route(":memory:", "GET", "/routes")
        self.assertEqual(status, 200)
        self.assertIn("POST /api/infer", routes)
        self.assertIn("POST /api/chunk", routes)

    def test_invalid_json(self):
        status, payload = route(":memory:", "POST", "/api/base", b"{incomplete")
        self.assertEqual(status, 400)
        self.assertIn("error", payload)

    def test_unknown_post(self):
        self.assertEqual(route(":memory:", "POST", "/api/invalid", b"{}")[0], 404)

    def test_body_must_be_object(self):
        self.assertEqual(route(":memory:", "POST", "/api/base", b"[]")[0], 400)

    def test_persisted_http_inference(self):
        with TemporaryDirectory() as temp:
            path = Path(temp) / "bridge.db"
            with connect(path) as db:
                demo(db, read_case())
            request = json.dumps(dict(lane="compat", values=[1,3,1,0])).encode()
            status, result = route(path, "POST", "/api/infer", request)
            self.assertEqual(status, 200)
            self.assertEqual(result["result"], [5,15,4,-3])

    def test_cli_fails_for_missing_file(self):
        with TemporaryDirectory() as temp:
            missing = Path(temp) / "not-there.json"
            from contextlib import redirect_stderr
            from io import StringIO
            with redirect_stderr(StringIO()) as stream:
                result = main(["--db", ":memory:", "call", "ingest", f"@{missing}"])
            self.assertEqual(result, 2)
            self.assertIn("error", json.loads(stream.getvalue()))

    def test_fuzz_seed_is_local(self):
        a = fuzz(4, 88, read_case())
        b = fuzz(4, 88, read_case())
        self.assertEqual(a, b)
        self.assertEqual(a["equivalent"], 4)
