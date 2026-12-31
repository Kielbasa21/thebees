"""Game builds that are ready to try, each with the script that starts it."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

from thebees import store
from thebees import tickets as T

GAMES = {"hexgame": "hexgame", "2d-combat": "2D Combat"}
MAX_POINTS = 50

_ANSWER = "answer:"
_LISTS = ("features", "checks", "questions")
_FIELDS = ("game", "name", "release", "room", "branch", "commit", "script", "tested", *_LISTS)


def k_build(bid):
    return T._k("build", bid, prefix=store.key_prefix())


def k_builds():
    return T._k("builds", prefix=store.key_prefix())


def script_digest(path) -> str:
    """The digest of a start script. ValueError when it cannot be run."""
    path = Path(path)
    if not path.is_absolute():
        raise ValueError("script must be an absolute path")
    if not path.is_file() or not os.access(path, os.X_OK):
        raise ValueError(f"script {path} must be an executable file on this machine")
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _points(values, label) -> list[str]:
    out = [T._check_text(value, label).strip() for value in values]
    return [value for value in out if value]


def _validate(fields: dict) -> dict:
    T._check_fields(fields, _FIELDS, "build")
    out = {}
    for k, v in fields.items():
        if k == "release":
            out[k] = "1" if v else ""
        elif k in ("name", "branch", "commit"):
            out[k] = T._check_short(v, k)
        elif k == "game":
            out[k] = T._check_choice(v, tuple(GAMES), "game")
        elif k == "room":
            out[k] = T._check_id(v, "room")
        elif k in _LISTS:
            if len(v) > MAX_POINTS:
                raise ValueError(f"a build can have at most {MAX_POINTS} {k}")
            if k == "questions":
                pairs = [(T._check_text(q, "question").strip(), T._check_text(s, "suggestion").strip()) for q, s in v]
                v = [{"question": q, "suggestion": s} for q, s in dict(pairs).items() if q]
            else:
                v = _points(v, k)
            out[k] = json.dumps(v, ensure_ascii=False)
        else:
            out[k] = T._check_text(v, k, allow_empty=False).strip()
    if "script" in out:
        if not out.get("tested"):
            raise ValueError("a script needs `tested`: say how you checked that this build runs")
        out["script_digest"] = script_digest(out["script"])
    return out


def _from_hash(data: dict) -> dict:
    out = {k: data.get(k, "") for k in ("id", *_FIELDS, "script_digest", "created_by", "created_at", "updated_by", "updated_at")}
    out["release"] = out["release"] == "1"
    for k in _LISTS:
        out[k] = json.loads(out[k] or "[]")
    # By question, so an answer outlives a resend that drops or rewords its question.
    out["answers"] = {k[len(_ANSWER):]: json.loads(v) for k, v in data.items() if k.startswith(_ANSWER)}
    return out


# A game's build is known by its name, so sending it again updates it. A game has one release build.
# ARGV: p, fields_json, actor, now
_LUA_SEND = T._LUA_PREAMBLE + """
local p, fields, actor, now = ARGV[1], cjson.decode(ARGV[2]), ARGV[3], ARGV[4]
local id
local others = {}
for _, bid in ipairs(redis.call("SMEMBERS", p .. ":live:builds")) do
  local found = redis.call("HMGET", p .. ":live:build:" .. bid, "game", "name")
  if found[1] == fields.game then
    if string.lower(found[2] or "") == string.lower(fields.name) then id = bid else others[#others + 1] = bid end
  end
end
if not id then
  id = "build-" .. tostring(redis.call("INCR", p .. ":live:seq:build"))
  redis.call("SADD", p .. ":live:builds", id)
  redis.call("HSET", p .. ":live:build:" .. id, "id", id, "created_by", actor, "created_at", now)
end
for k, v in pairs(fields) do redis.call("HSET", p .. ":live:build:" .. id, k, v) end
redis.call("HSET", p .. ":live:build:" .. id, "updated_by", actor, "updated_at", now)
if fields.release == "1" then
  for _, bid in ipairs(others) do redis.call("HSET", p .. ":live:build:" .. bid, "release", "") end
end
bump(p)
return {"ok", id}
"""

# ARGV: p, bid, question, answer_json ("" clears it)
_LUA_ANSWER = T._LUA_PREAMBLE + """
local key, field = ARGV[1] .. ":live:build:" .. ARGV[2], "answer:" .. ARGV[3]
if redis.call("EXISTS", key) == 0 then return {"not_found", "unknown build: " .. ARGV[2]} end
if ARGV[4] == "" then
  redis.call("HDEL", key, field)
else
  local asked = redis.call("HEXISTS", key, field) == 1
  for _, one in ipairs(cjson.decode(redis.call("HGET", key, "questions") or "[]")) do
    asked = asked or one.question == ARGV[3]
  end
  if not asked then return {"not_found", "this build no longer has that question"} end
  redis.call("HSET", key, field, ARGV[4])
end
bump(ARGV[1])
return {"ok", ARGV[2]}
"""

# ARGV: p, bid
_LUA_DELETE = T._LUA_PREAMBLE + """
if redis.call("SREM", ARGV[1] .. ":live:builds", ARGV[2]) == 0 then
  return {"not_found", "unknown build: " .. ARGV[2]}
end
redis.call("DEL", ARGV[1] .. ":live:build:" .. ARGV[2])
bump(ARGV[1])
return {"ok", ARGV[2]}
"""


def send_build(r, game, name, *, actor, **fields) -> dict:
    """Add a build, or change the given fields of the game's build of that name."""
    clean = _validate({"game": game, "name": name, **fields})
    res = r.eval(_LUA_SEND, 0, store.key_prefix(), json.dumps(clean), T._check_id(actor, "actor"), store.now_iso())
    T._raise_lua_err(res)
    return get_build(r, res[1])


def list_builds(r, *, game=None) -> list[dict]:
    """The release build of each game first, then the newest."""
    pipe = r.pipeline()
    for bid in r.smembers(k_builds()):
        pipe.hgetall(k_build(bid))
    found = [_from_hash(h) for h in pipe.execute() if h and game in (None, h["game"])]
    found.sort(key=lambda b: (b["updated_at"], T._num_id(b["id"])), reverse=True)
    return sorted(found, key=lambda b: (list(GAMES).index(b["game"]), not b["release"]))


def get_build(r, bid) -> dict:
    clean = T._check_id(bid, "build id")
    h = r.hgetall(k_build(clean))
    if not h:
        raise KeyError(f"unknown build: {clean}")
    return _from_hash(h)


def answer_question(r, bid, question, answer, *, actor) -> dict:
    """Save the answer to one of the build's questions. An empty answer clears it."""
    question, answer = T._check_text(question, "question", allow_empty=False).strip(), T._check_text(answer, "answer").strip()
    saved = {"answer": answer, "by": T._check_id(actor, "actor"), "at": store.now_iso()}
    bid = T._check_id(bid, "build id")
    T._raise_lua_err(r.eval(_LUA_ANSWER, 0, store.key_prefix(), bid, question, json.dumps(saved) if answer else ""))
    return get_build(r, bid)


def delete_build(r, bid) -> None:
    T._raise_lua_err(r.eval(_LUA_DELETE, 0, store.key_prefix(), T._check_id(bid, "build id")))
