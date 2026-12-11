#!/bin/sh
# Runs on the QNX target. Starts the demo system with one bug switched on,
# records a kernel trace while motor_ctl runs, and leaves it in /dev/shmem.
#   run_demo.sh <none|inversion|hog|logblock|mutex|mutexfix> [seconds]
BUG=${1:-none}
SECS=${2:-3}
D=$(dirname "$0")
KEV=/dev/shmem/culprit_${BUG}.kev

slay -f motor_ctl sensor_srv planner logger tracelogger >/dev/null 2>&1
rm -f "$KEV"

"$D/logger" -b "$BUG" &
"$D/sensor_srv" -b "$BUG" &
"$D/planner" -b "$BUG" &
waitfor /dev/sensor 5 || { echo "sensor_srv did not start"; exit 1; }

# Trace a little longer than motor_ctl runs. Wide events carry priorities and
# more kernel-call detail. Kernel and logger buffers are enlarged for 1 kHz load.
tracelogger -w -k 32 -b 1024 -s $((SECS + 1)) -f "$KEV" >/dev/null 2>&1 &
sleep 0.3
"$D/motor_ctl" -b "$BUG" -d "$SECS"
sleep 1.2

slay -f planner sensor_srv logger >/dev/null 2>&1
ls -l "$KEV"
