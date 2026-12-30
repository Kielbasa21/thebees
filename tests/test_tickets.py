"""Tests for src/thebees/tickets.py (data layer, validation, concurrency, lifecycle isolation)."""

from __future__ import annotations

import concurrent.futures
import contextlib
import io
import math
import os
import tempfile
import unittest
import uuid
from unittest import mock

import fakeredis

from thebees import artifacts, gc, store, tickets

PNG = b"\x89PNG\r\n\x1a\n" + b"\0" * 20


def _try_real_redis():
    url = os.environ.get("THEBEES_TEST_URL", "redis://127.0.0.1:6379/15")
    if not url.rstrip("/").endswith("/15"):
        return None
    try:
        r = store.connect(url)
        r.ping()
        return r
    except Exception:
        return None


def _prefix():
    return f"thebees_t_{uuid.uuid4().hex[:10]}"


class FakeRedisCase(unittest.TestCase):
    def setUp(self):
        self._old_prefix = os.environ.get("THEBEES_KEY_PREFIX")
        self._pfx = _prefix()
        os.environ["THEBEES_KEY_PREFIX"] = self._pfx
        self.r = fakeredis.FakeRedis(decode_responses=True)

    def tearDown(self):
        if self._old_prefix is None:
            os.environ.pop("THEBEES_KEY_PREFIX", None)
        else:
            os.environ["THEBEES_KEY_PREFIX"] = self._old_prefix

    def _prefix(self):
        return _prefix()


class TestTickets(FakeRedisCase):
    """Full unit suite against fakeredis."""

    def test_groups_crud_and_delete_guards(self):
        v0 = tickets.version(self.r)
        g1 = tickets.add_group(self.r, "Core", color="blue", description="Core engine", actor="alice")
        g2 = tickets.add_group(self.r, "UI", color="teal", description="Pages", actor="alice")
        self.assertEqual(g1["id"], "g-1")
        self.assertEqual(g2["id"], "g-2")
        self.assertEqual(g1["color"], "blue")
        self.assertEqual(g1["ticket_count"], 0)
        self.assertGreater(tickets.version(self.r), v0)

        t1 = tickets.add_ticket(self.r, "Ship tickets", actor="alice", group=g1["id"])
        groups = {g["id"]: g for g in tickets.list_groups(self.r)}
        self.assertEqual(groups[g1["id"]]["ticket_count"], 1)
        self.assertEqual(groups[g2["id"]]["ticket_count"], 0)

        updated = tickets.update_group(self.r, g1["id"], name="Core v2", color="green")
        self.assertEqual(updated["name"], "Core v2")
        self.assertEqual(updated["color"], "green")
        self.assertEqual(updated["ticket_count"], 1)

        with self.assertRaises(ValueError):
            tickets.delete_group(self.r, g1["id"])
        with self.assertRaises(ValueError):
            tickets.delete_group(self.r, g1["id"], move_to=g1["id"])
        with self.assertRaises(KeyError):
            tickets.delete_group(self.r, g1["id"], move_to="g-999")

        res = tickets.delete_group(self.r, g1["id"], move_to=g2["id"])
        self.assertEqual(res["moved"], 1)
        self.assertEqual(tickets.get_ticket(self.r, t1["id"])["group"], g2["id"])

        res2 = tickets.delete_group(self.r, g2["id"], move_to="")
        self.assertEqual(res2["moved"], 1)
        self.assertEqual(tickets.get_ticket(self.r, t1["id"])["group"], "")
        self.assertEqual(tickets.list_groups(self.r), [])

        with self.assertRaises(KeyError):
            tickets.update_group(self.r, "g-999", name="Nope")
        with self.assertRaises(KeyError):
            tickets.delete_group(self.r, "g-999")

    def test_tickets_crud_filters_and_activity_cap(self):
        g = tickets.add_group(self.r, "Backend", color="amber", description="Servers")
        c = tickets.add_chat(self.r, "Auth redesign", actor="bob")

        t1 = tickets.add_ticket(
            self.r, "Add OAuth", actor="bob",
            description="Support OAuth2", group=g["id"], status="todo",
            priority="high", assignee="dev-1", room="auth-rm", chat=c["id"],
            goal="Fast login", outcome="",
        )
        self.assertEqual(t1["id"], "BEE-1")
        self.assertEqual(t1["status"], "todo")
        self.assertEqual(t1["priority"], "high")
        self.assertEqual(t1["created_by"], "bob")
        self.assertEqual(t1["goal"], "Fast login")
        self.assertNotIn("activity", t1)

        t2 = tickets.add_ticket(self.r, "Docs", actor="bob", status="backlog")
        self.assertEqual(t2["id"], "BEE-2")

        self.assertEqual([t["id"] for t in tickets.list_tickets(self.r, status="todo")], ["BEE-1"])
        self.assertEqual([t["id"] for t in tickets.list_tickets(self.r, group=g["id"])], ["BEE-1"])
        self.assertEqual([t["id"] for t in tickets.list_tickets(self.r, group="")], ["BEE-2"])
        self.assertEqual([t["id"] for t in tickets.list_tickets(self.r, room="auth-rm")], ["BEE-1"])
        self.assertEqual([t["id"] for t in tickets.list_tickets(self.r, chat=c["id"])], ["BEE-1"])
        self.assertEqual([t["id"] for t in tickets.list_tickets(self.r, assignee="dev-1")], ["BEE-1"])
        self.assertEqual([t["id"] for t in tickets.list_tickets(self.r, assignee="")], ["BEE-2"])

        v_before = tickets.version(self.r)
        # No-op update does not add activity or bump version.
        tickets.update_ticket(self.r, t1["id"], actor="dev-1", priority="high")
        self.assertEqual(tickets.version(self.r), v_before)
        self.assertEqual(len(tickets.get_ticket(self.r, t1["id"])["activity"]), 1)

        upd = tickets.update_ticket(self.r, t1["id"], actor="dev-1", status="review", outcome="Shipped PR #1")
        self.assertEqual(upd["status"], "review")
        self.assertEqual(upd["outcome"], "Shipped PR #1")
        full = tickets.get_ticket(self.r, t1["id"])
        self.assertEqual(full["activity"][0]["kind"], "created")
        changed_fields = {a["field"]: a for a in full["activity"] if a["kind"] == "changed"}
        self.assertEqual(changed_fields["status"]["old"], "todo")
        self.assertEqual(changed_fields["status"]["new"], "review")
        self.assertEqual(changed_fields["outcome"]["new"], "Shipped PR #1")

        # Cap activity at 200 entries, keeping the newest.
        for i in range(210):
            entry = tickets.comment_ticket(self.r, t1["id"], f"note-{i}", actor="dev-1")
            self.assertEqual(entry["kind"], "comment")
        act = tickets.get_ticket(self.r, t1["id"])["activity"]
        self.assertEqual(len(act), tickets.ACTIVITY_CAP)
        self.assertEqual(act[-1]["text"], "note-209")
        self.assertEqual(act[0]["text"], "note-10")

        # Deleting a ticket removes it and its activity.
        tickets.delete_ticket(self.r, t1["id"], actor="bob")
        with self.assertRaises(KeyError):
            tickets.get_ticket(self.r, t1["id"])
        with self.assertRaises(KeyError):
            tickets.delete_ticket(self.r, t1["id"], actor="bob")

    def test_dependencies_order_and_loops(self):
        def add(title, *deps):
            return tickets.add_ticket(self.r, title, actor="bob", depends_on=list(deps))

        for title in ("A", "B", "C", "D"):
            add(title)
        self.assertEqual(add("E", "BEE-4", "BEE-2", "BEE-4")["depends_on"], ["BEE-2", "BEE-4"])
        b = tickets.update_ticket(self.r, "BEE-2", actor="bob", depends_on="BEE-3, BEE-1")
        self.assertEqual((b["depends_on"], b["waiting_on"], b["step"]), (["BEE-1", "BEE-3"], ["BEE-1", "BEE-3"], 2))
        rows = tickets.list_tickets(self.r)
        self.assertEqual({t["id"]: t["step"] for t in rows}, {"BEE-1": 1, "BEE-2": 2, "BEE-3": 1, "BEE-4": 1, "BEE-5": 3})
        self.assertEqual([t["step"] for t in tickets.in_order(rows)], [1, 1, 1, 2, 3])

        for tid, deps in (("BEE-1", "BEE-1"), ("BEE-1", "BEE-2"), ("BEE-3", "BEE-4,BEE-5")):
            with self.assertRaises(ValueError):
                tickets.update_ticket(self.r, tid, actor="bob", depends_on=deps)
        with self.assertRaises(KeyError):
            add("F", "BEE-99")
        self.assertEqual(len(tickets.list_tickets(self.r)), 5)

        tickets.update_ticket(self.r, "BEE-1", actor="bob", status="done")
        self.assertEqual(tickets.get_ticket(self.r, "BEE-2")["waiting_on"], ["BEE-3"])
        tickets.delete_ticket(self.r, "BEE-3", actor="bob")
        b = tickets.get_ticket(self.r, "BEE-2")
        self.assertEqual((b["depends_on"], b["waiting_on"]), (["BEE-1"], []))
        self.assertEqual((b["activity"][-1]["field"], b["activity"][-1]["new"]), ("depends_on", "BEE-1"))

    def test_move_ticket_ordering_and_rebalance(self):
        a = tickets.add_ticket(self.r, "A", actor="u", status="todo")
        b = tickets.add_ticket(self.r, "B", actor="u", status="todo")
        c = tickets.add_ticket(self.r, "C", actor="u", status="todo")
        self.assertEqual([t["id"] for t in tickets.list_tickets(self.r, status="todo")], [a["id"], b["id"], c["id"]])

        # Move C between A and B.
        tickets.move_ticket(self.r, c["id"], "todo", actor="u", after=a["id"], before=b["id"])
        order = [t["id"] for t in tickets.list_tickets(self.r, status="todo")]
        self.assertEqual(order, [a["id"], c["id"], b["id"]])

        # Move B to top (before A).
        tickets.move_ticket(self.r, b["id"], "todo", actor="u", before=a["id"])
        self.assertEqual([t["id"] for t in tickets.list_tickets(self.r, status="todo")], [b["id"], a["id"], c["id"]])

        # Move B to bottom (after C).
        tickets.move_ticket(self.r, b["id"], "todo", actor="u", after=c["id"])
        self.assertEqual([t["id"] for t in tickets.list_tickets(self.r, status="todo")], [a["id"], c["id"], b["id"]])

        # Repeatedly bisect between A and C until precision exhaustion triggers rebalance.
        d = tickets.add_ticket(self.r, "D", actor="u", status="in_progress")
        for i in range(60):
            cur = [t["id"] for t in tickets.list_tickets(self.r, status="todo")]
            if i % 2 == 0:
                tickets.move_ticket(self.r, b["id"], "todo", actor="u", after=cur[0], before=cur[1])
            else:
                tickets.move_ticket(self.r, c["id"], "todo", actor="u", after=cur[0], before=cur[1])
            col = tickets.list_tickets(self.r, status="todo")
            ranks = [t["rank"] for t in col]
            self.assertTrue(all(math.isfinite(x) for x in ranks))
            self.assertEqual(ranks, sorted(set(ranks)), f"ranks collided on iter {i}: {ranks}")

        # Moving cross-column appends when before/after omitted.
        tickets.move_ticket(self.r, d["id"], "todo", actor="u")
        self.assertEqual(tickets.list_tickets(self.r, status="todo")[-1]["id"], d["id"])

        # update_ticket changing status without explicit rank appends to end of new column.
        first_backlog = tickets.add_ticket(self.r, "Early", actor="u", status="backlog", rank=1.0)
        upd_moved = tickets.update_ticket(self.r, first_backlog["id"], actor="u", status="todo")
        todo_col = tickets.list_tickets(self.r, status="todo")
        self.assertEqual(todo_col[-1]["id"], first_backlog["id"])
        self.assertGreater(upd_moved["rank"], todo_col[-2]["rank"])

        # update_ticket changing status with explicit rank honors that rank.
        explicit_rank = tickets.add_ticket(self.r, "Pinned", actor="u", status="backlog")
        upd_pinned = tickets.update_ticket(self.r, explicit_rank["id"], actor="u", status="todo", rank=0.5)
        self.assertEqual(upd_pinned["rank"], 0.5)
        self.assertEqual(tickets.list_tickets(self.r, status="todo")[0]["id"], explicit_rank["id"])

        # Invalid move inputs rejected.
        with self.assertRaises(ValueError):
            tickets.move_ticket(self.r, d["id"], "todo", actor="u", before=d["id"])
        with self.assertRaises(ValueError):
            tickets.move_ticket(self.r, d["id"], "todo", actor="u", before=a["id"], after=a["id"])
        col = [t["id"] for t in tickets.list_tickets(self.r, status="todo")]
        with self.assertRaises(ValueError):
            tickets.move_ticket(self.r, d["id"], "todo", actor="u", after=col[2], before=col[0])
        other = tickets.add_ticket(self.r, "Other", actor="u", status="done")
        with self.assertRaises(ValueError):
            tickets.move_ticket(self.r, d["id"], "todo", actor="u", before=other["id"])
        with self.assertRaises(KeyError):
            tickets.move_ticket(self.r, d["id"], "todo", actor="u", before="BEE-999")

    def test_shared_groups_chats_messages_and_unlink(self):
        pg1 = tickets.add_group(self.r, "Q1", description="First quarter")
        pg2 = tickets.add_group(self.r, "Q2", description="Second quarter")
        c = tickets.add_chat(self.r, "Roadmap", actor="alice", group=pg1["id"], room="hive", summary="Draft")
        self.assertEqual(c["id"], "PLAN-1")
        self.assertEqual(c["status"], "open")
        self.assertEqual(c["message_count"], 0)
        self.assertEqual(c["tickets"], [])

        t = tickets.add_ticket(self.r, "Milestone 1", actor="alice", chat=c["id"], group=pg1["id"])
        self.assertEqual([x["id"] for x in tickets.list_chats(self.r, room="hive")], [c["id"]])
        self.assertEqual(tickets.list_chats(self.r, room=""), [])
        counted = tickets.list_groups(self.r)[0]
        self.assertEqual((counted["ticket_count"], counted["chat_count"]), (1, 1))
        m1 = tickets.say(self.r, c["id"], "First idea", actor="alice")
        m2 = tickets.say(self.r, c["id"], "Looks good", actor="planner")
        self.assertNotEqual(m1["id"], m2["id"])

        full = tickets.get_chat(self.r, c["id"])
        self.assertEqual(full["message_count"], 2)
        self.assertEqual([m["body"] for m in full["messages"]], ["First idea", "Looks good"])
        self.assertEqual(full["tickets"], [t["id"]])
        self.assertEqual([ti["id"] for ti in full["ticket_items"]], [t["id"]])

        tickets.update_chat(self.r, c["id"], actor="alice", status="planned", summary="Agreed")
        self.assertEqual(tickets.get_chat(self.r, c["id"])["status"], "planned")

        with self.assertRaises(ValueError):
            tickets.delete_group(self.r, pg1["id"])
        moved = tickets.delete_group(self.r, pg1["id"], move_to=pg2["id"])
        self.assertEqual(moved["moved"], 2)
        self.assertEqual(tickets.get_ticket(self.r, t["id"])["group"], pg2["id"])
        self.assertEqual(tickets.list_chats(self.r, group=pg2["id"])[0]["id"], c["id"])

        # Deleting chat unlinks tickets and logs activity.
        del_res = tickets.delete_chat(self.r, c["id"])
        self.assertEqual(del_res["unlinked"], 1)
        t_after = tickets.get_ticket(self.r, t["id"])
        self.assertEqual(t_after["chat"], "")
        self.assertTrue(any(a["field"] == "chat" and a["old"] == c["id"] and a["new"] == "" for a in t_after["activity"]))
        with self.assertRaises(KeyError):
            tickets.get_chat(self.r, c["id"])

    def test_settings_and_validation(self):
        self.assertEqual(
            tickets.get_settings(self.r),
            {"tracker_enabled": False, "tracked_rooms": [], "desk_room": "live-desk"},
        )
        s = tickets.set_settings(self.r, tracker_enabled=True, tracked_rooms=["alpha", "beta", "alpha"])
        self.assertEqual(
            s,
            {"tracker_enabled": True, "tracked_rooms": ["alpha", "beta"], "desk_room": "live-desk"},
        )
        s2 = tickets.set_settings(self.r, desk_room="ops-desk")
        self.assertTrue(s2["tracker_enabled"])
        self.assertEqual(s2["desk_room"], "ops-desk")

        # Validation failures.
        for fn in (
            lambda: tickets.add_group(self.r, "", description="d"),
            lambda: tickets.add_group(self.r, "x" * 201, description="d"),
            lambda: tickets.add_group(self.r, "bad", color="neon", description="d"),
            lambda: tickets.add_group(self.r, "undescribed", description=" "),
            lambda: tickets.add_ticket(self.r, "   ", actor="u"),
            lambda: tickets.add_ticket(self.r, "ok", actor="bad id"),
            lambda: tickets.add_ticket(self.r, "ok", actor="u", status="invalid"),
            lambda: tickets.add_ticket(self.r, "ok", actor="u", priority="critical"),
            lambda: tickets.add_ticket(self.r, "ok", actor="u", description="é" * (8 * 1024 + 1)),
            lambda: tickets.add_ticket(self.r, "ok", actor="u", rank=float("nan")),
            lambda: tickets.add_ticket(self.r, "ok", actor="u", rank=True),
            lambda: tickets.add_ticket(self.r, "ok", actor="u", unknown="x"),
            lambda: tickets.set_settings(self.r, tracker_enabled="yes"),
            lambda: tickets.set_settings(self.r, tracked_rooms=["bad room"]),
            lambda: tickets.set_settings(self.r, desk_room="../evil"),
            lambda: tickets.set_settings(self.r, bogus=1),
        ):
            with self.assertRaises(ValueError):
                fn()

        with self.assertRaises(KeyError):
            tickets.add_ticket(self.r, "ok", actor="u", group="g-404")
        with self.assertRaises(KeyError):
            tickets.add_ticket(self.r, "ok", actor="u", chat="PLAN-404")
        with self.assertRaises(ValueError):
            tickets.get_ticket(self.r, "../bad")

    def test_concurrency_unique_ids_disjoint_updates_and_moves(self):
        # 1. Concurrent add -> unique ids.
        def _add(i):
            return tickets.add_ticket(self.r, f"Task {i}", actor="u", status="todo")["id"]

        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            ids = list(pool.map(_add, range(24)))
        self.assertEqual(len(ids), 24)
        self.assertEqual(len(set(ids)), 24)

        # 2. Concurrent updates to different fields of one ticket -> neither lost.
        target = ids[0]
        field_updates = [
            ("title", "Final Title"),
            ("description", "Final Desc"),
            ("priority", "urgent"),
            ("assignee", "dev-9"),
            ("room", "room-9"),
            ("goal", "Final Goal"),
            ("outcome", "Final Outcome"),
            ("status", "in_progress"),
        ]
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            futs = [
                pool.submit(tickets.update_ticket, self.r, target, actor=f"w-{i}", **{k: v})
                for i, (k, v) in enumerate(field_updates)
            ]
            for f in futs:
                f.result()
        got = tickets.get_ticket(self.r, target)
        for k, v in field_updates:
            self.assertEqual(got[k], v, f"lost concurrent update for field {k}")
        changed = {a["field"] for a in got["activity"] if a["kind"] == "changed"}
        self.assertTrue({k for k, _ in field_updates}.issubset(changed))

        # 3. Concurrent moves between two anchor tickets -> unique finite ranks, consistent column.
        left = tickets.add_ticket(self.r, "Left", actor="u", status="review")
        right = tickets.add_ticket(self.r, "Right", actor="u", status="review")
        movers = [tickets.add_ticket(self.r, f"M-{i}", actor="u", status="backlog")["id"] for i in range(10)]

        def _move(tid):
            return tickets.move_ticket(self.r, tid, "review", actor="u", after=left["id"], before=right["id"])

        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(_move, movers))

        col = tickets.list_tickets(self.r, status="review")
        self.assertEqual(len(col), 12)
        self.assertEqual(col[0]["id"], left["id"])
        self.assertEqual(col[-1]["id"], right["id"])
        ranks = [t["rank"] for t in col]
        self.assertTrue(all(math.isfinite(x) for x in ranks))
        self.assertEqual(ranks, sorted(set(ranks)))

        # 4. Concurrent chat say -> no lost messages.
        chat = tickets.add_chat(self.r, "Concurrent", actor="u")
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            msgs = list(pool.map(lambda i: tickets.say(self.r, chat["id"], f"msg-{i}", actor="u"), range(20)))
        self.assertEqual(len({m["id"] for m in msgs}), 20)
        self.assertEqual(len(tickets.get_chat(self.r, chat["id"])["messages"]), 20)

    def test_merge_plan_groups(self):
        self.assertEqual(tickets.merge_plan_groups(self.r), 0)
        same = tickets.add_group(self.r, "Performance", description="Speed")
        p = store.key_prefix()
        for gid, name, description in (("pg-1", "performance", "Memory"), ("pg-2", "Ideas", "")):
            self.r.sadd(f"{p}:live:plan_groups", gid)
            self.r.hset(f"{p}:live:plan_group:{gid}", mapping={"id": gid, "name": name, "description": description})
        chats = [tickets.add_chat(self.r, gid, actor="u") for gid in ("pg-1", "pg-2", "none")]
        for chat in chats[:2]:
            self.r.hset(tickets.k_chat(chat["id"]), "group", chat["title"])

        self.assertEqual(tickets.merge_plan_groups(self.r), 2)
        groups = {g["name"]: g for g in tickets.list_groups(self.r)}
        self.assertEqual(sorted(groups), ["Ideas", "Performance"])
        self.assertEqual(groups["Performance"]["description"], "Speed\nMemory")
        self.assertEqual(
            [tickets.get_chat(self.r, c["id"])["group"] for c in chats], [same["id"], groups["Ideas"]["id"], ""],
        )
        self.assertEqual(list(self.r.scan_iter(f"{p}:live:plan_group*")), [])
        version = self.r.get(tickets.k_version())
        self.assertEqual(tickets.merge_plan_groups(self.r), 0)
        self.assertEqual(self.r.get(tickets.k_version()), version)

    def test_archive_clear_and_gc_preserve_tickets_and_plans(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            old_state = os.environ.get("THEBEES_STATE_DIR")
            os.environ["THEBEES_STATE_DIR"] = tmpdir
            try:
                g = tickets.add_group(self.r, "Keep", color="green", description="Kept")
                c = tickets.add_chat(self.r, "Important Plan", actor="alice", group=g["id"])
                tickets.say(self.r, c["id"], "Don't lose me", actor="alice")
                t = tickets.add_ticket(self.r, "Important Ticket", actor="alice", group=g["id"], chat=c["id"], room="live")
                tickets.comment_ticket(self.r, t["id"], "Keep comment", actor="alice")
                tickets.set_settings(self.r, tracker_enabled=True, tracked_rooms=["live"])

                # Seed a room literally named "live" to test namespace collision resistance.
                store.join_member(self.r, "live", "worker-1", role="worker")
                self.r.xadd(store.k_stream("live"), store.make_fields("alice", "all", "hello"))

                arch = store.archive_room(self.r, "live", 3600, force=True)
                self.assertEqual(arch["status"], "ok")

                # Re-seed and clear room "live".
                store.join_member(self.r, "live", "worker-2", role="worker")
                self.r.xadd(store.k_stream("live"), store.make_fields("alice", "all", "hello2"))
                clr = store.clear_room(self.r, "live", force=True)
                self.assertEqual(clr["status"], "ok")

                # Run gc against self.r.
                with mock.patch.object(store, "connect", return_value=self.r), \
                     contextlib.redirect_stdout(io.StringIO()):
                    gc.run_gc(type("Args", (), {
                        "url": "redis://127.0.0.1:6379/15",
                        "dry_run": False,
                        "max_age": 0.0,
                        "all_caches": False,
                        "panels": True,
                        "caches": False,
                        "logs": True,
                        "force": True,
                        "json": True,
                    })())

                self.assertEqual(tickets.get_ticket(self.r, t["id"])["title"], "Important Ticket")
                self.assertEqual(len(tickets.get_ticket(self.r, t["id"])["activity"]), 2)
                self.assertEqual(tickets.get_chat(self.r, c["id"])["messages"][0]["body"], "Don't lose me")
                self.assertEqual(tickets.list_groups(self.r)[0]["id"], g["id"])
                self.assertTrue(tickets.get_settings(self.r)["tracker_enabled"])
            finally:
                if old_state is None:
                    os.environ.pop("THEBEES_STATE_DIR", None)
                else:
                    os.environ["THEBEES_STATE_DIR"] = old_state


    def test_prefix_isolation(self):
        old = os.environ.get("THEBEES_KEY_PREFIX")
        p1 = self._prefix()
        p2 = self._prefix()
        try:
            os.environ["THEBEES_KEY_PREFIX"] = p1
            t1 = tickets.add_ticket(self.r, "In p1", actor="u")
            os.environ["THEBEES_KEY_PREFIX"] = p2
            self.assertEqual(tickets.list_tickets(self.r), [])
            t2 = tickets.add_ticket(self.r, "In p2", actor="u")
            self.assertEqual(t2["id"], "BEE-1")
            os.environ["THEBEES_KEY_PREFIX"] = p1
            self.assertEqual([t["title"] for t in tickets.list_tickets(self.r)], ["In p1"])
            self.assertEqual(tickets.get_ticket(self.r, t1["id"])["title"], "In p1")
        finally:
            if old is None:
                os.environ.pop("THEBEES_KEY_PREFIX", None)
            else:
                os.environ["THEBEES_KEY_PREFIX"] = old


class TestTicketsRealRedis(unittest.TestCase):
    """Focused Lua and concurrency checks against real Redis db 15."""

    @classmethod
    def setUpClass(cls):
        cls._redis = _try_real_redis()
        if cls._redis is None:
            raise unittest.SkipTest("real Redis db 15 not available")

    def setUp(self):
        self._old_prefix = os.environ.get("THEBEES_KEY_PREFIX")
        self._pfx = _prefix()
        os.environ["THEBEES_KEY_PREFIX"] = self._pfx
        self.r = self._redis

    def tearDown(self):
        for k in list(self.r.scan_iter(match=f"{self._pfx}:*", count=1000)):
            self.r.delete(k)
        if self._old_prefix is None:
            os.environ.pop("THEBEES_KEY_PREFIX", None)
        else:
            os.environ["THEBEES_KEY_PREFIX"] = self._old_prefix

    def test_real_redis_lua_crud_and_move_rebalance(self):
        g = tickets.add_group(self.r, "Core", color="blue", description="Engine", actor="alice")
        c = tickets.add_chat(self.r, "Plan", actor="alice")
        a = tickets.add_ticket(self.r, "A", actor="alice", group=g["id"], chat=c["id"], status="todo")
        b = tickets.add_ticket(self.r, "B", actor="alice", status="todo")
        d = tickets.add_ticket(self.r, "D", actor="alice", status="backlog", rank=1.0)

        upd = tickets.update_ticket(self.r, d["id"], actor="alice", status="todo")
        self.assertGreater(upd["rank"], b["rank"])
        self.assertEqual([t["id"] for t in tickets.list_tickets(self.r, status="todo")], [a["id"], b["id"], d["id"]])

        for _ in range(55):
            cur = [t["id"] for t in tickets.list_tickets(self.r, status="todo")]
            tickets.move_ticket(self.r, cur[2], "todo", actor="alice", after=cur[0], before=cur[1])
            ranks = [t["rank"] for t in tickets.list_tickets(self.r, status="todo")]
            self.assertTrue(all(math.isfinite(x) for x in ranks))
            self.assertEqual(ranks, sorted(set(ranks)))

        self.assertEqual(tickets.delete_group(self.r, g["id"], move_to="")["moved"], 1)
        self.assertEqual(tickets.delete_chat(self.r, c["id"])["unlinked"], 1)
        self.assertEqual(tickets.get_ticket(self.r, a["id"])["chat"], "")

    def test_real_redis_concurrency_unique_ids_disjoint_updates_and_moves(self):
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            ids = list(pool.map(lambda i: tickets.add_ticket(self.r, f"Task {i}", actor="u", status="todo")["id"], range(16)))
        self.assertEqual(len(set(ids)), 16)

        target = ids[0]
        updates = [
            ("title", "Final"), ("description", "Desc"), ("priority", "urgent"),
            ("assignee", "dev-1"), ("room", "rm-1"), ("goal", "G"), ("outcome", "O"), ("status", "in_progress"),
        ]
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            futs = [pool.submit(tickets.update_ticket, self.r, target, actor=f"w-{i}", **{k: v}) for i, (k, v) in enumerate(updates)]
            for f in futs:
                f.result()
        got = tickets.get_ticket(self.r, target)
        for k, v in updates:
            self.assertEqual(got[k], v)

        left = tickets.add_ticket(self.r, "Left", actor="u", status="review")
        right = tickets.add_ticket(self.r, "Right", actor="u", status="review")
        movers = [tickets.add_ticket(self.r, f"M-{i}", actor="u", status="backlog")["id"] for i in range(8)]
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(lambda tid: tickets.move_ticket(self.r, tid, "review", actor="u", after=left["id"], before=right["id"]), movers))
        col = tickets.list_tickets(self.r, status="review")
        self.assertEqual(len(col), 10)
        self.assertEqual((col[0]["id"], col[-1]["id"]), (left["id"], right["id"]))
        ranks = [t["rank"] for t in col]
        self.assertEqual(ranks, sorted(set(ranks)))

        chat = tickets.add_chat(self.r, "Concurrent", actor="u")
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            msgs = list(pool.map(lambda i: tickets.say(self.r, chat["id"], f"m-{i}", actor="u"), range(12)))
        self.assertEqual(len({m["id"] for m in msgs}), 12)
        self.assertEqual(len(tickets.get_chat(self.r, chat["id"])["messages"]), 12)



class TestHierarchy(FakeRedisCase):
    def group(self, name, parent=""):
        return tickets.add_group(self.r, name, description="d", parent=parent)["id"]

    def test_groups_nest_in_tree_order(self):
        a, b = self.group("A"), self.group("B")
        a1 = self.group("A1", a)
        a2 = self.group("A2", a)
        deep = self.group("Deep", a1)
        tickets.add_ticket(self.r, "T", actor="u", room="r", group=deep)
        rows = tickets.list_groups(self.r)
        self.assertEqual([(g["id"], g["depth"]) for g in rows], [(a, 0), (a1, 1), (deep, 2), (a2, 1), (b, 0)])
        self.assertEqual([g["ticket_count"] for g in rows], [0, 0, 1, 0, 0])
        with self.assertRaises(KeyError):
            self.group("X", "g-999")
        with self.assertRaises(KeyError):
            tickets.update_group(self.r, a, parent="g-999")
        for parent in (a, a1, deep):
            with self.assertRaisesRegex(ValueError, "under itself"):
                tickets.update_group(self.r, a, parent=parent)
        self.assertEqual(tickets.update_group(self.r, a1, parent="")["parent"], "")
        self.assertEqual(tickets.update_group(self.r, a, parent=deep)["parent"], deep)

    def test_deleting_a_group_keeps_what_is_inside(self):
        top = self.group("Top")
        middle = self.group("Middle", top)
        low = self.group("Low", middle)
        art = artifacts.add_graph(self.r, "G", "diagram", "A -> B", actor="u", group=middle)
        with self.assertRaises(ValueError):
            tickets.delete_group(self.r, middle)
        tickets.delete_group(self.r, middle, move_to=top)
        self.assertEqual({g["id"]: g["parent"] for g in tickets.list_groups(self.r)}, {top: "", low: top})
        self.assertEqual(artifacts.get_artifact(self.r, art["id"])["group"], top)

    def test_deleting_a_group_with_its_contents(self):
        top = self.group("Top")
        middle = self.group("Middle", top)
        low = self.group("Low", middle)
        chat = tickets.add_chat(self.r, "C", actor="u", group=low, room="r")["id"]
        tickets.say(self.r, chat, "hi", actor="u")
        gone = [tickets.add_ticket(self.r, "T", actor="u", group=g, room="r")["id"] for g in (middle, low)]
        kept = tickets.add_ticket(self.r, "K", actor="u", group=top, room="r")["id"]
        stays = tickets.add_ticket(self.r, "S", actor="u", group=top, room="r", chat=chat, depends_on=[*gone, kept])["id"]
        artifacts.add_picture(self.r, "P", PNG, actor="u", group=low)
        art = artifacts.add_graph(self.r, "G", "diagram", "A", actor="u", group=top)["id"]
        with self.assertRaises(ValueError):
            tickets.delete_group(self.r, middle, move_to=top, contents=True)
        with self.assertRaises(KeyError):
            tickets.delete_group(self.r, "g-999", contents=True)
        version = tickets.version(self.r)
        self.assertEqual(tickets.delete_group(self.r, middle, contents=True), {
            "id": middle, "moved": 0, "deleted": {"groups": 2, "tickets": 2, "chats": 1, "artifacts": 1}})
        self.assertGreater(tickets.version(self.r), version)
        self.assertEqual([g["id"] for g in tickets.list_groups(self.r)], [top])
        self.assertEqual({t["id"] for t in tickets.list_tickets(self.r)}, {kept, stays})
        self.assertEqual(tickets.list_chats(self.r), [])
        self.assertEqual([a["id"] for a in artifacts.list_artifacts(self.r)], [art])
        ticket = tickets.get_ticket(self.r, stays)
        self.assertEqual((ticket["chat"], ticket["depends_on"]), ("", [kept]))
        self.assertLessEqual({"chat", "depends_on"}, {a.get("field") for a in ticket["activity"]})
        self.assertEqual([k for k in self.r.scan_iter("*") if ":messages:" in str(k) or ":picture:" in str(k)], [])


class TestArtifacts(FakeRedisCase):
    def test_graphs(self):
        gid = tickets.add_group(self.r, "G", description="d")["id"]
        version = tickets.version(self.r)
        art = artifacts.add_graph(self.r, "Week", "bar", 'Day,Open,Done\nMon,"1,200",2\nTue,,-3.5\n', actor="u", group=gid, room="r")
        self.assertGreater(tickets.version(self.r), version)
        self.assertEqual(art["graph"], {"heading": "Day", "labels": ["Mon", "Tue"], "series": [
            {"name": "Open", "values": [1200, None]}, {"name": "Done", "values": [2, -3.5]}]})
        self.assertEqual(tickets.list_groups(self.r)[0]["artifact_count"], 1)
        self.assertEqual(artifacts.update_artifact(self.r, art["id"], actor="u", kind="line")["kind"], "line")
        with self.assertRaises(ValueError):
            artifacts.update_artifact(self.r, art["id"], actor="u", kind="picture")
        flow = artifacts.update_artifact(self.r, art["id"], actor="u", kind="diagram", data="A -> B -> A: again\nC")
        self.assertEqual(flow["graph"], {"nodes": ["A", "B", "C"], "edges": [
            {"from": 0, "to": 1, "label": ""}, {"from": 1, "to": 0, "label": "again"}]})
        self.assertEqual([len(artifacts.list_artifacts(self.r, **f)) for f in ({}, {"group": gid}, {"room": "x"})], [1, 1, 0])
        with self.assertRaises(KeyError):
            artifacts.get_picture(self.r, art["id"])
        with self.assertRaises(KeyError):
            artifacts.add_graph(self.r, "G", "diagram", "A", actor="u", group="g-999")
        artifacts.delete_artifact(self.r, art["id"])
        with self.assertRaises(KeyError):
            artifacts.delete_artifact(self.r, art["id"])

    def test_tables(self):
        want = {"head": ["Option", "Notes"], "rows": [["A", "x, y"], ["B | C", ""]]}
        for data in ('Option,Notes\nA,"x, y"\nB | C\n', "Option\tNotes\nA\tx, y\nB | C\t",
                     "| Option | Notes |\n|:---|---:|\n| A | x, y |\n| B \\| C | |"):
            art = artifacts.add_graph(self.r, "T", "table", data, actor="u")
            self.assertEqual(art["graph"], want, data)
        with self.assertRaises(ValueError):
            artifacts.update_artifact(self.r, art["id"], actor="u", kind="bar")
        wide = ",".join("c" * (artifacts.MAX_COLUMNS + 1))
        for data in ("A,B", "A\n1,2", ",\n1,2", f"{wide}\n1", "| A |\n|---|"):
            with self.assertRaises(ValueError, msg=data):
                artifacts.add_graph(self.r, "T", "table", data, actor="u")

    def test_bad_graph_data_is_refused(self):
        wide = ",".join(f"s{i}" for i in range(artifacts.MAX_SERIES + 1))
        for kind, data in (("bar", ""), ("bar", "Day,N"), ("bar", "Day\nMon"), ("bar", "Day,N\nMon,x"), ("bar", "Day,N\nMon,nan"),
                           ("bar", "Day,N\nMon,1,2"), ("line", "Day,N\nMon,"), ("line", f"Day,{wide}\nMon,1"),
                           ("line", "Day,N\n" + "a,1\n" * (artifacts.MAX_ROWS + 1)), ("diagram", "A ->"), ("diagram", " \n"),
                           ("diagram", "\n".join(f"n{i}" for i in range(artifacts.MAX_NODES + 1))), ("pie", "Day,N\nMon,1")):
            with self.assertRaises(ValueError, msg=(kind, data[:30])):
                artifacts.add_graph(self.r, "G", kind, data, actor="u")
        self.assertEqual(artifacts.list_artifacts(self.r), [])

    def test_pictures(self):
        for raw, kind in ((PNG, "png"), (b"\xff\xd8\xff\xe0", "jpeg"), (b"GIF89a..", "gif"), (b"RIFF1234WEBPVP8 ", "webp")):
            art = artifacts.add_picture(self.r, "P", raw, actor="u")
            self.assertEqual((art["type"], art["size"]), (f"image/{kind}", len(raw)))
            self.assertEqual(artifacts.get_picture(self.r, art["id"]), (f"image/{kind}", raw))
        for bad in (b"<svg xmlns='http://www.w3.org/2000/svg'/>", b"", "not base64!", None,
                    PNG + b"\0" * artifacts.MAX_PICTURE_BYTES):
            with self.assertRaises(ValueError):
                artifacts.add_picture(self.r, "P", bad, actor="u")
        self.assertEqual(artifacts.update_artifact(self.r, art["id"], actor="u", caption="c")["caption"], "c")
        with self.assertRaises(ValueError):
            artifacts.update_artifact(self.r, art["id"], actor="u", data="A,B\nx,1")
        artifacts.delete_artifact(self.r, art["id"])
        self.assertIsNone(self.r.get(artifacts.k_picture(art["id"])))


if __name__ == "__main__":
    unittest.main()
