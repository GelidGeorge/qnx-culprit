#!/usr/bin/env bash
# Run a command on, or copy a file to, the QNX virtual machine started by target/vm.sh.
#   ./target/tssh.sh 'pidin'               run a command on the target
#   ./target/tssh.sh cp local_file /tmp/   copy a file to the target
set -euo pipefail
ROOT="${QNX_ROOT:-$(cd "$(dirname "$0")/../.." && pwd)}"
O=(-i "$ROOT/vm/ssh/id_ed25519" -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o LogLevel=ERROR)
P="${SSH_PORT:-2222}"
if [ "${1:-}" = cp ]; then scp -P "$P" "${O[@]}" "$2" "root@localhost:$3"; else ssh -p "$P" "${O[@]}" root@localhost "$@"; fi
