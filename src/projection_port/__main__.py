"""Command-line entry for release preparation and worker operations."""
import argparse
import json
from pathlib import Path
import sys

from .errors import PortError
from .experiments import FIXTURE, bench, demo, fuzz, read_case, setup
from .gateway.contracts import connect
from .gateway.http import server
from .gateway.service import OPERATIONS, dispatch
from .release.replay import replay_chain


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
    replay = sub.add_parser("replay", help="run the full publish/session acceptance chain")
    replay.add_argument("--case", default=FIXTURE)
    publish_cli = sub.add_parser("publish", help="load a case file, ingest its job and publish it")
    publish_cli.add_argument("--case", default=FIXTURE)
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
        if options.command == "replay":
            report = replay_chain(options.db, read_case(options.case))
            print(json.dumps(report, ensure_ascii=False, sort_keys=True))
            return 0 if report["ok"] else 1
        if options.command == "call":
            body = options.payload
            if body.startswith("@"):
                body = Path(body[1:]).read_text(encoding="utf-8")
            with connect(options.db) as db:
                response = dispatch(db, options.operation, json.loads(body))
        elif options.command == "publish":
            case = read_case(options.case)
            with connect(options.db) as db:
                setup(db, case)
                dispatch(db, "ingest", case["job"])
                response = dispatch(db, "publish", dict(job=case["job"]["job"]))
                response["inference"] = {
                    lane["lane"]: dispatch(
                        db, "infer", dict(lane=lane["lane"], values=case.get("activation", [])))
                    for lane in case["lanes"]
                }
        else:
            case = read_case(options.case)
            if options.command == "demo":
                with connect(options.db) as db:
                    response = demo(db, case)
            elif options.command == "bench":
                response = bench(options.rounds, options.size, case)
            else:
                response = fuzz(options.rounds, options.seed, case)
    except PortError as exc:
        print(json.dumps(exc.wire(), ensure_ascii=False), file=sys.stderr)
        return 2
    except (KeyError, ValueError, OSError) as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2
    print(json.dumps(response, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
