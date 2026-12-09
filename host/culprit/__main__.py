"""Culprit: which deadline was missed on QNX, and why.

  culprit analyze TRACE --events END_CODE --deadline 700us
  culprit analyze TRACE --thread NAME     --deadline 10ms
  culprit compare BEFORE AFTER (same options)
  culprit threads TRACE

TRACE is the text `traceprinter -f file.kev` writes. Options:
  --events N     jobs are marked by user trace event N: d0 = job number, d1 = µs since due
  --thread NAME  no markers: a job is one wake-up of this thread (name, or pid:tid)
  --wait-on SRV  with --thread: the thread gets its work from a blocking call to this server
  --deadline D   for example 700us, 10ms
  --json         print the analysis as JSON
  --html FILE    also write a one-page report
  --gate         exit with status 1 if any job was late (for continuous integration)
"""
import argparse
import json
import os
import re
import sys

from . import analyze as an
from . import report
from .trace import parse


def duration(s):
    m = re.fullmatch(r"([\d.]+)\s*(us|µs|ms|s)?", s)
    if not m:
        raise argparse.ArgumentTypeError("use a duration like 700us or 10ms")
    return float(m[1]) * {"us": 1, "µs": 1, None: 1, "ms": 1e3, "s": 1e6}[m[2]]


def run(path, a):
    tr = parse(path)
    if a.events is not None:
        jobs = an.jobs_from_events(tr, a.events)
        if not jobs:
            sys.exit(f"culprit: no user trace event {a.events} in {path}")
    else:
        ths = tr.find_threads(a.thread)
        if not ths:
            sys.exit(f"culprit: no thread matching '{a.thread}' in {path} (try: culprit threads {path})")
        jobs = max((an.jobs_from_thread(tr, th, a.wait_on) for th in ths), key=len)
        if not jobs:
            sys.exit(f"culprit: thread '{a.thread}' never waits for work in MsgReceive in this trace. "
                     "If it waits by a blocking read on a server, name that server with --wait-on.")
    return an.analyze(tr, jobs, a.deadline)


def main(argv=None):
    p = argparse.ArgumentParser(prog="culprit", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)

    def common(c):
        g = c.add_mutually_exclusive_group(required=True)
        g.add_argument("--events", type=int)
        g.add_argument("--thread")
        c.add_argument("--deadline", type=duration, required=True)
        c.add_argument("--wait-on", help="with --thread: the server whose blocking call delivers the work")
        c.add_argument("--json", action="store_true")

    c = sub.add_parser("analyze")
    c.add_argument("trace")
    common(c)
    c.add_argument("--html")
    c.add_argument("--gate", action="store_true")
    c = sub.add_parser("compare")
    c.add_argument("before")
    c.add_argument("after")
    common(c)
    c = sub.add_parser("threads")
    c.add_argument("trace")
    a = p.parse_args(argv)

    if a.cmd == "threads":
        tr = parse(a.trace)
        print(f"{'thread':40} {'priority':>8}  {'ran':>10}")
        rows = []
        for th in tr.states:
            ran = sum(b - x for x, b, s, _p, _l in tr.intervals(th, 0, tr.t_end) if s == "RUNNING")
            prios = [s[2] for s in tr.states[th] if s[1] == "RUNNING"]
            if prios:
                rows.append((ran, tr.name(th), max(prios)))
        for ran, name, prio in sorted(rows, reverse=True):
            print(f"{name:40} {prio:>8}  {report.ms(ran):>10}")
        return 0

    if a.cmd == "analyze":
        r = run(a.trace, a)
        print(json.dumps(r, indent=1) if a.json else report.text(r, os.path.basename(a.trace)))
        if a.html:
            with open(a.html, "w") as f:
                f.write(report.page(r, os.path.basename(a.trace)))
            print(f"report: {a.html}", file=sys.stderr)
        return 1 if a.gate and r["late"] else 0

    ra, rb = run(a.before, a), run(a.after, a)
    if a.json:
        print(json.dumps({"before": ra, "after": rb}, indent=1))
    else:
        print(report.compare_text(ra, rb, os.path.basename(a.before), os.path.basename(a.after)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
