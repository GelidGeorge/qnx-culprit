#!/usr/bin/env bash
# Host side: run one demo scenario on the virtual machine, fetch its kernel trace, decode
# it with the SDP's traceprinter, and hand it to Deadline Detective.
#   ./target/scenario.sh <none|inversion|hog|logblock> [seconds]
# Output: traces/<bug>.kev, <bug>.txt (traceprinter), <bug>.summary
set -euo pipefail
BUG="${1:-none}"
SECS="${2:-3}"
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"
TSSH="$HERE/tssh.sh"
OUT="$HERE/../traces"
mkdir -p "$OUT"

"$TSSH" "/tmp/dd/run_demo.sh $BUG $SECS" | tee "$OUT/$BUG.summary"
scp -q -P "${SSH_PORT:-2222}" -i "$ROOT/vm/ssh/id_ed25519" \
    -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o LogLevel=ERROR \
    "root@localhost:/dev/shmem/dd_$BUG.kev" "$OUT/$BUG.kev"
"$HERE/../env/qnx-env.sh" run \
  "source ~/qnx800/qnxsdp-env.sh >/dev/null && traceprinter -f ~/qnxprojects/deadline-detective/traces/$BUG.kev > ~/qnxprojects/deadline-detective/traces/$BUG.txt"
echo "trace: $OUT/$BUG.kev ($(wc -l < "$OUT/$BUG.txt") decoded lines)"
"$HERE/../dd" analyze "$OUT/$BUG.txt" --events 101 --deadline 700us
