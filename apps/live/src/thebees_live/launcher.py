"""Starts builds on this machine, after the tests that are running on it."""

from __future__ import annotations

import os
import subprocess
import threading
import time
from pathlib import Path

from thebees import builds, jobs, store

MACHINE = "local"  # the id of this machine in machines.collect()
BUSY = {"test": "a test is", "measure": "a measurement is"}
MAX_LOG_LINE = 200


def busy_note(r) -> str:
    """Why a build has to wait on this machine, or an empty string."""
    running = [job for job in jobs.snapshot(r)["active"] if job["state"] == "running" and job["kind"] in BUSY]
    if not running:
        return ""
    more = f" (and {len(running) - 1} more)" if len(running) > 1 else ""
    room = f" in {running[0]['room']}" if running[0].get("room") else ""
    return (f"Waiting for “{running[0]['title']}”{more}: {BUSY[running[0]['kind']]} running{room}, and a game would "
            "disturb it. The build starts by itself afterwards.")


class Launcher:
    """One start per build. They are kept in memory: a restart of the page drops waiting starts, and open games stay open."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._starts: dict[str, dict] = {}
        self._processes: dict[str, subprocess.Popen] = {}

    def status(self) -> list[dict]:
        with self._lock:
            return [dict(one) for one in self._starts.values()]

    def start(self, r, build_id: str, machine: str) -> None:
        build = builds.get_build(r, build_id)
        if machine != MACHINE:
            raise ValueError(f"unknown machine: {machine}")
        self._check(build)
        with self._lock:
            if self._starts.get(build["id"], {}).get("state") in ("waiting", "running"):
                raise ValueError(f"{build['name']} is already {self._starts[build['id']]['state']}")
            self._set(build["id"], "waiting", "Checking that no test is running")
        self.tick(r)

    def cancel(self, build_id: str) -> None:
        with self._lock:
            if self._starts.get(build_id, {}).get("state") != "waiting":
                raise ValueError("this build is not waiting to start")
            del self._starts[build_id]

    def tick(self, r) -> bool:
        """Notice games that ended and start waiting builds when the machine is free. True if something changed."""
        with self._lock:
            before = {key: dict(one) for key, one in self._starts.items()}
            for build_id, process in list(self._processes.items()):
                if process.poll() is not None:
                    del self._processes[build_id]
                    self._ended(build_id, process.returncode)
            waiting = [key for key, one in self._starts.items() if one["state"] == "waiting"]
            if waiting:
                note = busy_note(r)
                for build_id in waiting:
                    if note:
                        self._set(build_id, "waiting", note)
                    else:
                        self._run(r, build_id)
            return before != self._starts

    def _set(self, build_id: str, state: str, note: str) -> None:
        self._starts[build_id] = {"build": build_id, "machine": MACHINE, "state": state, "note": note}

    @staticmethod
    def _check(build: dict) -> None:
        if not build["script"]:
            raise ValueError("no tested start script has been sent for this build yet")
        if builds.script_digest(build["script"]) != build["script_digest"]:
            raise ValueError("the start script changed after it was tested; its coordinator has to test and send it again")

    @staticmethod
    def _log(build_id: str) -> Path:
        return Path(store.state_root()) / "builds" / f"{build_id}.log"

    def _run(self, r, build_id: str) -> None:
        try:
            build = builds.get_build(r, build_id)
            self._check(build)
            log = self._log(build_id)
            log.parent.mkdir(parents=True, exist_ok=True)
            env = {k: v for k, v in os.environ.items() if not k.startswith(("THEBEES_", "PYTHON"))}
            with log.open("wb") as out:
                self._processes[build_id] = subprocess.Popen(
                    [build["script"]], cwd=os.path.dirname(build["script"]), env=env, stdin=subprocess.DEVNULL,
                    stdout=out, stderr=subprocess.STDOUT, start_new_session=True,
                )
        except (KeyError, ValueError, OSError) as exc:
            self._set(build_id, "failed", f"Did not start: {exc.args[0] if isinstance(exc, KeyError) else exc}")
        else:
            self._set(build_id, "running", time.strftime("Started at %H:%M"))

    def _ended(self, build_id: str, code: int) -> None:
        if code == 0:
            del self._starts[build_id]
            return
        try:
            lines = self._log(build_id).read_text(errors="replace").split("\n")
        except OSError:
            lines = []
        last = next((line.strip() for line in reversed(lines) if line.strip()), "")[:MAX_LOG_LINE]
        how = f"Stopped by signal {-code}" if code < 0 else f"Stopped with code {code}"
        self._set(build_id, "failed", f"{how}{': ' + last if last else ''}. Full log: {self._log(build_id)}")
