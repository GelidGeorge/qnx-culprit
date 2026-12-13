# Devpost draft: Culprit

Category: **Developer Tooling & Host Tools**. Bonus entries (a project can win at most one bonus prize): **Best Codelab / Tutorial**
(docs/codelab-find-a-missed-deadline.md: find why a QNX thread missed its deadline, from a
kernel trace) and **Best use of QNX-specific Technologies**.

Video rules: under 3 minutes, public on YouTube, no copyrighted music, no third-party
logos or trademarks on screen.

Status on 12 December 2026: the tool, 12 tests, the sample traces and the codelab are
done. The video (`video/culprit.mp4`, rendered from `viz/video/v1.js`) carries a
stand-in computer voice and does not show the mutex case yet. The repository is not
public yet.

## Project name

Culprit

## Tagline

Which deadline was missed on QNX, and why: read from the kernel trace, with proof.

## Devpost description (paste and adjust)

**Try it in your browser, nothing to install:** https://gelidgeorge.github.io/qnx-culprit/app.html
It runs Culprit's own Python files with Pyodide, on the bundled QNX 8.0 traces or your own; the output is the same as the command line, and your trace stays on your machine.

### Inspiration
A real-time program that misses its deadline one time in a thousand is the hardest kind
of bug. QNX records everything needed to explain it in the kernel trace, but a few
seconds of trace is hundreds of thousands of lines, and reading it takes someone who
already knows which threads to look at and when. I wanted the trace to answer the
question by itself.

### What it does
Culprit is a host tool (macOS, Linux or Windows) that reads a QNX 8.0 kernel
trace and reports:

- **which jobs were late**, how late, and how often;
- **what held each one up**, as a split of the time: its own work, waiting on a server,
  pushed aside by a thread of the same or higher priority, or held up by a thread of
  *lower* priority (priority inversion);
- **the proof**: the priority the server really ran at while serving its client, and the
  trace line numbers each statement rests on;
- **the QNX-specific fix** for that cause;
- **before and after**: `culprit compare` puts two traces side by side and says whether the fix
  worked;
- **a gate for continuous integration**: `--gate` fails the build if any job was late.

It follows the two ways one QNX thread waits for another:
- **Message passing:** when the late thread is blocked in `MsgSend`, it finds the server
  thread that received the message, what that thread was doing, and who had the CPU.
- **Mutexes:** when the late thread is blocked on a mutex, it finds the holder (the
  thread whose `SyncMutexUnlock` kernel call releases the same mutex address) and shows
  the holder's priority while it held the lock. On a mutex created with
  `PTHREAD_PRIO_NONE` it proves the holder ran at priority 10 while a priority-50 thread
  waited, and names the fix: QNX's default, `PTHREAD_PRIO_INHERIT`.

It works with markers (one user trace event per job) or without changing the program
(a job is one wake-up of a named thread).

### How it differs from a trace viewer
A trace viewer, such as the System Profiler in QNX Momentics, draws the events on a
timeline; finding the cause is still the engineer's job. Culprit gives the answer and
the means to check it:

- it measures every job against **your** deadline, not just the events;
- it follows the chain through message passing and mutexes to the thread that really
  had the CPU;
- it **proves** an inversion from the trace itself (the priority the server actually ran
  at) and gives the line numbers, so nobody has to take the tool's word for it;
- it names the QNX fix, and `compare` shows whether the fix worked;
- `--gate` turns it into a test that fails a build;
- it is standard-library Python: it runs on any host, in CI, and in a browser.

### The case that shows why it is needed
The demo system has two different bugs that give **exactly the same numbers**: 1,144
late cycles of 3,000. One is a priority inversion (a server created with
`_NTO_CHF_FIXED_PRIORITY`); the other is another program running at too high a priority.
No counter tells them apart, and the fixes are opposite. Culprit names each
one correctly, and shows that the 1,144 misses are 143 incidents.

### The same bug through a mutex
A fourth demo bug shares a calibration table between the 1 kHz loop and a priority-10
thread, under a mutex with inheritance switched off: 415 of 4,000 cycles late. Culprit
names it "priority inversion through a mutex", points at the holder's unlock in the
trace, and `culprit compare` shows the fix (QNX's default mutex): 0 of 4,000 late.

### Tested on a program it was not written for
I ran it on kernel traces from Relay, my separate car-to-car message layer for QNX.
Without any change to Relay, it found that with priority inheritance switched off the
car's control loop froze 16 times, for up to 399.65 ms, and named the cause: `relayd`
served the priority-30 driver at priority 10 while a priority-20 app had the CPU. With
inheritance on, no job in 1,670 was late.

### How I built it
- **Target (QNX 8.0, C):** a small motor controller as four processes: a 1 kHz loop on a
  timer pulse, a sensor resource manager, a bursty planner and a log server, with three
  bugs that can be switched on. They mark jobs with `TraceEvent` user events.
- **Capture:** `tracelogger` on the target, `traceprinter` from the SDP on the host.
- **Host (Python, standard library only):** a reader that rebuilds every thread's state
  and priority over time and pairs each `MsgSend` with the server thread that received
  it; an analyzer that splits each late job's time by cause; text, JSON and one-page
  HTML reports with a timeline of the worst case.
- **Checks:** 12 automated tests on recorded QNX 8.0 traces. The late counts must equal
  what the program on QNX counted for itself (they do: 0, 1,144, 1,144, 90, 415 and 0).

### Challenges
- Getting QNX 8.0 to run at native speed on an Apple Silicon laptop needed a patch to
  the emulator; without it the timing was too noisy to produce clean traces.
- A late job makes the next jobs start late. Counted naively, one incident looks like
  eight. The tool groups them with the job that began the chain.
- A client that is still SEND-blocked has not been received by any server thread yet, so
  there is no server thread to follow. The tool looks at the server's waiting thread
  instead, which is where the inversion shows.

### What I learned
Priority inheritance through message passing is the default on QNX and you only see it
when it is missing. In the trace it is one number: the priority the server thread runs
at while it works for a client.

### What's next
- Read the binary `.kev` file directly, so the SDP is not needed to decode.
- Follow condition variables and semaphores the way mutexes and servers are followed.
- A plain-language summary written by a language model from the proven facts. The tool
  is complete without it; today it uses no AI at run time.

### Evidence of QNX use
| What | Where |
|---|---|
| Reads QNX 8.0 instrumented-kernel traces: thread states, message-passing events, user events | `host/culprit/trace.py` |
| Follows `MsgSend` to the server thread and checks priority inheritance | `host/culprit/analyze.py` |
| Follows a blocked mutex to its holder from `SyncMutexLock`/`SyncMutexUnlock` kernel calls | `host/culprit/trace.py`, `host/culprit/analyze.py` |
| Demo system on QNX 8.0: `resmgr_attach`, timer pulses, `name_attach`, `TraceEvent`, `_NTO_CHF_FIXED_PRIORITY`, a `PTHREAD_PRIO_NONE` mutex | `target/src/`, `target/include/demo.h` |
| Trace capture and decoding with `tracelogger` and `traceprinter` | `target/run_demo.sh`, `target/scenario.sh` |
| Recorded QNX 8.0 traces and what the target counted for itself | `samples/` |

### New during the submission period
Everything. The first file was written on 28 November 2026.

### Honest limits
- Reads `traceprinter` text, not the binary trace.
- Follows message passing and mutexes; not condition variables or semaphores yet.
- "Who had the CPU" is exact for threads pinned to one CPU and approximate for threads
  that migrate.
- Tested on QNX 8.0 aarch64 in QEMU only; not on hardware.

### Use of AI
I built this with an AI coding assistant (Claude). The tool itself uses no AI when it
runs: every statement in a report is computed from the trace.

### Build and run
QNX SDP 8.0 (QNX OS 8.0.0); target QEMU `virt` aarch64le (`mkqnximage --type=qemu`);
toolchain `qcc -Vgcc_ntoaarch64le` (GCC 12.2); host tool Python 3.8 or newer.
Instructions: README.md.

### Contact
GelidGeorge: open an issue on the repository.

## Video plan (under 3 minutes)

1. The problem: same numbers, two different bugs (20 s)
2. Record a trace on QNX 8.0 (20 s)
3. `culprit analyze` on the inversion: the cause, the proof, the timeline (50 s)
4. `culprit analyze` on the hog: same numbers, different answer (25 s)
5. The fix, and `culprit compare` before and after (25 s)
6. The same inversion through a mutex: the holder found, the fix compared (20 s)
7. It works on Relay, a program it was not written for (15 s)
8. The gate for continuous integration, and the tests (10 s)
