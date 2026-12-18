# SPDX-FileCopyrightText: 2026 Kirill Ponomarev
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The chart is a profile-bound read, never a workflow action."""
import io
import json
import shlex
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from tests import test_desktop_team as fixtures
from wild_boar_proxy import custom_client
from wild_boar_proxy.native_launcher import Launcher, serve


class NativeMetricsTests(unittest.TestCase):
    def setUp(self):
        c = self.case = fixtures.TeamTests()
        self.addCleanup(c.doCleanups)
        c.setUp()
        c.engine.custom = True
        self.client = c.client
        self.team = c.make(choices={"Codex": "orchestrator", "DIP": "free"})
        self.launcher = Launcher(c.client, c.window(self.team))
        self.handle = self.launcher.handle
        status = self.handle({"action": "status"})
        self.assertEqual(status["status"], "ok")
        self.read = dict(action="metrics", hours=48, revision=status["revision"])

    def test_graph_never_refreshes_launch_or_consumes_recovery(self):
        self.launcher.recovery = recovery = object()
        with patch.object(self.client, "_launch_snapshot", side_effect=AssertionError("unexpected status")):
            for hours, size in [(6, 180), (12, 144), (24, 144), (48, 192)]:
                result = self.handle(dict(self.read, hours=hours))
                self.assertEqual(result["machine_error_code"], "OK")
                self.assertEqual(len(result["metrics"]["bins"]), size)
                self.assertLess(len(json.dumps(result)), 16000)
                self.assertNotIn(self.launcher.metric_scope, str(result))
                self.assertFalse(result["metrics"]["directCodex"])
            for change in ({"hours": 3}, {"hours": True}, {"hours": 6.0}, {"hours": "6"},
                           {"revision": "old"}, {"profile": "other"}):
                result = self.handle(dict(self.read, **change))
                self.assertNotIn("metrics", result)
                self.assertNotEqual(result["status"], "ok")
        self.assertIs(self.launcher.recovery, recovery)
        self.case.network.assert_not_called()

    def test_poll_after_dispatch_settings_pipe_and_profile_change(self):
        self.case.network.return_value.latency_ms = 246
        self.assertEqual(self.team.request(fixtures.ask())["status"], "ok")
        result = self.handle(self.read)["metrics"]
        self.assertEqual([sum(row[i] for row in result["bins"]) for i in range(1, 5)], [1, 0, 0, 246])
        self.assertNotIn("Вычисли", str(result))
        child = SimpleNamespace(stdout=io.BytesIO(b'{"metrics":6}\n{"graph":31}\n'), stdin=io.BytesIO())
        settings = Mock(mode="settings", secure_fd=-1)
        with patch.object(custom_client, "_stop"):
            self.client._serve_workspace(child, settings)
        settings.handle.assert_not_called()
        message = json.loads(child.stdin.getvalue())
        self.assertEqual((message["event"], message["data"]["hours"]), ("metrics", 6))
        self.assertEqual(sum(row[-1] for row in message["data"]["bins"]), 246)
        self.assertEqual(self.client.graph_options, 31)
        self.client.bind_metrics(SimpleNamespace(profile="another", account="other"))
        self.assertFalse(self.handle(self.read)["metrics"]["available"])
        self.assertFalse(any(row[1] for row in self.client.read_metrics(6)["bins"]))
        self.client.bind_metrics(None)
        self.assertNotIn("bins", self.client.read_metrics(48))
        self.case.network.assert_called_once()

    def test_transient_snapshot_error_is_not_a_launch_error(self):
        with patch.object(self.case.providers.metrics, "snapshot", side_effect=OSError):
            self.assertTrue(self.handle(self.read)["metrics"]["stale"])
        self.assertTrue(self.handle(self.read)["metrics"]["available"])
        self.client.codex_only = True
        self.assertTrue(self.handle(self.read)["metrics"]["directCodex"])
        self.case.network.assert_not_called()

    def test_old_graph_is_test_data_only(self):
        rows = json.loads(Path(__file__).with_name("fixtures").joinpath("graphite-reference.json").read_text())
        self.assertEqual(len(rows), len(self.handle(self.read)["metrics"]["bins"]))
        self.assertGreater(sum(row[-1] for row in rows), 0)
        self.assertNotIn("Example.json", custom_client.PANEL_RESOURCES)
        self.assertFalse(Path(custom_client.__file__).with_name("Graphite").joinpath("Example.json").exists())
        self.assertFalse(any(any(row[1:]) for row in self.handle(self.read)["metrics"]["bins"]))

def make_metrics_peer(path: Path):
    # The real native pipe opens this temporary, network-free controller.
    script = (f"import sys; sys.path.insert(0, {str(Path(__file__).resolve().parents[1])!r}); "
              "from tests.test_native_metrics import serve_fixture; serve_fixture()")
    path.write_text(f"#!/bin/sh\nexec {shlex.quote(sys.executable)} -BI -c {shlex.quote(script)}\n")
    path.chmod(0o700)


def serve_fixture():
    fixture = NativeMetricsTests()
    source, sink = sys.stdin.buffer, sys.stdout.buffer

    def serve_next(action):
        line = source.readline()
        assert json.loads(line)["action"] == action
        serve(fixture.launcher, io.BytesIO(line), sink)

    def send(**kwargs):
        n = fixture.case.network.call_count
        if n == 1:
            serve_next("metrics")  # in flight, before the mocked HTTP response
        return SimpleNamespace(status_code=200 if n <= 3 else 503, latency_ms=n * 200,
                               payload={"choices": [{"message": {"content": "323"}}]})

    try:
        fixture.setUp()
        fixture.case.network.side_effect = send
        serve_next("status")
        for i in range(5):
            result = fixture.team.request(fixtures.ask(task=f"fixture {i}"))
            assert result["status"] == ("ok" if i < 3 else "blocked")
        for _ in range(4):
            serve_next("metrics")
        assert fixture.case.network.call_count == 5
    finally:
        fixture.doCleanups()
