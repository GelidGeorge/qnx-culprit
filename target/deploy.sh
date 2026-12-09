#!/usr/bin/env bash
# Host side: build the demo target in the QNX container and copy it to the
# running virtual machine (target/vm.sh) at /tmp/culprit.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"
TSSH="$HERE/tssh.sh"

"$HERE/../env/qnx-env.sh" run \
  'source ~/qnx800/qnxsdp-env.sh >/dev/null && make -C ~/qnxprojects/culprit/target'

"$TSSH" 'mkdir -p /tmp/culprit'
for f in "$HERE"/build/aarch64le/* "$HERE/run_demo.sh"; do
  "$TSSH" cp "$f" /tmp/culprit/
done
"$TSSH" 'chmod +x /tmp/culprit/*; ls -l /tmp/culprit'
