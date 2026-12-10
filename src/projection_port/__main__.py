"""Command-line entry for release preparation and worker operations."""
import argparse
import json
from pathlib import Path
import sys

from .experiments import FIXTURE, bench, demo, fuzz, read_case
from .gateway.contracts import connect
from .gateway.http import server
from .gateway.service import OPERATIONS, dispatch


def main(argv=None):
    parser = argparse.ArgumentParser(description="Projection-layer checkpoint workbench")
    parser.add_argument("--db", default="projection.sqlite3")
    sub = parser.add_subparsers(dest="command", required=True)
    operation = sub.add_parser("call")
    operation.add_argument("operation", choices=sorted(OPERATIONS))
    operation.add_argument("payload", help="JSON object or @file")
    listener = sub.add_parser("serve")
    listener.add_argument("--host", default="127.0.0.1")
    listener.add_argument("--port", type=int, default=20490)
    for command in ("demo", "bench", "fuzz"):
        activity = sub.add_parser(command)
        activity.add_argument("--case", default=FIXTURE)
        if command == "bench":
            activity.add_argument("--rounds", type=int, default=15)
            activity.add_argument("--size", type=int, default=128)
        elif command == "fuzz":
            activity.add_argument("--rounds", type=int, default=160)
            activity.add_argument("--seed", type=int, default=138)
    options = parser.parse_args(argv)
    try:
        if options.command == "serve":
            with server(options.db, options.host, options.port) as listener:
                listener.serve_forever()
            return 0
        if options.command == "call":
            body = options.payload
            if body.startswith("@"):
                body = Path(body[1:]).read_text(encoding="utf-8")
            with connect(options.db) as db:
                response = dispatch(db, options.operation, json.loads(body))
        else:
            case = read_case(options.case)
            if options.command == "demo":
                with connect(options.db) as db:
                    response = demo(db, case)
            elif options.command == "bench":
                response = bench(options.rounds, options.size, case)
            else:
                response = fuzz(options.rounds, options.seed, case)
    except (KeyError, ValueError, OSError) as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2
    print(json.dumps(response, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
