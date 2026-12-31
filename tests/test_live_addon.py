"""Tests for `thebees live` addon lifecycle and `thebees ticket` / `thebees plan` CLI verbs."""

from __future__ import annotations

import contextlib
import io
import json
import os
import sys
import tempfile
import types
import unittest
import uuid
from pathlib import Path
from unittest import mock

import fakeredis

from thebees import builds, cli, live_addon, selfupdate, store


class TestLiveAddon(unittest.TestCase):
    def setUp(self):
        self._old_env = {k: os.environ.get(k) for k in ("THEBEES_AGENT", "SWARM_AGENT")}
        os.environ.pop("THEBEES_AGENT", None)
        os.environ.pop("SWARM_AGENT", None)

    def tearDown(self):
        for k, v in self._old_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def test_install_and_uninstall_commands_reuse_shared_logic(self):
        with tempfile.TemporaryDirectory() as fake_repo:
            live_dir = Path(fake_repo) / "apps" / "live"
            live_dir.mkdir(parents=True)
            (live_dir / "pyproject.toml").write_text("[project]\nname = 'thebees-live'\n", encoding="utf-8")
            info_uv = selfupdate.InstallInfo(
                mode="local", repo=fake_repo, vcs_url="", requested_revision="", commit_id="",
                editable=True, installer="uv", uv_tool=False, python_exe="/usr/bin/python3",
            )
            cmd = live_addon.install_command(info_uv, which=lambda _: "/usr/local/bin/uv", has_pip=False)
            self.assertEqual(cmd[:5], ["/usr/local/bin/uv", "pip", "install", "--python", "/usr/bin/python3"])
            self.assertIn("--no-deps", cmd)
            self.assertIn("-e", cmd)
            self.assertTrue(cmd[-1].endswith(os.path.join("apps", "live")))

            un_cmd = live_addon.uninstall_command(info_uv, which=lambda _: "/usr/local/bin/uv", has_pip=False)
            self.assertEqual(un_cmd, ["/usr/local/bin/uv", "pip", "uninstall", "--python", "/usr/bin/python3", "thebees-live"])

            info_pip = selfupdate.InstallInfo(
                mode="local", repo=fake_repo, vcs_url="", requested_revision="", commit_id="",
                editable=False, installer="pip", uv_tool=False, python_exe="/usr/bin/python3",
            )
            pip_cmd = live_addon.install_command(info_pip, which=lambda _: None, has_pip=True)
            self.assertEqual(pip_cmd[0], "/usr/bin/python3")
            self.assertIn("-m", pip_cmd)
            self.assertIn("pip", pip_cmd)
            self.assertNotIn("-e", pip_cmd)
            self.assertTrue(pip_cmd[-1].endswith(os.path.join("apps", "live")))

            # Missing apps/live/pyproject.toml falls back to git+URL#subdirectory=apps/live
            missing_repo = selfupdate.InstallInfo(
                mode="local", repo=str(Path(fake_repo) / "missing"), vcs_url="", requested_revision="",
                commit_id="", editable=True, installer="uv", uv_tool=False, python_exe="/usr/bin/python3",
            )
            target, editable = live_addon.resolve_source(missing_repo)
            self.assertFalse(editable)
            self.assertTrue(target.endswith("#subdirectory=apps/live"))

        bad_vcs = selfupdate.InstallInfo(
            mode="vcs", repo="", vcs_url="https://example.com/repo.git#egg=evil", requested_revision="",
            commit_id="", editable=False, installer="pip", uv_tool=False, python_exe="/usr/bin/python3",
        )
        with self.assertRaises(ValueError):
            live_addon.resolve_source(bad_vcs)

    def test_run_live_command_lifecycle_and_worker_refusal(self):
        parser = cli.build_parser()
        args = parser.parse_args(["live", "--port", "9001", "--no-open"])
        self.assertEqual(args.cmd, "live")
        self.assertEqual(args.host, "127.0.0.1")
        self.assertEqual(args.port, 9001)
        self.assertTrue(args.no_open)

        calls = []
        fake_mod = types.ModuleType("thebees_live")
        fake_server = types.ModuleType("thebees_live.server")
        fake_server.run_live = lambda a: calls.append(("run", a.port, a.no_open)) or 0
        fake_mod.server = fake_server

        with mock.patch.dict(sys.modules, {"thebees_live": fake_mod, "thebees_live.server": fake_server}), \
             mock.patch.object(live_addon, "is_installed", return_value=False), \
             mock.patch.object(live_addon, "install_addon", side_effect=lambda: calls.append("install") or 0):
            rc = live_addon.run_live_command(args)
        self.assertEqual(rc, 0)
        self.assertEqual(calls, ["install", ("run", 9001, True)])

        calls.clear()
        with mock.patch.dict(sys.modules, {"thebees_live": fake_mod, "thebees_live.server": fake_server}), \
             mock.patch.object(live_addon, "is_installed", return_value=True), \
             mock.patch.object(live_addon, "install_addon", side_effect=lambda: calls.append("install") or 0):
            rc = live_addon.run_live_command(args)
        self.assertEqual(rc, 0)
        self.assertEqual(calls, [("run", 9001, True)])

        calls.clear()
        install_args = parser.parse_args(["live", "install"])
        with mock.patch.object(live_addon, "install_addon", side_effect=lambda: calls.append("install") or 0):
            self.assertEqual(live_addon.run_live_command(install_args), 0)
        self.assertEqual(calls, ["install"])

        calls.clear()
        uninstall_args = parser.parse_args(["live", "uninstall"])
        with mock.patch.object(live_addon, "uninstall_addon", side_effect=lambda: calls.append("uninstall") or 0):
            self.assertEqual(live_addon.run_live_command(uninstall_args), 0)
        self.assertEqual(calls, ["uninstall"])

        # Refused inside worker (all actions).
        for env_key in ("THEBEES_AGENT", "SWARM_AGENT"):
            os.environ[env_key] = "worker-a"
            try:
                for argv in (["live"], ["live", "install"], ["live", "uninstall"]):
                    with contextlib.redirect_stderr(io.StringIO()):
                        self.assertEqual(cli.main(argv), 2)
            finally:
                os.environ.pop(env_key, None)


class TestTicketAndPlanCLI(unittest.TestCase):
    def setUp(self):
        self._old_env = {
            k: os.environ.get(k)
            for k in ("THEBEES_AGENT", "SWARM_AGENT", "THEBEES_KEY_PREFIX", "THEBEES_ROOM")
        }
        os.environ.pop("THEBEES_AGENT", None)
        os.environ.pop("SWARM_AGENT", None)
        os.environ["THEBEES_KEY_PREFIX"] = f"thebees_cli_{uuid.uuid4().hex[:8]}"
        os.environ["THEBEES_ROOM"] = "ambient-room"
        self.r = fakeredis.FakeRedis(decode_responses=True)

    def tearDown(self):
        for k, v in self._old_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def _run(self, argv, *, stdin_text=""):
        out = io.StringIO()
        err = io.StringIO()
        with mock.patch.object(store, "connect", return_value=self.r), \
             mock.patch.object(sys, "stdin", io.TextIOWrapper(io.BytesIO(stdin_text.encode()))), \
             contextlib.redirect_stdout(out), \
             contextlib.redirect_stderr(err):
            rc = cli.main(argv)
        return rc, out.getvalue(), err.getvalue()

    def test_ticket_and_plan_cli_full_flow_and_sanitization(self):
        # Ticket group + ticket CRUD
        rc, out, _ = self._run(["ticket", "group-add", "Core", "--color", "blue", "--description", "Engine", "--json"])
        self.assertEqual(rc, 0)
        g = json.loads(out)
        self.assertEqual(g["id"], "g-1")

        # Plan group + chat CRUD
        rc, out, _ = self._run(["plan", "group-add", "Q1", "--description", "First quarter", "--json"])
        self.assertEqual(rc, 0)
        pg = json.loads(out)
        rc, out, _ = self._run(["plan", "add", "Design \x1b[31mlive\x1b[0m", "--as", "alice", "--group", pg["id"], "--room", "proj-room", "--json"])
        self.assertEqual(rc, 0)
        chat = json.loads(out)
        self.assertEqual(chat["room"], "proj-room")
        rc, out, _ = self._run(["plan", "list", "--room", "other", "--json"])
        self.assertEqual(json.loads(out), [])
        self.assertEqual(chat["id"], "PLAN-1")

        rc, out, _ = self._run(["plan", "say", chat["id"], "-", "--as", "alice", "--json"], stdin_text="Hello\x1b[2Jplan")
        self.assertEqual(rc, 0)
        msg = json.loads(out)
        self.assertEqual(msg["author"], "alice")

        # Ticket add with --room (must NOT be overwritten by THEBEES_ROOM)
        rc, out, _ = self._run([
            "--json", "ticket", "add", "Build \x1b[32mCLI\x1b[0m", "--as", "alice",
            "--group", g["id"], "--status", "todo", "--priority", "high",
            "--room", "proj-room", "--chat", chat["id"], "--goal", "Easy CLI",
        ])
        self.assertEqual(rc, 0)
        t1 = json.loads(out)
        self.assertEqual(t1["id"], "BEE-1")
        self.assertEqual(t1["room"], "proj-room")

        rc, out, _ = self._run(["ticket", "add", "Second", "--as", "alice", "--room", "other-room", "--status", "todo", "--json"])
        self.assertEqual(rc, 0)
        t2 = json.loads(out)

        rc, out, _ = self._run(["ticket", "list", "--room", "proj-room", "--json"])
        self.assertEqual(rc, 0)
        self.assertEqual([t["id"] for t in json.loads(out)], [t1["id"]])

        rc, out, _ = self._run(["ticket", "move", t2["id"], "todo", "--as", "alice", "--before", t1["id"], "--json"])
        self.assertEqual(rc, 0)
        rc, out, _ = self._run(["ticket", "list", "--status", "todo", "--json"])
        self.assertEqual([t["id"] for t in json.loads(out)], [t2["id"], t1["id"]])

        rc, out, _ = self._run(["ticket", "set", t1["id"], "--as", "alice", "--outcome", "Done!", "--json"])
        self.assertEqual(rc, 0)
        self.assertEqual(json.loads(out)["outcome"], "Done!")

        rc, out, _ = self._run(["ticket", "comment", t1["id"], "-", "--as", "alice", "--json"], stdin_text="Line1\n\x1b[31mRed")
        self.assertEqual(rc, 0)

        # Human output neutralizes ANSI escape sequences via store.terminal_line.
        rc, out, _ = self._run(["ticket", "show", t1["id"]])
        self.assertEqual(rc, 0)
        self.assertNotIn("\x1b", out)

        rc, out, _ = self._run(["plan", "show", chat["id"]])
        self.assertEqual(rc, 0)
        self.assertNotIn("\x1b", out)
        self.assertIn(t1["id"], out)

        rc, out, _ = self._run(["ticket", "groups"])
        self.assertEqual(rc, 0)
        self.assertIn("Core: Engine", out)
        self.assertIn("Q1: First quarter", out)
        self.assertEqual(self._run(["plan", "groups"])[1], out)

        rc, out, _ = self._run(["ticket", "group-set", g["id"], "--description", "Engine only", "--json"])
        self.assertEqual(rc, 0)
        self.assertEqual((json.loads(out)["name"], json.loads(out)["description"]), ("Core", "Engine only"))

        rc, out, _ = self._run(["plan", "set", chat["id"], "--as", "alice", "--status", "planned", "--json"])
        self.assertEqual(rc, 0)
        self.assertEqual(json.loads(out)["status"], "planned")

        # Unknown / bad input exit codes (no repr quotes on KeyError messages).
        rc, _, err = self._run(["ticket", "show", "BEE-999"])
        self.assertEqual(rc, 1)
        self.assertEqual(err.strip(), "thebees ticket show: unknown ticket: BEE-999")
        rc, _, err = self._run(["plan", "show", "PLAN-999"])
        self.assertEqual(rc, 1)
        self.assertEqual(err.strip(), "thebees plan show: unknown chat: PLAN-999")
        rc, _, _ = self._run(["ticket", "show", "../bad"])
        self.assertEqual(rc, 2)

        # Delete non-empty group refused, then succeeds with --move-to "".
        rc, _, _ = self._run(["ticket", "group-rm", g["id"]])
        self.assertEqual(rc, 2)
        rc, out, _ = self._run(["ticket", "group-rm", g["id"], "--move-to", "", "--json"])
        self.assertEqual(rc, 0)
        self.assertEqual(json.loads(out)["moved"], 1)

        rc, out, _ = self._run(["plan", "group-rm", pg["id"], "--move-to", "", "--json"])
        self.assertEqual(rc, 0)
        self.assertEqual(json.loads(out)["moved"], 1)

        rc, out, _ = self._run(["ticket", "rm", t2["id"], "--as", "alice", "--json"])
        self.assertEqual(rc, 0)
        rc, out, _ = self._run(["plan", "rm", chat["id"], "--json"])
        self.assertEqual(rc, 0)
        self.assertEqual(json.loads(out)["unlinked"], 1)

    def test_ticket_room_and_order(self):
        os.environ.pop("THEBEES_ROOM", None)

        def add(*argv):
            rc, out, err = self._run(["ticket", "add", *argv, "--as", "alice", "--json"])
            return json.loads(out) if rc == 0 else err

        self.assertIn("--room is required", add("Homeless"))
        rc, out, _ = self._run(["plan", "add", "Saves", "--as", "alice", "--room", "game", "--json"])
        chat = json.loads(out)["id"]
        last = add("Load", "--chat", chat)
        self.assertEqual(last["room"], "game")
        os.environ["THEBEES_ROOM"] = "ambient"
        self.assertEqual(add("From the chat", "--chat", chat)["room"], "game")
        first = add("Save")
        self.assertEqual(first["room"], "ambient")

        rc, out, err = self._run(["ticket", "set", last["id"], "--as", "alice", "--depends-on", first["id"],
                                  "--status", "in_progress"])
        self.assertEqual(rc, 0)
        self.assertIn(f"waits for {first['id']}", out)
        self.assertIn(f"still waits for {first['id']}", err)
        rc, out, _ = self._run(["ticket", "list", "--ordered", "--json"])
        self.assertEqual(json.loads(out)[-1]["id"], last["id"])
        rc, _, err = self._run(["ticket", "set", first["id"], "--as", "alice", "--depends-on", last["id"]])
        self.assertNotEqual(rc, 0)
        self.assertIn("already waits for", err)
        rc, out, _ = self._run(["ticket", "set", last["id"], "--as", "alice", "--depends-on", "", "--json"])
        self.assertEqual(json.loads(out)["depends_on"], [])

    def test_subgroups_pictures_and_graphs(self):
        def ok(*argv, stdin_text=""):
            rc, out, err = self._run([*argv, "--json"], stdin_text=stdin_text)
            self.assertEqual(rc, 0, err)
            return json.loads(out)

        top = ok("ticket", "group-add", "Top", "--description", "d")["id"]
        sub = ok("plan", "group-add", "Sub", "--description", "d", "--parent", top)["id"]
        self.assertEqual(self._run(["plan", "group-set", top, "--parent", sub])[0], 2)
        rc, out, _ = self._run(["plan", "groups"])
        self.assertIn(f"\n  {sub}", out)
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "p.png")
            with open(path, "wb") as f:
                f.write(b"\x89PNG\r\n\x1a\n1234")
            picture = ok("plan", "art-add", "P", "--as", "a", "--group", sub, "--room", "r", "--picture", path)
        self.assertEqual((picture["type"], picture["size"], picture["room"]), ("image/png", 12, "r"))
        graph = ok("plan", "art-add", "G", "--as", "a", "--group", top, "--bar", "-", stdin_text="Day,N\nMon,1\n")
        ok("plan", "art-set", graph["id"], "--as", "a", "--kind", "line", "--data", "-", stdin_text="Day,N\nMon,5\n")
        self.assertEqual(ok("plan", "art-list", "--group", top)[0]["graph"]["series"][0]["values"], [5])
        self.assertEqual(self._run(["plan", "art-add", "G", "--as", "a", "--line", "-"], stdin_text="x")[0], 2)
        self.assertEqual(self._run(["plan", "art-add", "G", "--as", "a", "--picture", "/nonexistent.png"])[0], 2)

        os.environ["THEBEES_AGENT"] = "worker-a"
        self.assertEqual(self._run(["plan", "art-rm", graph["id"]])[0], 2)
        self.assertEqual(self._run(["plan", "art-set", graph["id"], "--as", "other", "--title", "x"])[0], 2)
        self.assertEqual(self._run(["plan", "art-set", graph["id"], "--as", "worker-a", "--title", "x"])[0], 0)
        del os.environ["THEBEES_AGENT"]
        self.assertEqual(ok("plan", "art-rm", graph["id"]), {"id": graph["id"]})
        table = ok("plan", "art-add", "T", "--as", "a", "--group", sub, "--table", "-", stdin_text="|A|B|\n|-|-|\n|x|y|\n")
        self.assertEqual(table["graph"], {"head": ["A", "B"], "rows": [["x", "y"]]})
        self.assertEqual(self._run(["plan", "group-rm", top, "--contents"])[1].strip(),
                         f"deleted {top} (2 groups, 0 tickets, 0 chats, 2 artifacts)")

    def test_builds(self):
        with tempfile.TemporaryDirectory() as tmp:
            script = os.path.join(tmp, "play.sh")
            with open(script, "w") as handle:
                handle.write("#!/bin/sh\n")
            send = ["build", "send", "--as", "a", "--game", "hexgame", "--json"]

            def ok(*argv):
                rc, out, err = self._run(list(argv))
                self.assertEqual(rc, 0, err)
                return json.loads(out)

            tested = ["--script", script, "--tested", "ran it"]
            self.assertEqual(self._run([*send, "--name", "R", *tested])[0], 2)  # not executable
            os.chmod(script, 0o755)
            self.assertEqual(self._run([*send, "--name", "R", "--script", script])[0], 2)
            self.assertEqual(self._run([*send, "--name", "R", "--question", "a", "b", "c"])[0], 2)
            self.assertEqual(self._run(["build", "send", "--as", "a", "--game", "chess", "--name", "R"])[0], 2)
            first = ok(*send, "--name", "R", "--release", *tested, "--feature", "F", "--question", "Q", "S", "--question", "Q2")
            self.assertEqual(first["questions"], [{"question": "Q", "suggestion": "S"}, {"question": "Q2", "suggestion": ""}])
            again = ok(*send, "--name", "r", "--check", "C", "--feature", "")
            self.assertEqual((again["id"], again["features"], again["checks"], again["script"], again["release"]),
                             (first["id"], [], ["C"], script, True))
            second = ok(*send, "--name", "R2", "--release")
            self.assertEqual([(b["id"], b["release"]) for b in ok("build", "list", "--json")],
                             [(second["id"], True), (first["id"], False)])
            self.assertIn("Suggestion: S", self._run(["build", "show", first["id"]])[1])

            builds.answer_question(self.r, first["id"], "Q", "Do it", actor="web")
            self.assertIn("Answer: Do it", self._run(["build", "show", first["id"]])[1])
            ok(*send, "--name", "R", "--question", "")
            self.assertIn("answered earlier: Q | Answer: Do it", self._run(["build", "show", first["id"]])[1])

            os.environ["THEBEES_AGENT"] = "a"
            self.assertEqual(self._run([*send, "--name", "R", *tested])[0], 2)
            self.assertEqual(self._run(["build", "rm", first["id"]])[0], 2)
            self.assertEqual(self._run([*send, "--name", "R", "--feature", "F"])[0], 0)
            del os.environ["THEBEES_AGENT"]
            self.assertEqual(self._run(["build", "rm", first["id"]])[0], 0)
            self.assertEqual(self._run(["build", "show", first["id"]])[0], 1)

    def test_worker_scope_and_refusals(self):
        rc, out, _ = self._run(["ticket", "group-add", "G", "--description", "d", "--json"])
        gid = json.loads(out)["id"]
        rc, out, _ = self._run(["plan", "group-add", "PG", "--description", "d", "--json"])
        pgid = json.loads(out)["id"]
        rc, out, _ = self._run(["ticket", "add", "T", "--as", "worker-a", "--room", "r", "--json"])
        tid = json.loads(out)["id"]
        rc, out, _ = self._run(["plan", "add", "C", "--as", "worker-a", "--json"])
        cid = json.loads(out)["id"]

        os.environ["THEBEES_AGENT"] = "worker-a"
        # Matching actor allowed.
        rc, _, _ = self._run(["ticket", "set", tid, "--as", "worker-a", "--status", "in_progress"])
        self.assertEqual(rc, 0)
        rc, _, _ = self._run(["ticket", "comment", tid, "progress", "--as", "worker-a"])
        self.assertEqual(rc, 0)
        rc, _, _ = self._run(["ticket", "move", tid, "review", "--as", "worker-a"])
        self.assertEqual(rc, 0)
        rc, _, _ = self._run(["plan", "say", cid, "note", "--as", "worker-a"])
        self.assertEqual(rc, 0)

        # Mismatched actor refused.
        for argv in (
            ["ticket", "add", "Bad", "--as", "other"],
            ["ticket", "set", tid, "--as", "other", "--status", "done"],
            ["ticket", "move", tid, "done", "--as", "other"],
            ["ticket", "comment", tid, "hi", "--as", "other"],
            ["plan", "add", "Bad", "--as", "other"],
            ["plan", "say", cid, "hi", "--as", "other"],
            ["plan", "set", cid, "--as", "other", "--status", "done"],
        ):
            rc, _, _ = self._run(argv)
            self.assertEqual(rc, 2, f"expected 2 for {argv}")

        # rm / group-rm refused.
        for argv in (
            ["ticket", "rm", tid, "--as", "worker-a"],
            ["ticket", "group-rm", gid],
            ["ticket", "group-set", gid, "--name", "Mine"],
            ["plan", "rm", cid],
            ["plan", "group-rm", pgid],
        ):
            rc, _, _ = self._run(argv)
            self.assertEqual(rc, 2, f"expected 2 for {argv}")


if __name__ == "__main__":
    unittest.main()
