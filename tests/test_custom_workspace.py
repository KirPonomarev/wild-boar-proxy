# SPDX-FileCopyrightText: 2026 Kirill Ponomarev
# SPDX-License-Identifier: AGPL-3.0-or-later
from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
from unittest import TestCase, mock

from wild_boar_proxy import custom_workspace as native
from wild_boar_proxy import web_workflow_control as control
from wild_boar_proxy.external_models import credentials, http_client
from wild_boar_proxy.workflow_companion import WorkflowCompanion


def api_actor(alias="DIP"):
    return {"provider": "deepseek", "alias": alias, "transport": "api", "region": "Global", "model": "deepseek-flash",
            "workspace": "", "thinking": "off"}


class WorkspaceTests(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.temp = Path(tmp.name).resolve()
        root = self.temp / "local"
        root.mkdir(mode=0o700)
        managed = root / "managed"
        external = managed / "external-models"
        external.mkdir(parents=True, mode=0o700)
        self.enterContext(mock.patch.dict(os.environ, WBP_MANAGED_DIR=str(managed), WBP_EXTERNAL_MODELS_DIR=str(external)))
        self.providers = native.DesktopProviders(root, lambda: {})
        credentials.admit_native_credential(self.providers.paths, provider="deepseek", value="unit-value-only", replace=False)
        self.providers.save([api_actor()], 0)
        self.state = control.WorkflowControlState(adapter=self.providers, registry_loader=self.providers.registry,
                                                   live_dispatch_authorized=True, lease_root=managed / "lease")
        self.network = self.enterContext(mock.patch.object(http_client, "request_json"))
        self.respond("final answer")
        self.base = WorkflowCompanion(root / "test-profile", "Separate", "1" * 64, {})
        self.base.custom = True
        self.workspace = native.Workspace(self.base, self.state, "api_only", {"DIP": "developer"})
        self.addCleanup(self.workspace.close)
        self.start = self.workspace.open()
        self.notify = mock.Mock()

    def respond(self, reply):
        self.network.return_value = SimpleNamespace(status_code=200, payload={"choices": [{"message": {"content": reply}}]})

    def submit(self, **overrides):
        data = self.workspace.conversations.data()
        payload = {"action": "send", "alias": "DIP", "text": "first", "choices": {"DIP": "developer"}, "coding": False,
                   "targets": [], "thread": data["thread"], "revision": data["revision"], "request": "0"*32,
                   "policy": "fresh", "model": "", "effort": "", "attachments": []}
        return self.workspace.handle({**payload, **overrides}, self.notify)

    def test_native_paths_are_private_and_replay_stops(self):
        self.assertNotIn("unit-value-only", json.dumps(self.start))
        self.assertNotIn(self.workspace.opened["session"], json.dumps(self.start))
        for overrides in ({"path": "/other"}, {"session": "external"}, {"alias": "Other"},
                          {"targets": ["DIP"]}, {"choices": {"DIP": "unknown"}}, {"text": "Agent 3: hello"}):
            self.assertEqual(self.submit(**overrides)["status"], "blocked")
        self.network.assert_not_called()
        result = self.submit()
        self.assertEqual(result["status"], "ok", result.get("machine_error_code"))
        self.assertEqual([r["text"] for r in result["chat"]["messages"]], ["first", "final answer"])
        self.assertEqual(self.notify.call_count, 2)
        self.assertEqual(self.submit()["status"], "blocked")
        self.network.assert_called_once()
        self.workspace.engine.close()
        result = self.submit(request="1"*32, policy="continue", choices={"DIP": {"custom": "Second role"}})
        self.assertEqual(result["status"], "ok")
        prompt = self.network.call_args.kwargs["payload"]["messages"][0]["content"]
        self.assertIn("Second role", prompt)
        self.assertIn("final answer", prompt)
        self.assertEqual(self.network.call_count, 2)

    def test_key_uses_its_own_channel(self):
        reader, writer = os.pipe()
        self.addCleanup(os.close, reader)
        self.addCleanup(os.close, writer)
        self.workspace.secure_fd = reader
        value = b"unit-example-other"
        os.write(writer, value)
        data = {"action": "storeKey", "provider": "kimi", "size": len(value), "replace": False}
        rejected = self.workspace.handle({**data, "value": "wrong-channel"}, self.notify)
        self.assertEqual(rejected["status"], "blocked")
        result = self.workspace.handle(data, self.notify)
        self.assertEqual(result["status"], "ok", result.get("machine_error_code"))
        self.assertNotIn(value.decode(), json.dumps(result))
        self.assertTrue(self.providers.has_key("kimi"))
        self.assertNotIn(value.decode(), self.providers.path.read_text())
        self.network.assert_not_called()

    def test_save_reload_and_run_explicit_sequence(self):
        steps = [{"text": "draft", "role": "developer", "alias": "DIP", "from": 0},
                 {"text": "review", "role": {"custom": "check"}, "alias": "DIP", "from": 1}]
        saved = self.workspace.handle({"action": "saveSequence", "name": "local", "steps": steps}, self.notify)
        self.assertEqual(saved["sequences"]["local"], steps)
        intent = {"action": "sequence", "thread": self.start["chat"]["thread"], "revision": 0,
                  "request": "a"*32, "steps": steps, "model": "", "effort": ""}
        result = self.workspace.handle(intent, self.notify)
        self.assertEqual(result["status"], "ok", result.get("machine_error_code"))
        self.assertEqual(len(result["chat"]["messages"]), 4)
        self.assertEqual(self.network.call_count, 2)
        self.assertIn("final answer", self.network.call_args.kwargs["payload"]["messages"][0]["content"])
        self.assertEqual(self.workspace.handle(intent, self.notify)["status"], "blocked")
        self.assertEqual(self.network.call_count, 2)
        deleted = self.workspace.handle({"action": "removeSequence", "name": "local"}, self.notify)
        self.assertEqual(deleted["sequences"], {})

    def test_rebinding_changes_the_actor_without_fallback(self):
        result = self.workspace.handle({"action": "saveSlots", "slots": [api_actor("Reader")],
                                        "revision": 1}, self.notify)
        self.assertEqual(result["setup"]["actors"][0]["alias"], "Reader")
        self.assertEqual(self.submit()["status"], "blocked")
        self.network.assert_not_called()

    def test_code_mode_must_bind_visible_attachments_and_never_auto_applies(self):
        path = self.temp / "demo"
        (path / ".git").mkdir(parents=True)
        (path / ".git/HEAD").write_text("ref: refs/heads/example\n")
        target = path / "example.py"
        target.write_text("x = 0\n")
        for request in ({"action": "project", "path": str(path)}, {"action": "attach", "files": ["example.py"]}):
            self.assertEqual(self.workspace.handle(request, self.notify)["status"], "ok")
        self.assertEqual(self.submit(coding=True)["status"], "blocked")
        self.respond(json.dumps({"summary": "fix", "changes": [
            {"operation": "replace", "path": "example.py", "before": "x = 0", "after": "x = 42"}]}))
        result = self.submit(coding=True, attachments=["example.py"])
        self.assertEqual(result["status"], "ok", result.get("machine_error_code"))
        self.assertIn("+x = 42", result["project"]["diff"])
        self.assertEqual(target.read_text(), "x = 0\n")
        self.assertEqual(self.workspace.handle({"action": "openThread", "id": ""}, self.notify)["status"], "blocked")
        applied = self.workspace.handle({"action": "apply", "change": result["project"]["change"]}, self.notify)
        self.assertTrue(applied["project"]["undo"])
        self.assertEqual(target.read_text(), "x = 42\n")
