#!/usr/bin/env bash
# Check that the gate stops a trace with late jobs, for the right reason.
#   tools/expect-late.sh TRACE "CAUSE"
# Exit 0 only if `culprit --gate` exits with status 1 and its report names CAUSE.
set -u
cd "$(dirname "$0")/.."
out=$(./culprit analyze "$1" --events 101 --deadline 700us --gate 2>&1)
status=$?
echo "$out"
[ "$status" -eq 1 ] || { echo "FAIL: the gate exited with $status, not 1" >&2; exit 1; }
grep -q "$2" <<<"$out" || { echo "FAIL: the report does not name '$2'" >&2; exit 1; }
echo "OK: the gate stopped it, cause: $2"
