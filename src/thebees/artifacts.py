"""Pictures, graphs and tables kept in planning groups."""

from __future__ import annotations

import base64
import binascii
import csv
import json
import math
import re

from thebees import store
from thebees import tickets as T

GRAPH_KINDS = ("bar", "line", "diagram", "table")
KINDS = ("picture", *GRAPH_KINDS)

MAX_PICTURE_BYTES = 4 * 1024 * 1024
MAX_SERIES = 8
MAX_COLUMNS = 12
MAX_ROWS = 200
MAX_NODES = 60
MAX_EDGES = 200

_FIELDS = ("group", "room", "title", "caption", "kind", "data")


def k_picture(aid, prefix=None):
    return T._k("picture", aid, prefix=prefix)


def picture_type(raw: bytes) -> str:
    """The media type of a picture, judged by its content; SVG is refused because it can carry scripts."""
    if raw.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if raw.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if raw.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if raw.startswith(b"RIFF") and raw[8:12] == b"WEBP":
        return "image/webp"
    raise ValueError("picture must be a PNG, JPEG, GIF or WebP file")


def _parse_number(text: str, where: str):
    text = text.strip()
    if not text:
        return None
    try:
        value = float(text.replace(",", ""))
    except ValueError:
        value = math.nan
    if not math.isfinite(value):
        raise ValueError(f"{where}: {text!r} is not a number")
    return value


def _cells(text: str) -> tuple[list[str], list[list[str]]]:
    """The headings and the rows of CSV, tab-separated or Markdown table text, all rows as wide as the headings."""
    lines = [line.strip("\r\n ") for line in text.splitlines() if line.strip()]
    if lines and lines[0].startswith("|"):
        table = [re.split(r"(?<!\\)\|", line.removeprefix("|").removesuffix("|")) for line in lines]
        table = [[cell.replace("\\|", "|") for cell in row] for row in table]
        if len(table) > 1 and all(re.fullmatch(r"\s*:?-+:?\s*", cell) for cell in table[1]):
            del table[1]
    else:
        try:
            table = list(csv.reader(lines, delimiter="\t" if lines and "\t" in lines[0] else ",", skipinitialspace=True))
        except csv.Error as e:
            raise ValueError(f"data is not valid CSV: {e}") from e
    if len(table) < 2:
        raise ValueError("data needs a line of headings and at least one line of values")
    head, *rows = [[cell.strip() for cell in row] for row in table]
    if len(rows) > MAX_ROWS:
        raise ValueError(f"data can have at most {MAX_ROWS} lines of values")
    for number, row in enumerate(rows, 1):
        if len(row) > len(head):
            raise ValueError(f"values line {number} has more columns than the headings")
        row += [""] * (len(head) - len(row))
    return head, rows


def _parse_table(text: str) -> dict:
    head, rows = _cells(text)
    if not any(head):
        raise ValueError("the first line must name the columns, such as: Option,Cost,Notes")
    if len(head) > MAX_COLUMNS:
        raise ValueError(f"a table can have at most {MAX_COLUMNS} columns")
    return {"head": head, "rows": rows}


def _parse_series(text: str) -> dict:
    head, rows = _cells(text)
    names = head[1:]
    if not names or not all(names):
        raise ValueError("the first line must name the labels and then each series, such as: Month,Tickets")
    if len(names) > MAX_SERIES:
        raise ValueError(f"a graph can have at most {MAX_SERIES} series")
    labels, series = [], [{"name": name, "values": []} for name in names]
    for number, row in enumerate(rows, 1):
        labels.append(row[0])
        for one, cell in zip(series, row[1:]):
            one["values"].append(_parse_number(cell, f"values line {number}"))
    if all(value is None for one in series for value in one["values"]):
        raise ValueError("graph data has no numbers")
    return {"heading": head[0], "labels": labels, "series": series}


def _parse_diagram(text: str) -> dict:
    nodes: dict[str, int] = {}
    edges = []
    for line in text.splitlines():
        if not line.strip():
            continue
        *names, last = line.split("->")
        label = ""
        if names:
            last, _, label = last.partition(":")
        names = [name.strip() for name in (*names, last)]
        if not all(names):
            raise ValueError(f"diagram line {line.strip()!r} has an arrow without a box on both sides")
        ids = [nodes.setdefault(name, len(nodes)) for name in names]
        steps = list(zip(ids, ids[1:]))
        edges += [{"from": a, "to": b, "label": label.strip() if i == len(steps) - 1 else ""}
                  for i, (a, b) in enumerate(steps)]
    if not nodes:
        raise ValueError("a diagram needs at least one line, such as: Plan -> Build")
    if len(nodes) > MAX_NODES or len(edges) > MAX_EDGES:
        raise ValueError(f"a diagram can have at most {MAX_NODES} boxes and {MAX_EDGES} arrows")
    return {"nodes": list(nodes), "edges": edges}


def parse_graph(kind: str, data: str) -> dict:
    T._check_text(data, "data", allow_empty=False)
    return {"diagram": _parse_diagram, "table": _parse_table}.get(kind, _parse_series)(data)


def _validate(fields: dict) -> dict:
    T._check_fields(fields, _FIELDS, "artifact")
    out = {}
    for k, v in fields.items():
        if k == "title":
            out[k] = T._check_short(v, "title")
        elif k == "kind":
            out[k] = T._check_choice(v, KINDS, "kind")
        elif k in ("group", "room"):
            out[k] = T._check_id(v, k, allow_empty=True)
        else:
            out[k] = T._check_text(v, k)
    return out


def _from_hash(data: dict) -> dict:
    out = {k: data.get(k, "") for k in ("id", *_FIELDS, "created_by", "created_at", "updated_at")}
    if out["kind"] == "picture":
        out["type"] = data.get("type", "")
        out["size"] = int(data.get("size") or 0)
    else:
        out["graph"] = parse_graph(out["kind"], out["data"])
    return out


# ARGV: p, payload_json, picture_base64 ("" for a graph)
_LUA_ADD = T._LUA_PREAMBLE + """
local p = ARGV[1]
local data = cjson.decode(ARGV[2])
if data.group ~= "" and redis.call("EXISTS", p .. ":live:group:" .. data.group) == 0 then
  return {"not_found", "unknown group: " .. data.group}
end
local id = "art-" .. tostring(redis.call("INCR", p .. ":live:seq:artifact"))
data.id = id
for k, v in pairs(data) do
  redis.call("HSET", p .. ":live:artifact:" .. id, k, v)
end
if ARGV[3] ~= "" then redis.call("SET", p .. ":live:picture:" .. id, ARGV[3]) end
redis.call("SADD", p .. ":live:artifacts", id)
bump(p)
return {"ok", id}
"""

# ARGV: p, aid, fields_json, now
_LUA_UPDATE = T._LUA_PREAMBLE + """
local p, aid = ARGV[1], ARGV[2]
local key = p .. ":live:artifact:" .. aid
if redis.call("EXISTS", key) == 0 then
  return {"not_found", "unknown artifact: " .. aid}
end
local fields = cjson.decode(ARGV[3])
if (fields.group or "") ~= "" and redis.call("EXISTS", p .. ":live:group:" .. fields.group) == 0 then
  return {"not_found", "unknown group: " .. fields.group}
end
local changed = false
for k, v in pairs(fields) do
  if (redis.call("HGET", key, k) or "") ~= v then
    redis.call("HSET", key, k, v)
    changed = true
  end
end
if changed then
  redis.call("HSET", key, "updated_at", ARGV[4])
  bump(p)
end
return {"ok", aid}
"""

# ARGV: p, aid
_LUA_DELETE = T._LUA_PREAMBLE + """
local p, aid = ARGV[1], ARGV[2]
if redis.call("SREM", p .. ":live:artifacts", aid) == 0 then
  return {"not_found", "unknown artifact: " .. aid}
end
redis.call("DEL", p .. ":live:artifact:" .. aid, p .. ":live:picture:" .. aid)
bump(p)
return {"ok", aid}
"""


def list_artifacts(r, *, group=None, room=None) -> list[dict]:
    """Oldest first. A picture's bytes are left out; read them with `get_picture`."""
    p = store.key_prefix()
    pipe = r.pipeline()
    for aid in sorted(r.smembers(T.k_artifacts(p)), key=lambda aid: (T._num_id(aid), aid)):
        pipe.hgetall(T.k_artifact(aid, p))
    return [_from_hash(h) for h in pipe.execute()
            if h and group in (None, h["group"]) and room in (None, h["room"])]


def get_artifact(r, aid) -> dict:
    clean = T._check_id(aid, "artifact id")
    h = r.hgetall(T.k_artifact(clean, store.key_prefix()))
    if not h:
        raise KeyError(f"unknown artifact: {clean}")
    return _from_hash(h)


def get_picture(r, aid) -> tuple[str, bytes]:
    """The media type and bytes of a picture."""
    artifact = get_artifact(r, aid)
    raw = r.get(k_picture(artifact["id"], store.key_prefix()))
    if raw is None:
        raise KeyError(f"{artifact['id']} is not a picture")
    return artifact["type"], base64.b64decode(raw)


def _add(r, payload: dict, actor, picture: str = "") -> dict:
    payload["created_by"] = T._check_id(actor, "actor")
    payload["created_at"] = payload["updated_at"] = store.now_iso()
    res = r.eval(_LUA_ADD, 0, store.key_prefix(), json.dumps(payload), picture)
    T._raise_lua_err(res)
    return get_artifact(r, res[1])


def add_picture(r, title, picture: bytes | str, *, actor, group="", room="", caption="") -> dict:
    """Add a picture from its bytes, or from base64 text."""
    if isinstance(picture, str):
        try:
            picture = base64.b64decode(picture, validate=True)
        except (binascii.Error, ValueError) as e:
            raise ValueError("picture must be base64") from e
    if not isinstance(picture, bytes):
        raise ValueError("picture must be a file")
    if len(picture) > MAX_PICTURE_BYTES:
        raise ValueError(f"picture must be at most {MAX_PICTURE_BYTES // (1024 * 1024)} MB")
    payload = _validate({"title": title, "group": group, "room": room, "caption": caption, "kind": "picture"})
    payload |= {"type": picture_type(picture), "size": str(len(picture))}
    return _add(r, payload, actor, base64.b64encode(picture).decode())


def add_graph(r, title, kind, data, *, actor, group="", room="", caption="") -> dict:
    """Add a graph from text: CSV or a Markdown table for `bar`, `line` and `table`, lines such as `A -> B: label` for `diagram`."""
    T._check_choice(kind, GRAPH_KINDS, "kind")
    parse_graph(kind, data)
    payload = _validate(
        {"title": title, "group": group, "room": room, "caption": caption, "kind": kind, "data": data})
    return _add(r, payload, actor)


def update_artifact(r, aid, *, actor, **f) -> dict:
    T._check_id(actor, "actor")
    current = get_artifact(r, aid)
    fields = _validate(f)
    if current["kind"] == "picture":
        if fields.get("kind", "picture") != "picture" or fields.get("data"):
            raise ValueError("a picture cannot become a graph")
    elif "kind" in fields or "data" in fields:
        kind = T._check_choice(fields.get("kind", current["kind"]), GRAPH_KINDS, "kind")
        parse_graph(kind, fields.get("data", current["data"]))
    res = r.eval(_LUA_UPDATE, 0, store.key_prefix(), current["id"], json.dumps(fields), store.now_iso())
    T._raise_lua_err(res)
    return get_artifact(r, current["id"])


def delete_artifact(r, aid) -> dict:
    clean = T._check_id(aid, "artifact id")
    T._raise_lua_err(r.eval(_LUA_DELETE, 0, store.key_prefix(), clean))
    return {"id": clean}
