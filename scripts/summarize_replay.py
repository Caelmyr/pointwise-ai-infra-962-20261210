#!/usr/bin/env python3
"""Summarize a ``projection_port replay`` JSON report on stdin.

Prints one PASS/FAIL line per acceptance check and exits non-zero when any
check failed, so the replay shell command can be used in CI.
"""
import json
import sys


def main():
    report = json.load(sys.stdin)
    checks = report.get("checks", [])
    for check in checks:
        print(("PASS" if check.get("ok") else "FAIL"), check.get("name"))
    passed = sum(1 for check in checks if check.get("ok"))
    print(f"--- {passed}/{len(checks)} checks passed; db={report.get('db')}")
    if not report.get("ok"):
        for check in checks:
            if not check.get("ok"):
                print("DETAIL", json.dumps(check.get("detail"), ensure_ascii=False))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
