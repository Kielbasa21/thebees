"""Tickets, plan chats, groups, and live-page settings stored in Redis."""

from __future__ import annotations

import json
import math
import re
from collections import Counter

from thebees import store

COLORS = ("slate", "blue", "teal", "green", "amber", "orange", "red", "pink", "violet")
STATUSES = ("backlog", "todo", "in_progress", "review", "done")
PRIORITIES = ("low", "medium", "high", "urgent")
CHAT_STATUSES = ("open", "planned", "done")

MAX_SHORT_LEN = 200
MAX_TEXT_BYTES = 16 * 1024
ACTIVITY_CAP = 200
RANK_STEP = 1000.0
DEFAULT_DESK_ROOM = "live-desk"

_GROUP_FIELDS = ("name", "color", "description", "parent")
_TICKET_FIELDS = (
    "title", "description", "group", "status", "priority",
    "assignee", "room", "chat", "goal", "outcome", "depends_on", "rank",
)
_CHAT_FIELDS = ("group", "room", "title", "summary", "status")
_SETTINGS_FIELDS = ("tracker_enabled", "tracked_rooms", "desk_room")

_ID_NUM_RE = re.compile(r"(\d+)$")


def _k(kind, *parts, prefix=None):
    return store._key("live", kind, *parts, prefix=prefix)


def k_version(prefix=None):
    return _k("version", prefix=prefix)


def k_settings(prefix=None):
    return _k("settings", prefix=prefix)


def k_groups(prefix=None):
    return _k("groups", prefix=prefix)


def k_group(gid, prefix=None):
    return _k("group", gid, prefix=prefix)


def k_tickets(prefix=None):
    return _k("tickets", prefix=prefix)


def k_ticket(tid, prefix=None):
    return _k("ticket", tid, prefix=prefix)


def k_activity(tid, prefix=None):
    return _k("activity", tid, prefix=prefix)


def k_chats(prefix=None):
    return _k("chats", prefix=prefix)


def k_chat(cid, prefix=None):
    return _k("chat", cid, prefix=prefix)


def k_messages(cid, prefix=None):
    return _k("messages", cid, prefix=prefix)


def k_artifacts(prefix=None):
    return _k("artifacts", prefix=prefix)


def k_artifact(aid, prefix=None):
    return _k("artifact", aid, prefix=prefix)


def _check_id(value, label, *, allow_empty=False):
    if not isinstance(value, str):
        raise ValueError(f"{label} must be a string")
    if value == "":
        if allow_empty:
            return ""
        raise ValueError(f"{label} cannot be empty")
    if not store._ID_RE.fullmatch(value):
        raise ValueError(f"{label} {value!r} must match [A-Za-z0-9._-]+")
    return value


def _check_short(value, label):
    if not isinstance(value, str):
        raise ValueError(f"{label} must be a string")
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{label} cannot be empty")
    if len(cleaned) > MAX_SHORT_LEN:
        raise ValueError(f"{label} must be at most {MAX_SHORT_LEN} characters")
    return cleaned


def _check_text(value, label, *, allow_empty=True):
    if not isinstance(value, str):
        raise ValueError(f"{label} must be a string")
    if not allow_empty and not value.strip():
        raise ValueError(f"{label} cannot be empty")
    if len(value.encode("utf-8")) > MAX_TEXT_BYTES:
        raise ValueError(f"{label} must be at most {MAX_TEXT_BYTES} bytes")
    return value


def _check_choice(value, allowed, label):
    if not isinstance(value, str) or value not in allowed:
        opts = ", ".join(allowed)
        raise ValueError(f"{label} must be one of: {opts}")
    return value


def _check_rank(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("rank must be a finite number")
    out = float(value)
    if not math.isfinite(out):
        raise ValueError("rank must be a finite number")
    return out


def _check_fields(fields, allowed, label):
    unknown = sorted(set(fields) - set(allowed))
    if unknown:
        raise ValueError(f"unknown {label} field(s): {', '.join(unknown)}")


def _check_depends_on(value):
    """Ticket ids, as a list or comma separated text, in the form they are stored: comma separated, oldest first."""
    if isinstance(value, str):
        value = [part.strip() for part in value.split(",") if part.strip()]
    if not isinstance(value, (list, tuple)):
        raise ValueError("depends_on must be a list of ticket ids")
    return ",".join(sorted({_check_id(tid, "depends_on") for tid in value}, key=lambda tid: (_num_id(tid), tid)))


def _format_rank(value: float) -> str:
    return f"{float(value):.17g}"


def _num_id(item_id: str) -> int:
    m = _ID_NUM_RE.search(item_id)
    return int(m.group(1)) if m else 0


def _validate_ticket_fields(fields: dict) -> dict:
    _check_fields(fields, _TICKET_FIELDS, "ticket")
    out = {}
    for k, v in fields.items():
        if k == "title":
            out[k] = _check_short(v, "title")
        elif k in ("description", "goal", "outcome"):
            out[k] = _check_text(v, k, allow_empty=True)
        elif k == "status":
            out[k] = _check_choice(v, STATUSES, "status")
        elif k == "priority":
            out[k] = _check_choice(v, PRIORITIES, "priority")
        elif k in ("group", "assignee", "room", "chat"):
            out[k] = _check_id(v, k, allow_empty=True)
        elif k == "depends_on":
            out[k] = _check_depends_on(v)
        elif k == "rank":
            out[k] = _check_rank(v)
    return out


def _validate_group_fields(fields: dict) -> dict:
    _check_fields(fields, _GROUP_FIELDS, "group")
    out = {}
    for k, v in fields.items():
        if k == "name":
            out[k] = _check_short(v, "name")
        elif k == "color":
            out[k] = _check_choice(v, COLORS, "color")
        elif k == "description":
            out[k] = _check_text(v, "description", allow_empty=False)
        elif k == "parent":
            out[k] = _check_id(v, "parent", allow_empty=True)
    return out


def _validate_chat_fields(fields: dict) -> dict:
    _check_fields(fields, _CHAT_FIELDS, "chat")
    out = {}
    for k, v in fields.items():
        if k == "title":
            out[k] = _check_short(v, "title")
        elif k == "summary":
            out[k] = _check_text(v, "summary", allow_empty=True)
        elif k == "status":
            out[k] = _check_choice(v, CHAT_STATUSES, "status")
        elif k in ("group", "room"):
            out[k] = _check_id(v, k, allow_empty=True)
    return out


def _raise_lua_err(res):
    if not (isinstance(res, list) and res and res[0] in ("not_found", "bad_input")):
        return
    msg = str(res[1]) if len(res) > 1 else "operation failed"
    if res[0] == "not_found":
        raise KeyError(msg)
    raise ValueError(msg)


_LUA_PREAMBLE = """
local function num_id(id)
  local n = string.match(id, "(%d+)$")
  return tonumber(n) or 0
end
local function fmt_rank(v)
  return string.format("%.17g", v)
end
local function bump(p)
  redis.call("INCR", p .. ":live:version")
end
local function push_activity(p, tid, entry, cap)
  local key = p .. ":live:activity:" .. tid
  redis.call("RPUSH", key, cjson.encode(entry))
  redis.call("LTRIM", key, -cap, -1)
end
local function col_tickets(p, status, exclude_id)
  local ids = redis.call("SMEMBERS", p .. ":live:tickets")
  local items = {}
  for _, id in ipairs(ids) do
    if id ~= exclude_id then
      local s = redis.call("HGET", p .. ":live:ticket:" .. id, "status")
      if s == status then
        local rv = tonumber(redis.call("HGET", p .. ":live:ticket:" .. id, "rank")) or 0
        items[#items + 1] = {id = id, rank = rv, num = num_id(id)}
      end
    end
  end
  table.sort(items, function(a, b)
    if a.rank ~= b.rank then return a.rank < b.rank end
    if a.num ~= b.num then return a.num < b.num end
    return a.id < b.id
  end)
  return items
end
local function each_id(text)
  return string.gmatch(text or "", "[^,]+")
end
-- Why `tid` cannot depend on the tickets in `text`: one is unknown, or already waits for `tid`.
local function bad_depends_on(p, tid, text)
  for dep in each_id(text) do
    if redis.call("EXISTS", p .. ":live:ticket:" .. dep) == 0 then
      return {"not_found", "unknown ticket: " .. dep}
    end
    if dep == tid then
      return {"bad_input", tid .. " cannot depend on itself"}
    end
    local seen, stack = {[dep] = true}, {dep}
    while #stack > 0 do
      local id = table.remove(stack)
      for before in each_id(redis.call("HGET", p .. ":live:ticket:" .. id, "depends_on") or "") do
        if before == tid then
          return {"bad_input", tid .. " cannot depend on " .. dep .. ", which already waits for " .. tid}
        end
        if not seen[before] then
          seen[before] = true
          stack[#stack + 1] = before
        end
      end
    end
  end
  return nil
end
"""

# ARGV: p, payload_json
_LUA_ADD_GROUP = _LUA_PREAMBLE + """
local p = ARGV[1]
local data = cjson.decode(ARGV[2])
if data.parent ~= "" and redis.call("EXISTS", p .. ":live:group:" .. data.parent) == 0 then
  return {"not_found", "unknown group: " .. data.parent}
end
local id = "g-" .. tostring(redis.call("INCR", p .. ":live:seq:group"))
data.id = id
local args = {}
for k, v in pairs(data) do
  args[#args + 1] = k
  args[#args + 1] = v
end
redis.call("HSET", p .. ":live:group:" .. id, unpack(args))
redis.call("SADD", p .. ":live:groups", id)
bump(p)
return {"ok", id}
"""

# ARGV: p, gid, fields_json
_LUA_UPDATE_GROUP = _LUA_PREAMBLE + """
local p, gid = ARGV[1], ARGV[2]
local key = p .. ":live:group:" .. gid
if redis.call("EXISTS", key) == 0 then
  return {"not_found", "unknown group: " .. gid}
end
local fields = cjson.decode(ARGV[3])
local above = fields.parent or ""
if above ~= "" and redis.call("EXISTS", p .. ":live:group:" .. above) == 0 then
  return {"not_found", "unknown group: " .. above}
end
while above ~= "" do
  if above == gid then
    return {"bad_input", "group " .. gid .. " cannot go under itself or one of its subgroups"}
  end
  above = redis.call("HGET", p .. ":live:group:" .. above, "parent") or ""
end
local changed = false
for k, v in pairs(fields) do
  local old = redis.call("HGET", key, k) or ""
  if old ~= v then
    redis.call("HSET", key, k, v)
    changed = true
  end
end
if changed then bump(p) end
return {"ok", gid}
"""

# Deletes the items in `gone` (kind -> ids), and clears what the tickets that stay said about them.
# Returns how many of those tickets were linked to a deleted chat.
_LUA_REMOVE = """
local function remove(p, gone, now, cap)
  local extra = {ticket = "activity", chat = "messages", artifact = "picture"}
  local is_gone = {}
  for kind, ids in pairs(gone) do
    for _, id in ipairs(ids) do
      is_gone[kind .. ":" .. id] = true
      redis.call("DEL", p .. ":live:" .. kind .. ":" .. id)
      if extra[kind] then redis.call("DEL", p .. ":live:" .. extra[kind] .. ":" .. id) end
      redis.call("SREM", p .. ":live:" .. kind .. "s", id)
    end
  end
  local unlinked = 0
  for _, tid in ipairs(redis.call("SMEMBERS", p .. ":live:tickets")) do
    local key = p .. ":live:ticket:" .. tid
    local function change(field, old, new)
      redis.call("HSET", key, field, new, "updated_at", now)
      push_activity(p, tid, {at = now, actor = "system", kind = "changed", field = field, old = old, new = new, text = ""}, cap)
    end
    local chat = redis.call("HGET", key, "chat") or ""
    if is_gone["chat:" .. chat] then
      change("chat", chat, "")
      unlinked = unlinked + 1
    end
    local old, kept = redis.call("HGET", key, "depends_on") or "", {}
    for dep in each_id(old) do
      if not is_gone["ticket:" .. dep] then kept[#kept + 1] = dep end
    end
    local new = table.concat(kept, ",")
    if new ~= old then change("depends_on", old, new) end
  end
  return unlinked
end
"""

# ARGV: p, gid, now, activity_cap. Deletes the group, its subgroups at any depth, and all that is in them.
_LUA_DELETE_GROUP_CONTENTS = _LUA_PREAMBLE + _LUA_REMOVE + """
local p, gid = ARGV[1], ARGV[2]
if redis.call("EXISTS", p .. ":live:group:" .. gid) == 0 then
  return {"not_found", "unknown group: " .. gid}
end
local children = {}
for _, id in ipairs(redis.call("SMEMBERS", p .. ":live:groups")) do
  local parent = redis.call("HGET", p .. ":live:group:" .. id, "parent") or ""
  children[parent] = children[parent] or {}
  table.insert(children[parent], id)
end
local gone, inside = {group = {gid}}, {[gid] = true}
local at = 1
while gone.group[at] do
  for _, id in ipairs(children[gone.group[at]] or {}) do
    if not inside[id] then
      inside[id] = true
      table.insert(gone.group, id)
    end
  end
  at = at + 1
end
for _, kind in ipairs({"ticket", "chat", "artifact"}) do
  gone[kind] = {}
  for _, id in ipairs(redis.call("SMEMBERS", p .. ":live:" .. kind .. "s")) do
    if inside[redis.call("HGET", p .. ":live:" .. kind .. ":" .. id, "group") or ""] then
      table.insert(gone[kind], id)
    end
  end
end
remove(p, gone, ARGV[3], tonumber(ARGV[4]))
bump(p)
return {"ok", #gone.group, #gone.ticket, #gone.chat, #gone.artifact}
"""

# ARGV: p, gid, has_move_to (0/1), move_to, now, cap
_LUA_DELETE_GROUP = _LUA_PREAMBLE + """
local p, gid, has_move, move_to = ARGV[1], ARGV[2], ARGV[3] == "1", ARGV[4]
local now, cap = ARGV[5], tonumber(ARGV[6])
local key = p .. ":live:group:" .. gid
if redis.call("EXISTS", key) == 0 then
  return {"not_found", "unknown group: " .. gid}
end
if has_move and move_to ~= "" then
  if move_to == gid then
    return {"bad_input", "cannot move items into the group being deleted"}
  end
  if redis.call("EXISTS", p .. ":live:group:" .. move_to) == 0 then
    return {"not_found", "unknown group: " .. move_to}
  end
end
local matching = {}
for _, kind in ipairs({"ticket", "chat", "artifact"}) do
  for _, id in ipairs(redis.call("SMEMBERS", p .. ":live:" .. kind .. "s")) do
    if redis.call("HGET", p .. ":live:" .. kind .. ":" .. id, "group") == gid then
      matching[#matching + 1] = {kind = kind, id = id}
    end
  end
end
if #matching > 0 and not has_move then
  return {"bad_input", "group " .. gid .. " still has " .. tostring(#matching) .. " item(s); pass move_to"}
end
for _, item in ipairs(matching) do
  redis.call("HSET", p .. ":live:" .. item.kind .. ":" .. item.id, "group", move_to, "updated_at", now)
  if item.kind == "ticket" then
    push_activity(p, item.id, {at = now, actor = "system", kind = "changed", field = "group", old = gid, new = move_to, text = ""}, cap)
  end
end
local above = redis.call("HGET", key, "parent") or ""
for _, id in ipairs(redis.call("SMEMBERS", p .. ":live:groups")) do
  local child = p .. ":live:group:" .. id
  if redis.call("HGET", child, "parent") == gid then redis.call("HSET", child, "parent", above) end
end
redis.call("DEL", key)
redis.call("SREM", p .. ":live:groups", gid)
bump(p)
return {"ok", tostring(#matching)}
"""

# Planning once had groups of its own. Fold them into the shared ones, joining groups of the same name.
# ARGV: p
_LUA_MERGE_PLAN_GROUPS = _LUA_PREAMBLE + """
local p = ARGV[1]
local old_ids = redis.call("SMEMBERS", p .. ":live:plan_groups")
if #old_ids == 0 then return 0 end
table.sort(old_ids, function(a, b) return num_id(a) < num_id(b) end)
local by_name = {}
for _, gid in ipairs(redis.call("SMEMBERS", p .. ":live:groups")) do
  by_name[string.lower(redis.call("HGET", p .. ":live:group:" .. gid, "name") or "")] = gid
end
local new_ids = {}
for _, old_id in ipairs(old_ids) do
  local old_key = p .. ":live:plan_group:" .. old_id
  local name = redis.call("HGET", old_key, "name") or old_id
  local description = redis.call("HGET", old_key, "description") or ""
  local gid = by_name[string.lower(name)]
  if gid then
    local key = p .. ":live:group:" .. gid
    local current = redis.call("HGET", key, "description") or ""
    if current == "" then
      redis.call("HSET", key, "description", description)
    elseif description ~= "" and description ~= current then
      redis.call("HSET", key, "description", current .. "\\n" .. description)
    end
  else
    gid = "g-" .. tostring(redis.call("INCR", p .. ":live:seq:group"))
    redis.call("HSET", p .. ":live:group:" .. gid, "id", gid, "name", name, "color", "slate",
      "description", description, "created_at", redis.call("HGET", old_key, "created_at") or "")
    redis.call("SADD", p .. ":live:groups", gid)
    by_name[string.lower(name)] = gid
  end
  new_ids[old_id] = gid
  redis.call("DEL", old_key)
end
for _, cid in ipairs(redis.call("SMEMBERS", p .. ":live:chats")) do
  local key = p .. ":live:chat:" .. cid
  local gid = new_ids[redis.call("HGET", key, "group") or ""]
  if gid then redis.call("HSET", key, "group", gid) end
end
redis.call("DEL", p .. ":live:plan_groups", p .. ":live:seq:plan_group")
bump(p)
return #old_ids
"""

# ARGV: p, payload_json, has_rank (0/1), rank_step, now, actor, cap
_LUA_ADD_TICKET = _LUA_PREAMBLE + """
local p = ARGV[1]
local data = cjson.decode(ARGV[2])
local has_rank = ARGV[3] == "1"
local step = tonumber(ARGV[4])
local now, actor, cap = ARGV[5], ARGV[6], tonumber(ARGV[7])
if data.group ~= "" and redis.call("EXISTS", p .. ":live:group:" .. data.group) == 0 then
  return {"not_found", "unknown group: " .. data.group}
end
if data.chat ~= "" and redis.call("EXISTS", p .. ":live:chat:" .. data.chat) == 0 then
  return {"not_found", "unknown chat: " .. data.chat}
end
local bad = bad_depends_on(p, "", data.depends_on)
if bad then return bad end
local tid = "BEE-" .. tostring(redis.call("INCR", p .. ":live:seq:ticket"))
data.id = tid
if not has_rank then
  local col = col_tickets(p, data.status, "")
  if #col == 0 then
    data.rank = fmt_rank(step)
  else
    data.rank = fmt_rank(col[#col].rank + step)
  end
else
  data.rank = fmt_rank(tonumber(data.rank))
end
local args = {}
for k, v in pairs(data) do
  args[#args + 1] = k
  args[#args + 1] = tostring(v)
end
redis.call("HSET", p .. ":live:ticket:" .. tid, unpack(args))
redis.call("SADD", p .. ":live:tickets", tid)
push_activity(p, tid, {at = now, actor = actor, kind = "created", field = "", old = "", new = "", text = ""}, cap)
bump(p)
return {"ok", tid}
"""

# ARGV: p, tid, fields_json, now, actor, cap, rank_step
_LUA_UPDATE_TICKET = _LUA_PREAMBLE + """
local p, tid = ARGV[1], ARGV[2]
local key = p .. ":live:ticket:" .. tid
if redis.call("EXISTS", key) == 0 then
  return {"not_found", "unknown ticket: " .. tid}
end
local fields = cjson.decode(ARGV[3])
local now, actor, cap, step = ARGV[4], ARGV[5], tonumber(ARGV[6]), tonumber(ARGV[7])
if fields.group ~= nil and fields.group ~= "" then
  if redis.call("EXISTS", p .. ":live:group:" .. fields.group) == 0 then
    return {"not_found", "unknown group: " .. fields.group}
  end
end
if fields.chat ~= nil and fields.chat ~= "" then
  if redis.call("EXISTS", p .. ":live:chat:" .. fields.chat) == 0 then
    return {"not_found", "unknown chat: " .. fields.chat}
  end
end
if fields.depends_on ~= nil then
  local bad = bad_depends_on(p, tid, fields.depends_on)
  if bad then return bad end
end
local old_status = redis.call("HGET", key, "status") or ""
local append_status = (fields.status ~= nil and fields.status ~= old_status and fields.rank == nil)
local changed = false
local keys = {}
for k in pairs(fields) do keys[#keys + 1] = k end
table.sort(keys)
for _, k in ipairs(keys) do
  local v = fields[k]
  local old = redis.call("HGET", key, k) or ""
  local new_str = tostring(v)
  local same = (old == new_str)
  if k == "rank" then
    local on = tonumber(old)
    local nn = tonumber(v)
    same = (on ~= nil and nn ~= nil and on == nn)
    new_str = fmt_rank(nn)
  end
  if not same then
    redis.call("HSET", key, k, new_str)
    push_activity(p, tid, {at = now, actor = actor, kind = "changed", field = k, old = old, new = new_str, text = ""}, cap)
    changed = true
  end
end
if append_status then
  local col = col_tickets(p, fields.status, tid)
  local new_rank = (#col == 0) and step or (col[#col].rank + step)
  redis.call("HSET", key, "rank", fmt_rank(new_rank))
end
if changed then
  redis.call("HSET", key, "updated_at", now)
  bump(p)
end
return {"ok", tid}
"""

# ARGV: p, tid, status, before, after, step, now, actor, cap
_LUA_MOVE_TICKET = _LUA_PREAMBLE + """
local p, tid, status, before, after = ARGV[1], ARGV[2], ARGV[3], ARGV[4], ARGV[5]
local step, now, actor, cap = tonumber(ARGV[6]), ARGV[7], ARGV[8], tonumber(ARGV[9])
local key = p .. ":live:ticket:" .. tid
if redis.call("EXISTS", key) == 0 then
  return {"not_found", "unknown ticket: " .. tid}
end
if before ~= "" and redis.call("EXISTS", p .. ":live:ticket:" .. before) == 0 then
  return {"not_found", "unknown ticket: " .. before}
end
if after ~= "" and redis.call("EXISTS", p .. ":live:ticket:" .. after) == 0 then
  return {"not_found", "unknown ticket: " .. after}
end
if before ~= "" then
  local bs = redis.call("HGET", p .. ":live:ticket:" .. before, "status")
  if bs ~= status then
    return {"bad_input", "before ticket " .. before .. " is not in status " .. status}
  end
end
if after ~= "" then
  local as = redis.call("HGET", p .. ":live:ticket:" .. after, "status")
  if as ~= status then
    return {"bad_input", "after ticket " .. after .. " is not in status " .. status}
  end
end
local old_status = redis.call("HGET", key, "status") or ""
local old_rank = tonumber(redis.call("HGET", key, "rank")) or 0
local col = col_tickets(p, status, tid)

local function find_idx(target)
  for i, item in ipairs(col) do
    if item.id == target then return i end
  end
  return nil
end

local new_rank = old_rank
local rebalance_pos = nil
if before == "" and after == "" then
  if old_status ~= status then
    if #col == 0 then new_rank = step else new_rank = col[#col].rank + step end
  end
else
  local ai = (after ~= "") and find_idx(after) or nil
  local bi = (before ~= "") and find_idx(before) or nil
  if ai ~= nil and bi ~= nil and ai >= bi then
    return {"bad_input", "after must precede before in target column"}
  end
  local lo, hi, pos
  if ai ~= nil then
    pos = ai + 1
    lo = col[ai].rank
    if ai < #col then hi = col[ai + 1].rank end
  else
    pos = bi
    hi = col[bi].rank
    if bi > 1 then lo = col[bi - 1].rank end
  end
  if lo ~= nil and hi ~= nil then
    local mid = (lo + hi) / 2.0
    if mid <= lo or mid >= hi or (hi - lo) < 1e-9 or mid ~= mid then
      rebalance_pos = pos
    else
      new_rank = mid
    end
  elseif lo ~= nil then
    local cand = lo + step
    if cand <= lo or cand ~= cand then rebalance_pos = pos else new_rank = cand end
  else
    local cand = hi - step
    if cand >= hi or cand ~= cand then rebalance_pos = pos else new_rank = cand end
  end
end

local changed = false
if rebalance_pos ~= nil then
  table.insert(col, rebalance_pos, {id = tid, rank = 0, num = num_id(tid)})
  for i, item in ipairs(col) do
    local rv = fmt_rank(i * step)
    redis.call("HSET", p .. ":live:ticket:" .. item.id, "rank", rv)
  end
  new_rank = rebalance_pos * step
  changed = true
elseif old_rank ~= new_rank then
  redis.call("HSET", key, "rank", fmt_rank(new_rank))
  changed = true
end

if old_status ~= status then
  redis.call("HSET", key, "status", status)
  push_activity(p, tid, {at = now, actor = actor, kind = "changed", field = "status", old = old_status, new = status, text = ""}, cap)
  changed = true
end
if changed then
  redis.call("HSET", key, "updated_at", now)
  bump(p)
end
return {"ok", tid}
"""

# ARGV: p, tid, entry_json, now, cap
_LUA_COMMENT_TICKET = _LUA_PREAMBLE + """
local p, tid = ARGV[1], ARGV[2]
local key = p .. ":live:ticket:" .. tid
if redis.call("EXISTS", key) == 0 then
  return {"not_found", "unknown ticket: " .. tid}
end
local entry = cjson.decode(ARGV[3])
local now, cap = ARGV[4], tonumber(ARGV[5])
push_activity(p, tid, entry, cap)
redis.call("HSET", key, "updated_at", now)
bump(p)
return {"ok", tid}
"""

# ARGV: p, tid, now, cap
_LUA_DELETE_TICKET = _LUA_PREAMBLE + _LUA_REMOVE + """
local p, tid = ARGV[1], ARGV[2]
if redis.call("EXISTS", p .. ":live:ticket:" .. tid) == 0 then
  return {"not_found", "unknown ticket: " .. tid}
end
remove(p, {ticket = {tid}}, ARGV[3], tonumber(ARGV[4]))
bump(p)
return {"ok", tid}
"""

# ARGV: p, payload_json
_LUA_ADD_CHAT = _LUA_PREAMBLE + """
local p = ARGV[1]
local data = cjson.decode(ARGV[2])
if data.group ~= "" and redis.call("EXISTS", p .. ":live:group:" .. data.group) == 0 then
  return {"not_found", "unknown group: " .. data.group}
end
local cid = "PLAN-" .. tostring(redis.call("INCR", p .. ":live:seq:chat"))
data.id = cid
local args = {}
for k, v in pairs(data) do
  args[#args + 1] = k
  args[#args + 1] = tostring(v)
end
redis.call("HSET", p .. ":live:chat:" .. cid, unpack(args))
redis.call("SADD", p .. ":live:chats", cid)
bump(p)
return {"ok", cid}
"""

# ARGV: p, cid, fields_json, now
_LUA_UPDATE_CHAT = _LUA_PREAMBLE + """
local p, cid = ARGV[1], ARGV[2]
local key = p .. ":live:chat:" .. cid
if redis.call("EXISTS", key) == 0 then
  return {"not_found", "unknown chat: " .. cid}
end
local fields = cjson.decode(ARGV[3])
local now = ARGV[4]
if fields.group ~= nil and fields.group ~= "" then
  if redis.call("EXISTS", p .. ":live:group:" .. fields.group) == 0 then
    return {"not_found", "unknown group: " .. fields.group}
  end
end
local changed = false
for k, v in pairs(fields) do
  local old = redis.call("HGET", key, k) or ""
  if old ~= v then
    redis.call("HSET", key, k, v)
    changed = true
  end
end
if changed then
  redis.call("HSET", key, "updated_at", now)
  bump(p)
end
return {"ok", cid}
"""

# ARGV: p, cid, body, author, now
_LUA_SAY = _LUA_PREAMBLE + """
local p, cid, body, author, now = ARGV[1], ARGV[2], ARGV[3], ARGV[4], ARGV[5]
local key = p .. ":live:chat:" .. cid
if redis.call("EXISTS", key) == 0 then
  return {"not_found", "unknown chat: " .. cid}
end
local mid = "m-" .. tostring(redis.call("INCR", p .. ":live:seq:msg"))
local msg = {id = mid, at = now, author = author, body = body}
redis.call("RPUSH", p .. ":live:messages:" .. cid, cjson.encode(msg))
redis.call("HSET", key, "updated_at", now)
bump(p)
return {"ok", mid}
"""

# ARGV: p, cid, now, cap
_LUA_DELETE_CHAT = _LUA_PREAMBLE + _LUA_REMOVE + """
local p, cid = ARGV[1], ARGV[2]
if redis.call("EXISTS", p .. ":live:chat:" .. cid) == 0 then
  return {"not_found", "unknown chat: " .. cid}
end
local unlinked = remove(p, {chat = {cid}}, ARGV[3], tonumber(ARGV[4]))
bump(p)
return {"ok", tostring(unlinked)}
"""

# ARGV: p, fields_json
_LUA_SET_SETTINGS = _LUA_PREAMBLE + """
local p = ARGV[1]
local key = p .. ":live:settings"
local fields = cjson.decode(ARGV[2])
local changed = false
for k, v in pairs(fields) do
  local old = redis.call("HGET", key, k)
  if old ~= v then
    redis.call("HSET", key, k, v)
    changed = true
  end
end
if changed then bump(p) end
return "ok"
"""


def _ticket_from_hash(data: dict) -> dict:
    return {
        "id": data.get("id", ""),
        "title": data.get("title", ""),
        "description": data.get("description", ""),
        "group": data.get("group", ""),
        "status": data.get("status", "backlog"),
        "priority": data.get("priority", "medium"),
        "assignee": data.get("assignee", ""),
        "room": data.get("room", ""),
        "chat": data.get("chat", ""),
        "goal": data.get("goal", ""),
        "outcome": data.get("outcome", ""),
        "depends_on": [tid for tid in data.get("depends_on", "").split(",") if tid],
        "created_by": data.get("created_by", ""),
        "created_at": data.get("created_at", ""),
        "updated_at": data.get("updated_at", ""),
        "rank": float(data.get("rank") or 0.0),
    }


def _group_from_hash(data: dict, ticket_count: int = 0, chat_count: int = 0, artifact_count: int = 0) -> dict:
    return {
        "id": data.get("id", ""),
        "name": data.get("name", ""),
        "color": data.get("color", "slate"),
        "description": data.get("description", ""),
        "parent": data.get("parent", ""),
        "created_at": data.get("created_at", ""),
        "ticket_count": ticket_count,
        "chat_count": chat_count,
        "artifact_count": artifact_count,
    }


def _chat_from_hash(data: dict, msg_count: int, ticket_ids: list[str]) -> dict:
    return {
        "id": data.get("id", ""),
        "group": data.get("group", ""),
        "room": data.get("room", ""),
        "title": data.get("title", ""),
        "summary": data.get("summary", ""),
        "status": data.get("status", "open"),
        "created_by": data.get("created_by", ""),
        "created_at": data.get("created_at", ""),
        "updated_at": data.get("updated_at", ""),
        "message_count": msg_count,
        "tickets": ticket_ids,
    }


def _ticket_sort_key(t: dict):
    try:
        si = STATUSES.index(t["status"])
    except ValueError:
        si = len(STATUSES)
    return (si, float(t["rank"]), _num_id(t["id"]), t["id"])


def _load_all_tickets(r, prefix: str) -> list[dict]:
    ids = sorted(r.smembers(k_tickets(prefix)))
    if not ids:
        return []
    pipe = r.pipeline()
    for tid in ids:
        pipe.hgetall(k_ticket(tid, prefix))
    items = [_ticket_from_hash(h) for h in pipe.execute() if h]
    items.sort(key=_ticket_sort_key)
    _add_order(items)
    return items


def _add_order(items: list[dict]) -> None:
    """Give each ticket `waiting_on`, its unfinished dependencies (none once it is done), and `step`, one more than its
    latest dependency's.

    Tickets sorted by step are in an order they can be done in; those on the same step do not wait for each other."""
    by_id = {t["id"]: t for t in items}

    def step(ticket):
        if "step" not in ticket:
            ticket["step"] = 1  # ends the walk if damaged data holds a loop
            ticket["step"] += max((step(by_id[tid]) for tid in ticket["depends_on"] if tid in by_id), default=0)
        return ticket["step"]

    for ticket in items:
        step(ticket)
        ticket["waiting_on"] = [] if ticket["status"] == "done" else [
            tid for tid in ticket["depends_on"] if tid in by_id and by_id[tid]["status"] != "done"
        ]


def in_order(items: list[dict]) -> list[dict]:
    """Tickets in the order to do them: dependencies first, then as they already were."""
    return sorted(items, key=lambda t: t["step"])


def _load_ticket(r, tid: str, prefix: str) -> dict:
    for ticket in _load_all_tickets(r, prefix):
        if ticket["id"] == tid:
            return ticket
    raise KeyError(f"unknown ticket: {tid}")


def _load_all_chats_meta(r, prefix: str) -> list[dict]:
    ids = sorted(r.smembers(k_chats(prefix)))
    if not ids:
        return []
    tickets_by_chat: dict[str, list[str]] = {}
    for t in _load_all_tickets(r, prefix):
        if t["chat"]:
            tickets_by_chat.setdefault(t["chat"], []).append(t["id"])
    pipe = r.pipeline()
    for cid in ids:
        pipe.hgetall(k_chat(cid, prefix))
        pipe.llen(k_messages(cid, prefix))
    raw = pipe.execute()
    out = []
    for i in range(0, len(raw), 2):
        h, mcount = raw[i], int(raw[i + 1] or 0)
        if not h:
            continue
        cid = h.get("id", "")
        out.append(_chat_from_hash(h, mcount, tickets_by_chat.get(cid, [])))
    out.sort(key=lambda c: (c["updated_at"], _num_id(c["id"]), c["id"]), reverse=True)
    return out


def merge_plan_groups(r) -> int:
    """Move groups made when Planning kept its own into the shared ones; does nothing once that is done."""
    return int(r.eval(_LUA_MERGE_PLAN_GROUPS, 0, store.key_prefix()))


def _in_tree_order(groups: list[dict]) -> list[dict]:
    """Every group followed by its subgroups, each with its `depth`."""
    known = {g["id"] for g in groups}
    children: dict[str, list[dict]] = {}
    for g in groups:
        if g["parent"] not in known:
            g["parent"] = ""
        children.setdefault(g["parent"], []).append(g)
    out = []
    stack = [(g, 0) for g in reversed(children.get("", []))]
    while stack:
        g, depth = stack.pop()
        g["depth"] = depth
        out.append(g)
        stack.extend((child, depth + 1) for child in reversed(children.get(g["id"], [])))
    return out


def list_groups(r) -> list[dict]:
    """All groups, parents before their subgroups. Counts leave out what is in subgroups."""
    p = store.key_prefix()
    gids = sorted(r.smembers(k_groups(p)), key=lambda x: (_num_id(x), x))
    if not gids:
        return []
    in_tickets = Counter(t["group"] for t in _load_all_tickets(r, p))
    counts = [in_tickets]
    for ids, key in ((k_chats, k_chat), (k_artifacts, k_artifact)):
        pipe = r.pipeline()
        for item_id in r.smembers(ids(p)):
            pipe.hget(key(item_id, p), "group")
        counts.append(Counter(pipe.execute()))
    pipe = r.pipeline()
    for gid in gids:
        pipe.hgetall(k_group(gid, p))
    return _in_tree_order(
        [_group_from_hash(h, *(count[gid] for count in counts)) for gid, h in zip(gids, pipe.execute()) if h])


def add_group(r, name, *, description, color="slate", parent="", actor="") -> dict:
    clean_name = _check_short(name, "name")
    clean_color = _check_choice(color, COLORS, "color")
    clean_desc = _check_text(description, "description", allow_empty=False)
    clean_parent = _check_id(parent, "parent", allow_empty=True)
    _check_id(actor, "actor", allow_empty=True)
    p = store.key_prefix()
    now = store.now_iso()
    payload = {
        "name": clean_name,
        "parent": clean_parent,
        "color": clean_color,
        "description": clean_desc,
        "created_at": now,
    }
    res = r.eval(_LUA_ADD_GROUP, 0, p, json.dumps(payload))
    _raise_lua_err(res)
    return next(g for g in list_groups(r) if g["id"] == res[1])


def update_group(r, gid, **f) -> dict:
    clean_gid = _check_id(gid, "group id")
    fields = _validate_group_fields(f)
    p = store.key_prefix()
    res = r.eval(_LUA_UPDATE_GROUP, 0, p, clean_gid, json.dumps(fields))
    _raise_lua_err(res)
    for g in list_groups(r):
        if g["id"] == clean_gid:
            return g
    raise KeyError(f"unknown group: {clean_gid}")


def delete_group(r, gid, *, move_to=None, contents=False) -> dict:
    """Delete a group. What is inside moves to `move_to`, or with `contents` is deleted too, subgroups included."""
    clean_gid = _check_id(gid, "group id")
    if contents:
        if move_to is not None:
            raise ValueError("the contents can be moved or deleted, not both")
        res = r.eval(_LUA_DELETE_GROUP_CONTENTS, 0, store.key_prefix(), clean_gid, store.now_iso(), ACTIVITY_CAP)
        _raise_lua_err(res)
        return {"id": clean_gid, "moved": 0,
                "deleted": dict(zip(("groups", "tickets", "chats", "artifacts"), map(int, res[1:])))}
    has_move = 0
    clean_move = ""
    if move_to is not None:
        has_move = 1
        clean_move = _check_id(move_to, "move_to", allow_empty=True)
    p = store.key_prefix()
    res = r.eval(
        _LUA_DELETE_GROUP, 0, p,
        clean_gid, has_move, clean_move, store.now_iso(), ACTIVITY_CAP,
    )
    _raise_lua_err(res)
    return {"id": clean_gid, "moved": int(res[1])}


def list_tickets(r, *, status=None, group=None, room=None, chat=None, assignee=None) -> list[dict]:
    if status is not None:
        status = _check_choice(status, STATUSES, "status")
    if group is not None:
        group = _check_id(group, "group", allow_empty=True)
    if room is not None:
        room = _check_id(room, "room", allow_empty=True)
    if chat is not None:
        chat = _check_id(chat, "chat", allow_empty=True)
    if assignee is not None:
        assignee = _check_id(assignee, "assignee", allow_empty=True)
    p = store.key_prefix()
    out = []
    for t in _load_all_tickets(r, p):
        if status is not None and t["status"] != status:
            continue
        if group is not None and t["group"] != group:
            continue
        if room is not None and t["room"] != room:
            continue
        if chat is not None and t["chat"] != chat:
            continue
        if assignee is not None and t["assignee"] != assignee:
            continue
        out.append(t)
    return out


def get_ticket(r, tid) -> dict:
    clean_tid = _check_id(tid, "ticket id")
    p = store.key_prefix()
    ticket = _load_ticket(r, clean_tid, p)
    raw_act = r.lrange(k_activity(clean_tid, p), 0, -1)
    ticket["activity"] = [json.loads(item) for item in raw_act]
    return ticket


def add_ticket(r, title, *, actor, **fields) -> dict:
    clean_title = _check_short(title, "title")
    clean_actor = _check_id(actor, "actor")
    clean_fields = _validate_ticket_fields(fields)
    now = store.now_iso()
    has_rank = "rank" in clean_fields
    rank_val = clean_fields.pop("rank", 0.0)
    payload = {
        "title": clean_title,
        "description": clean_fields.get("description", ""),
        "group": clean_fields.get("group", ""),
        "status": clean_fields.get("status", "backlog"),
        "priority": clean_fields.get("priority", "medium"),
        "assignee": clean_fields.get("assignee", ""),
        "room": clean_fields.get("room", ""),
        "chat": clean_fields.get("chat", ""),
        "goal": clean_fields.get("goal", ""),
        "outcome": clean_fields.get("outcome", ""),
        "depends_on": clean_fields.get("depends_on", ""),
        "created_by": clean_actor,
        "created_at": now,
        "updated_at": now,
        "rank": _format_rank(rank_val) if has_rank else "0",
    }
    p = store.key_prefix()
    res = r.eval(
        _LUA_ADD_TICKET, 0, p,
        json.dumps(payload), int(has_rank), RANK_STEP, now, clean_actor, ACTIVITY_CAP,
    )
    _raise_lua_err(res)
    return _load_ticket(r, res[1], p)


def update_ticket(r, tid, *, actor, **fields) -> dict:
    clean_tid = _check_id(tid, "ticket id")
    clean_actor = _check_id(actor, "actor")
    clean_fields = _validate_ticket_fields(fields)
    now = store.now_iso()
    p = store.key_prefix()
    res = r.eval(
        _LUA_UPDATE_TICKET, 0, p, clean_tid,
        json.dumps(clean_fields), now, clean_actor, ACTIVITY_CAP, RANK_STEP,
    )
    _raise_lua_err(res)
    return _load_ticket(r, clean_tid, p)


def move_ticket(r, tid, status, *, actor, before=None, after=None) -> dict:
    clean_tid = _check_id(tid, "ticket id")
    clean_status = _check_choice(status, STATUSES, "status")
    clean_actor = _check_id(actor, "actor")
    clean_before = "" if before is None else _check_id(before, "before")
    clean_after = "" if after is None else _check_id(after, "after")
    if clean_before == clean_tid or clean_after == clean_tid:
        raise ValueError("before/after cannot be the ticket being moved")
    if clean_before and clean_after and clean_before == clean_after:
        raise ValueError("before and after cannot be the same ticket")
    now = store.now_iso()
    p = store.key_prefix()
    res = r.eval(
        _LUA_MOVE_TICKET, 0, p,
        clean_tid, clean_status, clean_before, clean_after,
        RANK_STEP, now, clean_actor, ACTIVITY_CAP,
    )
    _raise_lua_err(res)
    return _load_ticket(r, clean_tid, p)


def comment_ticket(r, tid, text, *, actor) -> dict:
    clean_tid = _check_id(tid, "ticket id")
    clean_text = _check_text(text, "text", allow_empty=False)
    clean_actor = _check_id(actor, "actor")
    now = store.now_iso()
    entry = {
        "at": now,
        "actor": clean_actor,
        "kind": "comment",
        "field": "",
        "old": "",
        "new": "",
        "text": clean_text,
    }
    p = store.key_prefix()
    res = r.eval(
        _LUA_COMMENT_TICKET, 0, p,
        clean_tid, json.dumps(entry), now, ACTIVITY_CAP,
    )
    _raise_lua_err(res)
    return entry


def delete_ticket(r, tid, *, actor) -> dict:
    clean_tid = _check_id(tid, "ticket id")
    _check_id(actor, "actor")
    p = store.key_prefix()
    res = r.eval(_LUA_DELETE_TICKET, 0, p, clean_tid, store.now_iso(), ACTIVITY_CAP)
    _raise_lua_err(res)
    return {"id": clean_tid, "deleted": True}


def list_chats(r, *, group=None, room=None) -> list[dict]:
    if group is not None:
        group = _check_id(group, "group", allow_empty=True)
    if room is not None:
        room = _check_id(room, "room", allow_empty=True)
    p = store.key_prefix()
    chats = _load_all_chats_meta(r, p)
    if group is not None:
        chats = [c for c in chats if c["group"] == group]
    if room is not None:
        chats = [c for c in chats if c["room"] == room]
    return chats


def get_chat(r, cid) -> dict:
    clean_cid = _check_id(cid, "chat id")
    p = store.key_prefix()
    h = r.hgetall(k_chat(clean_cid, p))
    if not h:
        raise KeyError(f"unknown chat: {clean_cid}")
    raw_msgs = r.lrange(k_messages(clean_cid, p), 0, -1)
    msgs = [json.loads(m) for m in raw_msgs]
    ticket_items = in_order([t for t in _load_all_tickets(r, p) if t["chat"] == clean_cid])
    ticket_ids = [t["id"] for t in ticket_items]
    chat = _chat_from_hash(h, len(msgs), ticket_ids)
    chat["messages"] = msgs
    chat["ticket_items"] = ticket_items
    return chat


def add_chat(r, title, *, actor, group="", room="", summary="") -> dict:
    clean_title = _check_short(title, "title")
    clean_actor = _check_id(actor, "actor")
    clean_group = _check_id(group, "group", allow_empty=True)
    clean_room = _check_id(room, "room", allow_empty=True)
    clean_summary = _check_text(summary, "summary", allow_empty=True)
    now = store.now_iso()
    payload = {
        "group": clean_group,
        "room": clean_room,
        "title": clean_title,
        "summary": clean_summary,
        "status": "open",
        "created_by": clean_actor,
        "created_at": now,
        "updated_at": now,
    }
    p = store.key_prefix()
    res = r.eval(_LUA_ADD_CHAT, 0, p, json.dumps(payload))
    _raise_lua_err(res)
    cid = res[1]
    h = r.hgetall(k_chat(cid, p))
    return _chat_from_hash(h, 0, [])


def update_chat(r, cid, *, actor, **f) -> dict:
    clean_cid = _check_id(cid, "chat id")
    _check_id(actor, "actor")
    clean_fields = _validate_chat_fields(f)
    now = store.now_iso()
    p = store.key_prefix()
    res = r.eval(_LUA_UPDATE_CHAT, 0, p, clean_cid, json.dumps(clean_fields), now)
    _raise_lua_err(res)
    for c in _load_all_chats_meta(r, p):
        if c["id"] == clean_cid:
            return c
    raise KeyError(f"unknown chat: {clean_cid}")


def say(r, cid, body, *, actor) -> dict:
    clean_cid = _check_id(cid, "chat id")
    clean_body = _check_text(body, "body", allow_empty=False)
    clean_actor = _check_id(actor, "actor")
    now = store.now_iso()
    p = store.key_prefix()
    res = r.eval(_LUA_SAY, 0, p, clean_cid, clean_body, clean_actor, now)
    _raise_lua_err(res)
    return {"id": res[1], "at": now, "author": clean_actor, "body": clean_body}


def delete_chat(r, cid) -> dict:
    clean_cid = _check_id(cid, "chat id")
    p = store.key_prefix()
    res = r.eval(_LUA_DELETE_CHAT, 0, p, clean_cid, store.now_iso(), ACTIVITY_CAP)
    _raise_lua_err(res)
    return {"id": clean_cid, "unlinked": int(res[1])}


def version(r) -> int:
    raw = r.get(k_version(store.key_prefix()))
    return int(raw) if raw else 0


def get_settings(r) -> dict:
    raw = r.hgetall(k_settings(store.key_prefix()))
    tracked = []
    if raw.get("tracked_rooms"):
        try:
            parsed = json.loads(raw["tracked_rooms"])
            if isinstance(parsed, list):
                tracked = [str(x) for x in parsed]
        except ValueError:
            tracked = []
    return {
        "tracker_enabled": raw.get("tracker_enabled") == "1",
        "tracked_rooms": tracked,
        "desk_room": raw.get("desk_room") or DEFAULT_DESK_ROOM,
    }


def set_settings(r, **f) -> dict:
    _check_fields(f, _SETTINGS_FIELDS, "settings")
    updates = {}
    if "tracker_enabled" in f:
        if not isinstance(f["tracker_enabled"], bool):
            raise ValueError("tracker_enabled must be a bool")
        updates["tracker_enabled"] = "1" if f["tracker_enabled"] else "0"
    if "tracked_rooms" in f:
        rooms = f["tracked_rooms"]
        if not isinstance(rooms, (list, tuple)):
            raise ValueError("tracked_rooms must be a list of room ids")
        seen: list[str] = []
        for rm in rooms:
            clean_rm = _check_id(rm, "room")
            if clean_rm not in seen:
                seen.append(clean_rm)
        updates["tracked_rooms"] = json.dumps(seen)
    if "desk_room" in f:
        updates["desk_room"] = _check_id(f["desk_room"], "desk_room")
    if updates:
        p = store.key_prefix()
        r.eval(_LUA_SET_SETTINGS, 0, p, json.dumps(updates))
    return get_settings(r)
