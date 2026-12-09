# Codelab: find why a QNX thread missed its deadline, from a kernel trace

**What you will do:** take a real-time program on QNX 8.0 that misses its deadline, record
a kernel trace, and find the cause in it: first by hand, so you know what the trace
says, then with Culprit. You will meet two bugs with identical symptoms and
see how the trace tells them apart.

**What you will learn about QNX:**

- how to record and decode a kernel trace (`tracelogger`, `traceprinter`);
- how to mark your own events in it (`TraceEvent`);
- what thread states (`RUNNING`, `READY`, `SEND`, `REPLY`, `RECEIVE`) look like in a trace;
- what priority inheritance through message passing looks like when it works, and when
  it does not.

**Time:** 30 minutes with the recorded traces; about an hour more to record your own.

**You need:** Python 3.8 or newer. For steps 6 and 7 also QNX SDP 8.0 (free with a QNX
Everywhere licence) and a QNX 8.0 target; QEMU is enough.

---

## 1. The program

`target/` holds a small motor controller as four QNX processes, all on one CPU:

| Process | Priority | What it does |
|---|---|---|
| `motor_ctl` | 50 | Every millisecond: read the sensor, compute, sometimes log. Must finish within 700 µs. |
| `sensor_srv` | 10 | A resource manager at `/dev/sensor`. Each read costs 150 µs. |
| `planner` | 30 | Background work: 6 ms busy, 14 ms asleep. |
| `logger` | 10 | A log server. |

`sensor_srv` has the lowest priority and `motor_ctl` the highest, yet the fast loop
depends on the slow server. On QNX that is fine: when `motor_ctl` sends a message to
`sensor_srv`, the server's thread runs at priority 50 for that request. This is
**priority inheritance through message passing**, and it is the default.

Every process takes `-b BUG` to switch one fault on. You will look at two:

- `inversion`: `sensor_srv` creates its channel with `_NTO_CHF_FIXED_PRIORITY`.
- `hog`: `planner` runs at priority 60 instead of 30.

## 2. The symptom

This is what the program counted for itself in each run (`samples/*.summary`):

```text
bug=none       cycles=3000 misses=0    (0.00%)  mean_resp=229us  worst_resp=632us
bug=inversion  cycles=3000 misses=1144 (38.13%) mean_resp=1550us worst_resp=6652us
bug=hog        cycles=3000 misses=1144 (38.13%) mean_resp=1545us worst_resp=6274us
```

The two bugs give the same number of misses, the same mean and nearly the same worst
case. From these numbers alone you cannot tell which bug you have.

## 3. Mark your jobs in the trace

`motor_ctl` writes one user event when a cycle ends (`target/include/demo.h`):

```c
static inline void demo_trace(int code, int d0, int d1)
{
    (void)TraceEvent(_NTO_TRACE_INSERTSUSEREVENT, code, d0, d1);
}
...
demo_trace(DEMO_EV_CYCLE_END, cycle, response_us);    /* code 101 */
```

`d0` is the cycle number and `d1` the microseconds since the cycle was due. That one
line is all a program needs for Culprit to find its jobs. (If you cannot
change the program, step 8 shows how to do without it.)

## 4. Read the trace by hand

Unpack one recorded trace and look at a late cycle:

```bash
gunzip -c samples/motor-inversion.txt.gz > /tmp/inversion.txt
```

```bash
sed -n '248472,248475p;252360,252361p' /tmp/inversion.txt
```

This is the worst cycle of the run, as `traceprinter` prints it:

```text
t:0x468a3c5a CPU:00 COMM     :SND_MESSAGE  rcvid:0x00000001 pid:1110038
t:0x468a3c5c CPU:00 THREAD   :THREADY      pid:1110038 tid:1 priority:10 policy:1
t:0x468a3c5e CPU:00 THREAD   :THREPLY      pid:1142809 tid:1 priority:50 policy:1
t:0x468a3c60 CPU:00 THREAD   :THRUNNING    pid:1110039 tid:1 priority:30 policy:1
...
t:0x468cac3f CPU:00 USREVENT :EVENT:101    , d0:0x00000909 d1:0x000019fc
t:0x468cac42 CPU:00 USREVENT :EVENT:102    , d0:0x00000909 d1:0x00001740
```

Read it line by line:

1. `SND_MESSAGE`: `motor_ctl` sends its read request to `sensor_srv` (pid 1110038).
2. `THREADY ... priority:10`: the server's thread is made ready to run, **at priority
   10**. With inheritance it would say 50.
3. `THREPLY ... priority:50`: `motor_ctl` (pid 1142809) is now blocked, waiting for the
   reply.
4. `THRUNNING ... priority:30`: the CPU goes to the `planner` (pid 1110039), because 30
   beats 10. A priority-50 thread is now waiting on a priority-30 one.
5. `EVENT:101`: your own marker. Cycle 0x909 (2,313) ended 0x19fc = 6,652 µs after it
   was due. The deadline was 700 µs.

To explain one late cycle by hand you follow the chain: `motor_ctl` is REPLY-blocked,
on which server, what is that server's thread doing, and if it is READY, who has the
CPU instead and at what priority. A four-second trace is about 330,000 lines.

## 5. Let the tool walk the chain

```bash
./culprit analyze samples/motor-inversion.txt.gz --events 101 --deadline 700us
```

```text
  RESULT: 1144 of 3000 jobs late (38.13%).

  Cause 1: Priority inversion  (1144 late jobs)
    What happened: motor_ctl (priority 50) was held up by lower-priority planner
                   (priority 30), which had the CPU while sensor_srv waited for it.
    It happened 143 times; 1001 more jobs were late only because they started behind those.
    Proof: sensor_srv ran at priority 10 while serving a priority-50 client. It did not inherit.
    Check it yourself: trace lines 248473, 248474, 252346, 252360
```

Three things to notice:

- **The count matches** what the program counted (1,144).
- **1,144 misses are 143 incidents.** Each time the planner's 6 ms burst lands on a
  sensor read, about eight cycles pile up behind it.
- **The proof is one number**: the priority the server ran at. Open the trace at the
  listed lines and you will find the `THREADY ... priority:10` you read in step 4.

Now the other bug, with the same symptoms:

```bash
./culprit analyze samples/motor-hog.txt.gz --events 101 --deadline 700us
```

```text
  Cause 1: Pushed aside by a thread of the same or higher priority  (1144 late jobs)
    What happened: motor_ctl (priority 50) could not get the CPU: planner (priority 60).
```

Same numbers, different cause, opposite fix. Here inheritance worked (the tool saw
`sensor_srv` serve at 50); the planner simply outranks the control loop.

Add `--html report.html` to either command for a page with a timeline of the worst case.

## 6. Fix it and prove the fix

The inversion is one flag in `target/src/sensor_srv.c`: the channel must not be created
with `_NTO_CHF_FIXED_PRIORITY`. Running with `-b none` is the fixed program. Compare:

```bash
./culprit compare samples/motor-inversion.txt.gz samples/motor-none.txt.gz --events 101 --deadline 700us
```

```text
                inversion      none
late jobs            1144         0
mean response     1.55 ms    229 µs
worst response    6.65 ms    632 µs
VERDICT: fixed. No job is late any more.
```

## 7. Record your own trace on QNX 8.0

On the target, start the trace just before the part you care about:

```bash
tracelogger -w -k 32 -b 1024 -s 4 -f /dev/shmem/run.kev
```

- `-w` records wide events. **Without it the trace has no priorities** and inversion
  cannot be shown.
- `-s 4` records for four seconds; `-k` and `-b` enlarge the buffers so a 1 kHz loop
  does not overflow them.

Copy `run.kev` to the host and decode it with the SDP:

```bash
traceprinter -f run.kev > run.txt
```

With the repository's scripts, the whole loop for the demo system is one command (after
the one-time setup in the README):

```bash
./target/scenario.sh inversion
```

It starts the four processes on QNX with that bug, records, fetches, decodes, and runs
Culprit on the result.

## 8. A program you cannot change

Without markers, name the thread. A job is then one wake-up: from the moment the thread
is made READY until it waits for work again.

```bash
./culprit threads samples/relay-inheritance-off.txt.gz
```

```bash
./culprit analyze samples/relay-inheritance-off.txt.gz --thread driver --wait-on carlink --deadline 2ms
```

This trace is from a different project (a car computer running a message layer called
Relay). Its `driver` thread gets its work from a blocking `read` on a device served by
`carlink`, which is what `--wait-on` says. The tool finds 16 freezes of up to 400 ms and
the same cause as before: a server that did not inherit.

## 9. Keep it fixed

In continuous integration, record a trace of your timing test and gate the build on it:

```bash
./culprit analyze run.txt --events 101 --deadline 700us --gate
```

The command exits with status 1 if any job was late, and the log already says why.

## What you learned

- A kernel trace holds the full reason for a missed deadline; counters do not.
- On QNX a server works at its client's priority, and in a trace that is visible as the
  priority on the server's `THRUNNING` lines.
- Priority inversion and a high-priority hog can be indistinguishable from outside and
  need opposite fixes.
- `TraceEvent` user events cost one line and make your own deadlines part of the trace.
