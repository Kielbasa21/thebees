"""Active Review: discover art agents, their latest renders, and latest-version catalogs."""

from __future__ import annotations

import os
import re
import time
import urllib.parse
from datetime import datetime
from pathlib import Path

from thebees import board, store
from thebees_live import resources

ART_ROLES = frozenset({"artist", "visual"})
REVIEW_TTL_S = 3.0
MAX_ART_BYTES = 25 * 1024 * 1024
MAX_LOG_BYTES = 512 * 1024
MAX_FILES_PER_AGENT = 500
MAX_SCAN_DEPTH = 4

ART_CONTENT_TYPES = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
}

SKIP_DIRS = frozenset({
    ".git", ".hg", ".svn", ".venv", ".art-venv", "venv", "node_modules", "__pycache__",
    ".pytest_cache", ".mypy_cache", ".ruff_cache", ".cache", "dist", "build", ".godot",
})
SKIP_SUBPATHS = frozenset({"target/debug", "target/release", "target/tmp"})
SOURCE_DIR_NAMES = frozenset({"sources", "source", "refs", "ref", "raw"})

_EDIT_LINE_RE = re.compile(r"^\[\d\d:\d\d:\d\d\]\s+▸\s+(?:edit|Edit|Write|write)\s+(.+)$")
_IMG_PATH_RE = re.compile(r"(?<![\w.-])([~./]?[\w./-]+\.(?:png|jpg|jpeg|webp|gif))(?![\w.-])", re.IGNORECASE)
_ART_DIR_RE = re.compile(r"(?<![\w./-])((?:godot/)?art/[\w-]+)(?:/[\w./-]*)?", re.IGNORECASE)
_GIT_REF_PREFIX_RE = re.compile(r"(?:branch|checkout|merge|rebase|origin|refs/heads|on)\s+[`'\"]?$", re.IGNORECASE)

_DIR_VER_RE = re.compile(r"^(?:v|ver|rev|r|round|pass|iter)[_-]?(\d+)$", re.IGNORECASE)
_DIR_AFTER_RE = re.compile(r"^after[_-]?(\d*)$", re.IGNORECASE)
_STEM_NUM_VER_RE = re.compile(
    r"^(?P<base>.+?)[._-](?:v|ver|rev|r|round|pass|iter)[_-]?(?P<num>\d+)$", re.IGNORECASE,
)
_STEM_TAG_VER_RE = re.compile(
    r"^(?P<base>.+?)[._-](?P<tag>old|orig|original|backup|bak|prev|previous|draft|wip|before|new|final|latest|after)$",
    re.IGNORECASE,
)
_OLD_TAGS = frozenset({"old", "orig", "original", "backup", "bak", "prev", "previous", "draft", "wip", "before"})
_NEW_TAGS = frozenset({"new", "final", "latest", "after"})
_AGENT_STOP_WORDS = frozenset({
    "astra", "nano", "helium", "neon", "opus", "claude", "codex", "deepseek",
    "low", "high", "med", "medium", "pass", "art", "final", "first", "second", "third", "hero", "new",
})


def _parse_iso_ts(value: str) -> float | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def _workspace_root(raw: str) -> Path | None:
    text = (raw or "").strip()
    if not text:
        return None
    try:
        root = Path(text).expanduser().resolve()
    except OSError:
        return None
    return root if root.is_dir() else None


def _rel_inside(root: Path, candidate: str) -> Path | None:
    text = candidate.strip().strip("`'\"(),;[]")
    if not text or "\x00" in text:
        return None
    try:
        path = Path(text).expanduser()
        target = (path if path.is_absolute() else root / path).resolve()
    except (OSError, ValueError):
        return None
    if not target.is_relative_to(root):
        return None
    return target


def _has_direct_images(directory: Path) -> bool:
    try:
        for entry in directory.iterdir():
            if entry.is_file() and entry.suffix.lower() in ART_CONTENT_TYPES:
                return True
    except OSError:
        return False
    return False


def _art_bucket(root: Path, target: Path, *, allow_generic_parent: bool = False) -> str | None:
    """Map a file or folder inside `root` to its primary art directory (e.g. `art/livestock`)."""
    try:
        rel = target.relative_to(root)
    except ValueError:
        return None
    parts = rel.parts
    if not parts:
        return None
    if parts[0] == "art" and len(parts) >= 2:
        candidate = root / "art" / parts[1]
        if candidate.is_dir():
            return f"art/{parts[1]}"
    if len(parts) >= 3 and parts[0] == "godot" and parts[1] == "art":
        # Prefer the matching art/<sub/> render dir if it exists; otherwise keep godot/art/<sub>.
        art_peer = root / "art" / parts[2]
        if art_peer.is_dir():
            return f"art/{parts[2]}"
        candidate = root / "godot" / "art" / parts[2]
        if candidate.is_dir():
            return f"godot/art/{parts[2]}"
    if not allow_generic_parent:
        return None
    parent = target if target.is_dir() else target.parent
    if not parent.is_dir() or not _has_direct_images(parent):
        return None
    try:
        rel_parent = parent.relative_to(root)
    except ValueError:
        return None
    return rel_parent.as_posix() if rel_parent.parts else "."


def _read_tail_text(path: str, limit: int = MAX_LOG_BYTES) -> str:
    try:
        size = os.path.getsize(path)
        with open(path, "rb") as handle:
            if size > limit:
                handle.seek(size - limit)
            return handle.read().decode("utf-8", errors="replace")
    except OSError:
        return ""


def _log_hints(log_path: str, root: Path) -> tuple[list[str], list[str]]:
    """Return (edited_art_dirs, image_art_dirs) referenced in the agent's worker log."""
    text = _read_tail_text(log_path)
    if not text:
        return [], []
    edited: list[str] = []
    images: list[str] = []
    for line in text.splitlines():
        match = _EDIT_LINE_RE.match(line)
        if match:
            for chunk in match.group(1).split(","):
                target = _rel_inside(root, chunk)
                if target and target.exists():
                    bucket = _art_bucket(root, target, allow_generic_parent=True)
                    if bucket and bucket not in edited:
                        edited.append(bucket)
            continue
        for raw_img in _IMG_PATH_RE.findall(line):
            target = _rel_inside(root, raw_img)
            if target and target.is_file() and target.suffix.lower() in ART_CONTENT_TYPES:
                bucket = _art_bucket(root, target, allow_generic_parent=True)
                if bucket and bucket not in images:
                    images.append(bucket)
    return edited, images


def _post_hints(posts: list[dict], agent: str, root: Path) -> tuple[list[str], list[str]]:
    """Return (own_dirs, brief_dirs) mentioned in the agent's posts and briefs."""
    own: list[str] = []
    brief: list[str] = []
    for msg in posts:
        body = msg.get("body", "")
        if not body:
            continue
        target_list = own if msg.get("from") == agent else brief
        for raw_img in _IMG_PATH_RE.findall(body):
            found = _rel_inside(root, raw_img)
            if found and found.is_file() and found.suffix.lower() in ART_CONTENT_TYPES:
                bucket = _art_bucket(root, found, allow_generic_parent=True)
                if bucket and bucket not in target_list:
                    target_list.append(bucket)
        for m in _ART_DIR_RE.finditer(body):
            prefix = body[max(0, m.start() - 24):m.start()]
            if _GIT_REF_PREFIX_RE.search(prefix):
                continue
            found = _rel_inside(root, m.group(1))
            if found and found.exists():
                bucket = _art_bucket(root, found)
                if bucket and bucket not in target_list:
                    target_list.append(bucket)
    return own, brief


def _name_match_dirs(agent: str, track: str, root: Path) -> list[str]:
    """Match tokens from agent id or track against subdirectories of `<workspace>/art/`."""
    art_root = root / "art"
    if not art_root.is_dir():
        return []
    raw_tokens = re.findall(r"[a-z]+", f"{agent} {track}".lower())
    tokens = [tok for tok in raw_tokens if len(tok) >= 3 and tok not in _AGENT_STOP_WORDS]
    if not tokens:
        return []
    matched: list[str] = []
    try:
        entries = sorted(art_root.iterdir(), key=lambda p: p.name)
    except OSError:
        return []
    for child in entries:
        if not child.is_dir() or child.name.startswith("."):
            continue
        sub = child.name.lower()
        sub_parts = [p for p in re.split(r"[_-]+", sub) if len(p) >= 3]
        hit = False
        for tok in tokens:
            if tok == sub or sub.startswith(tok) or tok.startswith(sub):
                hit = True
                break
            if any(tok == part or part.startswith(tok) or tok.startswith(part) for part in sub_parts):
                hit = True
                break
        if hit:
            matched.append(f"art/{child.name}")
    return matched


def _scan_dir_images(root: Path, rel_dir: str, limit: int = MAX_FILES_PER_AGENT) -> list[dict]:
    """Collect image files under `root / rel_dir`, enforcing workspace containment."""
    base = root if rel_dir in ("", ".") else (root / rel_dir)
    try:
        resolved_base = base.resolve()
    except OSError:
        return []
    if not resolved_base.is_dir() or not resolved_base.is_relative_to(root):
        return []
    items: list[dict] = []
    base_depth = len(resolved_base.parts)
    for current, dirnames, filenames in os.walk(resolved_base):
        cur_path = Path(current)
        depth = len(cur_path.parts) - base_depth
        if depth >= MAX_SCAN_DEPTH:
            dirnames[:] = []
        else:
            kept = []
            for d in sorted(dirnames):
                if d.startswith(".") or d in SKIP_DIRS:
                    continue
                child = cur_path / d
                try:
                    rel_child = child.resolve().relative_to(root).as_posix()
                except (OSError, ValueError):
                    continue
                if rel_child in SKIP_SUBPATHS:
                    continue
                kept.append(d)
            dirnames[:] = kept
        for fname in sorted(filenames):
            if fname.startswith("."):
                continue
            ext = os.path.splitext(fname)[1].lower()
            if ext not in ART_CONTENT_TYPES:
                continue
            fpath = cur_path / fname
            try:
                resolved = fpath.resolve()
                if not resolved.is_relative_to(root):
                    continue
                st = resolved.stat()
            except OSError:
                continue
            if not os.path.isfile(resolved) or st.st_size <= 0 or st.st_size > MAX_ART_BYTES:
                continue
            rel_posix = resolved.relative_to(root).as_posix()
            rel_parts = resolved.relative_to(root).parts
            is_source = any(part.lower() in SOURCE_DIR_NAMES for part in rel_parts[:-1])
            items.append({
                "path": rel_posix,
                "name": fname,
                "dir": resolved.parent.relative_to(root).as_posix() if resolved.parent != root else "",
                "mtime_ns": st.st_mtime_ns,
                "mtime_ms": st.st_mtime_ns // 1_000_000,
                "size": st.st_size,
                "is_source": is_source,
            })
            if len(items) >= limit:
                return items
    return items


def version_key(rel_path: str) -> tuple[tuple[str, str], tuple[int, int, int]]:
    """Compute `(family_key, version_rank)` so versioned art files collapse to their latest copy.

    Preserves distinct LODs (`lod0`/`lod1`), camera distances (`field_3.5`/`field_10`),
    and icon sizes (`village_32`/`village_64`).
    """
    posix = Path(rel_path).as_posix()
    parent = os.path.dirname(posix)
    filename = os.path.basename(posix)
    stem, _ext = os.path.splitext(filename)

    dir_rank = (0, 0)
    norm_parts: list[str] = []
    for part in [p for p in parent.split("/") if p]:
        m = _DIR_VER_RE.match(part)
        if m:
            dir_rank = (1, int(m.group(1)))
            norm_parts.append("<ver>")
            continue
        m_after = _DIR_AFTER_RE.match(part)
        if m_after:
            num = int(m_after.group(1)) if m_after.group(1) else 0
            dir_rank = (1, num)
            norm_parts.append("<ba>")
            continue
        if part.lower() == "before":
            dir_rank = (-1, 0)
            norm_parts.append("<ba>")
            continue
        norm_parts.append(part.lower())

    stem_rank = (0, 0)
    base = stem.lower()
    if base == "before":
        base = "<before_after>"
        stem_rank = (-1, 0)
    elif base == "after":
        base = "<before_after>"
        stem_rank = (1, 0)
    else:
        for _ in range(2):
            m_tag = _STEM_TAG_VER_RE.match(base)
            if m_tag:
                tag = m_tag.group("tag").lower()
                base = m_tag.group("base")
                if tag in _OLD_TAGS:
                    stem_rank = (-1, stem_rank[1])
                elif tag in _NEW_TAGS:
                    stem_rank = (2, stem_rank[1])
                continue
            m_num = _STEM_NUM_VER_RE.match(base)
            if m_num:
                base = m_num.group("base")
                stem_rank = (1, int(m_num.group("num")))
                continue
            break

    family = ("/".join(norm_parts), base)
    # Combine stage priority and numeric version cleanly.
    stage = dir_rank[0] if dir_rank[0] != 0 else stem_rank[0]
    major = dir_rank[1] if dir_rank[0] > 0 else stem_rank[1]
    minor = stem_rank[1] if dir_rank[0] > 0 else 0
    return family, (stage, major, minor)


def collapse_versions(items: list[dict], *, include_all: bool = False) -> tuple[list[dict], int]:
    """Keep only the latest version of each art family unless `include_all` is True.

    Returns `(filtered_items, hidden_count)`.
    """
    groups: dict[tuple[str, str], list[tuple[tuple[int, int, int], dict]]] = {}
    for item in items:
        family, rank = version_key(item["path"])
        groups.setdefault(family, []).append((rank, item))

    result: list[dict] = []
    hidden = 0
    for entries in groups.values():
        entries.sort(key=lambda pair: (pair[0], pair[1]["mtime_ns"], pair[1]["path"]), reverse=True)
        winner = entries[0][1]
        older_count = len(entries) - 1
        hidden += older_count
        if include_all:
            for idx, (_rank, entry) in enumerate(entries):
                result.append({
                    **entry,
                    "is_latest": idx == 0,
                    "hidden_versions": older_count if idx == 0 else 0,
                })
        else:
            result.append({**winner, "is_latest": True, "hidden_versions": older_count})
    return result, hidden


def _art_url(room: str, agent: str, rel_path: str, mtime_ns: int) -> str:
    query = urllib.parse.urlencode({"room": room, "agent": agent, "path": rel_path, "v": str(mtime_ns)})
    return f"/api/art?{query}"


def _format_item(room: str, agent: str, item: dict, joined_ts: float | None) -> dict:
    fresh = bool(joined_ts is not None and (item["mtime_ns"] / 1e9) >= joined_ts - 2.0)
    return {
        "path": item["path"],
        "name": item["name"],
        "dir": item["dir"],
        "mtime_ms": item["mtime_ms"],
        "size": item["size"],
        "is_source": item["is_source"],
        "fresh": fresh,
        "is_latest": item.get("is_latest", True),
        "hidden_versions": item.get("hidden_versions", 0),
        "src": _art_url(room, agent, item["path"], item["mtime_ns"]),
    }


def _sort_catalog(items: list[dict]) -> list[dict]:
    """Rendered previews first, fresh updates first, newest mtime first."""
    return sorted(
        items,
        key=lambda item: (item["is_source"], not item["fresh"], -item["mtime_ms"], item["path"]),
    )


def _pick_latest(items: list[dict]) -> dict | None:
    if not items:
        return None
    primary = [item for item in items if not item["is_source"]]
    pool = primary or items
    fresh = [item for item in pool if item["fresh"]]
    candidates = fresh or pool
    return max(candidates, key=lambda item: (item["mtime_ms"], item["path"]))


def read_art_file(r, room: str, agent: str, rel_path: str) -> tuple[str, bytes]:
    """Read an art image strictly inside the agent's workspace. Raises ValueError/KeyError."""
    room, agent = store.moved_to(r, resources.safe_id(room)), resources.safe_id(agent)
    info = r.hgetall(store.k_member(room, agent))
    if not info:
        raise KeyError(f"no worker {agent!r} in room {room!r}")
    root = _workspace_root(info.get("workspace", ""))
    if not root:
        raise KeyError(f"no workspace for {agent!r}")
    if not isinstance(rel_path, str) or not rel_path or "\x00" in rel_path or rel_path.startswith("/"):
        raise ValueError("invalid art path")
    parts = Path(rel_path).parts
    if any(part in ("..", "") for part in parts):
        raise ValueError("invalid art path")
    try:
        target = (root / rel_path).resolve()
    except (OSError, ValueError) as exc:
        raise ValueError("invalid art path") from exc
    if not target.is_relative_to(root):
        raise ValueError("art path escapes workspace")
    ext = target.suffix.lower()
    if ext not in ART_CONTENT_TYPES:
        raise ValueError("unsupported image type")
    if not target.is_file():
        raise KeyError(f"art file not found: {rel_path}")
    size = target.stat().st_size
    if size <= 0 or size > MAX_ART_BYTES:
        raise ValueError("art file too large")
    return ART_CONTENT_TYPES[ext], target.read_bytes()


class ArtReview:
    """Cached view of art agents across live rooms and their latest renders."""

    def __init__(self) -> None:
        self._cached: tuple[float, dict] | None = None
        self._scope_cache: dict[tuple[str, str], tuple[tuple, list[str]]] = {}
        self._posts_cache: dict[str, tuple[int, dict[str, list[dict]]]] = {}

    def _room_agent_posts(self, r, room: str, stream_len: int) -> dict[str, list[dict]]:
        """Index recent posts by involved sender/recipient once per room."""
        cached = self._posts_cache.get(room)
        if cached and cached[0] == stream_len:
            return cached[1]
        index: dict[str, list[dict]] = {}
        for msg_id, fields in reversed(r.xrevrange(store.k_stream(room), count=250)):
            msg = {"id": msg_id, **fields}
            involved: set[str] = set()
            sender = (fields.get("from") or "").strip()
            if sender:
                involved.add(sender)
            for field in ("to", "cc"):
                for token in (fields.get(field) or "").split(","):
                    name = token.strip().lstrip("@")
                    if name and name != "all":
                        involved.add(name)
            for name in involved:
                bucket = index.setdefault(name, [])
                bucket.append(msg)
                if len(bucket) > 20:
                    del bucket[:-20]
        self._posts_cache[room] = (stream_len, index)
        return index

    def _discover_dirs(
        self, r, room: str, agent: str, info: dict, root: Path, shared_workspace: bool, stream_len: int,
    ) -> list[str]:
        log_path = store.room_file(room, f"{agent}.log")
        try:
            log_stamp = os.stat(log_path).st_mtime_ns
        except OSError:
            log_stamp = 0
        track = board.clean(info.get("track", ""))
        cache_key = (room, agent)
        stamp = (str(root), log_stamp, stream_len, track, shared_workspace)
        cached = self._scope_cache.get(cache_key)
        if cached and cached[0] == stamp:
            return cached[1]

        edited_dirs, log_img_dirs = _log_hints(log_path, root)
        if edited_dirs:
            chosen = edited_dirs
        else:
            name_dirs = _name_match_dirs(agent, track, root)
            if name_dirs:
                confirmed = [d for d in name_dirs if d in log_img_dirs]
                chosen = confirmed or name_dirs
            else:
                posts = self._room_agent_posts(r, room, stream_len).get(agent, [])
                own_dirs, brief_dirs = _post_hints(posts, agent, root)
                if own_dirs:
                    chosen = own_dirs
                elif brief_dirs:
                    chosen = brief_dirs[:2]
                elif log_img_dirs:
                    chosen = log_img_dirs[:2]
                elif not shared_workspace:
                    chosen = ["art"] if (root / "art").is_dir() else ["."]
                else:
                    chosen = []

        self._scope_cache[cache_key] = (stamp, chosen)
        return chosen

    def _agent_items(
        self, r, room: str, agent: str, info: dict, shared_workspace: bool, stream_len: int,
        *, include_all: bool = False, dir_cache: dict[tuple[Path, str], list[dict]] | None = None,
    ) -> tuple[list[str], list[dict], int]:
        root = _workspace_root(info.get("workspace", ""))
        if not root:
            return [], [], 0
        art_dirs = self._discover_dirs(r, room, agent, info, root, shared_workspace, stream_len)
        seen: dict[str, dict] = {}
        for rel_dir in art_dirs:
            key = (root, rel_dir)
            scanned = dir_cache.get(key) if dir_cache is not None else None
            if scanned is None:
                scanned = _scan_dir_images(root, rel_dir)
                if dir_cache is not None:
                    dir_cache[key] = scanned
            for item in scanned:
                seen[item["path"]] = item
        collapsed, hidden = collapse_versions(list(seen.values()), include_all=include_all)
        joined_ts = _parse_iso_ts(info.get("joined", ""))
        formatted = [_format_item(room, agent, item, joined_ts) for item in collapsed]
        return art_dirs, _sort_catalog(formatted), hidden

    def _agent_summary(
        self, r, room: str, agent: str, info: dict, present: bool, shared_workspace: bool, stream_len: int,
        dir_cache: dict[tuple[Path, str], list[dict]],
    ) -> dict:
        state = store.shown_state(info.get("state"), present)
        active = state not in ("retired", "gone")
        art_dirs, items, hidden = self._agent_items(
            r, room, agent, info, shared_workspace, stream_len, dir_cache=dir_cache,
        )
        latest = _pick_latest(items)
        return {
            "room": room,
            "agent": agent,
            "role": board.clean(info.get("role", "")) or "artist",
            "track": board.clean(info.get("track", "")),
            "doing": board.clean(info.get("doing", "")),
            "model": board.clean(info.get("model", "")),
            "state": state,
            "state_at": board.clean(info.get("state_at", "")),
            "joined": board.clean(info.get("joined", "")),
            "present": present,
            "active": active,
            "art_dirs": art_dirs,
            "item_count": len(items),
            "hidden_count": hidden,
            "latest": latest,
        }

    def build(self, r) -> dict:
        now = time.monotonic()
        if self._cached and now - self._cached[0] < REVIEW_TTL_S:
            return self._cached[1]

        room_rows = store.list_rooms(r)
        stream_lens = {row["room"]: row["messages"] for row in room_rows}
        rooms = [row["room"] for row in room_rows]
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
            pipe.exists(store.k_presence(room, agent))
        raw = pipe.execute()

        art_members: list[tuple[str, str, dict, bool]] = []
        ws_counts: dict[str, int] = {}
        for i, (room, agent) in enumerate(pairs):
            info, present = raw[2 * i], bool(raw[2 * i + 1])
            role = (info.get("role") or "").strip().lower()
            if role not in ART_ROLES:
                continue
            art_members.append((room, agent, info, present))
            root = _workspace_root(info.get("workspace", ""))
            if root:
                key = str(root)
                ws_counts[key] = ws_counts.get(key, 0) + 1

        agents: list[dict] = []
        dir_cache: dict[tuple[Path, str], list[dict]] = {}
        for room, agent, info, present in art_members:
            root = _workspace_root(info.get("workspace", ""))
            shared = bool(root and ws_counts.get(str(root), 0) > 1)
            agents.append(
                self._agent_summary(r, room, agent, info, present, shared, stream_lens.get(room, 0), dir_cache)
            )

        state_order = {"working": 0, "blocked": 1, "waiting": 2}
        agents.sort(
            key=lambda item: (
                not item["active"],
                state_order.get(item["state"], 3),
                -(item["latest"]["mtime_ms"] if item["latest"] else 0),
                item["agent"],
            )
        )
        result = {"agents": agents}
        self._cached = (now, result)
        return result

    def catalog(self, r, room: str, agent: str, *, include_all: bool = False) -> dict:
        room, agent = store.moved_to(r, resources.safe_id(room)), resources.safe_id(agent)
        info = r.hgetall(store.k_member(room, agent))
        if not info:
            raise KeyError(f"no worker {agent!r} in room {room!r}")
        present = bool(r.exists(store.k_presence(room, agent)))
        root = _workspace_root(info.get("workspace", ""))
        shared = False
        if root:
            ws_str = str(root)
            count = 0
            for key in r.scan_iter(match=store._key("member", room, "*"), count=store.SCAN_COUNT):
                other = r.hgetall(key)
                if (other.get("role") or "").strip().lower() in ART_ROLES:
                    other_root = _workspace_root(other.get("workspace", ""))
                    if other_root and str(other_root) == ws_str:
                        count += 1
                        if count > 1:
                            shared = True
                            break
        stream_len = r.xlen(store.k_stream(room))
        art_dirs, items, hidden = self._agent_items(
            r, room, agent, info, shared, stream_len, include_all=include_all,
        )
        state = store.shown_state(info.get("state"), present)
        return {
            "agent": {
                "room": room,
                "agent": agent,
                "role": board.clean(info.get("role", "")) or "artist",
                "track": board.clean(info.get("track", "")),
                "doing": board.clean(info.get("doing", "")),
                "model": board.clean(info.get("model", "")),
                "state": state,
                "state_at": board.clean(info.get("state_at", "")),
                "joined": board.clean(info.get("joined", "")),
                "present": present,
                "active": state not in ("retired", "gone"),
                "art_dirs": art_dirs,
            },
            "items": items,
            "hidden_count": hidden,
            "include_all": include_all,
        }


def empty() -> dict:
    return {"agents": []}
