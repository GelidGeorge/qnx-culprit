#!/usr/bin/env bash
# Boot the QNX 8.0 aarch64 image built by env/make-image.sh in QEMU, with user-mode
# networking. The image, the SSH key and the patched QEMU live in QNX_ROOT/vm, the
# folder beside this repository.
# On Apple Silicon it uses Apple's Hypervisor with the patched QEMU from
# env/build-qemu.sh (stock QEMU cannot run QNX there: docs/hvf-on-apple-silicon.md).
# Anywhere else, or without the patched build, it uses software emulation, which
# works but has noisier timing. Force that with QEMU_ACCEL=tcg.
#   ./target/vm.sh          run in the foreground, serial console here (Ctrl-A X quits)
#   ./target/vm.sh -d       run in the background
#   ./target/vm.sh stop     stop a background virtual machine
# Override the machine/CPU with QEMU_MACHINE / QEMU_CPU / QEMU_ACCEL if a boot fails.
set -euo pipefail
ROOT="${QNX_ROOT:-$(cd "$(dirname "$0")/../.." && pwd)}"
VM="$ROOT/vm/qemu-aarch64/output"
SSH_PORT="${SSH_PORT:-2222}"
PATCHED="$ROOT/vm/qemu-src/build/qemu-system-aarch64"
if [ -z "${QEMU_ACCEL:-}" ]; then
  if [ -x "$PATCHED" ]; then QEMU_ACCEL=hvf,kernel-irqchip=off; else QEMU_ACCEL=tcg; fi
fi
ACCEL="$QEMU_ACCEL"
if [ "${ACCEL%%,*}" = hvf ]; then
  QEMU_BIN="${QEMU_BIN:-$PATCHED}"; CPU="${QEMU_CPU:-host}"
else
  QEMU_BIN="${QEMU_BIN:-qemu-system-aarch64}"; CPU="${QEMU_CPU:-cortex-a57}"
fi
MACHINE="${QEMU_MACHINE:-virt,gic-version=3}"

if [ "${1:-}" = stop ]; then
  [ -f "$VM/qemu.pid" ] && kill "$(cat "$VM/qemu.pid")" && rm -f "$VM/qemu.pid" && echo stopped || echo "not running"
  exit 0
fi

args=(
  -machine "$MACHINE" -accel "$ACCEL" -cpu "$CPU" -smp "${QEMU_SMP:-2}" -m 1G
  -kernel "${QEMU_IFS:-$VM/ifs.bin}"
  -drive "file=$VM/disk-qemu,format=raw,if=none,id=drv0" -device virtio-blk-device,drive=drv0
  -netdev "user,id=net0,hostfwd=tcp:127.0.0.1:${SSH_PORT}-:22" -device virtio-net-device,netdev=net0,mac=52:54:00:cd:fb:45
  -object rng-random,filename=/dev/urandom,id=rng0 -device virtio-rng-device,rng=rng0
  -nographic -pidfile "$VM/qemu.pid"
)

if [ "${1:-}" = -d ]; then
  rm -f "$VM/qemu.out"
  "$QEMU_BIN" "${args[@]}" -serial "file:$VM/qemu.out" -monitor none </dev/null >"$VM/qemu.stderr" 2>&1 &
  echo "started (pid $!, accel $ACCEL), console log: $VM/qemu.out"
else
  exec "$QEMU_BIN" "${args[@]}" -serial mon:stdio
fi
