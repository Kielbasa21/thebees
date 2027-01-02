"""Active Review, Roles: which agents are configured for which work, read fresh from the files that decide it."""

from __future__ import annotations

import os
import re

from thebees import config
from thebees_live.assistants import SEATS

MAX_SOURCE_BYTES = 512 * 1024
ABOUT = {
    "simple": "Small, well-defined jobs",
    "worker": "Normal building work",
    "deep": "Hard problems",
    "verifier": "Reviews of finished work",
    "verifier-lite": "Lighter reviews",
    "visual": "Interface design and anything judged by eye",
    "artist": "Art",
}


def preferences_path() -> str:
    """The written preferences sit beside config.yaml."""
    return os.path.join(os.path.dirname(config.config_path()), "preferences.yaml")


def _agent(seat: str, entry: dict) -> dict:
    return {"model": entry["model"], "effort": entry.get("effort") or "", "seat": seat}


def _role(cfg: dict, name: str) -> dict:
    """The models `thebees spawn --role` may pick, in its order when no seat is out of quota."""
    role = {"role": name, "about": ABOUT.get(name, ""), "writes": not config.is_readonly_role(cfg, name),
            "first": [], "then": [], "last": [], "problem": ""}
    try:
        band = config.role_band(cfg, name)
    except SystemExit as exc:
        return {**role, "problem": str(exc)}
    prefer, avoid = config.prefer_for(cfg, name), config.avoid_for(cfg, name)
    free = dict.fromkeys(cfg["seats"], 100)
    found = config.candidates(cfg, band, {}, marked={}, role=name, prefer=prefer)
    found += config.local_candidates(cfg, band, free, role=name, prefer=prefer)
    ranked = []
    for _, index, seat, entry, _ in found:
        rank = config.prefer_rank(prefer, seat, entry["model"], cfg["seats"])
        if config.is_avoided(cfg, avoid, seat, entry["model"]):
            place = "last"
        else:
            place = "first" if rank < len(prefer) else "then"
        ranked.append((rank, -index, place, _agent(seat, entry)))
    for _, _, place, agent in sorted(ranked, key=lambda item: item[:2]):
        role[place].append(agent)
    if not ranked:
        role["problem"] = "No configured model can take this role"
    return role


def _assistant(name: str, argv: tuple) -> dict:
    flags = dict(zip(argv[::2], argv[1::2]))
    if "--model" not in flags:
        return {"name": name, "role": flags["--role"], "agent": None}
    agent = {"model": flags["--model"], "effort": flags.get("--effort", ""), "seat": flags.get("--harness", "")}
    return {"name": name, "role": "", "agent": agent}


def _words(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _source_state(source: str, quote: str) -> str:
    """Whether the note a preference came from still says it: `current`, `changed`, `missing`, or empty when unknown."""
    if not source or not quote:
        return ""
    try:
        with open(os.path.expanduser(source), encoding="utf-8", errors="replace") as f:
            return "current" if _words(quote) in _words(f.read(MAX_SOURCE_BYTES)) else "changed"
    except OSError:
        return "missing"


def _text(entry: dict, key: str) -> str:
    value = entry.get(key)
    if value is None:
        return ""
    if isinstance(value, (dict, list)):
        raise ValueError(f"{key} must be text")
    return str(value).strip()


def _preference(entry) -> dict:
    if not isinstance(entry, dict) or not _text(entry, "job"):
        raise ValueError("each preference needs a job")
    agents = entry.get("agents") or []
    if not isinstance(agents, list) or not all(isinstance(agent, dict) and _text(agent, "model") for agent in agents):
        raise ValueError(f"{entry['job']}: agents must be a list, each with a model")
    out = {key: _text(entry, key) for key in ("job", "note", "source", "quote")}
    out["agents"] = [{key: _text(agent, key) for key in ("step", "model", "effort", "seat")} for agent in agents]
    out["source_state"] = _source_state(out["source"], out["quote"])
    return out


def _written() -> dict:
    path = preferences_path()
    out = {"path": path, "items": [], "problems": []}
    try:
        entries = config.read_file(path).get("preferences") or []
        if not isinstance(entries, list):
            raise ValueError("preferences must be a list")
    except (SystemExit, ValueError) as exc:
        out["problems"].append(str(exc))
        return out
    for entry in entries:
        try:
            out["items"].append(_preference(entry))
        except ValueError as exc:
            out["problems"].append(str(exc))
    return out


def build() -> dict:
    path = config.config_path()
    automatic = {"path": path, "roles": [], "problem": ""}
    try:
        cfg = config.load(path)
        automatic["roles"] = [_role(cfg, name) for name in cfg["roles"]]
    except SystemExit as exc:
        automatic["problem"] = str(exc)
    return {
        "written": _written(),
        "automatic": automatic,
        "assistants": [_assistant(name, argv) for name, argv in SEATS.items()],
    }
