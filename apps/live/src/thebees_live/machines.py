"""What this machine is and how busy it is. `collect()` returns a list so remote machines can be added to it."""

from __future__ import annotations

import functools
import glob
import os
import re
import shutil
import subprocess
import time

from thebees import store


def _run(*argv: str) -> str | None:
    try:
        done = subprocess.run(argv, capture_output=True, text=True, timeout=5, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout.strip() if done.returncode == 0 and done.stdout.strip() else None


def _number(text: str | None) -> int | None:
    return int(text) if text and text.isdigit() else None


@functools.lru_cache(maxsize=None)
def _fixed_facts() -> dict:
    host = os.uname().nodename.split(".")[0]
    product, version = _run("sw_vers", "-productName"), _run("sw_vers", "-productVersion")
    return {
        "name": host if host and not host.isdigit() else "This Mac",
        "model": _run("sysctl", "-n", "hw.model"),
        "chip": _run("sysctl", "-n", "machdep.cpu.brand_string"),
        "os": f"{product} {version}" if product and version else None,
        "cores": os.cpu_count(),
        "memory_bytes": _number(_run("sysctl", "-n", "hw.memsize")),
    }


def memory_used(vm_stat: str | None) -> int | None:
    """Active, wired and compressed pages from `vm_stat` output, in bytes."""
    size = re.search(r"page size of (\d+) bytes", vm_stat or "")
    pages = dict(re.findall(r'^"?([^:"]+)"?:\s+(\d+)\.$', vm_stat or "", re.MULTILINE))
    wanted = ("Pages active", "Pages wired down", "Pages occupied by compressor")
    if not size or any(name not in pages for name in wanted):
        return None
    return int(size.group(1)) * sum(int(pages[name]) for name in wanted)


def _uptime() -> int | None:
    boot = re.search(r"\bsec = (\d+)", _run("sysctl", "-n", "kern.boottime") or "")
    return max(0, int(time.time()) - int(boot.group(1))) if boot else None


def _running_workers() -> tuple[int, int]:
    """(rooms, workers) with a live worker process under this state root."""
    rooms, workers = set(), 0
    for path in glob.glob(os.path.join(glob.escape(store.state_root()), "*", "*.pid")):
        if store.may_be_running(path):
            rooms.add(os.path.dirname(path))
            workers += 1
    return len(rooms), workers


def collect() -> list[dict]:
    try:
        load = [round(value, 2) for value in os.getloadavg()]
    except OSError:
        load = None
    try:
        disk = shutil.disk_usage(os.path.expanduser("~"))
    except OSError:
        disk = None
    rooms, workers = _running_workers()
    return [{
        "id": "local",
        **_fixed_facts(),
        "memory_used_bytes": memory_used(_run("vm_stat")),
        "load": load,
        "disk_total": disk.total if disk else None,
        "disk_free": disk.free if disk else None,
        "uptime_s": _uptime(),
        "online": True,
        "this_machine": True,
        "rooms": rooms,
        "workers": workers,
    }]
