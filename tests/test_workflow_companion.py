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
from wild_boar_proxy import actor_registry, web_workflow_control as control
from wild_boar_proxy.custom_agent_bindings import default_agent_bindings
from wild_boar_proxy.deepseek_route_profile import build_deepseek_route_definition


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

    def chat_state(self):
        route = build_deepseek_route_definition(enabled=True)
        document = actor_registry.build_actor_registry_document(
            default_agent_bindings(primary_model_id="gpt-5.5", api_route_id=route["route_id"]),
            route_records=[route],
        )
        return control.WorkflowControlState(
            registry_document=document, adapter=mock.Mock(), live_dispatch_authorized=True,
        )

    def start(self, state=None):
        instance = self.bind()
        with (mock.patch.object(companion, "EXECUTABLE", self.profile / "installation_id"),
              mock.patch.object(companion.subprocess, "run", return_value=mock.Mock(returncode=0)),
              mock.patch.object(companion, "_Channel", return_value=self.rpc)):
            result = instance.open_chat(state, "chatgpt_plus_api") if state else instance.open()
        return instance, result

    def test_api_only_binds_registry_without_opening_codex(self):
        state = self.chat_state()
        instance = self.bind()
        with mock.patch.object(instance, "_launch") as launch, mock.patch.object(control, "run_chat_turn") as dispatch:
            for mode in ("unknown", None, {}):
                self.assertEqual(instance.open_chat(state, mode)["machine_error_code"], "WBP_CHAT_MODE")
            state.live_dispatch_authorized = False
            for mode in ("api_only", "chatgpt_plus_api"):
                self.assertEqual(instance.open_chat(state, mode)["machine_error_code"], "WBP_CHAT_MODE_UNAVAILABLE")
            state.live_dispatch_authorized = True
            result = instance.open_chat(state, "api_only")
            self.assertFalse(result["profile_bound"])
            self.assertEqual([a["alias"] for a in result["actors"]], ["DIP"])
            sid = result["session"]
            for alias, text in (("Codex", "test"), ("DIP", "DIPP: test"), ("DIP", "Codex: message"),
                                ("DIP", "DIP:  "), ("DIP", []), ("", "test")):
                self.assertEqual(instance.message(state, sid, alias, text, "")["status"], "blocked")
            self.assertEqual(instance.ask(sid, "test", "")["status"], "blocked")
            dispatch.assert_not_called()
            dispatch.return_value = {"status": "ok", "output_text": "answer", "live_provider_proven": True}
            result = instance.message(state, sid, "DIP", "agent 2: question", "independent check")
            self.assertEqual(result["alias"], "DIP")
            dispatch.assert_called_once_with(state, state.registry_document(), "DIP", "question", "independent check")
            state.registry_document()["slot_bindings"][1]["aliases"].append("Other")
            changed = instance.message(state, sid, "DIP", "question", "")
            self.assertEqual(changed["machine_error_code"], "WBP_CHAT_REGISTRY_CHANGED")
            self.assertEqual(instance.message(state, sid, "DIP", "question", "")["machine_error_code"],
                             "WBP_COMPANION_EXPIRED")
            dispatch.assert_called_once()
            launch.assert_not_called()

    def test_mixed_chat_no_relay_new_context_after_role_change_and_identity_recheck(self):
        state = self.chat_state()
        instance, result = self.start(state)
        self.assertTrue(result["profile_bound"])
        sid = result["session"]
        self.rpc.receive.side_effect = [
            {"method": "item/completed", "params": {"threadId": "test-thread", "turnId": "test-turn",
             "item": {"type": "agentMessage", "phase": "final_answer", "text": "answer"}}},
            {"method": "turn/completed", "params": {"threadId": "test-thread",
             "turn": {"id": "test-turn", "status": "completed"}}},
        ] * 3
        with mock.patch.object(control, "run_chat_turn") as dispatch:
            self.assertEqual(instance.message(state, sid, "Codex", "DIP: wrong", "")["status"], "blocked")
            for role in ("orchestrator", "orchestrator", "reviewer"):
                answer = instance.message(state, sid, "Codex", "Codex: test", role)
                self.assertEqual(answer["output_text"], "answer")
                self.assertEqual(self.rpc.request.call_args.kwargs["input"][0]["text"],
                                 f"Роль для этого сообщения. {role}\n\ntest")
            self.account["account"]["planType"] = "plus"
            self.assertEqual(instance.message(state, sid, "Codex", "test", "scanner")["machine_error_code"],
                             "WBP_COMPANION_ACCOUNT")
            dispatch.assert_not_called()
        methods = [call.args[0] for call in self.rpc.request.call_args_list]
        self.assertEqual(methods.count("thread/start"), 2)
        self.assertEqual(methods.count("turn/start"), 3)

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
