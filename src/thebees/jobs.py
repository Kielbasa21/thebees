"""Long jobs on a machine: a list anyone can read, and a first come, first served queue shared by every room.

A job is recorded by its title, never by its command line, which can hold passwords or tokens. The queue is a Redis
list per machine. A job looks only at the jobs ahead of it, and nothing is ever added ahead of a waiting job except a
job that is already running, so deciding whether to start needs no lock."""

from __future__ import annotations

import contextlib
import os
import re
import signal
import subprocess
import sys
import threading
import time

from thebees import store, tickets

KINDS = ("build", "test", "measure", "other")
SLOTS = 4  # jobs that may run at once; a measurement runs alone
KEEP_RECENT = 200
BEAT_SECS = 5
LOST_SECS = 30
POLL_SECS = 1
REDIS_GRACE_SECS = 30
GRANT_ENV = "THEBEES_JOB_RUN"  # the worker sets it for seats that may write
NESTED_ENV = "THEBEES_JOB"  # the id of the job a command runs in
FORWARDED_SIGNALS = (signal.SIGTERM, signal.SIGINT, signal.SIGHUP)


def _k(kind, *parts):
    return store._key("live", kind, *parts)


def k_job(job_id):
    return _k("job", job_id)


def k_alive(job_id):
    return _k("job-alive", job_id)


def k_active(machine):
    return _k("jobs-active", machine)


def k_recent(machine):
    return _k("jobs-recent", machine)


def machine_id():
    """This machine's name when it was first asked for. macOS renames the host as networks change; the queue must not."""
    path = os.path.join(store.account_state_root(), "machine-id")
    host = re.sub(r"[^A-Za-z0-9._-]+", "-", os.uname().nodename.split(".")[0]) or "machine"
    temp = f"{path}.{os.getpid()}"
    try:
        if not os.path.exists(path):
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(temp, "w", encoding="utf-8") as f:
                f.write(host)
            try:
                with contextlib.suppress(FileExistsError):
                    os.link(temp, path)
            finally:
                os.unlink(temp)
        with open(path, encoding="utf-8") as f:
            return tickets._check_id(f.read().strip(), "machine id")
    except (OSError, ValueError):
        return host


def new_job(title, kind, *, agent="", room="", ticket="", folder=""):
    title = " ".join(tickets._check_short(title, "title").split())
    if kind not in KINDS:
        raise ValueError(f"kind must be one of {', '.join(KINDS)}")
    return {
        "id": "", "machine": machine_id(), "kind": kind, "title": title,
        "agent": tickets._check_id(agent, "agent", allow_empty=True),
        "room": tickets._check_id(room, "room", allow_empty=True),
        "ticket": tickets._check_id(ticket, "ticket", allow_empty=True),
        "folder": folder, "state": "waiting", "created": store.now_iso(), "started": "", "ended": "", "exit_code": "",
    }


def add(r, job):
    job["id"] = f"job-{r.incr(_k('job-seq'))}"
    beat(r, job)


def beat(r, job):
    """Say that `job` still exists, and list it again if it was taken for lost or Redis was emptied."""
    listed = job["id"] in r.lrange(k_active(job["machine"]), 0, -1)
    pipe = r.pipeline()
    pipe.set(k_alive(job["id"]), "1", ex=LOST_SECS)
    pipe.hset(k_job(job["id"]), mapping=job)
    if not listed:
        push = pipe.lpush if job["state"] == "running" else pipe.rpush
        push(k_active(job["machine"]), job["id"])
    pipe.execute()


def finish(r, job, state, exit_code=""):
    job.update(state=state, ended=store.now_iso(), exit_code=str(exit_code))
    r.lrem(k_active(job["machine"]), 0, job["id"])
    _record_end(r, job["machine"], job["id"], job)


def _record_end(r, machine, job_id, fields):
    pipe = r.pipeline()
    pipe.hset(k_job(job_id), mapping=fields)
    pipe.delete(k_alive(job_id))
    pipe.lrem(k_recent(machine), 0, job_id)
    pipe.lpush(k_recent(machine), job_id)
    pipe.lrange(k_recent(machine), KEEP_RECENT, -1)
    pipe.ltrim(k_recent(machine), 0, KEEP_RECENT - 1)
    dropped = pipe.execute()[-2]
    if dropped:
        r.delete(*map(k_job, dropped))


def ahead_of(r, job):
    """Ids of the jobs `job` has to wait for, or None while it is not listed. Lost jobs ahead of it are cleared."""
    queue = r.lrange(k_active(job["machine"]), 0, -1)
    if job["id"] not in queue:
        return None
    older = []
    for job_id in queue[:queue.index(job["id"])]:
        if r.exists(k_alive(job_id)):
            older.append((job_id, r.hget(k_job(job_id), "kind")))
        elif r.lrem(k_active(job["machine"]), 0, job_id):
            _record_end(r, job["machine"], job_id, {"state": "lost", "ended": store.now_iso()})
    if job["kind"] == "measure" or len(older) >= SLOTS or any(kind == "measure" for _, kind in older):
        return [job_id for job_id, _ in older]
    return []


def _explain(active):
    """Say on each waiting job what it waits for, and on each job in the way how many it blocks and why.

    Follows the rules of `ahead_of`."""
    blocked = {}  # blocking job id: {reason: number of jobs}
    for i, job in enumerate(active):
        older = active[:i]
        if job["state"] != "waiting" or not older:
            continue
        measures = [o for o in older if o["kind"] == "measure"]
        if measures:
            ahead, blocks = measures, "measurements run alone"
            waits = blocks
        elif job["kind"] == "measure":
            ahead, blocks = older, "a waiting measurement has to run alone"
            waits = "this measurement has to run alone"
        elif len(older) >= SLOTS:
            ahead, blocks = older, f"only {SLOTS} jobs run at once"
            waits = blocks
        else:
            continue
        more = f" and {len(ahead) - 1} more" if len(ahead) > 1 else ""
        job["waits"] = f"Waiting for “{ahead[0]['title']}”{more}: {waits}"
        for other in ahead:
            reasons = blocked.setdefault(other["id"], {})
            reasons[blocks] = reasons.get(blocks, 0) + 1
    for job in active:
        if job["id"] in blocked:
            job["blocks"] = "; ".join(f"Blocking {n} job{'s' if n > 1 else ''}: {why}"
                                      for why, n in blocked[job["id"]].items())


def snapshot(r, machine=None):
    """{"active": [...], "recent": [...]} for one machine, in queue order and newest first. Changes nothing.

    Active jobs that block others or wait for others say so in `blocks` and `waits`."""
    machine = machine or machine_id()
    active = r.lrange(k_active(machine), 0, -1)
    recent = [job_id for job_id in r.lrange(k_recent(machine), 0, -1) if job_id not in active]
    pipe = r.pipeline()
    for job_id in active + recent:
        pipe.hgetall(k_job(job_id))
        pipe.exists(k_alive(job_id))
    found = pipe.execute()
    out = {"active": [], "recent": []}
    for i, job_id in enumerate(active + recent):
        job, alive = found[2 * i], found[2 * i + 1]
        if not job.get("title"):
            continue
        if job["state"] in ("waiting", "running") and not alive:
            job["state"] = "lost"
        out["active" if job["state"] in ("waiting", "running") else "recent"].append(job)
    _explain(out["active"])
    return out


# ---- `thebees job run` ------------------------------------------------------

def _say(text):
    print(f"thebees job: {store.terminal_line(text)}", file=sys.stderr, flush=True)


def _wait_turn(r, job, stopped):
    """Return when `job` may start, a signal arrived, or Redis stayed away too long to keep work waiting."""
    told, last_ok = False, time.monotonic()
    looked = time.time()
    while not stopped:
        if time.time() - looked > LOST_SECS / 2:  # the machine slept: let the others report before calling them lost
            time.sleep(BEAT_SECS * 2)
        looked = time.time()
        try:
            ahead = ahead_of(r, job)
            last_ok = time.monotonic()
        except store.redis_errors("RedisError"):
            if time.monotonic() - last_ok > REDIS_GRACE_SECS:
                _say("lost Redis while waiting; starting without the queue")
                return
            ahead = None
        if ahead == []:
            return
        if ahead and not told:
            _say(f"{job['id']} is waiting for {len(ahead)} earlier job{'s' if len(ahead) > 1 else ''}")
            told = True
        time.sleep(POLL_SECS)


def _execute(argv, env, early, running):
    """Run argv with this process's streams. Signals go to it, those in `early` as soon as it exists."""
    try:
        child = subprocess.Popen(argv, env=env)
    except OSError as exc:
        _say(f"cannot run {argv[0]}: {exc.strerror}")
        return 126 if isinstance(exc, PermissionError) else 127
    running.append(child)
    while early:
        child.send_signal(early.pop(0))
    code = child.wait()
    return code if code >= 0 else 128 - code


def run(args):
    """Record the command after `--`, wait for its turn, run it, and exit with its code.

    Without Redis the command still runs, unlisted."""
    worker = store.worker_agent_env()
    if worker and os.environ.get(GRANT_ENV) != "1":
        _say(f"run: refused for worker {worker}: only seats that may write run jobs")
        return 2
    if not args.tail:
        _say("run: give the command after `--`, as in `thebees job run --title \"Unit tests\" -- pytest`")
        return 2
    agent = args.as_agent or worker
    if worker and agent != worker:
        _say("run: worker identity must match THEBEES_AGENT")
        return 2
    try:
        job = new_job(
            args.title, args.kind, agent=agent, ticket=args.ticket or "", folder=os.getcwd(),
            room=args.room or os.environ.get("THEBEES_ROOM") or "",
        )
    except ValueError as exc:
        _say(f"run: {exc}")
        return 2

    missing = [flag for flag, value in (("--room", job["room"]), ("--as", job["agent"])) if not value]
    if missing and not os.environ.get(NESTED_ENV):
        _say(f"run: pass {' and '.join(missing)} so the job shows whose it is")

    early, running, done = [], [], threading.Event()

    def on_signal(signum, _frame):
        if not running:
            early.append(signum)
        elif signum != signal.SIGINT or not sys.stdin.isatty():  # a terminal already sent Ctrl-C to the command
            running[0].send_signal(signum)

    previous = {
        sig: signal.signal(sig, on_signal) for sig in FORWARDED_SIGNALS if signal.getsignal(sig) != signal.SIG_IGN
    }
    try:
        if os.environ.get(NESTED_ENV):  # part of a job that already had its turn
            return _execute(args.tail, None, early, running)
        try:
            r = store.connect(args.url)
            add(r, job)
        except Exception as exc:  # noqa: BLE001  the list must never stop the work
            _say(f"not listed or queued, Redis is unavailable: {exc}")
            return _execute(args.tail, None, early, running)

        def keep_alive():
            while not done.wait(BEAT_SECS):
                with contextlib.suppress(Exception):
                    beat(r, job)

        beats = threading.Thread(target=keep_alive, daemon=True)
        beats.start()
        state, code = "failed", ""
        try:
            _wait_turn(r, job, early)
            if early:
                state, code = "cancelled", 128 + early[0]
                return code
            job.update(state="running", started=store.now_iso())
            with contextlib.suppress(store.redis_errors("RedisError")):
                beat(r, job)
            code = _execute(args.tail, {**os.environ, NESTED_ENV: job["id"]}, early, running)
            state = "done" if code == 0 else "failed"
            return code
        finally:
            done.set()
            beats.join()
            with contextlib.suppress(store.redis_errors("RedisError")):
                finish(r, job, state, code)
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)
