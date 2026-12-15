# SPDX-FileCopyrightText: 2026 Kirill Ponomarev
# SPDX-License-Identifier: AGPL-3.0-or-later
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import fcntl
import json
from pathlib import Path
import tempfile
from unittest import TestCase, mock

from wild_boar_proxy import custom_threads as threads
from wild_boar_proxy import thread_context_ledger as ledger
from wild_boar_proxy.workflow_companion import CompanionError


class ConversationTests(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.store = threads.Conversations(self.root, "first")
        self.sequence = 0

    def send(self, binding, text="next", policy="fresh", version=1):
        self.sequence += 1
        data = self.store.data()
        return self.store.prepare(thread=data["thread"], revision=data["revision"], text=text, binding=binding,
                                  policy=policy, binding_revision=version, request_id=f"{self.sequence:032x}")[0]

    def test_scoped_context_share_only_by_choice(self):
        self.assertEqual(self.send("A", "A-private"), "")
        self.store.record("A", "answer-one", binding="A", revision=1, native=True)
        self.assertEqual(self.send("B", "B-private", "continue"), "")
        self.store.record("B", "answer-two", binding="B", revision=1)
        self.assertEqual(self.send("A", "A-2", "continue", version=2), "")
        context = self.send("A", policy="continue")
        self.assertIn("A-private", context)
        self.assertIn("answer-one", context)
        self.assertNotIn("A-2", context)
        self.assertNotIn("B-private", context)
        self.assertIn("B-private", self.send("A", policy="shared"))
        self.assertEqual(self.send("A", policy="fresh"), "")

    def test_unanswered_turn_not_forwarded_even_in_shared_history(self):
        self.send("A", "not-sent")
        self.send("B", "sent")
        self.store.record("B", "completed", binding="B", revision=1)
        self.send("A", "cancelled")
        history = self.send("A", policy="shared")
        self.assertIn("completed", history)
        self.assertNotIn("not-sent", history)
        self.assertNotIn("cancelled", history)
        self.assertEqual(self.store.data()["messages"][0]["text"], "not-sent")

    def test_late_answer_rejected_after_another_writer_changed_the_visible_ledger(self):
        self.send("A")
        tab = threads.Conversations(self.root, "first")
        tab.select(self.store.thread)
        tab.record("B", "other", binding="B", revision=1)
        with self.assertRaises(CompanionError):
            self.store.record("A", "stale", binding="A", revision=1, expected_revision=1)
        self.assertEqual(self.store.data()["messages"][-1]["text"], "other")

    def test_private_json_and_assignments_are_never_saved_or_resent(self):
        self.send("A")
        for field in ("access_token", "refresh_token", "id_token", "client_secret", "private_key"):
            marker = "isolated-" + field + "-fixture"
            for value in (json.dumps({field: marker}), field.upper() + "=" + marker):
                with self.assertRaises(CompanionError):
                    self.send("A", text=value)
                row = self.store.record("A", value, binding="A", revision=1)
                self.assertNotIn(marker, row["text"])
                self.assertNotIn(marker, self.send("A", policy="shared"))
                for path in self.root.rglob("*.json"):
                    self.assertNotIn(marker, path.read_text())

    def test_fork_pins_visible_prefix_and_preserves_original(self):
        self.send("A", "first")
        item = self.store.record("A", "second", binding="A", revision=1, native=True)
        self.send("A", "third")
        original = self.store.data()
        branch = self.store.fork(self.store.thread, original["revision"], item["id"])
        self.assertNotEqual(original["thread"], branch["thread"])
        self.assertEqual([m["text"] for m in branch["messages"]], ["first", "second"])
        self.assertNotIn("third", self.send("A", policy="shared"))
        reopened = threads.Conversations(self.root, "first")
        self.assertEqual(len(reopened.list_threads()), 2)
        self.assertEqual(reopened.select(original["thread"])["messages"], original["messages"])
        other = threads.Conversations(self.root, "other")
        self.assertFalse(other.list_threads())
        with self.assertRaises(FileNotFoundError):
            other.select(original["thread"])
        with self.assertRaises(ValueError):
            reopened.select("../anything")
        self.store.update_summary(branch["thread"], title="Custom", archived=True)
        row = next(r for r in reopened.list_threads() if r["id"] == branch["thread"])
        self.assertEqual(row["title"], "Custom")
        self.assertTrue(row["archived"])

    def test_revision_and_idempotency_guard(self):
        request = dict(thread=self.store.thread, revision=0, policy="fresh", binding="A", text="test",
                       binding_revision=1, request_id="f" * 32)
        self.store.prepare(**request)
        for version in (0, 1):
            with self.assertRaises(CompanionError):
                self.store.prepare(**{**request, "revision": version})
        self.assertEqual(len(self.store.data()["messages"]), 1)

    def test_secrets_redacted_and_permissions(self):
        self.send("A")
        marker = "Bearer " + "x" * 34
        item = self.store.record("A", "answer " + marker, binding="A", revision=1)
        self.assertNotIn(marker, json.dumps(item))
        with self.assertRaises(CompanionError):
            self.send("A", text=marker)
        for path in self.root.rglob("*.json"):
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            self.assertNotIn(marker, path.read_text())

    def test_recover_first_message_after_interrupted_summary_without_exposing_partial_fork(self):
        with mock.patch.object(threads, "write_record", side_effect=OSError("interrupted")):
            with self.assertRaises(OSError):
                self.send("A", "first question")
        reopened = threads.Conversations(self.root, "first")
        self.assertEqual([row["id"] for row in reopened.list_threads()], [self.store.thread])
        chat = reopened.select(self.store.thread)
        self.assertEqual(chat["messages"][0]["text"], "first question")
        with mock.patch.object(threads, "write_record", side_effect=OSError("interrupted")):
            with self.assertRaises(OSError):
                reopened.fork(chat["thread"], chat["revision"], chat["messages"][0]["id"])
        self.assertEqual([row["id"] for row in reopened.list_threads()], [self.store.thread])

    def test_active_thread_drops_title_when_its_last_message_expires(self):
        self.send("A")
        home = self.store.root / self.store.thread
        self.store._active.ttl_seconds = 0
        data = self.store.data()
        self.assertEqual(data["messages"], [])
        self.assertEqual(data["threads"], [])
        self.assertFalse((home / "summary.json").exists())

    def test_expired_orphan_cleaned_on_listing(self):
        self.send("A")
        home = self.store.root / self.store.thread
        (home / "summary.json").unlink()
        with mock.patch.object(threads, "_TTL", 0):
            self.assertEqual(self.store.list_threads(), [])
        self.assertEqual(json.loads((home / ledger.LEDGER_FILE).read_bytes())["entries"], [])

    def test_stale_title_removed_under_ledger_lock_and_recovered_after_restart(self):
        self.send("A", "expired")
        home = self.store.root / self.store.thread
        old_unlink = Path.unlink
        checked = []
        def check_lock(path, *args, **kwargs):
            if path.name == "summary.json":
                with (home / "ledger.lock").open("rb") as handle:
                    with self.assertRaises(BlockingIOError):
                        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    checked.append(True)
            return old_unlink(path, *args, **kwargs)
        with mock.patch.object(Path, "unlink", new=check_lock):
            with mock.patch.object(self.store._active, "ttl_seconds", 0):
                self.store._snapshot()
        self.assertEqual(checked, [True])
        with mock.patch.object(threads, "write_record", side_effect=OSError("interrupted")):
            with self.assertRaises(OSError):
                self.send("A", "first after expiry")
        restored = threads.Conversations(self.root, "first")
        self.assertEqual(restored.list_threads()[0]["title"], "first after expiry")
        data = restored.select(self.store.thread)
        self.assertEqual(data["revision"], 2)
        self.assertEqual([row["text"] for row in data["messages"]], ["first after expiry"])

    def test_partial_expiry_keeps_renames_and_archive_but_replaces_automatic_title(self):
        for mode in ("auto", "manual", "legacy-auto", "legacy-manual"):
            with self.subTest(mode=mode):
                self.store = threads.Conversations(self.root, mode)
                self.send("A", "expired")
                self.send("A", "current")
                self.store.update_summary(self.store.thread, archived=True,
                                          title="pinned" if mode.endswith("manual") else None)
                home = self.store.root / self.store.thread
                summary = home / "summary.json"
                info = json.loads(summary.read_bytes())
                if mode.startswith("legacy"):
                    info.pop("title_until", None)
                elif mode == "auto":
                    info["title_until"] = 0
                summary.write_text(json.dumps(info))
                path = home / ledger.LEDGER_FILE
                doc = json.loads(path.read_bytes())
                doc["entries"][0]["observed_at_utc"] = (
                    datetime.now(timezone.utc) - timedelta(days=8)).isoformat()
                path.write_text(json.dumps(doc))
                restored = threads.Conversations(self.root, mode)
                row = restored.list_threads()[0]
                self.assertEqual(row["title"], "pinned" if mode.endswith("manual") else "current")
                self.assertTrue(row["archived"])
                self.assertEqual(len(restored.select(self.store.thread)["messages"]), 1)
                self.assertNotIn("expired", summary.read_text())

    def test_pruned_prefix_and_empty_generation_survive_reload(self):
        def reopen(ttl=None):
            return ledger.ThreadContextLedger(self.root, thread_id="one", max_entries=2, ttl_seconds=ttl)
        def add(log, i):
            log.append(entry_id=str(i), kind=ledger.ENTRY_USER_VISIBLE, source="user", content=str(i), context_digest="d")
        log = reopen()
        for i in range(4):
            add(log, i)
        self.assertEqual([e["revision"] for e in reopen().snapshot()["entries"]], [3, 4])
        self.assertEqual(reopen(0).snapshot()["entry_count"], 0)
        add(reopen(), 5)
        self.assertEqual([e["revision"] for e in reopen().snapshot()["entries"]], [5])
