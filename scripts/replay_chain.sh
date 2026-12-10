#!/usr/bin/env bash
# End-to-end replay of the training-job publish and cross-generation session
# acceptance chain described in the task brief.
#
# Uses a fresh scratch work library by default so repeated runs stay clean;
# set DB=/path/to/projection.sqlite3 to replay against an existing library
# (the replay is idempotent for its content-addressed release artifact and
# uses unique request tags per run).  Set KEEP_DB=1 to keep the scratch DB.
# The Python replay opens/closes the database between phases, so the restart
# and read-back checks are real.  Exits non-zero if any acceptance check fails.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
CASE="${CASE:-$ROOT/examples/replicas.json}"
DB="${DB:-$(mktemp -u /tmp/projection-replay-XXXXXX.sqlite3)}"

if [[ -z "${KEEP_DB:-}" ]]; then
  rm -f "$DB" "$DB-wal" "$DB-shm"
fi

PYTHONPATH="$ROOT/src" python3 -m projection_port --db "$DB" replay --case "$CASE" \
  | python3 -I "$ROOT/scripts/summarize_replay.py"
