"""Read a decoded QNX kernel trace (the text `traceprinter` writes, plain or .gz) into memory.

What comes out is small and plain:
  Trace.states[(pid, tid)]  list of (time_us, state, priority, line)   one entry per change
  Trace.running[cpu]        list of (time_us, (pid, tid), priority)    who got that CPU, when
  Trace.sends               list of Send: a thread's MsgSend and the server that took it
  Trace.mutex_waits         list of MutexWait: a thread blocked on a mutex, and its holder
  Trace.user                list of (time_us, code, d0, d1, (pid, tid), line)
  Trace.names               names of processes and threads

Times are microseconds from the first event. `line` is the line number in the trace file,
so every statement the analyzer makes can be checked against the trace itself.
Standard-library Python only.
"""
import bisect
import gzip
import re
from dataclasses import dataclass

EVENT = re.compile(r"^t:0x([0-9a-f]+) CPU:(\d+) (\w+)\s+:(\S+)\s*(.*)$")
FIELD = re.compile(r"(\w[\w>\-\[\]]*):(0x[0-9a-fA-F]+|-?\d+)")
CONT = re.compile(r"^\s+([\w>\-\[\]]+):(.*)$")

# Thread states in which the thread wants nothing from the CPU.
BLOCKED = {"SEND", "REPLY", "RECEIVE", "MUTEX", "CONDVAR", "SEM", "NANOSLEEP", "SIGWAITINFO",
           "SIGSUSPEND", "JOIN", "STOPPED", "WAITTHREAD", "WAITPAGE", "WAITCTX", "STACK",
           "NET_SEND", "NET_REPLY", "DEAD", "DESTROY", "INTR"}


@dataclass
class Send:
    """One MsgSend: `client` waited on the process `server_pid` from t0 to t1."""
    client: tuple
    server_pid: int
    t0: float
    t1: float = None            # when the reply made the client READY again
    t_recv: float = None        # when a server thread received it
    server: tuple = None        # the server thread that received it
    line: int = 0


@dataclass
class MutexWait:
    """`waiter` was blocked on the mutex at address `sync_p` from t0 to t1.

    The holder is the thread that released it: the kernel call SyncMutexUnlock on the
    same address, made by another thread while `waiter` was blocked. Only the owner of a
    mutex can unlock it, so that thread held it."""
    waiter: tuple
    sync_p: str
    t0: float
    t1: float = None
    holder: tuple = None
    line: int = 0
    unlock_line: int = 0


class Trace:
    def __init__(self):
        self.hz = 24e6
        self.header = {}
        self.states = {}
        self.running = {}
        self.sends = []
        self.sends_by = {}            # client thread -> its sends, in time order
        self.mutex_waits = []
        self.mutex_by = {}            # waiting thread -> its mutex waits, in time order
        self.ran_on = {}              # thread -> [(time_us, cpu)]
        self.user = []
        self.proc_names = {}
        self.thread_names = {}
        self.t_end = 0.0
        self.lines = 0

    # ---- names -------------------------------------------------------------------
    def proc(self, pid):
        return self.proc_names.get(pid, f"pid {pid}")

    def name(self, th):
        """A readable name: process, plus the thread's own name or number if it has one."""
        if th is None:
            return "?"
        pid, tid = th
        p = self.proc(pid)
        t = self.thread_names.get(th)
        if t and t != p:
            return f"{p}/{t}"
        many = sum(1 for k in self.states if k[0] == pid) > 1
        return f"{p}/thread {tid}" if many else p

    def find_threads(self, pattern):
        """Threads whose process or thread name contains `pattern` (or 'pid:tid')."""
        m = re.fullmatch(r"(\d+):(\d+)", pattern)
        if m:
            return [(int(m[1]), int(m[2]))]
        out = [th for th in self.states
               if pattern in self.proc(th[0]) or pattern in self.thread_names.get(th, "")]
        return sorted(out)

    # ---- lookups -----------------------------------------------------------------
    def state_at(self, th, t):
        """(state, priority, since, line) of thread `th` at time t."""
        s = self.states.get(th)
        if not s:
            return ("UNKNOWN", 0, 0.0, 0)
        i = bisect.bisect_right(s, (t, "~")) - 1
        if i < 0:
            return ("UNKNOWN", 0, 0.0, 0)
        return (s[i][1], s[i][2], s[i][0], s[i][3])

    def intervals(self, th, t0, t1):
        """Thread `th` between t0 and t1 as [(start, end, state, priority, line)]."""
        s = self.states.get(th, [])
        i = max(bisect.bisect_right(s, (t0, "~")) - 1, 0)
        out = []
        while i < len(s) and s[i][0] < t1:
            a = max(s[i][0], t0)
            b = min(s[i + 1][0] if i + 1 < len(s) else self.t_end, t1)
            if b > a:
                out.append((a, b, s[i][1], s[i][2], s[i][3]))
            i += 1
        return out

    def on_cpu(self, cpu, t0, t1):
        """Who had `cpu` between t0 and t1: [(start, end, thread, priority)]."""
        r = self.running.get(cpu, [])
        i = max(bisect.bisect_right(r, (t0, (1 << 62, 0))) - 1, 0)
        out = []
        while i < len(r) and r[i][0] < t1:
            a = max(r[i][0], t0)
            b = min(r[i + 1][0] if i + 1 < len(r) else self.t_end, t1)
            if b > a:
                out.append((a, b, r[i][1], r[i][2]))
            i += 1
        return out

    def last_cpu(self, th, t):
        """The CPU thread `th` last ran on before time t (0 if it has not run yet)."""
        r = self.ran_on.get(th)
        if not r:
            return 0
        i = bisect.bisect_right(r, (t, 1 << 30)) - 1
        return r[max(i, 0)][1]

    def send_at(self, th, t):
        """The MsgSend thread `th` was blocked in at time t, if any."""
        s = self.sends_by.get(th, [])
        i = bisect.bisect_right([x.t0 for x in s], t + 1) - 1 if len(s) < 64 else self._bis(s, t + 1)
        if i >= 0 and (s[i].t1 is None or s[i].t1 > t):
            return s[i]
        return None

    def mutex_at(self, th, t):
        """The mutex wait thread `th` was in at time t, if any."""
        for w in reversed(self.mutex_by.get(th, [])):
            if w.t0 <= t + 1:
                return w if (w.t1 is None or w.t1 > t) else None
        return None

    @staticmethod
    def _bis(s, t):
        lo, hi = 0, len(s)
        while lo < hi:
            mid = (lo + hi) // 2
            if s[mid].t0 <= t:
                lo = mid + 1
            else:
                hi = mid
        return lo - 1


def parse(path):
    tr = Trace()
    msb = {}                       # per CPU: high 32 bits of the clock
    first = None
    current = {}                   # cpu -> thread now running there
    open_send = {}                 # client thread -> Send not yet answered
    pending_server = {}            # cpu -> server pid named by the last SND_MESSAGE
    waiting = {}                   # server pid -> [Send] sent but not yet received
    name_block = None              # a PROCCREATE_NAME / PROCTHREAD_NAME being read
    call_block = None              # a SYNC_MUTEX_LOCK / UNLOCK kernel call being read
    last_lock = {}                 # thread -> sync_p of its last SyncMutexLock call
    open_mutex = {}                # waiting thread -> MutexWait not yet over

    def close_call():
        nonlocal call_block
        if not call_block:
            return
        kind, th, n0, f = call_block
        call_block = None
        sp = f.get("sync_p", "").strip()
        if not sp or th is None:
            return
        if kind == "LOCK":
            last_lock[th] = sp
        else:                                      # UNLOCK: th held this mutex
            for w in open_mutex.values():
                if w.sync_p == sp and w.waiter != th and w.holder is None:
                    w.holder, w.unlock_line = th, n0

    def close_name():
        nonlocal name_block
        if not name_block:
            return
        kind, f = name_block
        name_block = None
        if "pid" not in f or "name" not in f:
            return
        pid = int(f["pid"])
        nm = f["name"].strip().rsplit("/", 1)[-1]
        if kind == "PROCCREATE_NAME":
            tr.proc_names[pid] = nm
        elif "tid" in f:
            tr.thread_names[(pid, int(f["tid"]))] = nm

    opener = gzip.open if str(path).endswith(".gz") else open
    with opener(path, "rt", errors="replace") as fh:
        for n, line in enumerate(fh, 1):
            m = EVENT.match(line)
            if not m:
                if call_block:
                    c = CONT.match(line)
                    if c:
                        call_block[3][c[1]] = c[2]
                elif name_block:
                    c = CONT.match(line)
                    if c:
                        name_block[1][c[1]] = c[2]
                elif "::" in line and first is None:
                    k, _, v = line.partition("::")
                    tr.header[k.strip()] = v.strip()
                    if k.strip() == "TRACE_CYCLES_PER_SEC":
                        tr.hz = float(v)
                continue
            close_name()
            close_call()
            lsb, cpu, cls, ev, rest = int(m[1], 16), int(m[2]), m[3], m[4], m[5]
            if cls == "CONTROL":
                if ev == "TIME":
                    f = dict(FIELD.findall(rest))
                    msb[cpu] = int(f.get("msb", "0"), 16)
                continue
            ticks = (msb.get(cpu, 0) << 32) | lsb
            if first is None:
                first = ticks
            t = (ticks - first) * 1e6 / tr.hz
            if t > tr.t_end:
                tr.t_end = t

            if cls == "THREAD":
                f = dict(FIELD.findall(rest))
                if "pid" not in f or "tid" not in f:
                    continue
                th = (int(f["pid"]), int(f["tid"]))
                state = ev[2:]
                prio = int(f.get("priority", 0))
                if state in ("CREATE", "DESTROY") and "priority" not in f:
                    if state == "DESTROY":
                        tr.states.setdefault(th, []).append((t, "DEAD", 0, n))
                    continue
                tr.states.setdefault(th, []).append((t, state, prio, n))
                if state == "RUNNING":
                    current[cpu] = th
                    tr.running.setdefault(cpu, []).append((t, th, prio))
                    tr.ran_on.setdefault(th, []).append((t, cpu))
                elif state == "SEND" or state == "REPLY":
                    s = open_send.get(th)
                    if s is None and cpu in pending_server:
                        s = Send(th, pending_server.pop(cpu), t, line=n)
                        open_send[th] = s
                        tr.sends.append(s)
                        waiting.setdefault(s.server_pid, []).append(s)
                        tr.sends_by.setdefault(th, []).append(s)
                elif state == "MUTEX" and th not in open_mutex and th in last_lock:
                    w = MutexWait(th, last_lock[th], t, line=n)
                    open_mutex[th] = w
                    tr.mutex_waits.append(w)
                    tr.mutex_by.setdefault(th, []).append(w)
                if state in ("READY", "RUNNING") and th in open_mutex:
                    open_mutex.pop(th).t1 = t
                if state == "READY" and th in open_send:
                    open_send.pop(th).t1 = t
            elif cls == "COMM":
                f = dict(FIELD.findall(rest))
                if ev == "SND_MESSAGE":
                    pending_server[cpu] = int(f.get("pid", 0))
                elif ev == "REC_MESSAGE":
                    srv = current.get(cpu)
                    if srv is None:
                        continue
                    q = waiting.get(srv[0])
                    s = q.pop(0) if q else None
                    if s:
                        s.server, s.t_recv = srv, t
            elif cls == "KER_CALL" and ev.startswith(("SYNC_MUTEX_LOCK", "SYNC_MUTEX_UNLOCK")):
                kind = "UNLOCK" if ev.startswith("SYNC_MUTEX_UNLOCK") else "LOCK"
                call_block = (kind, current.get(cpu), n, {})
            elif cls == "USREVENT":
                f = dict(FIELD.findall(rest))
                code = int(ev.split(":")[1]) if ":" in ev else -1
                tr.user.append((t, code, int(f.get("d0", "0"), 16), int(f.get("d1", "0"), 16),
                                current.get(cpu), n))
            elif cls == "PROCESS" and ev in ("PROCCREATE_NAME", "PROCTHREAD_NAME"):
                name_block = (ev, {})
            tr.lines = n
    close_name()
    close_call()
    return tr
