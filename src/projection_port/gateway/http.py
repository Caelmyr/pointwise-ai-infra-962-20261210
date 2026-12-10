"""Expose the same operation contract over a local HTTP server."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from urllib.parse import unquote, urlsplit

from ..errors import PortError
from .contracts import MAX_BODY, connect
from .service import dispatch, OPERATIONS


def route(db_path, method, path, body=b""):
    url = urlsplit(path)
    if method == "GET" and url.path == "/healthz":
        return 200, {"status": "ok"}
    if method == "GET" and url.path == "/routes":
        return 200, [f"POST /api/{op}" for op in sorted(OPERATIONS)]
    if method == "POST" and url.path.startswith("/api/"):
        try:
            operation = unquote(url.path[5:])
            document = json.loads(body)
            with connect(db_path) as db:
                return 200, dispatch(db, operation, document)
        except PortError as exc:
            return exc.http_status, exc.wire()
        except KeyError as exc:
            return 404, {"error": str(exc)}
        except ValueError as exc:
            return 400, {"error": str(exc)}
    return 404, {"error": "unknown endpoint"}


def server(path, host, port):
    class Handler(BaseHTTPRequestHandler):
        def respond(self, code, result):
            out = json.dumps(result, ensure_ascii=True, allow_nan=False).encode("ascii")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(out)))
            self.end_headers()
            self.wfile.write(out)

        def do_GET(self):
            self.respond(*route(path, "GET", self.path))

        def do_POST(self):
            try:
                length = int(self.headers.get("Content-Length", "-1"))
            except ValueError:
                length = -1
            if not 0 <= length <= MAX_BODY:
                self.respond(413, {"error": "invalid or oversized body"})
                return
            self.respond(*route(path, "POST", self.path, self.rfile.read(length)))

    return ThreadingHTTPServer((host, port), Handler)
