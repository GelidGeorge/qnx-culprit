# Culprit: which deadline was missed on QNX, and why

A real-time program on QNX 8.0 misses its deadline now and then. The kernel trace holds
the reason, but it is hundreds of thousands of lines. **Culprit reads the
trace and tells you which jobs were late, what held them up, the proof, and the fix.**

It is a host tool (macOS, Linux or Windows; Python 3, nothing to install) for the text
that QNX's own `traceprinter` writes.

**Try it in your browser, nothing to install:** https://gelidgeorge.github.io/qnx-culprit/app.html
(it runs these same Python files with Pyodide; your trace stays on your machine).

```text
$ ./culprit analyze samples/motor-inversion.txt.gz --events 101 --deadline 700us
Culprit: motor-inversion.txt.gz
  QNX 8.0.0 on QEMU_virt, 4.001 s of trace
  thread motor_ctl: 3000 jobs, deadline 700 µs
  response time: mean 1.55 ms, 99% under 6.27 ms, worst 6.65 ms
  RESULT: 1144 of 3000 jobs late (38.13%).

  Cause 1: Priority inversion  (1144 late jobs)
    What happened: motor_ctl (priority 50) was held up by lower-priority planner
                   (priority 30), which had the CPU while sensor_srv waited for it.
    It happened 143 times; 1001 more jobs were late only because they started behind those.
    Where the time went: lower-priority thread had the CPU 96%, waiting on a server 2%, its own work 2%
    Proof: sensor_srv ran at priority 10 while serving a priority-50 client. It did not inherit.
    Worst case: job 2313 took 6.65 ms (at 2.6212 s)
    Check it yourself: trace lines 248473, 248474, 252346, 252360
    Fix: The server did not take on its client's priority. On QNX it does by default: check
         that the server's channel is not created with _NTO_CHF_FIXED_PRIORITY ...
```

> Video (under 3 minutes): *link added at submission*

## Why this is needed

Two different bugs can look identical from outside. The demo system in this repository
has a priority inversion and a high-priority CPU hog that both give **exactly 1,144
late cycles out of 3,000**, with the same mean and nearly the same worst case. No
counter or log tells them apart. The kernel trace does, and the fixes are opposite:
one is a channel flag on the server, the other is the priority of a different program.

Finding that by hand means knowing which threads to look at and when. Culprit
does the walk for you, and it does not guess: every number is a sum of intervals read
from the trace, and every finding lists the trace lines it rests on.

## Try it in one minute (no QNX needed)

Recorded QNX 8.0 traces are in `samples/`.

```bash
./culprit analyze samples/motor-inversion.txt.gz --events 101 --deadline 700us --html report.html
```

```bash
./culprit analyze samples/motor-hog.txt.gz --events 101 --deadline 700us
```

```bash
./culprit compare samples/motor-inversion.txt.gz samples/motor-none.txt.gz --events 101 --deadline 700us
```

```bash
./culprit analyze samples/motor-mutex.txt.gz --events 101 --deadline 700us
```

```bash
python3 -m unittest discover -s tests -v
```

The last command runs the 12 checks: on every sample, the tool must reach the known answer.

## What it tells apart

| Cause | What the trace shows | The QNX fix it suggests |
|---|---|---|
| **Priority inversion** | The late thread, or the server working for it, is READY while a thread of *lower* priority than the late thread has the CPU. Shown with the priority the server really ran at. | The server did not inherit: `_NTO_CHF_FIXED_PRIORITY` on its channel, or work handed to a low-priority worker. |
| **Pushed aside** | A thread of the same or higher priority has the CPU. | Decide who must win; lower the other, or bound it with `SCHED_SPORADIC`. |
| **Priority inversion through a mutex** | The late thread is blocked on a mutex. Culprit finds the holder (the thread that later unlocks the same mutex address in the kernel's `SyncMutexUnlock` call) and shows it READY at its own low priority while a middle-priority thread has the CPU. | The mutex was created with `PTHREAD_PRIO_NONE`; QNX's default, `PTHREAD_PRIO_INHERIT`, or `PTHREAD_PRIO_PROTECT` with a ceiling, fixes it. |
| **Slow server** | The late thread is blocked in `MsgSend` while the server runs. | Use `MsgSendPulse`, or move the call out of the timed loop. |
| **Blocked elsewhere** | Sleep, or waiting to be released because an earlier job overran. | Fix the earlier cause first. |
| **Its own work** | The thread itself ran for most of the time. | The budget is too small for the work. |

Late jobs that only started late behind an earlier one are counted with the job that
began the chain, so 1,144 misses read as "143 incidents", not 1,144 separate problems.

## Two ways to say what a job is

- **With markers** (`--events N`): the program emits one user trace event when a job
  ends, with `d0` = job number and `d1` = microseconds since the job was due
  (`TraceEvent(_NTO_TRACE_INSERTSUSEREVENT, N, job, response_us)`; see
  `target/include/demo.h`).
- **Without changing the program** (`--thread NAME`): a job is one wake-up of that
  thread, from being woken to waiting for work again. If the thread waits by a blocking
  `read` on a device instead of `MsgReceive`, name the server: `--wait-on carlink`.

## It works on programs it was not written for

`samples/relay-inheritance-*.txt.gz` are kernel traces of a car computer from
[Relay](https://github.com/GelidGeorge/qnx-relay), a separate car-to-car message layer
for QNX. Nothing in Relay knows about this tool.

```bash
./culprit analyze samples/relay-inheritance-off.txt.gz --thread driver --wait-on carlink --deadline 2ms
```

It reports 16 late jobs, the worst frozen for 399.65 ms, cause priority inversion:
`relayd` served the priority-30 driver at priority 10 while a priority-20 app had the
CPU. The same car with inheritance on (`relay-inheritance-on.txt.gz`) has no late job
in 1,670.

## Learn it step by step

[docs/codelab-find-a-missed-deadline.md](docs/codelab-find-a-missed-deadline.md) is a
30-minute codelab: read one late cycle in the trace by hand, then let the tool walk the
chain, meet two bugs with the same numbers, fix one and prove the fix.

## As a gate in continuous integration

```bash
./culprit analyze trace.txt --events 101 --deadline 700us --gate
```

`--gate` exits with status 1 if any job was late, and the report says why.
[.github/workflows/timing.yml](.github/workflows/timing.yml) is a ready GitHub workflow: it runs
the tests, lets a trace with no late job through, checks that one with late jobs is stopped
for the right reason, and keeps the HTML report. `--json`
gives the whole analysis to another program.

## Record your own trace on QNX 8.0

**Built and tested with:** QNX SDP 8.0 (QNX OS 8.0.0, QNX Everywhere licence) · target:
QEMU `virt` machine, aarch64le, image from `mkqnximage --type=qemu` · toolchain:
`qcc -Vgcc_ntoaarch64le` (GCC 12.2) · host tool: Python 3.8 or newer, standard library only.

On the target, around the run you care about:

```bash
tracelogger -w -k 32 -b 1024 -s 4 -f /dev/shmem/run.kev
```

On the host, with the SDP's tools:

```bash
traceprinter -f run.kev > run.txt
```

`-w` (wide events) matters: it puts thread priorities in the trace.

The demo system (`target/`: a 1 kHz motor controller, a sensor resource manager, a
planner and a logger, with three switchable bugs) is built and run like this, after the
one-time setup in `env/` (the same steps as any QNX 8.0 QEMU target):

```bash
./env/qnx-env.sh build && ./env/install-sdp.sh && ./env/install-pkgs.sh && ./env/make-image.sh
```

```bash
./target/vm.sh -d && ./target/deploy.sh
```

```bash
./target/scenario.sh inversion
```

`scenario.sh` runs the system on QNX with that bug, fetches the kernel trace, decodes it
and runs Culprit on it. Details: [target/README.md](target/README.md).

## Evidence of QNX use

| What | Where |
|---|---|
| Reads QNX 8.0 instrumented-kernel traces: thread states, `MsgSend`/`MsgReceive`/`MsgReply` events, user events | `host/culprit/trace.py` |
| Follows QNX message passing to the server thread and checks priority inheritance | `host/culprit/analyze.py` (`_blame_send`, `_blame_ready`) |
| Follows a blocked mutex to its holder from the kernel's `SyncMutexLock`/`SyncMutexUnlock` calls (`sync_p`) and checks the holder's priority | `host/culprit/trace.py` (`MutexWait`), `host/culprit/analyze.py` (`_blame_holder`) |
| Demo system on QNX 8.0: resource manager (`resmgr_attach`), timer pulses, `name_attach`, `TraceEvent` user events, `_NTO_CHF_FIXED_PRIORITY` and a `PTHREAD_PRIO_NONE` mutex as switchable bugs | `target/src/`, `target/include/demo.h` |
| Trace capture with `tracelogger`, decoding with the SDP's `traceprinter` | `target/run_demo.sh`, `target/scenario.sh` |
| Recorded QNX 8.0 traces, with what the target counted for itself | `samples/` |

## Limits, plainly

- It reads `traceprinter` text, not the binary `.kev` file, so the SDP is needed once to
  decode a trace.
- A mutex holder is found from its unlock call in the kernel, so it is found only for
  waits that end in a kernel unlock (any contended mutex does). Condition variables and
  semaphores are not followed yet.
- "Who had the CPU" uses the CPU the waiting thread last ran on. That is exact for
  threads pinned to one CPU (the samples) and an approximation for threads that migrate.
- It names causes from six patterns. A late job that fits none is reported as not
  explained; it is never forced into a pattern.
- Tested on QNX 8.0 aarch64 in QEMU. Not tested on hardware or on x86_64.

## Contact

GelidGeorge. Questions and bug reports: open an issue on this repository.

## License

Apache-2.0 ([LICENSE](LICENSE)), except `env/qemu-hvf-qnx.patch`, which modifies QEMU
and is GPL-2.0 ([env/QEMU-PATCH-LICENSE.md](env/QEMU-PATCH-LICENSE.md)). QNX SDP files
are not included; install them with your own QNX Everywhere licence.
