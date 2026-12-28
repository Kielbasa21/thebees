"""Tests for src/thebees/jobs.py: the queue, the record, and `thebees job run`."""

from __future__ import annotations

import contextlib
import io
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
import types
import unittest
import uuid
from pathlib import Path
from unittest import mock

import fakeredis

from thebees import cli, jobs, run_cmd, store, worker

SRC = str(Path(__file__).resolve().parents[1] / "src")
PY = sys.executable


class JobCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        env = mock.patch.dict(os.environ, {
            "THEBEES_STATE_DIR": str(self.tmp), "THEBEES_KEY_PREFIX": f"thebees_t_{uuid.uuid4().hex[:10]}",
        })
        env.start()
        self.addCleanup(env.stop)
        for name in ("THEBEES_AGENT", "SWARM_AGENT", "THEBEES_ROOM", jobs.GRANT_ENV, jobs.NESTED_ENV):
            os.environ.pop(name, None)
        self.r = fakeredis.FakeRedis(decode_responses=True)

    def job(self, kind="build", title="Job"):
        job = jobs.new_job(title, kind)
        jobs.add(self.r, job)
        return job

    def lose(self, job):
        self.r.delete(jobs.k_alive(job["id"]))

    def cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(store, "connect", return_value=self.r), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(list(argv))
        return code, out.getvalue(), err.getvalue()


class QueueTests(JobCase):
    def test_four_run_at_once_and_the_next_starts_when_any_ends(self):
        first = [self.job() for _ in range(4)]
        fifth, sixth = self.job("test"), self.job("other")
        for job in first:
            self.assertEqual(jobs.ahead_of(self.r, job), [])
        self.assertEqual(jobs.ahead_of(self.r, fifth), [j["id"] for j in first])
        jobs.finish(self.r, first[2], "done", 0)
        self.assertEqual(jobs.ahead_of(self.r, fifth), [])
        self.assertTrue(jobs.ahead_of(self.r, sixth))

    def test_a_measurement_runs_alone(self):
        before, measure, after = self.job(), self.job("measure"), self.job()
        self.assertEqual(jobs.ahead_of(self.r, measure), [before["id"]])
        self.assertTrue(jobs.ahead_of(self.r, after))
        jobs.finish(self.r, before, "done", 0)
        self.assertEqual(jobs.ahead_of(self.r, measure), [])
        self.assertTrue(jobs.ahead_of(self.r, after))
        jobs.finish(self.r, measure, "failed", 1)
        self.assertEqual(jobs.ahead_of(self.r, after), [])

    def notes(self):
        return [(j.get("blocks", ""), j.get("waits", "")) for j in jobs.snapshot(self.r)["active"]]

    def test_a_measurement_says_what_it_blocks(self):
        for kind in ("build", "measure", "test", "test"):
            self.job(kind, kind.title())
        behind = "Waiting for “Measure”: measurements run alone"
        self.assertEqual(self.notes(), [
            ("Blocking 1 job: a waiting measurement has to run alone", ""),
            ("Blocking 2 jobs: measurements run alone",
             "Waiting for “Build”: this measurement has to run alone"),
            ("", behind), ("", behind),
        ])
        out = self.cli("job", "list")[1]
        self.assertIn("Blocking 2 jobs", out)
        self.assertIn(behind, out)

    def test_a_full_queue_says_so(self):
        for n in range(4):
            self.job(title=f"Job {n}")
        self.assertEqual(self.notes(), [("", "")] * 4)
        self.job()
        self.assertEqual(self.notes(), [("Blocking 1 job: only 4 jobs run at once", "")] * 4
                         + [("", "Waiting for “Job 0” and 3 more: only 4 jobs run at once")])

    def test_notes_match_who_has_to_wait(self):
        for kind in ("build", "test", "build", "other", "build", "measure", "build", "measure"):
            self.job(kind)
        for job in jobs.snapshot(self.r)["active"]:
            self.assertEqual("waits" in job, bool(jobs.ahead_of(self.r, job)), job["id"])

    def test_a_lost_job_frees_its_place(self):
        gone, waiting = self.job("measure"), self.job()
        self.lose(gone)
        self.assertEqual([j["state"] for j in jobs.snapshot(self.r)["recent"]], ["lost"])
        self.assertEqual(self.r.lrange(jobs.k_active(jobs.machine_id()), 0, -1), [gone["id"], waiting["id"]])
        self.assertEqual(jobs.ahead_of(self.r, waiting), [])
        self.assertEqual([j["state"] for j in jobs.snapshot(self.r)["recent"]], ["lost"])

    def test_a_running_job_wrongly_called_lost_returns_to_the_front(self):
        running, waiting = self.job(), self.job("measure")
        running.update(state="running", started=store.now_iso())
        self.lose(running)
        self.assertEqual(jobs.ahead_of(self.r, waiting), [])
        jobs.beat(self.r, running)
        self.assertEqual(jobs.ahead_of(self.r, waiting), [running["id"]])
        found = jobs.snapshot(self.r)
        self.assertEqual([j["state"] for j in found["active"]], ["running", "waiting"])
        self.assertEqual(found["recent"], [])

    def test_an_emptied_redis_is_filled_again(self):
        job = self.job()
        self.r.flushall()
        self.assertIsNone(jobs.ahead_of(self.r, job))
        jobs.beat(self.r, job)
        self.assertEqual(jobs.ahead_of(self.r, job), [])

    def test_only_recent_jobs_are_kept(self):
        for _ in range(jobs.KEEP_RECENT + 3):
            jobs.finish(self.r, self.job(), "done", 0)
        recent = jobs.snapshot(self.r)["recent"]
        self.assertEqual((len(recent), recent[0]["id"]), (jobs.KEEP_RECENT, f"job-{jobs.KEEP_RECENT + 3}"))
        self.assertEqual(len(self.r.keys("*:live:job:*")), jobs.KEEP_RECENT)

    def test_the_machine_keeps_its_first_name(self):
        name = jobs.machine_id()
        with mock.patch.object(jobs.os, "uname", return_value=types.SimpleNamespace(nodename="other.local")):
            self.assertEqual(jobs.machine_id(), name)


class RunTests(JobCase):
    def recent(self):
        return jobs.snapshot(self.r)["recent"]

    def test_records_the_end_and_never_the_command(self):
        code, _, _ = self.cli("job", "run", "--title", "Unit\n tests", "--kind", "test", "--as", "dev", "--room", "web",
                              "--", PY, "-c", "import sys; sys.exit(7)  # s3cret")
        self.assertEqual(code, 7)
        (job,) = self.recent()
        self.assertEqual(
            [job[k] for k in ("title", "kind", "agent", "room", "state", "exit_code")],
            ["Unit tests", "test", "dev", "web", "failed", "7"],
        )
        self.assertNotIn("s3cret", json.dumps([self.r.hgetall(k) for k in self.r.keys("*:live:job:*")]))
        code, out, _ = self.cli("job", "list")
        self.assertEqual(code, 0)
        self.assertIn("web/dev", out)

    def test_the_printed_list_stops_at_20_finished_jobs(self):
        for _ in range(23):
            jobs.finish(self.r, self.job(), "done", 0)
        self.assertEqual(len(self.cli("job", "list")[1].splitlines()), 20)
        self.assertEqual(len(json.loads(self.cli("job", "list", "--json")[1])["recent"]), 23)

    def test_a_missing_command_is_127(self):
        code, _, err = self.cli("job", "run", "--title", "x", "--", "/no/such/program")
        self.assertEqual(code, 127)
        self.assertIn("pass --room and --as", err)
        self.assertEqual(self.recent()[0]["state"], "failed")

    def test_runs_without_redis(self):
        marker = self.tmp / "ran"
        err = io.StringIO()
        with mock.patch.object(store, "connect", side_effect=OSError("down")), contextlib.redirect_stderr(err):
            code = cli.main(["job", "run", "--title", "x", "--", PY, "-c", f"open({str(marker)!r}, 'w')"])
        self.assertEqual((code, marker.exists()), (0, True))
        self.assertIn("not listed", err.getvalue())

    def test_a_job_inside_a_job_does_not_queue(self):
        self.job("measure")
        os.environ[jobs.NESTED_ENV] = "job-1"
        self.assertEqual(self.cli("job", "run", "--title", "x", "--", PY, "-c", "")[0], 0)
        self.assertEqual(self.recent(), [])

    def test_only_writing_seats_run_jobs(self):
        marker = self.tmp / "ran"
        argv = ("job", "run", "--title", "x", "--", PY, "-c", f"open({str(marker)!r}, 'w')")
        os.environ["THEBEES_AGENT"] = "rev"
        self.assertEqual(self.cli(*argv)[0], 2)
        self.assertFalse(marker.exists())
        os.environ[jobs.GRANT_ENV] = "1"
        self.assertEqual(self.cli("job", "run", "--as", "dev", *argv[2:])[0], 2)
        self.assertEqual(self.cli(*argv)[0], 0)
        self.assertEqual(self.recent()[0]["agent"], "rev")

    def test_the_grant_follows_the_role(self):
        os.environ[jobs.GRANT_ENV] = "1"
        for role, granted in (("worker", True), ("verifier", False)):
            stub = types.SimpleNamespace(agent="a", room="r", role=role, seat={"kind": "claude"}, no_build_cache=True, cfg={})
            env = worker._base_env_with_cache(stub, "sid")[0]
            self.assertEqual(jobs.GRANT_ENV in env, granted, role)
        self.assertNotIn(jobs.GRANT_ENV, run_cmd._child_env(dict(os.environ)))


class ProcessTests(JobCase):
    """The real wrapper process against Redis database 15."""

    def setUp(self):
        super().setUp()
        self.url = os.environ.get("THEBEES_TEST_URL", "redis://127.0.0.1:6379/15")
        if not self.url.endswith("/15"):
            self.skipTest("needs database 15")
        try:
            self.r = store.connect(self.url)
        except Exception:  # noqa: BLE001
            self.skipTest("needs Redis")
        prefix = store.key_prefix()
        self.addCleanup(lambda: [self.r.delete(k) for k in self.r.scan_iter(f"{prefix}:*")])

    def start(self, code, kind="build"):
        proc = subprocess.Popen(
            [PY, "-m", "thebees", "--url", self.url, "job", "run", "--title", "x", "--kind", kind, "--", PY, "-c", code],
            env={**os.environ, "PYTHONPATH": SRC}, stderr=subprocess.DEVNULL,
        )
        self.addCleanup(lambda: proc.poll() is None and proc.kill())
        return proc

    def until(self, check):
        deadline = time.monotonic() + 20
        while not check():
            self.assertLess(time.monotonic(), deadline, "timed out")
            time.sleep(0.05)

    def states(self, which):
        return [j["state"] for j in jobs.snapshot(self.r)[which]]

    def test_a_signal_reaches_the_command_and_a_waiting_job_is_cancelled(self):
        ready = self.tmp / "ready"
        running = self.start(
            f"import signal,sys,time; signal.signal(15, lambda *a: sys.exit(5)); open({str(ready)!r}, 'w'); time.sleep(60)",
            "measure",
        )
        self.until(ready.exists)
        never = self.tmp / "never"
        waiting = self.start(f"open({str(never)!r}, 'w')")
        self.until(lambda: self.states("active") == ["running", "waiting"])
        waiting.send_signal(signal.SIGTERM)
        self.assertEqual(waiting.wait(20), 143)
        running.send_signal(signal.SIGTERM)
        self.assertEqual(running.wait(20), 5)
        self.assertEqual(self.states("recent"), ["failed", "cancelled"])
        self.assertFalse(never.exists())

    def test_measurements_never_overlap(self):
        log = self.tmp / "log"
        code = (f"import os,time; f=os.open({str(log)!r}, os.O_WRONLY|os.O_APPEND|os.O_CREAT); "
                "os.write(f, b'<'); time.sleep(.2); os.write(f, b'>')")
        procs = [self.start(code, "measure") for _ in range(4)]
        self.assertEqual([p.wait(60) for p in procs], [0] * 4)
        self.assertEqual(log.read_text(), "<>" * 4)


if __name__ == "__main__":
    unittest.main()
