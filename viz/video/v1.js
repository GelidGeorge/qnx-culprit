/* The Culprit video. Scene lengths follow the narration (tools/make_video.mjs measures
 * each scene's audio and writes v1.timeline.json). Every terminal scene shows real output of the
 * tool on the recorded QNX 8.0 traces in samples/ (saved in captures/outputs.json); long lines are
 * wrapped to fit the screen. */
window.FILM = {
  title: "Culprit",
  short: "Culprit",
  scenes: [
    { kind: "card", chip: "the problem", kicker: "QNX Global Hackathon · Developer Tooling and Host Tools", title: "Culprit",
      lead: "Which deadline was missed on QNX, and why: read from the kernel trace, with proof.",
      points: [{ t: "A real-time loop on QNX 8.0 must finish every cycle within <b>700 microseconds</b>.", at: 0.3 },
               { t: "Sometimes it does not. The counters say <b>how often</b>. They do not say <b>why</b>.", at: 0.5 },
               { t: "The reason is in the kernel trace: <b>over 330,000 lines</b> for four seconds.", at: 0.72 }],
      say: "A real-time program on QNX misses a deadline now and then. Counters say how often, not why. The why is in the kernel trace: three hundred and thirty thousand lines for four seconds. Culprit reads it for you." },

    { kind: "table", chip: "same numbers, two bugs", title: "A 1 kHz motor controller on QNX 8.0, as counted by the program",
      head: ["Run", "Late cycles of 3,000", "Mean response", "Worst response"],
      rows: [{ c: ["Healthy", "<span class='g'>0</span>", "229 µs", "632 µs"] },
             { c: ["Bug A", "<span class='r'>1,144</span>", "1,550 µs", "6,652 µs"] },
             { c: ["Bug B", "<span class='r'>1,144</span>", "1,545 µs", "6,274 µs"] }],
      foot: "Two different bugs. The same count, the same mean, nearly the same worst case. The fixes are opposite.",
      say: "A motor controller on QNX eight, a thousand cycles a second. Two different bugs give the same numbers: eleven hundred and forty-four late cycles of three thousand. From outside, you cannot tell them apart." },

    { kind: "term", chip: "record on QNX", title: "the host · ./target/scenario.sh inversion  (runs on QNX 8.0, records with tracelogger)", revealBy: 0.5, head: "Where to look",
      text: ["$ ./target/scenario.sh inversion", "logger bug=inversion", "sensor_srv bug=inversion fixed_prio=1", "planner bug=inversion prio=30", "motor_ctl bug=inversion period=1000us deadline=700us", "motor_ctl: bug=inversion cycles=3000 misses=1144 (38.13%) mean_resp=1550us", "  worst_resp=6652us at cycle 2313", "-rw-r--r--  2 root root 5119215 2026-11-29 13:47 /dev/shmem/dd_inversion.kev", "# traceprinter, from the QNX SDP, turns the binary trace into text", "trace: traces/inversion.kev (336982 decoded lines)"],
      hl: ["misses=1144", "336982 decoded lines"],
      notes: [{ at: 0.06, t: "Four QNX processes: a control loop, a <b>sensor resource manager</b>, a planner and a logger." },
              { at: 0.4, t: "<b>tracelogger</b> records the kernel's events on the target while they run." },
              { at: 0.7, t: "<b>traceprinter</b> decodes them on the host: 336,982 lines." }],
      say: "One command runs it on QNX, records the kernel trace with trace logger, and decodes it with trace printer." },

    { kind: "term", chip: "the cause", title: "the host · ./culprit analyze samples/motor-inversion.txt.gz --events 101 --deadline 700us", revealBy: 0.45, head: "What the trace says",
      text: ["$ ./culprit analyze samples/motor-inversion.txt.gz --events 101 --deadline 700us", "Culprit: motor-inversion.txt.gz", "  QNX 8.0.0 on QEMU_virt, 4.001 s of trace", "  thread motor_ctl: 3000 jobs, deadline 700 µs", "  response time: mean 1.55 ms, 99% under 6.27 ms, worst 6.65 ms", "  RESULT: 1144 of 3000 jobs late (38.13%).", "", "  Cause 1: Priority inversion  (1144 late jobs)", "    What happened: motor_ctl (priority 50) was held up by lower-priority planner", "      (priority 30), which had the CPU while sensor_srv waited for it.", "    It happened 143 times; 1001 more jobs were late only because they started behind", "      those.", "    Where the time went: lower-priority thread had the CPU 96%, waiting on a server", "      2%, its own work 2%", "    Proof: sensor_srv ran at priority 10 while serving a priority-50 client. It did", "      not inherit.", "    Worst case: job 2313 took 6.65 ms (at 2.6212 s)", "    Check it yourself: trace lines 248473, 248474, 252346, 252360"],
      bad: ["1144 of 3000 jobs late (38.13%)"], hl: ["Priority inversion", "143 times", "priority 10 while serving a priority-50 client", "248473, 248474, 252346, 252360"],
      notes: [{ at: 0.05, t: "The count matches what the program counted: <b>1,144</b>." },
              { at: 0.3, t: "<b>Priority inversion.</b> The priority-50 loop waited on a server that a priority-30 thread kept off the CPU." },
              { at: 0.55, t: "<b>143 incidents</b>, not 1,144: the rest only started late behind them." },
              { at: 0.78, t: "<b>Proof</b>, and the trace lines to check it." }],
      say: "Culprit reads the trace. Bug A is a priority inversion: the control loop, at priority fifty, waited on the sensor server, while a planner at thirty had the processor. Eleven hundred and forty-four late cycles are really a hundred and forty-three incidents. The proof: the server ran at priority ten for a priority fifty client. It did not inherit." },

    { kind: "page", chip: "the worst case", file: "viz/video/captures/report-inversion.html", zoom: 1.7, hold0: 0.2, hold1: 0.3, scrollTo: 330,
      say: "The report draws the worst case. The loop waits, in yellow. The server is ready but kept off the processor, in red. The planner runs, in green." },

    { kind: "term", chip: "same numbers, other cause", title: "the host · ./culprit analyze samples/motor-hog.txt.gz --events 101 --deadline 700us", revealBy: 0.45, head: "What the trace says",
      text: ["$ ./culprit analyze samples/motor-hog.txt.gz --events 101 --deadline 700us", "Culprit: motor-hog.txt.gz", "  QNX 8.0.0 on QEMU_virt, 4.001 s of trace", "  thread motor_ctl: 3000 jobs, deadline 700 µs", "  response time: mean 1.54 ms, 99% under 6.26 ms, worst 6.27 ms", "  RESULT: 1144 of 3000 jobs late (38.13%).", "", "  Cause 1: Pushed aside by a thread of the same or higher priority  (1144 late jobs)", "    What happened: motor_ctl (priority 50) could not get the CPU: planner (priority", "      60).", "    It happened 143 times; 1001 more jobs were late only because they started behind", "      those.", "    Where the time went: same or higher priority thread had the CPU 96%, waiting on", "      a server 2%, its own work 2%", "    Worst case: job 150 took 6.27 ms (at 0.4589 s)", "    Check it yourself: trace lines 27096, 27189, 27227, 27238"],
      bad: ["1144 of 3000 jobs late (38.13%)"], hl: ["Pushed aside by a thread of the same or higher priority", "planner (priority 60)"],
      notes: [{ at: 0.1, t: "The same <b>1,144</b>." },
              { at: 0.45, t: "A different cause: the planner runs at <b>priority 60</b>, above the loop." },
              { at: 0.75, t: "No inversion here: the tool saw the server inherit priority 50." }],
      say: "Bug B: same numbers, different answer. The planner runs at sixty, above the loop, and simply takes the processor. No inversion, a different fix." },

    { kind: "code", chip: "the fix", file: "target/src/sensor_srv.c", find: "if (bug == DEMO_BUG_INVERSION) chflags |= _NTO_CHF_FIXED_PRIORITY", offset: -3, lines: 9, wrap: 96, title: "Bug A is one flag on the server's channel",
      hl: [{ at: 0.1, match: ["_NTO_CHF_FIXED_PRIORITY"], note: "With <b>_NTO_CHF_FIXED_PRIORITY</b> the server keeps its own low priority. Without it, QNX gives the server thread the priority of the client it is working for." }],
      say: "The fix for bug A is one flag. The server's channel had fixed priority, so it never took on its client's. Remove it, and QNX priority inheritance does the rest." },

    { kind: "term", chip: "before and after", title: "the host · ./culprit compare BEFORE AFTER", revealBy: 0.5, head: "Did the fix work?",
      text: ["$ ./culprit compare samples/motor-inversion.txt.gz samples/motor-none.txt.gz --events 101", "  --deadline 700us", "                motor-inversion.txt.gz       motor-none.txt.gz", "jobs                              3000                    3000", "late jobs                         1144                       0", "late %                           38.13                     0.0", "mean response                  1.55 ms                  229 µs", "99% under                      6.27 ms                  276 µs", "worst response                 6.65 ms                  632 µs", "causes in motor-inversion.txt.gz: Priority inversion (1144)", "causes in motor-none.txt.gz: none", "VERDICT: fixed. No job is late any more."],
      ok: ["VERDICT: fixed. No job is late any more."], hl: ["1144", "6.65 ms"],
      notes: [{ at: 0.2, t: "Late cycles: <b>1,144 to 0</b>." }, { at: 0.6, t: "Worst response: <b>6.65 ms to 632 µs</b>." }],
      say: "Record again and compare: eleven hundred and forty-four late cycles become zero." },

    { kind: "term", chip: "through a mutex", title: "the host · the same trap, through a mutex instead of a message", revealBy: 0.5, head: "Following a mutex",
      text: ["$ ./culprit analyze samples/motor-mutex.txt.gz --events 101 --deadline 700us", "Culprit: motor-mutex.txt.gz", "  QNX 8.0.0 on QEMU_virt, 5.0 s of trace", "  thread motor_ctl/thread 1: 4000 jobs, deadline 700 µs", "  response time: mean 2.88 ms, 99% under 39.25 ms, worst 39.80 ms", "  RESULT: 415 of 4000 jobs late (10.38%).", "", "  Cause 1: Priority inversion through a mutex  (415 late jobs)", "    What happened: motor_ctl/thread 1 (priority 50) was held up by lower-priority", "      planner (priority 30), which had the CPU while motor_ctl/calibrate, holding the", "      mutex, waited for it.", "    Proof: motor_ctl/calibrate ran at priority 10 while holding a mutex a priority-50", "      thread was waiting for. It did not inherit.", "    Check it yourself: trace lines 397969, 397973, 398003, 398041, 398056, 398084", "    Fix: ... look for pthread_mutexattr_setprotocol(..., PTHREAD_PRIO_NONE) where this", "      mutex is created. QNX's default is PTHREAD_PRIO_INHERIT.", "$ ./culprit compare samples/motor-mutex.txt.gz samples/motor-mutexfix.txt.gz ...", "late jobs                         415                      0", "VERDICT: fixed. No job is late any more."],
      bad: ["415 of 4000 jobs late (10.38%)"], hl: ["Priority inversion through a mutex", "calibrate, holding the", "priority 10 while holding a mutex", "PTHREAD_PRIO_NONE"], ok: ["VERDICT: fixed. No job is late any more."],
      notes: [{ at: 0.08, t: "A calibration thread at <b>priority 10</b> shares a table with the loop, under a mutex with inheritance <b>switched off</b>." },
              { at: 0.4, t: "Culprit finds the holder: the thread whose <b>SyncMutexUnlock</b> kernel call releases the same mutex." },
              { at: 0.75, t: "QNX's default mutex: <b>415 to 0</b> late cycles of 4,000." }],
      say: "The same trap hides in mutexes. A priority ten thread holds a lock the loop needs, with inheritance switched off. Culprit finds the holder from the kernel's unlock call, and proves it ran at priority ten while the planner had the processor. With the QNX default mutex: four hundred and fifteen late cycles become zero." },

    { kind: "term", chip: "another program", title: "the host · a car computer running Relay, a separate project; no markers in its code", revealBy: 0.45, head: "A program it was not written for",
      text: ["$ ./culprit analyze samples/relay-inheritance-off.txt.gz --thread driver --wait-on", "  carlink --deadline 2ms", "Culprit: relay-inheritance-off.txt.gz", "  QNX 8.0.0 on QEMU_virt, 8.0 s of trace", "  thread driver: 444 jobs, deadline 2.00 ms", "  response time: mean 13.73 ms, 99% under 394.50 ms, worst 399.65 ms", "  RESULT: 16 of 444 jobs late (3.6%).", "", "  Cause 1: Priority inversion  (16 late jobs)", "    What happened: driver (priority 30) was held up by lower-priority", "      maker_a/maker_a-busy (priority 20), which had the CPU while relayd/thread 1", "      waited for it.", "    Where the time went: lower-priority thread had the CPU 100%", "    Proof: relayd/thread 1 ran at priority 10 while serving a priority-30 client. It", "      did not inherit.", "    Worst case: job 310 took 399.65 ms (at 5.9112 s)", "    Check it yourself: trace lines 413104, 413133, 413134, 424948, 424959"],
      bad: ["16 of 444 jobs late (3.6%)"], hl: ["Priority inversion", "399.65 ms", "priority 10 while serving a priority-30 client"],
      notes: [{ at: 0.1, t: "No markers: a job is one wake-up of the <b>driver</b> thread." },
              { at: 0.45, t: "<b>16 freezes</b>, the worst 399.65 ms." },
              { at: 0.75, t: "The same cause, found in someone else's server." }],
      say: "It also works on code it was not written for: Relay, a separate car-to-car project. Sixteen freezes of up to four hundred milliseconds, same cause." },

    { kind: "term", chip: "keep it fixed", title: "the host · tests, and a gate for continuous integration", revealBy: 0.6, head: "Checked, and checkable",
      text: ["$ python3 -m unittest discover -s tests", "Ran 12 tests in 7.359s", "", "OK", "$ ./culprit analyze samples/motor-inversion.txt.gz --events 101 --deadline 700us --gate >", "  /dev/null; echo $?", "1"],
      ok: ["OK"], hl: ["Ran 12 tests"],
      notes: [{ at: 0.1, t: "<b>12 tests</b> on recorded QNX 8.0 traces: the tool must reach the known answer on each." },
              { at: 0.6, t: "<b>--gate</b> exits with status 1 when a job is late, so a build can stop on it." }],
      say: "Twelve tests check it against recorded QNX traces, and the gate option fails a build when any job is late." },

    { kind: "card", chip: "summary", title: "Culprit", small: true,
      lead: "A host tool for QNX 8.0 kernel traces. Python, nothing to install.",
      points: [{ t: "Finds the late jobs, and <b>splits their time by cause</b>.", at: 0.15 },
               { t: "Follows QNX <b>messages and mutexes</b> to the thread really at fault, and <b>checks priority inheritance</b>.", at: 0.32 },
               { t: "Gives the <b>proof</b>, the trace lines, and the QNX fix.", at: 0.49 },
               { t: "It computes; it does not guess. No AI runs inside it.", at: 0.66 },
               { t: "Limits: reads decoded text, does not follow condition variables yet, tested in QEMU only.", at: 0.82 }],
      say: "Culprit follows QNX messages and mutexes to the thread really at fault, checks priority inheritance, and gives the proof and the fix. It computes; it does not guess. Try it in one minute." },
  ],
};
