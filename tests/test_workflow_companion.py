# SPDX-FileCopyrightText: 2026 Kirill Ponomarev
# SPDX-License-Identifier: AGPL-3.0-or-later

import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from wild_boar_proxy import workflow_companion as companion


class WorkflowCompanionTest(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.scope = self.root / "separate"
        self.scope.mkdir(mode=0o700)
        (self.scope / "runtime").mkdir(mode=0o700)
        self.profile = self.scope / "codex-home"
        self.profile.mkdir(mode=0o700)
        self.login = self.profile / "auth.json"
        for name in ("auth.json", "auth.json.lock", "auth.lock", "installation_id", "config.toml"):
            path = self.profile / name
            path.write_text("[mcp_servers.node_repl]\n" if name == "config.toml" else "test")
            path.chmod(0o600)
        stamp = self.login.stat()
        self.binding = {
            "profile_directory": self.scope.name, "label": "Separate Free",
            "account_sha256": hashlib.sha256(b"approved").hexdigest(),
            "sign_in": {name: getattr(stamp, name) for name in ("st_ino", "st_size", "st_mtime_ns")},
        }
        self.path = self.root / companion.COMPANION_CONFIG
        self.account = {"account": {"type": "chatgpt", "planType": "free"}, "userId": "approved"}
        self.rpc = mock.Mock()
        self.rpc.request.side_effect = lambda method, **kwargs: {
            "initialize": {},
            "account/read": self.account,
            "thread/start": {"thread": {"id": "test-thread"}, "sandbox": {"type": "readOnly"},
                             "approvalPolicy": "never", "modelProvider": "openai", "model": "test"},
            "turn/start": {"turn": {"id": "test-turn"}},
        }[method]

    def bind(self, **fields):
        self.path.write_text(json.dumps({**self.binding, **fields}))
        self.path.chmod(0o600)
        instance = companion.load_workflow_companion(self.root)
        self.addCleanup(instance.close)
        return instance

    def start(self):
        instance = self.bind()
        with (mock.patch.object(companion, "EXECUTABLE", self.profile / "installation_id"),
              mock.patch.object(companion.subprocess, "run", return_value=mock.Mock(returncode=0)),
              mock.patch.object(companion, "_Channel", return_value=self.rpc)):
            result = instance.open()
        return instance, result

    def test_owner_binding_only(self):
        self.assertIsNone(companion.load_workflow_companion(self.root))
        for directory in ("../primary", "profile", "managed", "home", "/primary"):
            with self.subTest(directory=directory), self.assertRaises(ValueError):
                self.bind(profile_directory=directory)
        for kwargs in ({"sign_in": {}}, {"account_sha256": None}, {"executable": "/tmp/program"}):
            with self.assertRaises(ValueError):
                self.bind(**kwargs)
        self.bind()
        self.path.chmod(0o644)
        with self.assertRaises(ValueError):
            companion.load_workflow_companion(self.root)

    def test_rejects_replaced_sign_in_config_and_link_before_launch(self):
        instance = self.bind()
        with mock.patch.object(companion.subprocess, "run") as verify:
            self.login.write_text("changed")
            self.assertEqual(instance.open()["machine_error_code"], "WBP_COMPANION_PROFILE_UNAVAILABLE")
            self.login.unlink()
            self.login.symlink_to(self.profile / "auth.lock")
            self.assertEqual(instance.open()["status"], "blocked")
            self.scope.rename(self.root / "renamed")
            self.scope.symlink_to(self.root / "renamed", target_is_directory=True)
            self.assertEqual(instance.open()["status"], "blocked")
            verify.assert_not_called()

    def test_unexpected_provider_configuration_blocked(self):
        (self.profile / "config.toml").write_text('model_provider="unexpected"\n[mcp_servers.node_repl]\n')
        self.assertEqual(self.bind().open()["machine_error_code"], "WBP_COMPANION_PROFILE_UNAVAILABLE")

    def test_blocks_wrong_plan_and_another_free_account_before_creating_thread(self):
        for plan, user in (("plus", "approved"), ("free", "other"), ("free", None)):
            self.account["account"]["planType"] = plan
            self.account["userId"] = user
            _, result = self.start()
            self.assertEqual(result["machine_error_code"], "WBP_COMPANION_ACCOUNT")
            self.assertFalse(any(c.args[0] == "thread/start" for c in self.rpc.request.call_args_list))

    def test_changed_account_cannot_receive_message(self):
        instance, result = self.start()
        self.account["userId"] = "different"
        self.assertEqual(instance.ask(result["session"], "question", "")["machine_error_code"], "WBP_COMPANION_ACCOUNT")
        self.rpc.close.assert_called_once()
        self.assertFalse(any(c.args[0] == "turn/start" for c in self.rpc.request.call_args_list))

    def test_only_final_answer_for_bound_turn_and_selected_role(self):
        instance, result = self.start()
        self.assertEqual(set(result), {"session", "status", "machine_error_code", "profile_bound", "label", "model"})
        sid = result["session"]
        for invalid in (("stale", "question", ""), (sid, "DIP: question", ""), (sid, " ", ""), (sid, "text", {})):
            self.assertEqual(instance.ask(*invalid)["status"], "blocked")
        def item(thread, turn, phase, text):
            return {"method": "item/completed", "params": {"threadId": thread, "turnId": turn,
                    "item": {"type": "agentMessage", "phase": phase, "text": text}}}
        self.rpc.receive.side_effect = [
            item("test-thread", "test-turn", "final_answer", "answer"),
            item("test-thread", "test-turn", "commentary", "internal"),
            item("other", "test-turn", "final_answer", "wrong thread"),
            item("test-thread", "other", "final_answer", "wrong turn"),
            {"method": "turn/completed", "params": {"threadId": "test-thread",
             "turn": {"id": "test-turn", "status": "completed"}}},
        ]
        response = instance.ask(sid, "question", "reviewer")
        self.assertEqual(response, {"output_text": "answer", "status": "ok", "machine_error_code": "OK"})
        turn = self.rpc.request.call_args.kwargs
        self.assertEqual(turn["threadId"], "test-thread")
        self.assertIn("reviewer", turn["input"][0]["text"])
        instance.close("other")
        self.rpc.close.assert_not_called()
        instance.close(sid)
        self.rpc.close.assert_called_once()
        self.assertEqual(instance.ask(sid, "test", "")["machine_error_code"], "WBP_COMPANION_EXPIRED")
        self.assertFalse(list((self.scope / "runtime").iterdir()))

    def test_no_inherited_credentials_or_gui_launch(self):
        with mock.patch.dict(os.environ, {"OPENAI_API_KEY": "test", "CODEX_HOME": "/unrelated"}), \
                mock.patch.object(companion.subprocess, "Popen") as start:
            companion._Channel(self.profile, self.scope / "runtime")
        args, kwargs = start.call_args
        self.assertEqual(args[0][0], "/usr/bin/sandbox-exec")
        self.assertIn(str(companion.EXECUTABLE), args[0])
        self.assertIn("stdio://", args[0])
        self.assertNotIn("OPENAI_API_KEY", kwargs["env"])
        self.assertEqual(kwargs["env"]["CODEX_HOME"], str(self.profile))
        self.assertNotEqual(kwargs["env"]["HOME"], str(Path.home()))
        self.assertIn("(deny default)", companion._SANDBOX)
        self.assertNotIn("securityd", companion._SANDBOX)

    def test_failed_turn_omits_raw_error_and_cleans_up(self):
        instance, result = self.start()
        self.rpc.receive.side_effect = TimeoutError("private message")
        answer = instance.ask(result["session"], "question", "")
        self.assertEqual(answer["machine_error_code"], "WBP_COMPANION_TIMEOUT")
        self.assertNotIn("private message", str(answer))
        self.rpc.close.assert_called_once()
