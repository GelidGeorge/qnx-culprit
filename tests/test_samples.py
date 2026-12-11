"""Run Culprit on the recorded QNX 8.0 traces in samples/ and check that it
reaches the known answer for each. Run from the repository root:

    python3 -m unittest discover -s tests -v
"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "host"))

from culprit import analyze as an          # noqa: E402
from culprit.trace import parse            # noqa: E402


def motor(bug):
    tr = parse(os.path.join(ROOT, "samples", f"motor-{bug}.txt.gz"))
    return tr, an.analyze(tr, an.jobs_from_events(tr, 101), 700)


def target_count(bug):
    """What the program on QNX counted for itself."""
    with open(os.path.join(ROOT, "samples", f"motor-{bug}.summary")) as f:
        for line in f:
            if "misses=" in line:
                return int(line.split("misses=")[1].split()[0])
    raise AssertionError("no summary")


class MotorDemo(unittest.TestCase):
    def test_healthy_system_has_no_late_job(self):
        _tr, r = motor("none")
        self.assertEqual(r["jobs"], 3000)
        self.assertEqual(r["late"], 0)
        self.assertEqual(r["findings"], [])

    def test_late_counts_match_what_the_target_counted(self):
        for bug in ("none", "inversion", "hog", "logblock", "mutex", "mutexfix"):
            _tr, r = motor(bug)
            self.assertEqual(r["late"], target_count(bug), bug)

    def test_priority_inversion_is_named_with_proof(self):
        _tr, r = motor("inversion")
        f = r["findings"][0]
        self.assertEqual(f["cause"], "inversion")
        self.assertEqual(f["jobs"], 1144)
        self.assertIn("planner (priority 30)", f["what"])
        self.assertEqual(f["server_priority_seen"]["sensor_srv"], 10)     # did not inherit 50
        self.assertEqual(f["victim_priority"], 50)

    def test_hog_has_the_same_numbers_but_a_different_cause(self):
        _tr, r = motor("hog")
        f = r["findings"][0]
        self.assertEqual(r["late"], 1144)                                  # same as inversion
        self.assertEqual(f["cause"], "preempted")
        self.assertIn("planner (priority 60)", f["what"])
        self.assertEqual(f["server_priority_seen"]["sensor_srv"], 50)     # inheritance worked

    def test_blocking_send_to_a_slow_server(self):
        _tr, r = motor("logblock")
        f = r["findings"][0]
        self.assertEqual(f["cause"], "server")
        self.assertIn("logger", f["what"])
        self.assertEqual(f["started_here"], 30)                            # every 100th cycle

    def test_without_markers_the_same_cause_is_found(self):
        tr, _r = motor("inversion")
        th = tr.find_threads("motor_ctl")[0]
        r = an.analyze(tr, an.jobs_from_thread(tr, th), 700)
        self.assertEqual(r["findings"][0]["cause"], "inversion")
        self.assertEqual(r["findings"][0]["started_here"], 143)

    def test_every_finding_points_at_real_trace_lines(self):
        tr, r = motor("inversion")
        for line in r["findings"][0]["evidence_lines"]:
            self.assertTrue(0 < line <= tr.lines)


class MutexInversion(unittest.TestCase):
    """The fourth bug: a mutex shared with a low-priority thread, inheritance switched off."""

    def test_the_holder_is_followed_and_the_inversion_named(self):
        tr, r = motor("mutex")
        self.assertGreater(r["late"], 0)
        f = r["findings"][0]
        self.assertEqual(f["cause"], "inversion")
        self.assertIn("through a mutex", f["title"])
        self.assertIn("planner (priority 30)", f["what"])
        self.assertIn("calibrate, holding the mutex", f["what"])
        self.assertEqual(f["holder_priority_seen"]["motor_ctl/calibrate"], 10)   # did not inherit 50
        self.assertIn("PTHREAD_PRIO_NONE", f["fix"])

    def test_the_evidence_includes_the_holders_unlock(self):
        tr, r = motor("mutex")
        path = os.path.join(ROOT, "samples", "motor-mutex.txt.gz")
        import gzip
        with gzip.open(path, "rt") as fh:
            lines = fh.read().split("\n")
        cited = [lines[n - 1] for n in r["findings"][0]["evidence_lines"]]
        self.assertTrue(any("SYNC_MUTEX_UNLOCK" in l for l in cited))
        self.assertTrue(any("THMUTEX" in l and "priority:50" in l for l in cited))

    def test_with_qnx_default_mutex_nothing_is_late(self):
        _tr, r = motor("mutexfix")
        self.assertEqual(r["late"], 0)


class RelayCar(unittest.TestCase):
    """A different program, not written for this tool: the Relay car-to-car layer."""

    def run_car(self, name):
        tr = parse(os.path.join(ROOT, "samples", f"relay-inheritance-{name}.txt.gz"))
        th = tr.find_threads("driver")[0]
        return an.analyze(tr, an.jobs_from_thread(tr, th, "carlink"), 2000)

    def test_as_designed_the_control_loop_is_never_late(self):
        self.assertEqual(self.run_car("on")["late"], 0)

    def test_inheritance_off_is_found_as_priority_inversion(self):
        r = self.run_car("off")
        f = r["findings"][0]
        self.assertEqual(f["cause"], "inversion")
        self.assertIn("maker_a", f["what"])
        self.assertGreater(f["worst_response_us"], 300000)                 # frozen ~0.4 s


if __name__ == "__main__":
    unittest.main()
