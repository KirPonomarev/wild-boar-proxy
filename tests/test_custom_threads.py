# SPDX-FileCopyrightText: 2026 Kirill Ponomarev
# SPDX-License-Identifier: AGPL-3.0-or-later
from __future__ import annotations

import json
from pathlib import Path
import tempfile
from unittest import TestCase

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
