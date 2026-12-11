"""Find missed deadlines in a QNX kernel trace and say, from the trace alone, where the
time went.

A *job* is one piece of work with a deadline. Jobs are found in one of two ways:

  events   the program marks them with two user trace events (see target/include/demo.h):
           END(d0 = job number, d1 = microseconds since the job was due).
  thread   no markers: a job runs from the moment the thread is woken until it next
           waits for work (blocks in MsgReceive).

For every late job the time between "due" and "done" is split into:

  own         the thread itself was running
  server      it waited on a server (MsgSend) and the server thread was running
  preempted   it, or the server working for it, was READY while a thread of the same or
              higher priority had the CPU
  inversion   it, or the server working for it, was READY while a thread of LOWER
              priority than the late thread had the CPU
  holder      it waited on a mutex and the thread holding it was running
  blocked     it waited on something else (sleep, a mutex with no known holder, ...)
  other       time the trace does not explain

The largest share that is not `own` names the cause. Nothing here is a guess: every
share is a sum of intervals read from the trace, and each finding carries the line
numbers of the events it rests on.
"""
from collections import defaultdict
from dataclasses import dataclass, field

from .trace import BLOCKED

CAUSES = ("inversion", "preempted", "server", "holder", "blocked", "own", "other")


@dataclass
class Job:
    thread: tuple
    number: int
    due: float                 # microseconds; when the job should have started
    done: float                # when it finished
    line: int = 0
    shares: dict = field(default_factory=dict)        # cause -> microseconds
    who: dict = field(default_factory=dict)           # (cause, detail) -> microseconds
    evidence: list = field(default_factory=list)      # trace line numbers
    served_at: dict = field(default_factory=dict)     # server name -> lowest priority seen
    held_at: dict = field(default_factory=dict)       # mutex holder name -> lowest priority seen

    @property
    def response(self):
        return self.done - self.due


def jobs_from_events(tr, end_code):
    out = []
    for t, code, d0, d1, th, line in tr.user:
        if code == end_code and th is not None:
            out.append(Job(th, d0, t - d1, t, line))
    return out


def jobs_from_thread(tr, th, wait_on=None):
    """One job per wake-up of thread `th`.

    By default the thread waits for work in MsgReceive: a job runs from READY after
    RECEIVE until the next RECEIVE. With `wait_on`, the thread waits by a blocking call
    to that server (a blocking read on a device, for example): a job runs from the
    reply of one such call to the start of the next.
    """
    out, n = [], 0
    if wait_on:
        waits = [s for s in tr.sends_by.get(th, []) if wait_on in tr.proc(s.server_pid) and s.t1]
        for a, b in zip(waits, waits[1:]):
            n += 1
            out.append(Job(th, n, a.t1, b.t0, b.line))
        return out
    due, prev = None, None
    for t, state, _prio, line in tr.states.get(th, []):
        if state == "RECEIVE":
            if due is not None:
                n += 1
                out.append(Job(th, n, due, t, line))
            due = None
        elif prev == "RECEIVE" and state in ("READY", "RUNNING"):
            due = t
        prev = state
    return out


def _blame_ready(tr, job, victim_prio, th, a, b, via):
    """`th` was READY from a to b. Charge the time to whoever had its CPU."""
    cpu = tr.last_cpu(th, a)
    covered = 0.0
    for x, y, runner, rp in tr.on_cpu(cpu, a, b):
        if runner == th:
            continue
        d = y - x
        covered += d
        if runner[0] == 1 and rp >= 254:              # kernel's interrupt/timer threads
            cause, detail = "preempted", "interrupt handling"
        elif rp < victim_prio:
            cause = "inversion"
            detail = f"{tr.name(runner)} (priority {rp})"
        else:
            cause = "preempted"
            detail = f"{tr.name(runner)} (priority {rp})"
        if via and detail != "interrupt handling":
            detail += f", which had the CPU while {via} waited for it"
        job.shares[cause] = job.shares.get(cause, 0) + d
        job.who[(cause, detail)] = job.who.get((cause, detail), 0) + d
    if b - a - covered > 0:
        job.shares["other"] = job.shares.get("other", 0) + (b - a - covered)


def _blame_send(tr, job, victim_prio, send, a, b, depth=0):
    """The late thread waited on `send` from a to b. Follow the server."""
    srv = send.server
    sname = tr.name(srv) if srv else tr.proc(send.server_pid)
    job.evidence.append(send.line)
    if srv is None or send.t_recv is None or send.t_recv > a:
        # Not received yet. Look at the server's threads: one that is READY but not
        # running is being kept off the CPU, and that is where the time goes.
        end = min(b, send.t_recv) if send.t_recv else b
        cands = [srv] if srv else [th for th in tr.states if th[0] == send.server_pid]
        for x, y, state, prio, line in (iv for th in cands[:1] for iv in tr.intervals(th, a, end)):
            d = y - x
            if state == "READY":
                job.evidence.append(line)
                job.served_at[sname] = min(prio, job.served_at.get(sname, prio))
                _blame_ready(tr, job, victim_prio, cands[0], x, y, sname)
            else:
                job.shares["server"] = job.shares.get("server", 0) + d
                k = ("server", f"{sname} was busy and had not picked the request up")
                job.who[k] = job.who.get(k, 0) + d
        a = end
        if srv is None or a >= b:
            return
    for x, y, state, prio, line in tr.intervals(srv, a, b):
        d = y - x
        if state == "RUNNING":
            job.shares["server"] = job.shares.get("server", 0) + d
            k = ("server", f"{sname} was working")
            job.who[k] = job.who.get(k, 0) + d
            low = job.served_at.get(sname)
            if low is None or prio < low:
                job.served_at[sname] = prio
        elif state == "READY":
            job.evidence.append(line)
            low = job.served_at.get(sname)
            if low is None or prio < low:
                job.served_at[sname] = prio
            _blame_ready(tr, job, victim_prio, srv, x, y, sname)
        elif state in ("SEND", "REPLY") and depth < 4:
            nxt = tr.send_at(srv, x)
            if nxt:
                _blame_send(tr, job, victim_prio, nxt, x, y, depth + 1)
            else:
                job.shares["blocked"] = job.shares.get("blocked", 0) + d
        else:
            job.shares["blocked"] = job.shares.get("blocked", 0) + d
            k = ("blocked", f"{sname} was in state {state}")
            job.who[k] = job.who.get(k, 0) + d


def _blame_holder(tr, job, victim_prio, w, a, b):
    """The late thread waited from a to b on mutex wait `w`. Follow the holder."""
    job.evidence.append(w.line)
    if w.holder is None:
        job.shares["blocked"] = job.shares.get("blocked", 0) + (b - a)
        k = ("blocked", "on a mutex whose holder the trace does not show")
        job.who[k] = job.who.get(k, 0) + (b - a)
        return
    job.evidence.append(w.unlock_line)
    hname = tr.name(w.holder)
    for x, y, state, prio, line in tr.intervals(w.holder, a, b):
        d = y - x
        low = job.held_at.get(hname)
        if state in ("RUNNING", "READY") and (low is None or prio < low):
            job.held_at[hname] = prio
        if state == "RUNNING":
            job.shares["holder"] = job.shares.get("holder", 0) + d
            k = ("holder", f"{hname} held the mutex and was working")
            job.who[k] = job.who.get(k, 0) + d
        elif state == "READY":
            job.evidence.append(line)
            _blame_ready(tr, job, victim_prio, w.holder, x, y, f"{hname}, holding the mutex,")
        else:
            job.shares["blocked"] = job.shares.get("blocked", 0) + d
            k = ("blocked", f"{hname} held the mutex while in state {state}")
            job.who[k] = job.who.get(k, 0) + d


def explain(tr, job):
    """Fill job.shares / job.who / job.evidence from the trace."""
    th = job.thread
    # The thread's own priority: the highest it ran at inside the job (its base, not a dip).
    prios = [p for _a, _b, s, p, _l in tr.intervals(th, job.due, job.done) if s == "RUNNING"]
    victim_prio = max(prios) if prios else tr.state_at(th, job.done)[1]
    for a, b, state, prio, line in tr.intervals(th, job.due, job.done):
        d = b - a
        if state == "RUNNING":
            job.shares["own"] = job.shares.get("own", 0) + d
        elif state == "READY":
            job.evidence.append(line)
            _blame_ready(tr, job, victim_prio, th, a, b, None)
        elif state in ("SEND", "REPLY"):
            s = tr.send_at(th, a)
            if s:
                _blame_send(tr, job, victim_prio, s, a, b)
            else:
                job.shares["other"] = job.shares.get("other", 0) + d
        elif state == "MUTEX":
            w = tr.mutex_at(th, a)
            if w:
                _blame_holder(tr, job, victim_prio, w, a, b)
            else:
                job.shares["blocked"] = job.shares.get("blocked", 0) + d
                k = ("blocked", "in state MUTEX")
                job.who[k] = job.who.get(k, 0) + d
        elif state == "RECEIVE":
            # Waiting for the next piece of work while an earlier one is overdue: the
            # release itself was late (for example the timer pulse queued behind a block).
            job.shares["blocked"] = job.shares.get("blocked", 0) + d
            k = ("blocked", "waiting to be released")
            job.who[k] = job.who.get(k, 0) + d
        elif state in BLOCKED:
            job.shares["blocked"] = job.shares.get("blocked", 0) + d
            k = ("blocked", f"in state {state}")
            job.who[k] = job.who.get(k, 0) + d
        else:
            job.shares["other"] = job.shares.get("other", 0) + d
    job.victim_prio = victim_prio
    return job


def cause_of(job):
    """The largest share other than the thread's own running time, and who it was."""
    rest = {c: v for c, v in job.shares.items() if c != "own" and v > 0}
    if not rest or max(rest.values()) < job.shares.get("own", 0) * 0.25:
        return "own", "its own work"
    cause = max(rest, key=rest.get)
    details = {d: v for (c, d), v in job.who.items() if c == cause}
    detail = max(details, key=details.get) if details else ""
    return cause, detail


ADVICE = {
    "inversion": (
        "Priority inversion",
        "{victim} (priority {vp}) was held up by lower-priority {detail}.",
        "The server did not take on its client's priority. On QNX it does by default: "
        "check that the server's channel is not created with _NTO_CHF_FIXED_PRIORITY, and "
        "that the work is done in the thread that received the message, not handed to a "
        "low-priority worker."),
    "preempted": (
        "Pushed aside by a thread of the same or higher priority",
        "{victim} (priority {vp}) could not get the CPU: {detail}.",
        "Decide which of the two must win. Lower the other thread's priority below "
        "{vp}, or give it a budget (SCHED_SPORADIC) so it cannot run for this long."),
    "inversion-mutex": (
        "Priority inversion through a mutex",
        "{victim} (priority {vp}) was held up by lower-priority {detail}.",
        "The thread holding the mutex did not take on the waiting thread's priority. QNX "
        "mutexes inherit priority by default (PTHREAD_PRIO_INHERIT): look for "
        "pthread_mutexattr_setprotocol(..., PTHREAD_PRIO_NONE) where this mutex is created, or "
        "use PTHREAD_PRIO_PROTECT with a ceiling of at least {vp}."),
    "holder": (
        "Waiting on a mutex held too long",
        "{victim} was blocked on a mutex: {detail}.",
        "Shorten the work done while holding the mutex, or let the high-priority thread "
        "read a copy (double buffering) instead of waiting for the writer."),
    "server": (
        "Waiting on a server that takes too long",
        "{victim} was blocked in MsgSend: {detail}.",
        "A synchronous MsgSend blocks until the server replies. If the caller does not "
        "need the answer inside its deadline, send a pulse (MsgSendPulse) instead, or move "
        "the call out of the timed loop."),
    "blocked": (
        "Blocked on something other than a message",
        "{victim} was blocked: {detail}.",
        "If it was waiting to be released, an earlier job overran and this one started "
        "late: fix the earlier cause first. Otherwise look at what it waits for (a mutex "
        "held by a lower-priority thread needs a priority-inheritance mutex, the QNX default)."),
    "own": (
        "The work itself is too long",
        "{victim} was running for most of the time; nothing else held it up.",
        "The deadline is too tight for the work, or the work grew. Measure the job's own "
        "running time against its budget."),
    "other": (
        "Not explained by this trace",
        "{victim} was late, but the trace does not show why.",
        "Record a wider trace (tracelogger -w) so thread states and priorities are included."),
}


def analyze(tr, jobs, deadline_us):
    """Explain every late job and group them by cause. Returns a plain dict."""
    late = [j for j in jobs if j.response > deadline_us]
    # A job that overruns makes the next ones start late. Those are counted with the
    # job that started the chain, not explained again as if they had their own cause.
    groups = defaultdict(list)
    followers = defaultdict(int)
    root, prev = None, None
    for j in sorted(jobs, key=lambda j: j.due):
        chained = prev is not None and prev.done > j.due + 1 and root is not None
        if j.response > deadline_us:
            if chained:
                followers[id(root)] += 1
            else:
                root = j
                explain(tr, j)
                groups[cause_of(j)].append(j)
        elif not chained:
            root = None
        prev = j
    findings = []
    for (cause, detail), js in sorted(groups.items(), key=lambda kv: -(len(kv[1]) + sum(followers[id(j)] for j in kv[1]))):
        worst = max(js, key=lambda j: j.response)
        held = {}
        for j in js:
            for s, p in j.held_at.items():
                held[s] = min(p, held.get(s, p))
        key = "inversion-mutex" if cause == "inversion" and "holding the mutex" in detail else cause
        title, what, fix = ADVICE[key]
        victim = tr.name(worst.thread)
        shares = defaultdict(float)
        for j in js:
            for c, v in j.shares.items():
                shares[c] += v
        served = {}
        for j in js:
            for s, p in j.served_at.items():
                served[s] = min(p, served.get(s, p))
        findings.append({
            "cause": cause,
            "title": title,
            "what": what.format(victim=victim, vp=worst.victim_prio, detail=detail),
            "fix": fix.format(vp=worst.victim_prio),
            "jobs": len(js) + sum(followers[id(j)] for j in js),
            "started_here": len(js),
            "late_behind_them": sum(followers[id(j)] for j in js),
            "worst_response_us": round(worst.response),
            "worst_job": worst.number,
            "worst_at_s": round(worst.done / 1e6, 4),
            "mean_response_us": round(sum(j.response for j in js) / len(js)),
            "time_us": {c: round(v) for c, v in sorted(shares.items(), key=lambda kv: -kv[1])},
            "server_priority_seen": served,
            "holder_priority_seen": held,
            "victim_priority": worst.victim_prio,
            "evidence_lines": sorted(set(worst.evidence + [worst.line]))[:12],
            "example": _timeline(tr, worst),
        })
    resp = sorted(j.response for j in jobs)
    return {
        "trace": {k: tr.header.get(k, "") for k in
                  ("TRACE_SYS_RELEASE", "TRACE_MACHINE", "TRACE_DATE", "TRACE_FILE_NAME")},
        "seconds": round(tr.t_end / 1e6, 3),
        "jobs": len(jobs),
        "deadline_us": deadline_us,
        "late": len(late),
        "late_percent": round(100.0 * len(late) / len(jobs), 2) if jobs else 0.0,
        "mean_response_us": round(sum(resp) / len(resp)) if resp else 0,
        "worst_response_us": round(resp[-1]) if resp else 0,
        "p99_response_us": round(resp[int(len(resp) * 0.99) - 1]) if len(resp) > 1 else 0,
        "thread": tr.name(jobs[0].thread) if jobs else "",
        "findings": findings,
    }


def _timeline(tr, job):
    """The worst job as rows of (thread, [(start_us, end_us, state, priority)]), times from `due`."""
    threads = [job.thread]
    for w in tr.mutex_by.get(job.thread, []):
        if w.holder and w.t0 < job.done and (w.t1 or job.done) > job.due and w.holder not in threads:
            threads.append(w.holder)
    for s in tr.sends_by.get(job.thread, []):
        if s.server and s.t0 < job.done and (s.t1 or job.done) > job.due:
            if s.server not in threads:
                threads.append(s.server)
    busy = defaultdict(float)
    for cpu in tr.running:
        for a, b, th, _p in tr.on_cpu(cpu, job.due, job.done):
            if th not in threads and th[0] != 1:
                busy[th] += b - a
    threads += [th for th, v in sorted(busy.items(), key=lambda kv: -kv[1])[:3]
                if v > 0.03 * (job.done - job.due)]
    rows = []
    for th in threads:
        segs = [(round(a - job.due, 1), round(b - job.due, 1), st, p)
                for a, b, st, p, _l in tr.intervals(th, job.due, job.done)]
        rows.append({"thread": tr.name(th), "segments": segs})
    return {"job": job.number, "length_us": round(job.response), "rows": rows}
