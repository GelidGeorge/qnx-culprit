# Demo target: a 1 kHz motor controller with switchable timing bugs

Four QNX 8.0 processes, all pinned to CPU 0 and scheduled SCHED_FIFO:

| Process | Priority | Role |
|---|---|---|
| `motor_ctl` | 50 | 1 kHz loop driven by a timer pulse. Each cycle reads `/dev/sensor`, runs the control law (100 µs) and logs every 100 cycles. Deadline: 700 µs after its ideal release. |
| `sensor_srv` | 10 (inherits) | Resource manager for `/dev/sensor`. 150 µs of work per `read()`. |
| `planner` | 30 | Bursty background work: 6 ms of compute, then 14 ms of sleep. |
| `logger` | 10 (inherits) | Log server (`name_attach` "demo_logger"). Pulses are cheap; a synchronous message costs 2.5 ms of "I/O". |

## Bugs (`-b <bug>`, same flag for every process)

| Bug | What changes | What the trace shows |
|---|---|---|
| `none` | - | sensor_srv serves at priority 50 (inherited from motor_ctl). No misses. |
| `inversion` | sensor_srv's channel gets `_NTO_CHF_FIXED_PRIORITY` | motor_ctl starts on time, then waits REPLY-blocked. sensor_srv stays at priority 10 and the planner (30) runs over it. |
| `hog` | planner runs at 60, above motor_ctl | motor_ctl is READY but preempted, so its *release* is late, not its sensor read. |
| `logblock` | motor_ctl logs with `MsgSend()` instead of `MsgSendPulse()` | Every 100th cycle motor_ctl waits about 2.5 ms in SEND/REPLY while the logger runs slow I/O at inherited priority 50. |
| `mutex` | motor_ctl starts a calibration thread (priority 10) that rewrites a table every 2 ms under a mutex created with `PTHREAD_PRIO_NONE`; each cycle reads the table under the same mutex | motor_ctl blocks in MUTEX while the holder stays at priority 10 and the planner (30) runs over it. |
| `mutexfix` | The same, with QNX's default mutex (`PTHREAD_PRIO_INHERIT`) | The holder is raised to 50 while motor_ctl waits, finishes, and no cycle is late. |

Measured on the patched-QEMU hvf VM (2026-11-29), 3 s per run:

| Bug | Misses / 3,000 | Mean response | Worst response |
|---|---|---|---|
| none | 0 | 229 µs | 632 µs |
| inversion | 1,144 (38%) | 1,550 µs | 6,652 µs |
| hog | 1,144 (38%) | 1,545 µs | 6,274 µs |
| logblock | 90 (3%) | 301 µs | 2,777 µs |

Measured on the same VM on 2026-12-12, 4 s per run:

| Bug | Misses / 4,000 | Mean response | Worst response |
|---|---|---|---|
| mutex | 415 (10.38%) | 2,875 µs | 39,795 µs |
| mutexfix | 0 | 233 µs | 372 µs |

`inversion` and `hog` produce the same miss statistics. Only the kernel trace tells them apart, which is the case for Culprit.

## Trace markers

Each process emits simple user events (`TraceEvent(_NTO_TRACE_INSERTSUSEREVENT, code, d0, d1)`), with codes defined in `include/demo.h`:
- 100 / 101 / 102: cycle start / end / deadline miss
- 110 / 111: sensor request / reply
- 120 / 121: log send / done
- 130 / 131: sensor_srv begin / end (d1 = its *current* priority, so inheritance is visible)
- 140 / 141: planner burst / idle
- 150 / 151: logger begin / end

Each process also emits a string event (code 1) at startup naming the bug that's active.

## Run it

```bash
./vm/boot-qemu.sh -d                       # boot the QNX VM (hvf)
./culprit/target/deploy.sh      # build in the container, copy to /tmp/culprit
./culprit/target/scenario.sh inversion 3
```

`scenario.sh` runs `run_demo.sh` on the target, which starts the system and records `tracelogger -w` for the run. It then copies the `.kev` file to `culprit/traces/<bug>.kev` and decodes it with the host `traceprinter` into `<bug>.txt`.
