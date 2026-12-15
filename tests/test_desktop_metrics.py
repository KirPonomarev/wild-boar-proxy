# SPDX-FileCopyrightText: 2026 Kirill Ponomarev
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Native chart acceptance tests with isolated roots and fake provider responses."""
from __future__ import annotations

import json
from pathlib import Path
import tempfile
from threading import Event, Thread
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import uuid

from tests import test_custom_workspace, test_desktop_team as fixture
from tests.test_custom_providers import command
from tests.test_desktop_direct import message
from wild_boar_proxy import custom_providers, desktop_metrics, desktop_responses, web_workflow_control as control
from wild_boar_proxy.workflow_companion import CompanionError


def totals(metrics, hours=48):
    return [sum(row[column] for row in metrics.snapshot(hours)["bins"]) for column in range(1, 5)]


class HistoryTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.now = self.enterContext(patch.object(desktop_metrics, "time", return_value=1_800_000_001))
        self.clock = self.enterContext(patch.object(desktop_metrics, "monotonic", return_value=100.0))
        self.metrics = desktop_metrics.DesktopMetrics(self.root)
        self.store = self.root / "custom-desktop" / "metrics"

    def record(self, latency):
        call = self.metrics.turn(Event())
        call.begin("internal-dispatch-id")
        call.response(200, latency)
        call.verified("internal-dispatch-id")
        call.close()  # Even repeated cleanup must be idempotent.

    def test_idle_controller_no_storage_and_four_utc_grids(self):
        self.assertFalse(self.metrics.snapshot(6)["available"])
        self.metrics.select("separate")
        for hours, step, count in [(6, 2, 180), (12, 5, 144), (24, 10, 144), (48, 15, 192)]:
            data = self.metrics.snapshot(hours)
            self.assertTrue(data["available"])
            self.assertTrue(data["persistent"])
            self.assertEqual((data["step"], data["lastAt"], data["lastState"]), (step, 0, ""))
            start = 1_800_000_000 - (count - 1) * step * 60
            self.assertEqual(data["bins"], [[start + i * step * 60, 0, 0, 0, 0] for i in range(count)])
            self.assertLess(len(json.dumps(data)), 16_384)
        for invalid in [True, 6.0, 0, 100000]:
            with self.assertRaises(ValueError):
                self.metrics.snapshot(invalid)
        self.assertFalse(self.store.exists())

    def test_completion_bucket_sleep_expiry_and_private_restart(self):
        self.metrics.select("profile-name")
        measured = self.metrics.turn(Event())
        measured.begin("internal-dispatch-id")
        self.now.return_value += 119
        self.clock.return_value += 1.25
        self.assertEqual(self.metrics.snapshot(6)["waitingMs"], 1250)
        self.assertFalse(self.store.exists())
        measured.response(200, 1250)
        measured.verified("internal-dispatch-id")
        self.assertEqual(self.metrics.snapshot(6)["bins"][-2:], [
            [1_800_000_000, 0, 0, 0, 0], [1_800_000_120, 1, 0, 0, 1250]])
        path, = self.store.iterdir()
        self.assertEqual((self.store.stat().st_mode & 0o777, path.stat().st_mode & 0o777), (0o700, 0o600))
        self.assertNotIn("profile-name", str(path) + path.read_text())
        self.assertNotIn("internal-dispatch-id", path.read_text())
        self.now.return_value += 6 * 3600
        self.assertEqual(totals(self.metrics, 6), [0] * 4)
        self.assertEqual(totals(self.metrics, 12), [1, 0, 0, 1250])
        self.now.return_value += 42 * 3600
        self.assertEqual(totals(self.metrics), [0] * 4)
        self.assertEqual(self.metrics.snapshot(48)["lastState"], "")
        self.metrics.select("")
        self.metrics.select("profile-name")
        self.assertEqual(json.loads(path.read_text())["minutes"], [])
        self.record(750)
        self.assertEqual(len(json.loads(path.read_text())["minutes"]), 1)
        restarted = desktop_metrics.DesktopMetrics(self.root)
        restarted.select("profile-name")
        self.assertEqual(totals(restarted), [1, 0, 0, 750])
        self.assertEqual(restarted.snapshot(12)["lastAt"], self.now.return_value)

    def test_switch_drops_stale_worker_even_after_reselecting_original_profile(self):
        self.metrics.select("one")
        self.record(100)
        worker = self.metrics.turn(Event())
        worker.begin("late")
        self.metrics.select("one")
        self.assertEqual(self.metrics.snapshot(48)["active"], 1)
        self.metrics.select("two")
        self.assertEqual(self.metrics.snapshot(48)["active"], 0)
        self.assertEqual(totals(self.metrics), [0] * 4)
        self.record(200)
        self.metrics.select("one")
        worker.response(200, 900)
        worker.verified("late")
        worker.begin("stale")
        worker.verified("stale")
        self.assertEqual(totals(self.metrics), [1, 0, 0, 100])
        self.metrics.select("")
        self.record(300)
        self.assertEqual(totals(self.metrics), [0] * 4)
        self.metrics.select("two")
        self.assertEqual(totals(self.metrics), [1, 0, 0, 200])

    def test_receipt_must_match_and_latency_stops_before_verification(self):
        self.metrics.select("one")
        call = self.metrics.turn(Event(), require_team=True)
        call.begin("first")
        call.response(200, 30)
        call.verified("wrong-id")
        call.delivered("first")
        call.close()
        call.begin("second")
        self.clock.return_value += 0.25
        call.response(200, None)
        self.clock.return_value += 10
        call.verified("second")
        self.assertEqual(totals(self.metrics), [0, 1, 0, 0])
        call.delivered("second")
        self.assertEqual(totals(self.metrics), [1, 1, 0, 250])

    def test_controller_reads_memory_even_during_private_write(self):
        self.metrics.select("one")
        writing, release = Event(), Event()

        def persist(*args):
            writing.set()
            release.wait(5)

        with patch.object(desktop_metrics, "write_record", side_effect=persist):
            worker = Thread(target=self.record, args=(110,))
            worker.start()
            try:
                self.assertTrue(writing.wait(2))
                with patch.object(desktop_metrics, "read_record") as read:
                    for hours in (6, 12, 24, 48):
                        self.assertEqual(totals(self.metrics, hours), [1, 0, 0, 110])
                    read.assert_not_called()
                self.assertTrue(worker.is_alive())
            finally:
                release.set()
                worker.join(2)
        self.assertFalse(worker.is_alive())

    def test_invalid_or_nonprivate_history_is_neither_used_nor_overwritten(self):
        self.metrics.select("one")
        self.record(50)
        path, = self.store.iterdir()
        self.metrics.select("")
        path.chmod(0o644)
        original = path.read_bytes()
        self.metrics.select("one")
        self.assertEqual(totals(self.metrics), [0] * 4)
        self.assertFalse(self.metrics.snapshot(12)["persistent"])
        self.record(60)
        self.assertEqual(path.read_bytes(), original)
        path.chmod(0o600)
        path.write_text('{"minutes": [[0]], "lastAt": 5, "lastState": "ok"}')
        self.metrics.select("")
        self.metrics.select("one")
        self.assertEqual(totals(self.metrics), [0] * 4)
        self.assertFalse(self.metrics.snapshot(12)["persistent"])
        self.record(70)
        self.assertEqual(json.loads(path.read_text())["minutes"], [[0]])


class CompletionTests(unittest.TestCase):
    def setUp(self):
        self.fx = fixture.TeamTests()
        self.addCleanup(self.fx.doCleanups)
        self.fx.setUp()
        self.enterContext(patch.object(desktop_metrics, "time", return_value=1_800_000_021))
        self.metrics = self.fx.providers.metrics
        self.metrics.select("isolated")

    def test_three_successes_and_two_errors_in_one_interval_after_restart(self):
        seen = []

        def send(**kwargs):
            seen.append(self.metrics.snapshot(48))
            n = len(seen)
            return SimpleNamespace(status_code=200 if n <= 3 else 503, latency_ms=n * 200,
                                   payload={"choices": [{"message": {"content": "private-reply"}}]})

        self.fx.network.side_effect = send
        for n in range(5):
            result = self.fx.team.request(fixture.ask(task=f"private-question {n}"))
            self.assertEqual(result["status"], "ok" if n < 3 else "blocked")
        self.assertEqual([x["active"] for x in seen], [1] * 5)
        self.assertEqual([sum(x["bins"][-1][1:3]) for x in seen], list(range(5)))
        self.assertEqual(self.fx.network.call_count, 5)
        restarted = desktop_metrics.DesktopMetrics(self.fx.providers.root)
        restarted.select("isolated")
        for metrics in (self.metrics, restarted):
            sample = metrics.snapshot(48)
            self.assertEqual(sample["bins"][-1], [1_800_000_000, 3, 2, 0, 1200])
            self.assertEqual((sample["active"], sample["waitingMs"], sample["lastState"]), (0, 0, "error"))
            self.assertEqual(totals(metrics), [3, 2, 0, 1200])
        path, = (self.fx.providers.root / "custom-desktop/metrics").iterdir()
        for value in ("private-question", "private-reply", "only-in-fixture", "deepseek", "isolated"):
            self.assertNotIn(value, str(sample) + path.read_text())

    def test_direct_followup_and_explicit_ask_once_each_no_replay(self):
        turns = desktop_responses.DirectTurns(self.fx.make("api_only", {"DIP": "free"}))
        thread = str(uuid.uuid4())
        meta = {"turn_id": str(uuid.uuid4()), "model": "deepseek-flash", "request_kind": "turn",
                "agent_name": "/root", "thread_id": thread}
        body = {"input": [message("Question one")], "model": meta["model"], "stream": True}
        self.fx.network.return_value.latency_ms = 80
        self.assertEqual(turns.send(body, meta, thread), "323")
        with self.assertRaises(CompanionError):
            turns.send(body, meta, thread)
        body["input"] += [message("323", "assistant"), message("Question two")]
        meta["turn_id"] = str(uuid.uuid4())
        self.assertEqual(turns.send(body, meta, thread), "323")
        self.assertEqual(self.fx.team.request(fixture.ask())["status"], "ok")
        self.assertEqual(self.fx.team.request(fixture.ask())["machine_error_code"], "WBP_DESKTOP_DUPLICATE")
        self.assertEqual(self.fx.network.call_count, 3)
        self.assertEqual(totals(self.metrics), [3, 0, 0, 240])

    def test_incomplete_private_timeout_transport_and_cancel_never_count_as_success(self):
        def stop(**kwargs):
            kwargs["cancel_event"].set()
            raise InterruptedError

        self.fx.network.return_value.latency_ms = 900
        for i, effect in enumerate((None, None, TimeoutError(), OSError(), stop)):
            self.fx.network.side_effect = effect
            choice = self.fx.network.return_value.payload["choices"][0]
            choice["finish_reason"] = "length" if i == 0 else "stop"
            choice["message"]["content"] = "cat /Users/someone/private"
            result = self.fx.team.request(fixture.ask(task=f"run {i}"))
            self.assertEqual(result["status"], "blocked")
        self.assertEqual(self.fx.network.call_count, 5)
        self.assertEqual(totals(self.metrics), [0, 4, 1, 0])
        self.assertEqual(self.metrics.snapshot(6)["lastState"], "cancel")
        path, = (self.fx.providers.root / "custom-desktop/metrics").iterdir()
        self.assertEqual(json.loads(path.read_text())["minutes"][0][1:], [0, 1, 1, 0, 2, 1, 0])

    def test_blocked_unrelated_and_pre_transport_actions_leave_no_history(self):
        team = self.fx.team
        for intent in (fixture.ask("Unknown"), {"op": "catalogue"}, {"op": "team"}, fixture.ask(task="")):
            team.request(intent)
        self.fx.make("chatgpt_only", {"Codex": ""}).request(fixture.ask())
        with patch("wild_boar_proxy.external_models.validate._provider_headers", side_effect=ValueError):
            self.assertEqual(team.request(fixture.ask())["status"], "blocked")
        self.fx.network.assert_not_called()
        result = control.run_chat_turn(self.fx.client.state, team.registry, "DIP", "outside native", "")
        self.assertEqual(result["status"], "ok")
        self.fx.network.assert_called_once()
        self.assertEqual(totals(self.metrics), [0] * 4)
        self.assertFalse((self.fx.providers.root / "custom-desktop/metrics").exists())

    def test_statistics_write_failure_cannot_change_reply_or_repeat_dispatch(self):
        self.fx.network.return_value.latency_ms = 90
        with patch.object(desktop_metrics, "write_record", side_effect=OSError):
            reply = self.fx.team.request(fixture.ask())
        self.assertEqual(reply["value"]["reply"], "323")
        self.fx.network.assert_called_once()
        self.assertEqual(totals(self.metrics), [1, 0, 0, 90])
        self.assertFalse(self.metrics.snapshot(24)["persistent"])
        self.fx.team.request(fixture.ask(task="Another question"))
        self.assertTrue(self.metrics.snapshot(24)["persistent"])
        restarted = desktop_metrics.DesktopMetrics(self.fx.providers.root)
        restarted.select("isolated")
        self.assertEqual(totals(restarted), [2, 0, 0, 180])

    def test_catalogue_and_local_cli_are_excluded_even_inside_native_turn(self):
        providers = self.fx.providers
        registry, _ = custom_providers._configuration([command("kimi", "Check")], 1, "fixture")
        with (providers.native_turn(Event()),
              patch.object(custom_providers, "_catalogue_rows", return_value=[{"id": "test-model"}]),
              patch.object(providers, "dispatch_cli", return_value={"status": "ok"}) as cli):
            self.assertEqual(providers.discover("deepseek", "Global", ""), ["test-model"])
            control.run_chat_turn(self.fx.client.state, registry, "Check", "question", "")
            cli.assert_called_once()
        self.fx.network.assert_not_called()
        self.assertEqual(totals(self.metrics), [0] * 4)

    def test_failure_to_finish_measurement_cannot_change_delivery(self):
        with patch.object(self.metrics, "_finish", side_effect=OSError):
            reply = self.fx.team.request(fixture.ask())
        self.assertEqual(reply["value"]["reply"], "323")
        self.fx.network.assert_called_once()
        self.assertEqual(self.metrics.snapshot(6)["active"], 0)
        self.assertEqual(totals(self.metrics), [0] * 4)

    def test_failure_to_begin_measurement_cannot_block_a_provider(self):
        with patch.object(self.metrics, "_start", side_effect=OSError):
            reply = self.fx.team.request(fixture.ask())
        self.assertEqual(reply["value"]["reply"], "323")
        self.fx.network.assert_called_once()
        self.assertEqual(totals(self.metrics), [0] * 4)


class ChainTests(unittest.TestCase):
    def test_one_native_turn_can_complete_multiple_distinct_api_steps(self):
        fx = test_custom_workspace.WorkspaceTests()
        self.addCleanup(fx.doCleanups)
        fx.setUp()
        fx.providers.metrics.select("isolated")
        fx.network.return_value.latency_ms = 150
        steps = [{"text": "first", "role": "developer", "alias": "DIP", "from": 0},
                 {"text": "next", "role": "reviewer", "alias": "DIP", "from": 1}]
        result = fx.workspace.handle({"action": "sequence", "thread": fx.start["chat"]["thread"],
                                      "revision": 0, "request": "b"*32, "steps": steps,
                                      "model": "", "effort": ""}, fx.notify)
        self.assertEqual(result["status"], "ok")
        self.assertEqual(fx.network.call_count, 2)
        self.assertEqual(totals(fx.providers.metrics), [2, 0, 0, 300])
