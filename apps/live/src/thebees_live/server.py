"""Loopback HTTP and SSE server for the live page, with no dependencies beyond thebees."""

from __future__ import annotations

import argparse
import hashlib
import json
import secrets
import signal
import sys
import threading
import time
import traceback
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from thebees import artifacts, builds, jobs, spawn, store, tickets
from thebees_live import machines, resources, review, roles
from thebees_live.assistants import ACTOR, SEATS, Assistants, SpawnFailed
from thebees_live.launcher import Launcher

STATIC_DIR = Path(__file__).resolve().parent / "static"
DEFAULT_PORT = 8765
MAX_POST_BYTES = artifacts.MAX_PICTURE_BYTES * 4 // 3 + 256 * 1024  # a picture arrives as base64
SSE_INTERVAL_S = 1.0
TRACKER_INTERVAL_S = 2.0
STARTS_INTERVAL_S = 1.0
MACHINES_TTL_S = 5.0
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost"})
CSP = "default-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
SEND_KINDS = ("msg", "question", "fyi")
TICKET_FIELDS = (
    "title", "description", "group", "status", "priority", "assignee", "room", "chat", "goal", "outcome",
    "depends_on",
)
# Not the mimetypes registry: it is process-wide, and other modules change it.
CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".mjs": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
    ".ico": "image/x-icon",
}

def _check(args: dict, *names: str) -> dict:
    unknown = sorted(set(args) - set(names))
    if unknown:
        raise ValueError(f"unknown argument(s): {', '.join(unknown)}")
    return args


def _text(args: dict, name: str, default: str | None = None) -> str:
    value = args.get(name, default)
    if not isinstance(value, str):
        raise ValueError(f"{name} must be a string")
    return value


def _fields(args: dict, *names: str) -> dict:
    fields = args.get("fields")
    if not isinstance(fields, dict):
        raise ValueError("fields must be an object")
    return _check(fields, *names)


class Runtime:
    """One view of the state shared by every tab, and the actions on it."""

    def __init__(self, *, url: str | None = None, redis_client=None, static_dir: Path = STATIC_DIR) -> None:
        self.url = url or store.default_url()
        self.static_dir = static_dir
        self.token = secrets.token_urlsafe(24)
        self.stop_event = threading.Event()
        self.assistants = Assistants(self.url)
        self.launcher = Launcher()
        self._redis = redis_client
        self._resources = resources.Resources()
        self._review = review.ArtReview()
        self._board: tuple[int, dict] | None = None
        self._machines: tuple[float, list] | None = None
        self._build_lock = threading.Lock()
        self._changed = threading.Condition()
        self._generation = 0
        self._built: tuple[int, float, str, bytes] | None = None
        self._logged: set[str] = set()

    def redis(self):
        if self._redis is None:
            self._redis = store.connect(self.url)
        return self._redis

    def _log(self, exc: BaseException) -> None:
        """A traceback for each new kind of failure; an unreachable Redis is expected and shown on the page."""
        text = f"{type(exc).__name__}: {exc}"
        if text not in self._logged and not isinstance(exc, store.redis_errors("ConnectionError", "TimeoutError")):
            self._logged.add(text)
            traceback.print_exception(type(exc), exc, exc.__traceback__)

    # ---- state -------------------------------------------------------------

    def build(self) -> dict:
        if not self._machines or time.monotonic() - self._machines[0] >= MACHINES_TTL_S:
            self._machines = (time.monotonic(), machines.collect())
        state = {
            "ok": True, "version": 0, "ts_ms": int(time.time() * 1000), "redis_available": False, "redis_error": "",
            "groups": [], "tickets": [], "chats": [], "artifacts": [], "builds": [],
            "games": [{"id": key, "name": name} for key, name in builds.GAMES.items()], "starts": self.launcher.status(),
            "machines": self._machines[1],
            "assistants": [], "resources": resources.empty(), "art_review": review.empty(),
            "settings": {"tracker_enabled": False, "tracked_rooms": [], "desk_room": tickets.DEFAULT_DESK_ROOM},
        }
        try:
            r = self.redis()
            tickets.merge_plan_groups(r)
            # Read the version first: a write that lands during the reads is picked up by the next build.
            version = tickets.version(r)
            if not self._board or self._board[0] != version:
                self._board = (version, {
                    "groups": tickets.list_groups(r),
                    "tickets": tickets.list_tickets(r),
                    "chats": tickets.list_chats(r),
                    "artifacts": artifacts.list_artifacts(r),
                    "builds": builds.list_builds(r),
                })
            settings = tickets.get_settings(r)
            live = {
                **self._board[1],
                "version": version,
                "settings": settings,
                "machines": [{**machine, "jobs": jobs.snapshot(r)} for machine in self._machines[1]],
                "assistants": self.assistants.status(r, settings["desk_room"]),
                "resources": self._resources.build(r),
                "art_review": self._review.build(r),
                "redis_available": True,
            }
        except (Exception, SystemExit) as exc:  # the page stays up and says what is wrong
            self._board = None
            self._log(exc)
            return {**state, "redis_error": f"{type(exc).__name__}: {exc}"}
        return {**state, **live}

    def current(self) -> tuple[int, str, bytes]:
        """(generation, digest, body) of the state, rebuilt at most once per interval or after an action."""
        with self._build_lock:
            generation = self._generation
            built = self._built
            if not built or built[0] != generation or time.monotonic() - built[1] >= SSE_INTERVAL_S * 0.9:
                state = self.build()
                body = json.dumps(state, separators=(",", ":")).encode()
                del state["ts_ms"]
                digest = hashlib.sha256(json.dumps(state, sort_keys=True).encode()).hexdigest()
                built = self._built = (generation, time.monotonic(), digest, body)
            return built[0], built[2], built[3]

    def invalidate(self) -> None:
        with self._changed:
            self._generation += 1
            self._changed.notify_all()

    def wait(self, generation: int) -> None:
        with self._changed:
            self._changed.wait_for(
                lambda: self._generation != generation or self.stop_event.is_set(), timeout=SSE_INTERVAL_S,
            )

    def run_tracker(self) -> None:
        while not self.stop_event.wait(TRACKER_INTERVAL_S):
            try:
                if self.assistants.hand_over(self.redis()):
                    self.invalidate()
                if self.assistants.tick(self.redis()):
                    self.invalidate()
            except SpawnFailed:
                self.invalidate()  # recorded as the tracker's last_error
            except (Exception, SystemExit) as exc:  # one bad tick must not end tracking
                self._log(exc)

    def run_starts(self) -> None:
        while not self.stop_event.wait(STARTS_INTERVAL_S):
            try:
                if self.launcher.tick(self.redis()):
                    self.invalidate()
            except (Exception, SystemExit) as exc:  # one bad tick must not strand a waiting build
                self._log(exc)

    # ---- requests ----------------------------------------------------------

    def respond(self, handle, *args) -> tuple[int, dict]:
        """Run a request handler and turn its failures into a status and a readable error."""
        try:
            return 200, {"ok": True, **handle(self.redis(), *args)}
        except ValueError as exc:
            code, error = 400, str(exc)
        except KeyError as exc:
            code, error = 404, str(exc.args[0]) if exc.args else "not found"
        except SpawnFailed as exc:
            code, error = 409, str(exc)
        except (*store.redis_errors("RedisError"), OSError) as exc:
            code, error = 503, f"{type(exc).__name__}: {exc}"
        except (Exception, SystemExit) as exc:
            self._log(exc)
            code, error = 500, f"{type(exc).__name__}: {exc}"
        return code, {"ok": False, "error": error}

    def act(self, r, payload: dict) -> dict:
        args = dict(payload)
        action = args.pop("action", None)
        args.pop("actor", None)  # everything done here is done by "web"
        handler = getattr(self, f"_do_{action}", None) if isinstance(action, str) else None
        if handler is None:
            raise ValueError(f"unknown action {action!r}")
        try:
            return handler(r, args)
        finally:
            self.invalidate()

    def _do_group_add(self, r, args):
        _check(args, "name", "color", "description", "parent")
        name, description = args.pop("name", ""), args.pop("description", "")
        return {"group": tickets.add_group(r, name, description=description, actor=ACTOR, **args)}

    def _do_group_update(self, r, args):
        _check(args, "id", "name", "color", "description", "parent")
        return {"group": tickets.update_group(r, _text(args, "id"), **{k: v for k, v in args.items() if k != "id"})}

    def _do_group_delete(self, r, args):
        _check(args, "id", "move_to", "contents")
        contents = args.get("contents", False)
        if not isinstance(contents, bool):
            raise ValueError("contents must be true or false")
        return tickets.delete_group(r, _text(args, "id"), move_to=args.get("move_to"), contents=contents)

    def _do_ticket_add(self, r, args):
        _check(args, *TICKET_FIELDS)
        return {"ticket": tickets.add_ticket(r, args.pop("title", ""), actor=ACTOR, **args)}

    def _do_ticket_update(self, r, args):
        _check(args, "id", "fields")
        fields = _fields(args, *TICKET_FIELDS, "rank")
        return {"ticket": tickets.update_ticket(r, _text(args, "id"), actor=ACTOR, **fields)}

    def _do_ticket_move(self, r, args):
        _check(args, "id", "status", "before", "after")
        ticket = tickets.move_ticket(
            r, _text(args, "id"), _text(args, "status"), actor=ACTOR,
            before=args.get("before") or None, after=args.get("after") or None,
        )
        return {"ticket": ticket}

    def _do_ticket_comment(self, r, args):
        _check(args, "id", "text")
        return {"entry": tickets.comment_ticket(r, _text(args, "id"), _text(args, "text"), actor=ACTOR)}

    def _do_ticket_delete(self, r, args):
        _check(args, "id")
        return tickets.delete_ticket(r, _text(args, "id"), actor=ACTOR)

    def _do_chat_add(self, r, args):
        _check(args, "title", "group", "room", "summary")
        return {"chat": tickets.add_chat(r, args.pop("title", ""), actor=ACTOR, **args)}

    def _do_chat_update(self, r, args):
        _check(args, "id", "fields")
        fields = _fields(args, "title", "summary", "status", "group", "room")
        return {"chat": tickets.update_chat(r, _text(args, "id"), actor=ACTOR, **fields)}

    def _do_chat_delete(self, r, args):
        _check(args, "id")
        return tickets.delete_chat(r, _text(args, "id"))

    def _do_chat_say(self, r, args):
        _check(args, "id", "body", "ask")
        chat_id, body, ask = _text(args, "id"), _text(args, "body"), args.get("ask", False)
        if not isinstance(ask, bool):
            raise ValueError("ask must be true or false")
        if ask:
            # Start the planner before saving, so a failure leaves nothing to duplicate on retry.
            tickets.get_chat(r, chat_id)
            if not body.strip():
                raise ValueError("body cannot be empty")
            self.assistants.ensure(r, "planner")
        message = tickets.say(r, chat_id, body, actor=ACTOR)
        if ask:
            self.assistants.ask_planner(r, chat_id)
        return {"message": message}

    def _do_settings(self, r, args):
        _check(args, "tracker_enabled", "tracked_rooms")
        settings = tickets.set_settings(r, **args)
        self.assistants.sync_cursors(r, settings)
        return {"settings": settings}

    def _do_room_send(self, r, args):
        _check(args, "room", "to", "body", "kind")
        room = resources.live_room(r, args.get("room"))
        body, kind = _text(args, "body").strip(), _text(args, "kind", "msg")
        if not body or body == store.SHUTDOWN or len(body.encode()) > resources.BODY_CHARS:
            raise ValueError(f"body must be a message of 1 to {resources.BODY_CHARS} bytes")
        if kind not in SEND_KINDS:
            raise ValueError(f"kind must be one of: {', '.join(SEND_KINDS)}")
        try:
            to = store.recipients(_text(args, "to", "all"))
        except argparse.ArgumentTypeError as exc:
            raise ValueError(str(exc)) from None
        room, post_id = store.append_post(r, room, store.make_fields(ACTOR, to, body, kind=kind))
        return {"room": room, "id": post_id}

    def _assistant(self, args) -> str:
        _check(args, "name")
        name = _text(args, "name")
        if name not in SEATS:
            raise ValueError(f"name must be one of: {', '.join(SEATS)}")
        return name

    def _do_assistant_start(self, r, args):
        self.assistants.ensure(r, self._assistant(args))
        return {}

    def _do_artifact_add(self, r, args):
        _check(args, "title", "kind", "group", "room", "caption", "data", "picture")
        title, kind, data = args.pop("title", ""), args.pop("kind", ""), args.pop("data", "")
        picture = args.pop("picture", "")
        if kind == "picture":
            return {"artifact": artifacts.add_picture(r, title, picture, actor=ACTOR, **args)}
        return {"artifact": artifacts.add_graph(r, title, kind, data, actor=ACTOR, **args)}

    def _do_artifact_update(self, r, args):
        _check(args, "id", "fields")
        fields = _fields(args, "title", "caption", "group", "room", "kind", "data")
        return {"artifact": artifacts.update_artifact(r, _text(args, "id"), actor=ACTOR, **fields)}

    def _do_artifact_delete(self, r, args):
        _check(args, "id")
        return artifacts.delete_artifact(r, _text(args, "id"))

    def _do_build_start(self, r, args):
        args = _check(args, "id", "machine")
        self.launcher.start(r, _text(args, "id"), _text(args, "machine"))
        return {}

    def _do_build_answer(self, r, args):
        _check(args, "id", "question", "answer")
        question, answer = _text(args, "question"), _text(args, "answer")
        build = builds.answer_question(r, _text(args, "id"), question, answer, actor=ACTOR)
        if answer.strip():
            self._notify_build_answer(r, build, question.strip(), answer.strip())
        return {"build": build}

    def _notify_build_answer(self, r, build: dict, question: str, answer: str) -> None:
        try:
            room = resources.safe_id((build.get("room") or "").strip() or "live-server")
            recipient = (build.get("updated_by") or "").strip() or (build.get("created_by") or "").strip()
            if not recipient:
                return
            to = resources.safe_id(recipient)
            if to == "all":
                return
            name = store.terminal_line(build.get("name") or "")
            ref = " ".join(part for part in (
                f"branch {store.terminal_line(build['branch'])}" if build.get("branch") else "",
                f"commit {store.terminal_line(build['commit'])}" if build.get("commit") else "",
            ) if part)
            header = f"Build answer on {build['id']}"
            if name:
                header += f" ({name})"
            if ref:
                header += f" [{ref}]"
            body = f"{header}\nQ: {store.terminal_text(question)}\nA: {store.terminal_text(answer)}"
            store.append_post(r, room, store.make_fields(ACTOR, to, body, kind="msg", topic="build-answer"))
        except (Exception, SystemExit) as exc:
            self._log(exc)

    def _do_build_cancel(self, r, args):
        self.launcher.cancel(_text(_check(args, "id"), "id"))
        return {}

    def _do_assistant_stop(self, r, args):
        self.assistants.stop(r, self._assistant(args))
        return {}

    def read(self, r, path: str, query: dict) -> dict:
        def arg(name):
            return (query.get(name) or [""])[0]

        if path == "/api/ticket":
            return {"ticket": tickets.get_ticket(r, arg("id"))}
        if path == "/api/chat":
            return {"chat": tickets.get_chat(r, arg("id"))}
        if path == "/api/room":
            return resources.room_posts(r, arg("room"), arg("archive"))
        if path == "/api/worker":
            return resources.worker(r, arg("room"), arg("agent"))
        if path == "/api/art-catalog":
            return self._review.catalog(r, arg("room"), arg("agent"), include_all=arg("all") == "1")
        if path == "/api/roles":
            return roles.build()
        raise KeyError("not found")


class LiveHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(self, address: tuple[str, int], runtime: Runtime) -> None:
        self.runtime = runtime
        super().__init__(address, Handler)

    def handle_error(self, request, client_address) -> None:
        if not isinstance(sys.exc_info()[1], ConnectionError):
            super().handle_error(request, client_address)


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    timeout = 30  # a client that stops reading or sending does not hold its thread

    def log_message(self, format: str, *args) -> None:  # noqa: A002
        pass

    @property
    def runtime(self) -> Runtime:
        return self.server.runtime  # type: ignore[attr-defined]

    def _head(self, status: int, content_type: str, cache: str = "no-store") -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Cache-Control", cache)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", CSP)

    def _send(self, status: int, body: bytes, content_type: str, cache: str = "no-store") -> None:
        self._head(status, content_type, cache)
        self.send_header("Content-Length", str(len(body)))
        if status >= 400:
            # The request body may be unread, so the connection cannot be reused.
            self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, status: int, data: dict) -> None:
        self._send(status, json.dumps(data, separators=(",", ":")).encode(), "application/json; charset=utf-8")

    def _refuse(self, status: int, error: str) -> None:
        self._json(status, {"ok": False, "error": error})

    def _foreign(self) -> bool:
        port = self.server.server_address[1]
        allowed = {f"{host}:{port}" for host in LOOPBACK_HOSTS}
        hosts = self.headers.get_all("Host") or []
        if len(hosts) != 1 or hosts[0].strip().lower() not in allowed:
            self._refuse(403, "forbidden Host header")
            return True
        origins = self.headers.get_all("Origin") or []
        if origins and (len(origins) > 1 or origins[0].strip().lower() not in {f"http://{h}" for h in allowed}):
            self._refuse(403, "forbidden Origin header")
            return True
        return False

    def _static(self, path: str) -> None:
        relative = urllib.parse.unquote(path).lstrip("/") or "index.html"
        try:
            root = self.runtime.static_dir.resolve()
            target = (root / relative).resolve()
            if not target.is_relative_to(root):
                self._refuse(403, "forbidden path")
                return
            body = target.read_bytes()
        except (OSError, ValueError):
            self._refuse(404, "not found")
            return
        if target == root / "index.html":
            body = body.replace(b"__LIVE_CSRF_TOKEN__", self.runtime.token.encode())
        content_type = CONTENT_TYPES.get(target.suffix.lower(), "application/octet-stream")
        self._send(200, body, content_type)

    def _picture(self, artifact_id: str) -> None:
        found = {}

        def read(r):
            found["type"], found["body"] = artifacts.get_picture(r, artifact_id)
            return {}

        status, answer = self.runtime.respond(read)
        if status != 200:
            self._json(status, answer)
            return
        # An id is never used again and its picture never changes.
        self._send(200, found["body"], found["type"], "private, max-age=86400")

    def _art(self, query: dict) -> None:
        def arg(name):
            return (query.get(name) or [""])[0]

        found = {}

        def read(r):
            found["type"], found["body"] = review.read_art_file(r, arg("room"), arg("agent"), arg("path"))
            return {}

        status, answer = self.runtime.respond(read)
        if status != 200:
            self._json(status, answer)
            return
        self._send(200, found["body"], found["type"], "private, max-age=300")

    def _events(self) -> None:
        self._head(200, "text/event-stream; charset=utf-8")
        self.send_header("Connection", "close")
        self.end_headers()
        sent = ""
        try:
            while not self.runtime.stop_event.is_set():
                generation, digest, body = self.runtime.current()
                self.wfile.write(b": ping\n\n" if digest == sent else b"event: state\ndata: " + body + b"\n\n")
                sent = digest
                self.runtime.wait(generation)
        except OSError:
            return

    def do_GET(self) -> None:  # noqa: N802
        if self._foreign():
            return
        parsed = urllib.parse.urlsplit(self.path)
        if parsed.path == "/api/state":
            self._send(200, self.runtime.current()[2], "application/json; charset=utf-8")
        elif parsed.path == "/api/events":
            self._events()
        elif parsed.path == "/api/picture":
            self._picture((urllib.parse.parse_qs(parsed.query).get("id") or [""])[0])
        elif parsed.path == "/api/art":
            self._art(urllib.parse.parse_qs(parsed.query))
        elif parsed.path.startswith("/api/"):
            query = urllib.parse.parse_qs(parsed.query)
            self._json(*self.runtime.respond(self.runtime.read, parsed.path, query))
        else:
            self._static(parsed.path)

    def do_POST(self) -> None:  # noqa: N802
        if self._foreign():
            return
        if urllib.parse.urlsplit(self.path).path != "/api/action":
            self._refuse(404, "not found")
            return
        token = self.headers.get("X-Live-Token", "")
        if not token.isascii() or not secrets.compare_digest(token, self.runtime.token):
            self._refuse(403, "missing or invalid X-Live-Token")
            return
        length = self.headers.get("Content-Length", "")
        if not (length.isascii() and length.isdigit() and 0 < int(length) <= MAX_POST_BYTES):
            self._refuse(400, "invalid request body size")
            return
        try:
            payload = json.loads(self.rfile.read(int(length)).decode())
        except (ValueError, RecursionError):
            self._refuse(400, "invalid JSON")
            return
        if not isinstance(payload, dict):
            self._refuse(400, "JSON object expected")
            return
        self._json(*self.runtime.respond(self.runtime.act, payload))


def run_live(args) -> int:
    """Serve the live page until interrupted, opening a browser unless --no-open."""
    if (refused := spawn.refuse_if_worker("live")) is not None:
        return refused
    host, port = args.host.strip().lower(), args.port
    if host not in LOOPBACK_HOSTS:
        print(f"thebees live: refusing non-loopback bind host {host!r}; use 127.0.0.1 or localhost", file=sys.stderr)
        return 2
    if not 0 <= port <= 65535:
        print(f"thebees live: invalid port {port}; must be 0..65535", file=sys.stderr)
        return 2
    store.key_prefix()
    runtime = Runtime(url=args.url)
    try:
        try:
            server = LiveHTTPServer((host, port), runtime)
        except OSError:
            if port != DEFAULT_PORT:
                raise
            server = LiveHTTPServer((host, 0), runtime)
    except OSError as exc:
        print(f"thebees live: cannot bind {host}:{port}: {exc}", file=sys.stderr)
        return 1
    url = f"http://{host}:{server.server_address[1]}/"
    print(f"thebees live -> {url}  (Ctrl-C to quit)", flush=True)

    def shutdown(*_args):
        runtime.stop_event.set()
        runtime.invalidate()
        threading.Thread(target=server.shutdown, daemon=True).start()

    previous = {sig: signal.signal(sig, shutdown) for sig in (signal.SIGINT, signal.SIGTERM)}
    threading.Thread(target=runtime.run_tracker, daemon=True).start()
    threading.Thread(target=runtime.run_starts, daemon=True).start()
    try:
        if not args.no_open:
            threading.Timer(0.25, webbrowser.open, (url,)).start()
        server.serve_forever(poll_interval=0.25)
    finally:
        runtime.stop_event.set()
        server.server_close()
        for sig, handler in previous.items():
            signal.signal(sig, handler)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="thebees-live", description="Local web page for thebees.")
    parser.add_argument("--url", default=store.default_url(), help="Redis URL")
    parser.add_argument("--host", default="127.0.0.1", help="bind host (default 127.0.0.1)")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help=f"bind port (default {DEFAULT_PORT})")
    parser.add_argument("--no-open", action="store_true", help="do not open the browser")
    return run_live(parser.parse_args(argv))


if __name__ == "__main__":
    raise SystemExit(main())
