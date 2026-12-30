"""Rooms, members, posts and seat quotas: the data behind `thebees board`, as JSON."""

from __future__ import annotations

import math
import os
import time

from thebees import board, config as thebees_config, headroom, hive, session_model, store

RECENT_POSTS = 8
RECENT_BODY_CHARS = 600
ROOM_POSTS = 100
WORKER_POSTS = 30
BODY_CHARS = 16 * 1024
SLOW_TTL_S = 10.0


def _number(value, kind=int):
    try:
        number = kind(value or 0)
    except (TypeError, ValueError):
        return kind(0)
    return number if math.isfinite(number) else kind(0)


def safe_id(value) -> str:
    """A room or agent id that is also safe as a file name; raises ValueError otherwise."""
    if not isinstance(value, str) or not store._ID_RE.fullmatch(value) or value in (".", ".."):
        raise ValueError(f"invalid id {value!r}")
    return value


def post(msg_id: str, fields: dict, limit: int = BODY_CHARS) -> dict:
    body = fields.get("body", "")
    body = "[shutdown]" if body == store.SHUTDOWN else board.clean(body)[:limit]
    return {
        "id": msg_id,
        "ts_ms": store.ms_of(msg_id),
        "from": fields.get("from", ""),
        "to": fields.get("to", "all"),
        "cc": fields.get("cc", ""),
        "kind": fields.get("kind", "msg"),
        "topic": fields.get("topic", ""),
        "status": fields.get("status", ""),
        "body": body,
    }


def latest_posts(r, stream: str, count: int, limit: int = BODY_CHARS) -> list[dict]:
    return [post(msg_id, fields, limit) for msg_id, fields in reversed(r.xrevrange(stream, count=count))]


def member(r, room: str, agent: str, info: dict, groups, present: bool) -> dict:
    session_model.refresh_member_model(r, room, agent, info)

    def text(key):
        return board.clean(info.get(key, ""))

    return {
        "agent": agent,
        "role": text("role") or "worker",
        "track": text("track"),
        "harness": text("harness"),
        "model": text("model"),
        "state": store.shown_state(info.get("state"), present),
        "state_at": text("state_at"),
        "doing": text("doing"),
        "present": present,
        "groups": sorted(groups),
        "turns": _number(info.get("turns")),
        "tokens_in": _number(info.get("tokens_in")),
        "tokens_out": _number(info.get("tokens_out")),
        "tokens_cached": _number(info.get("tokens_cached")),
        "cost_usd": round(_number(info.get("cost_usd"), float), 4),
        "cost_estimated": bool(info.get("cost_estimated")),
        "verified": bool(info.get("verified")),
        "failure_reason": text("failure_reason"),
    }


def members_by_room(r, rooms: list[str]) -> dict[str, list[dict]]:
    """One keyspace scan for all rooms, so the scans do not grow with the number of rooms."""
    names: dict[str, set[str]] = {room: set() for room in rooms}
    for kind in ("member", "presence"):
        for key in r.scan_iter(match=store._key(kind, "*", "*"), count=store.SCAN_COUNT):
            room, agent = key.rsplit(":", 2)[-2:]
            if room in names:
                names[room].add(agent)
    pairs = [(room, agent) for room in rooms for agent in sorted(names[room])]
    pipe = r.pipeline()
    for room, agent in pairs:
        pipe.hgetall(store.k_member(room, agent))
        pipe.smembers(store.k_groups(room, agent))
        pipe.exists(store.k_presence(room, agent))
    results = pipe.execute()
    found: dict[str, list[dict]] = {room: [] for room in rooms}
    for i, (room, agent) in enumerate(pairs):
        info, groups, present = results[3 * i:3 * i + 3]
        found[room].append(member(r, room, agent, info, groups, bool(present)))
    return found


def tracks(members: list[dict]) -> list[dict]:
    """Progress per track, counted as the board's overview does: writers only, done when verified."""
    grouped: dict[str, list[dict]] = {}
    for one in members:
        if one["role"] == "coordinator" or one["role"] in hive.READONLY_ROLES:
            continue
        if one["state"] == "retired" and not one["verified"]:
            continue
        grouped.setdefault(one["track"].strip(), []).append(one)
    return [
        {"name": name or "Other", "done": sum(m["verified"] for m in group), "total": len(group)}
        for name, group in sorted(grouped.items(), key=lambda item: (not item[0], item[0]))
    ]


def read_headroom() -> dict:
    """Seat quota from the cached readings only; this never calls a vendor or runs a meter command."""
    try:
        cfg = thebees_config.load()
        rows = headroom.propagate_reserved(
            cfg, headroom.read_clouds(cfg, time.time(), allow_live=False, commands=False),
        )
    except (Exception, SystemExit) as exc:  # a broken config must not take the page down
        return {"ok": False, "age_s": None, "seats": [], "error": str(exc)}
    seats = [{
        "seat": name,
        "meter": row["meter"],
        "score": headroom.number(row["score"]),
        "windows": [{
            "label": f"{w['length_h']:g}h" if w["length_h"] < 48 else f"{w['length_h'] / 24:g}d",
            "used_pct": round(w["used"], 1),
            "resets_at": store.iso_from_ms(int(w["resets_at"] * 1000)) if w["resets_at"] else None,
        } for w in row["windows"]],
        "note": row["note"],
    } for name, row in rows.items()]
    ages = [row["age_s"] for row in rows.values() if row["age_s"] is not None]
    return {"ok": bool(seats), "age_s": round(max(ages)) if ages else None, "seats": seats}


class Resources:
    """Builds the resources view, rereading a room's posts only when its stream changed."""

    def __init__(self) -> None:
        self._posts: dict[str, tuple[tuple, list[dict]]] = {}
        self._slow: tuple[float, list, dict] | None = None

    def build(self, r) -> dict:
        rows = store.list_rooms(r)
        names = [row["room"] for row in rows]
        members = members_by_room(r, names)
        pipe = r.pipeline()
        for name in names:
            pipe.hmget(store.k_meta(name), "title", store.GOAL_FIELD, store.GOAL_SUBTITLE_FIELD)
        headers = pipe.execute()
        cache, rooms = {}, []
        for row, (title, goal, subtitle) in zip(rows, headers):
            name = row["room"]
            stamp = (row["messages"], row["last_activity_ms"])
            cached = self._posts.get(name)
            if not cached or cached[0] != stamp:
                cached = (stamp, latest_posts(r, store.k_stream(name), RECENT_POSTS, RECENT_BODY_CHARS))
            cache[name] = cached
            found = members[name]
            rooms.append({
                "room": name,
                "title": board.clean(title or ""),
                "goal": board.clean(goal or ""),
                "goal_subtitle": board.clean(subtitle or ""),
                "messages": row["messages"],
                "last_activity": row["last_activity"],
                "present": sum(m["present"] for m in found),
                "working": sum(m["state"] == "working" for m in found),
                "blocked": sum(m["state"] == "blocked" for m in found),
                "cost_usd": round(sum(m["cost_usd"] for m in found), 4),
                "tracks": tracks(found),
                "members": found,
                "recent_posts": cached[1],
            })
        self._posts = cache
        if not self._slow or time.monotonic() - self._slow[0] >= SLOW_TTL_S:
            archived = [{
                "room": row["room"],
                "title": board.clean(row["title"]),
                "archive_id": row["archive_id"],
                "archived_at": row["archived"],
                "messages": row["messages"],
            } for row in store.list_archived(r)]
            self._slow = (time.monotonic(), archived, read_headroom())
        states = [m["state"] for room in rooms for m in room["members"]]
        return {
            "totals": {
                "rooms": len(rooms),
                "workers": sum(room["present"] for room in rooms),
                "working": states.count("working"),
                "waiting": states.count("waiting"),
                "blocked": states.count("blocked"),
                "cost_usd": round(sum(room["cost_usd"] for room in rooms), 4),
            },
            "rooms": rooms,
            "archived_rooms": self._slow[1],
            "headroom": self._slow[2],
        }


def empty() -> dict:
    return {
        "totals": {"rooms": 0, "workers": 0, "working": 0, "waiting": 0, "blocked": 0, "cost_usd": 0.0},
        "rooms": [],
        "archived_rooms": [],
        "headroom": {"ok": False, "age_s": None, "seats": []},
    }


def live_room(r, room: str) -> str:
    """The current name of a live room: one with posts or a member present. Raises KeyError otherwise."""
    room = store.moved_to(r, safe_id(room))
    present = r.scan_iter(match=store.k_presence(room, "*"), count=store.SCAN_COUNT)
    if not r.exists(store.k_stream(room)) and next(present, None) is None:
        raise KeyError(f"no room {room!r}")
    return room


def room_posts(r, room: str, archive_id: str = "") -> dict:
    room = safe_id(room)
    if archive_id:
        if not store.ARCHIVE_ID_RE.fullmatch(archive_id) or store.archive_room_name(archive_id) != room:
            raise ValueError(f"invalid archive id {archive_id!r}")
        stream = store.archive_stream(archive_id)
        if not r.exists(stream):
            raise KeyError(f"no archive {archive_id!r}")
    else:
        room = live_room(r, room)
        stream = store.k_stream(room)
    return {"room": room, "posts": latest_posts(r, stream, ROOM_POSTS)}


def worker(r, room: str, agent: str) -> dict:
    room, agent = store.moved_to(r, safe_id(room)), safe_id(agent)
    info = r.hgetall(store.k_member(room, agent))
    if not info:
        raise KeyError(f"no worker {agent!r} in room {room!r}")
    groups = r.smembers(store.k_groups(room, agent))
    found = member(r, room, agent, info, groups, bool(r.exists(store.k_presence(room, agent))))
    path = store.room_file(room, f"{agent}.log")
    log_tail = [board.clean(line)[:2000] for line in board.read_log_tail(path)] if os.path.isfile(path) else []
    posts = store.search_posts(
        r, store.k_stream(room), lambda msg: store.involves(msg, agent, groups), limit=WORKER_POSTS,
    )
    return {
        "member": found,
        "log_tail": log_tail,
        "notes": board.clean(r.hget(store.k_notes(room, agent), "body") or ""),
        "posts": [post(msg["id"], msg) for msg in posts],
    }
