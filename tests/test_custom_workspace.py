# SPDX-FileCopyrightText: 2026 Kirill Ponomarev
# SPDX-License-Identifier: AGPL-3.0-or-later
from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile
from threading import Thread
from types import SimpleNamespace
from unittest import TestCase, mock

from wild_boar_proxy import custom_client, custom_workspace as native
from wild_boar_proxy.custom_local import write_record
from wild_boar_proxy import thread_context_ledger as ledger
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

    def alternate_profile(self):
        profile = "p-" + "a" * 32
        home = self.workspace.profiles.root / profile
        home.mkdir(mode=0o700)
        binding = {"label": "Second", "account_sha256": "2" * 64, "plan": "team",
                   "sign_in": {"st_ino": 123, "st_mtime_ns": 10, "st_size": 30}}
        write_record(home / "binding.json", binding)
        return profile

    def test_out_of_band_selection_never_reuses_an_existing_window_or_private_instruction(self):
        profile = self.alternate_profile()
        self.assertEqual(self.submit(choices={"DIP": {"custom": "local instruction"}})["status"], "ok")
        previous = self.workspace.storage
        write_record(self.workspace.profiles.selector, {"profile": profile})
        panel = custom_client.NativeClient(self.base, self.state)
        panel.workspace = self.workspace
        panel.process = mock.Mock()
        panel.process.poll.return_value = None
        panel.configuration = ("api_only", {"DIP": "developer"})
        with (mock.patch.object(WorkflowCompanion, "open_chat") as launch,
              mock.patch.object(panel, "_emit") as focus,
              mock.patch.object(self.providers, "save") as save):
            current = panel.desktop_metadata()["launch_revision"]
            for result in (
                self.submit(request="b"*32),
                self.workspace.handle({"action": "reconnect"}, self.notify),
                self.workspace.handle({"action": "saveSlots", "slots": [api_actor()], "revision": 1}, self.notify),
                panel.launch("api_only", {"DIP": "developer"}, launch_revision=current),
            ):
                self.assertEqual(result["machine_error_code"], "WBP_CUSTOM_PROFILE_CHANGED")
                self.assertNotIn("setup", result)
                self.assertNotIn("chat", result)
                self.assertNotIn("local instruction", json.dumps(result))
            launch.assert_not_called()
            focus.assert_not_called()
            save.assert_not_called()
        self.assertEqual(previous, self.workspace.storage)
        self.network.assert_called_once()

    def test_native_activation_starts_with_new_history_and_no_previous_file_or_role(self):
        profile = self.alternate_profile()
        original = self.workspace.owner
        first = self.submit(choices={"DIP": {"custom": "local instruction"}})["chat"]
        path = self.temp / "demo"
        path.mkdir()
        (path / "local.py").write_text("value = 1")
        self.workspace.project.select(str(path))
        self.workspace.project.attach(["local.py"])
        request = {"action": "activate", "profile": profile}
        with mock.patch.object(WorkflowCompanion, "open") as probe:
            self.assertEqual(self.workspace.handle(request, self.notify)["status"], "blocked")
            probe.assert_not_called()
            menu = self.workspace.handle({"action": "settings"}, self.notify)
            self.assertEqual(len(menu["profiles"]), 2)
            self.assertNotIn("account_sha256", json.dumps(menu))
            probe.return_value = {"status": "ok", "profile_bound": True, "plan": "team", "model": "x",
                                  "models": [{"id": "x"}]}
            result = self.workspace.handle(request, self.notify)
            self.assertEqual(result["status"], "ok")
            self.assertNotEqual(result["setup"]["teamRevision"], self.start["teamRevision"])
            self.assertFalse(result["setup"]["custom"])
            self.assertFalse(result["setup"]["project"])
            self.assertFalse(result["setup"]["chat"]["threads"])
            self.assertEqual(self.workspace.owner, profile)
            probe.return_value["plan"] = "free"
            self.assertEqual(self.workspace.handle({**request, "profile": original}, self.notify)["status"], "ok")
        self.assertEqual(self.workspace.conversations.select(first["thread"]), first)
        self.network.assert_called_once()

    def test_panel_revision_is_private_and_bound_to_selection_and_registry(self):
        panel = custom_client.NativeClient(self.base, self.state)
        view = panel.desktop_metadata()
        self.assertNotIn(self.base.account_sha256, json.dumps(view))
        self.assertNotIn("sign_in", json.dumps(view))
        allowed = view["launch_revision"]
        self.assertRegex(allowed, r"^[a-f0-9]{64}$")
        self.assertEqual(allowed, panel.desktop_metadata()["launch_revision"])
        restarted = custom_client.NativeClient(self.base, self.state)
        self.assertNotEqual(allowed, restarted.desktop_metadata()["launch_revision"])
        with mock.patch.object(custom_client, "_packaged_helper") as helper:
            for wrong in ("", None, {}, "неверно", "X" * 65):
                result = panel.launch("api_only", {"DIP": "developer"}, launch_revision=wrong)
                self.assertEqual(result["machine_error_code"], "WBP_CUSTOM_LAUNCH_CHANGED")
            self.providers.save([api_actor("Reader")], 1)
            self.assertEqual(panel.launch("api_only", {}, launch_revision=allowed)["machine_error_code"],
                             "WBP_CUSTOM_LAUNCH_CHANGED")
            latest = panel.desktop_metadata()["launch_revision"]
            self.base.pin = {"st_size": 20}
            self.assertEqual(panel.launch("api_only", {}, launch_revision=latest)["machine_error_code"],
                             "WBP_CUSTOM_LAUNCH_CHANGED")
            helper.assert_not_called()
        self.network.assert_not_called()

    def test_profile_drift_during_launch_closes_the_unconfirmed_session(self):
        alternate = self.alternate_profile()
        prior = self.workspace.profiles.selector
        open_chat = self.base.open_chat

        def change_during_open(*args, **kwargs):
            result = open_chat(*args, **kwargs)
            write_record(prior, {"profile": alternate})
            return result

        with mock.patch.object(self.base, "open_chat", side_effect=change_during_open):
            packet = self.workspace.handle({"action": "reconnect"}, self.notify)
        self.assertEqual(packet["machine_error_code"], "WBP_CUSTOM_PROFILE_CHANGED")
        self.assertIsNone(self.workspace.engine)
        self.assertFalse(self.base._session)
        self.network.assert_not_called()

    def test_idle_reopen_does_not_move_a_pending_instruction_to_a_replacement_model(self):
        self.workspace.engine.close()
        reopen = self.workspace.open

        def rebind_before_open(*args, **kwargs):
            self.providers.save([{**api_actor(), "model": "deepseek-pro"}], 1)
            return reopen(*args, **kwargs)

        with mock.patch.object(self.workspace, "open", side_effect=rebind_before_open):
            reply = self.submit(choices={"DIP": {"custom": "approved for Flash only"}})
        self.assertEqual(reply.get("machine_error_code"), "WBP_CUSTOM_LAUNCH_CHANGED")
        self.network.assert_not_called()
        self.notify.assert_not_called()
        self.assertFalse(self.workspace.conversations.data()["messages"])

    def test_idle_reopen_with_the_same_binding_sends_only_once(self):
        self.workspace.engine.close()
        reply = self.submit(choices={"DIP": "reviewer"})
        self.assertEqual(reply["status"], "ok", reply.get("machine_error_code"))
        self.assertEqual(reply["chat"]["messages"][-1]["delivery"]["role"], "reviewer")
        self.network.assert_called_once()

    def test_reconnect_keeps_the_same_team_but_replacing_a_model_resets_the_role(self):
        self.assertEqual(self.submit(choices={"DIP": {"custom": "local role"}})["status"], "ok")
        previous = self.start["teamRevision"]
        self.assertRegex(previous, r"^[0-9a-f]{32}$")
        for request in ({"action": "reconnect"},
                        {"action": "saveSlots", "slots": [api_actor()], "revision": 1}):
            updated = self.workspace.handle(request, self.notify)["setup"]
            self.assertEqual(updated["teamRevision"], previous)
            self.assertEqual(updated["custom"], {"DIP": "local role"})
            self.assertEqual(updated["chat"]["thread"], self.start["chat"]["thread"])
        change = {"action": "saveSlots", "slots": [{**api_actor(), "model": "deepseek-pro"}], "revision": 2}
        replaced = self.workspace.handle(change, self.notify)["setup"]
        self.assertNotEqual(replaced["teamRevision"], previous)
        self.assertEqual(replaced["selected"], {"DIP": "developer"})
        self.assertFalse(replaced["custom"])
        self.assertNotIn("local role", json.dumps(replaced))
        self.network.assert_called_once()

    def test_new_addresses_invalidate_the_old_recipient_preview_and_survive_reopen(self):
        names = {**api_actor(), "nicknames": ["Scout", "Скаут"]}
        for revision, slots in enumerate(([names], [names], [api_actor()]), 1):
            change = {"action": "saveSlots", "slots": slots, "revision": revision}
            after = self.workspace.handle(change, self.notify)["setup"]
            if revision != 2:
                self.assertNotEqual(after["teamRevision"], self.start["teamRevision"])
            else:
                self.assertEqual(after["teamRevision"], self.start["teamRevision"])
            self.assertEqual("Scout" in after["actors"][0]["aliases"], revision < 3)
            self.start = after
        self.network.assert_not_called()

    def _switch_during_reply(self, code):
        alternate = self.alternate_profile()

        def switch(*args, **kwargs):
            write_record(self.workspace.profiles.selector, {"profile": alternate})
            return self.network.return_value if code == 200 else SimpleNamespace(status_code=code, payload={})

        self.network.side_effect = switch
        reply = self.submit(text="scoped question")
        self.assertEqual(reply.get("machine_error_code"), "WBP_CUSTOM_PROFILE_CHANGED")
        self.assertFalse({"chat", "project", "setup"}.intersection(reply))
        self.assertNotIn("scoped question", json.dumps(reply))
        self.assertNotIn("final answer", str(self.notify.call_args_list))
        self.assertEqual([row["text"] for row in self.workspace.conversations.data()["messages"]], ["scoped question"])
        self.assertEqual(self.submit(request="b" * 32)["machine_error_code"], "WBP_CUSTOM_PROFILE_CHANGED")
        self.network.assert_called_once()

    def test_late_external_answer_is_discarded_after_profile_switch(self):
        self._switch_during_reply(200)

    def test_failed_external_answer_never_reattaches_the_previous_profiles_chat(self):
        self._switch_during_reply(401)

    def test_outdated_window_cannot_discover_models_or_enroll_an_account(self):
        write_record(self.workspace.profiles.selector, {"profile": self.alternate_profile()})
        with (mock.patch.object(self.providers, "discover", return_value=[]) as discover,
              mock.patch.object(self.workspace.profiles, "enroll") as enroll):
            for args in ({"action": "discover", "provider": "deepseek", "region": "Global", "workspace": ""},
                         {"action": "enroll", "label": "Third"}):
                result = self.workspace.handle(args, self.notify)
                self.assertEqual(result["machine_error_code"], "WBP_CUSTOM_PROFILE_CHANGED")
            discover.assert_not_called()
            enroll.assert_not_called()

    def test_reuse_checks_latest_team_after_custom_settings_change(self):
        panel = custom_client.NativeClient(self.base, self.state)
        panel.workspace = self.workspace
        panel.process = mock.Mock()
        panel.process.poll.return_value = None
        panel.configuration = ("api_only", {"DIP": "developer"})
        panel.window = {"status": "ok", "window": 101}
        change = {"action": "saveSlots", "slots": [api_actor("Reader")], "revision": 1}
        result = self.workspace.handle(change, self.notify)
        self.assertEqual(result["setup"]["selected"], {"Reader": "developer"})
        current = panel.desktop_metadata()["launch_revision"]
        with (mock.patch.object(panel, "_emit") as focus,
              mock.patch.object(custom_client, "_packaged_helper") as launch):
            self.assertEqual(panel.launch(*panel.configuration, launch_revision=current)["status"], "blocked")
            same = panel.launch("api_only", {"Reader": "developer"}, launch_revision=current)
            self.assertTrue(same["reused"])
            self.assertEqual(same["window"], 101)
            focus.assert_called_once_with(panel.process, {"event": "focus"})
            launch.assert_not_called()
            self.network.assert_not_called()

    def submit(self, **overrides):
        data = self.workspace.conversations.data()
        payload = {"action": "send", "alias": "DIP", "text": "first", "choices": {"DIP": "developer"}, "coding": False,
                   "targets": [], "thread": data["thread"], "revision": data["revision"], "request": "0"*32,
                   "policy": "fresh", "model": "", "effort": "", "attachments": [], "fileRecipients": []}
        return self.workspace.handle({**payload, **overrides}, self.notify)

    def test_free_role_in_api_workspace_preserves_only_the_requested_text(self):
        self.assertIn("free", [row["id"] for row in self.start["roles"]])
        result = self.submit(choices={"DIP": "free"}, text="Сравни варианты.")
        self.assertEqual(result["status"], "ok")
        self.assertEqual(self.network.call_args.kwargs["payload"]["messages"],
                         [{"role": "user", "content": "Сравни варианты."}])
        receipt = self.workspace.conversations.data()["messages"][-1]["delivery"]
        self.assertEqual(receipt["role"], "free")
        self.assertFalse(ledger.valid_delivery(dict(receipt, transport="codex", provider="chatgpt")))
        blocked = self.submit(choices={"DIP": "free"}, coding=True, request="c"*32)
        self.assertEqual(blocked["machine_error_code"], "WBP_CUSTOM_ROLE")
        self.network.assert_called_once()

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

    def test_stale_key_submission_is_drained_without_writing_or_echoing_it(self):
        reader, writer = os.pipe()
        self.addCleanup(os.close, reader)
        self.workspace.secure_fd = reader
        value = b"unit-example-rejected"
        with os.fdopen(writer, "wb") as stream:
            stream.write(value)
        write_record(self.workspace.profiles.selector, {"profile": self.alternate_profile()})
        request = {"action": "storeKey", "provider": "kimi", "size": len(value), "replace": False}
        with mock.patch.object(native, "admit_native_credential") as store:
            result = self.workspace.handle(request, self.notify)
            self.assertEqual(result["machine_error_code"], "WBP_CUSTOM_PROFILE_CHANGED")
            store.assert_not_called()
        self.assertNotIn(value.decode(), json.dumps(result))
        self.assertFalse(os.read(reader, 1))
        self.assertFalse(self.providers.has_key("kimi"))
        self.network.assert_not_called()

    def test_long_native_reply_is_complete_in_the_window_and_on_reopen(self):
        answer = "фрагмент 中\n" * 3560 + "end-of-reply"
        self.assertGreater(len(answer), 32_768)
        self.respond(answer)
        self.network.return_value.payload["choices"][0]["finish_reason"] = "stop"
        result = self.submit()
        self.assertEqual(result["status"], "ok", result.get("machine_error_code"))
        chat = result["chat"]
        self.assertTrue(chat["messages"][-1]["text"] == answer)
        self.workspace.conversations.select("")
        reopened = self.workspace.conversations.select(chat["thread"])
        self.assertTrue(reopened["messages"][-1]["text"] == answer)
        self.assertNotIn("end-of-reply", json.dumps(self.state.history.list()))
        for policy in ("continue", "shared"):
            refused = self.submit(request="b" * 32, policy=policy)
            self.assertEqual(refused["machine_error_code"], "WBP_CUSTOM_CONTEXT_LIMIT")
            self.assertIn("Вставить ответ", refused["human_message"])
            self.assertEqual(refused["chat"]["revision"], chat["revision"])
        self.network.assert_called_once()
        self.respond("new reply")
        self.assertEqual(self.submit(request="c" * 32, policy="fresh")["status"], "ok")
        self.assertNotIn("end-of-reply", str(self.network.call_args.kwargs["payload"]))

    def test_native_output_over_character_or_byte_limit_never_shows_a_partial_answer(self):
        for i, body in enumerate(("x." * 32_769, "中" * 32_769)):
            with self.subTest(length=len(body)):
                self.respond("unfinished-reply " + body)
                result = self.submit(request=str(i) * 32)
                self.assertEqual(result["status"], "blocked")
                self.assertEqual(result["machine_error_code"], "WORKFLOW_OUTPUT_LIMIT")
                self.assertIn("слишком велик", result["human_message"])
                self.assertNotIn("unfinished-reply", json.dumps(result))
                self.assertFalse(any("delivery" in item for item in result["chat"]["messages"]))
                self.assertEqual(self.network.call_count, i + 1)
                self.assertEqual(self.state.writer_lock.status()["status"], "free")

    def test_unfinished_provider_completion_stops_before_second_step(self):
        self.respond("syntactically valid prefix")
        self.network.return_value.payload["choices"][0]["finish_reason"] = "length"
        steps = [{"text": "first", "role": "developer", "alias": "DIP", "from": 0},
                 {"text": "second", "role": "reviewer", "alias": "DIP", "from": 1}]
        packet = self.workspace.handle({"action": "sequence", "thread": self.start["chat"]["thread"],
                                        "revision": 0, "request": "b"*32, "steps": steps,
                                        "model": "", "effort": ""}, self.notify)
        self.assertEqual(packet["machine_error_code"], "stream_incomplete")
        self.assertIn("прервал ответ", packet["human_message"])
        self.assertNotIn("syntactically valid prefix", json.dumps(packet))
        self.assertFalse(any("delivery" in item for item in packet["chat"]["messages"]))
        self.network.assert_called_once()
        self.assertEqual(self.state.writer_lock.status()["status"], "free")

    def test_longer_response_wait_is_bound_to_the_native_worker_only(self):
        requests = []
        outside = []

        def finish(**kw):
            requests.append(kw)
            thread = Thread(target=lambda: outside.append(self.providers._completion_options()))
            thread.start()
            thread.join(2)
            return SimpleNamespace(status_code=200, payload={"choices": [{"message": {"content": "ready"}}]})

        self.network.side_effect = finish
        self.assertEqual(self.submit()["status"], "ok")
        self.assertEqual(len(requests), 1)
        self.assertEqual(requests[0]["timeout_seconds"], 120.0)
        self.assertIs(requests[0]["cancel_event"], self.workspace.cancel)
        self.assertEqual(outside, [{}])
        self.assertEqual(self.providers._completion_options(), {})
        self.assertEqual(http_client.DEFAULT_PROVIDER_TIMEOUT_SECONDS, 5)

    def test_stop_during_provider_wait_releases_writer_and_does_not_run_later_steps(self):
        def stop(**kw):
            kw["cancel_event"].set()
            raise InterruptedError

        self.network.side_effect = stop
        steps = [{"text": "first", "role": "developer", "alias": "DIP", "from": 0},
                 {"text": "second", "role": "reviewer", "alias": "DIP", "from": 1}]
        packet = self.workspace.handle({"action": "sequence", "thread": self.start["chat"]["thread"],
                                        "revision": 0, "request": "b"*32, "steps": steps,
                                        "model": "", "effort": ""}, self.notify)
        self.assertEqual(packet["machine_error_code"], "WBP_CUSTOM_CANCELLED")
        self.assertIn("мог получить", packet["human_message"])
        self.assertEqual(self.network.call_count, 1)
        self.assertFalse(any("delivery" in item for item in packet["chat"]["messages"]))
        self.assertEqual(self.state.writer_lock.status()["status"], "free")
        self.assertEqual(self.providers._completion_options(), {})
        self.workspace.cancel.clear()
        self.network.side_effect = None
        self.assertEqual(self.submit(request="c"*32)["status"], "ok")
        self.assertEqual(self.network.call_count, 2)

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
        first, second = [m["delivery"] for m in result["chat"]["messages"] if not m["user"]]
        self.assertEqual([first["step"], second["step"]], [1, 2])
        self.assertEqual(first["total"], 2)
        self.assertEqual(second["from"], 1)
        self.assertEqual(first["operation"], "sequence")
        self.assertEqual(second["policy"], "prior")
        self.assertEqual(first["role"], "developer")
        self.assertEqual(second["role"], "custom")
        self.assertEqual(first["transport"], "api")
        self.assertEqual(second["model"], "deepseek-flash")
        self.assertNotEqual(first["dispatch"], second["dispatch"])
        self.assertEqual(first["run"], second["run"])
        self.assertNotEqual(first["context"], second["context"])
        self.assertNotIn("check", json.dumps(second))
        self.assertEqual(self.network.call_count, 2)
        self.assertIn("final answer", self.network.call_args.kwargs["payload"]["messages"][0]["content"])
        self.assertEqual(self.workspace.handle(intent, self.notify)["status"], "blocked")
        self.assertEqual(self.network.call_count, 2)
        deleted = self.workspace.handle({"action": "removeSequence", "name": "local"}, self.notify)
        self.assertEqual(deleted["sequences"], {})

    def run_chain(self, steps, *answers):
        self.network.side_effect = [
            SimpleNamespace(status_code=200, payload={"choices": [{"message": {"content": reply}}]})
            for reply in answers
        ]
        return self.workspace.handle({
            "action": "sequence", "thread": self.start["chat"]["thread"], "revision": 0,
            "request": "c" * 32, "steps": steps, "model": "", "effort": "",
        }, self.notify)

    def test_sequence_keeps_input_separate_and_stops_before_paying_for_the_next_step(self):
        steps = [{"text": "coin one word", "role": "", "alias": "DIP", "from": 0, "rule": "line"},
                 {"text": "include it and the product", "role": "developer", "alias": "DIP", "from": 1,
                  "rule": "contains"},
                 {"text": "check", "role": "reviewer", "alias": "DIP", "from": 2}]
        saved = self.workspace.handle({"action": "saveSequence", "name": "local", "steps": steps}, self.notify)
        self.assertEqual(saved["sequences"]["local"], steps)
        result = self.run_chain(steps, "quiltora", "31 527")
        self.assertEqual(result["status"], "blocked")
        self.assertEqual(result["machine_error_code"], "WBP_CUSTOM_OUTPUT_MISMATCH")
        self.assertEqual(self.network.call_count, 2)
        prompt = self.network.call_args.kwargs["payload"]["messages"][0]["content"]
        self.assertIn("ответ шага 1", prompt)
        self.assertIn('"quiltora"', prompt)
        self.assertTrue(prompt.endswith("include it and the product"))
        self.assertNotIn("coin one word", prompt)
        chat = result["chat"]
        first, second = [m for m in chat["messages"] if not m["user"]]
        self.assertTrue(first["delivery"]["accepted"])
        self.assertFalse(second["delivery"]["accepted"])
        self.assertEqual(second["text"], "31 527")
        self.assertEqual(second["delivery"]["rule"], "contains")
        self.workspace.conversations.select("")
        self.assertEqual(self.workspace.conversations.select(chat["thread"]), chat)
        self.network.side_effect = None
        self.assertEqual(self.submit(request="b" * 32, policy="shared")["status"], "ok")
        prompt = self.network.call_args.kwargs["payload"]["messages"][0]["content"]
        self.assertIn("quiltora", prompt)
        self.assertNotIn("31 527", prompt)
        self.assertNotIn("include it and the product", prompt)

    def test_sequence_checked_transfer_and_earlier_input_pin(self):
        steps = [{"text": "coin a word", "role": "", "alias": "DIP", "from": 0, "rule": "line"},
                 {"text": "append number", "role": "developer", "alias": "DIP", "from": 1, "rule": "contains"},
                 {"text": "copy first", "role": "reviewer", "alias": "DIP", "from": 1, "rule": "same"},
                 {"text": "make object", "role": "tester", "alias": "DIP", "from": 3, "rule": "json"}]
        result = self.run_chain(steps, "quiltora", "QUILTORA 527", "quiltora", '{"label":"quiltora"}')
        self.assertEqual(result["status"], "ok", result.get("machine_error_code"))
        self.assertEqual(self.network.call_count, 4)
        rows = [m["delivery"] for m in result["chat"]["messages"] if not m["user"]]
        self.assertEqual([r["from"] for r in rows], [0, 1, 1, 3])
        self.assertEqual([r["rule"] for r in rows], ["line", "contains", "same", "json"])
        self.assertTrue(all(r["accepted"] is True for r in rows))
        for invalid in (
            {**rows[1], "accepted": 1}, {**rows[1], "rule": "arbitrary"},
            {**rows[1], "operation": "direct"}, {**rows[1], "from": 0},
            {k: v for k, v in rows[1].items() if k != "rule"},
        ):
            self.assertFalse(ledger.valid_delivery(invalid))
        prompt = self.network.call_args_list[2].kwargs["payload"]["messages"][0]["content"]
        self.assertIn('"quiltora"', prompt)
        self.assertNotIn("527", prompt)

    def test_no_spend_if_any_step_has_an_invalid_rule(self):
        valid = {"text": "one word", "role": "", "alias": "DIP", "from": 0}
        for rule in ("same", "contains", "carry", "execute", None, True, [], {}):
            with self.subTest(rule=rule):
                result = self.run_chain([valid, {**valid, "rule": rule}])
                self.assertEqual(result["machine_error_code"], "WBP_CUSTOM_RULE")
                self.assertEqual(result["chat"]["messages"], [])
        self.network.assert_not_called()

    def test_output_rules_reject_misleading_near_matches(self):
        for rule, value, prior in (
            ("line", "first\nsecond", ""), ("line", "   ", ""), ("same", "DIP", "dip"),
            ("contains", "incomplete", "complete"), ("contains", "5200", "520"), ("contains", "x", ""),
            ("json", "false", ""), ("json", "json\n{}\n", ""), ("json", "[NaN]", ""),
            ("json", '{"a":1,"a":2}', ""), ("json", "[Infinity]", ""), ("json", "[" * 2000, ""),
        ):
            with self.subTest(rule=rule, value=value[:20]):
                self.assertFalse(native._accepted(rule, value, prior))
        self.assertTrue(native._accepted("contains", "«ЛУНА!»", "луна"))
        self.assertTrue(native._accepted("contains", "zero1 ZERO, status OK", "zero"))
        self.assertTrue(native._accepted("json", '[{"n":1}]', ""))

    def test_strict_role_does_not_instruct_reviewer_to_add_a_report(self):
        self.assertEqual(set(native._CHECKED_ROLES), set(native.ROLES) - {""})
        for role in native._CHECKED_ROLES:
            self.assertIn(native.ROLES[role][0], native._instruction(role, checked=True))
        custom = "compare units without rounding"
        self.assertEqual(native._instruction({"custom": custom}, checked=True), custom)
        steps = [{"text": "make a word", "role": "", "alias": "DIP", "from": 0, "rule": "line"},
                 {"text": "append total", "role": "developer", "alias": "DIP", "from": 1, "rule": "carry"},
                 {"text": "verify total and uppercase", "role": "reviewer", "alias": "DIP", "from": 2,
                  "rule": "carry"},
                 {"text": "lowercase", "role": "tester", "alias": "DIP", "from": 3, "rule": "carry"}]
        result = self.run_chain(steps, "quiltora", "quiltora 527", "Extra review\nQUILTORA 527")
        self.assertEqual(self.network.call_count, 3)
        self.assertEqual(result["machine_error_code"], "WBP_CUSTOM_OUTPUT_MISMATCH")
        prompt = self.network.call_args.kwargs["payload"]["messages"][0]["content"]
        self.assertIn("Ревьюер", prompt)
        self.assertIn("Ровно одна строка", prompt)
        self.assertNotIn("перечисли", prompt)
        self.assertIn('{"result": "quiltora 527"}', prompt)
        self.assertFalse(result["chat"]["messages"][-1]["delivery"]["accepted"])
        self.assertTrue(native._accepted("carry", "QUILTORA 527", "quiltora 527"))

    def test_multiline_input_stops_before_impossible_single_line_carry(self):
        steps = [{"text": "draft", "role": "", "alias": "DIP", "from": 0},
                 {"text": "copy", "role": "reviewer", "alias": "DIP", "from": 1, "rule": "carry"}]
        result = self.run_chain(steps, "word\nnumber")
        self.assertEqual(self.network.call_count, 1)
        self.assertEqual(result["machine_error_code"], "WBP_CUSTOM_STEP_INPUT")
        self.assertEqual(len(result["chat"]["messages"]), 2)

    def test_last_reply_is_labelled_and_current_task_follows_shared_data_on_both_lanes(self):
        primary, intent = self._open_three_actor_team()
        primary.side_effect = [{"dispatch_id": "codex-2", "output_text": "Codex 427"},
                               {"dispatch_id": "codex-4", "output_text": "878"}]
        for index, (recipient, prompt) in enumerate([("DIP", "first question"), ("Codex", "second question"),
                                                    ("DIP", "add twelve"), ("Codex", "double it")]):
            self.respond("DIP 61" if index == 0 else "439")
            answer = self.submit(**dict(intent, alias=recipient, text=prompt, request=str(index) * 32,
                                        policy="shared" if index else "fresh", targets=[]))
            self.assertEqual(answer["status"], "ok", answer.get("machine_error_code"))
            receipt = answer["chat"]["messages"][-1]["delivery"]
            self.assertEqual(receipt["history"], index * 2)
            sent = (primary.call_args.args[0] if recipient == "Codex" else
                    self.network.call_args.kwargs["payload"]["messages"][0]["content"])
            self.assertTrue(sent.endswith(prompt))
            if not index:
                self.assertNotIn("latest_reply", sent)
                continue
            rows = [json.loads(line) for line in sent.split("\n") if line.startswith('{"role"')]
            self.assertEqual([r["role"] for r in rows], ["user", "assistant"] * index)
            self.assertEqual([r["text"] for r in rows if r.get("latest_reply")],
                             [["DIP 61"], ["Codex 427"], ["439"]][index-1])
            self.assertEqual(rows[-1]["role"], "assistant")
            self.assertNotIn("delivery", sent)
        self.assertEqual((self.network.call_count, primary.call_count), (2, 2))
        self.assertNotIn("latest_reply", json.dumps(self.workspace.conversations.data()))

    def test_receipt_survives_reload_and_fork_but_is_never_forwarded(self):
        response = self.submit()
        chat = response["chat"]
        row = chat["messages"][-1]
        self.assertEqual(row["delivery"]["policy"], "fresh")
        self.assertEqual(row["delivery"]["history"], 0)
        self.workspace.conversations.select("")
        reopened = self.workspace.conversations.select(chat["thread"])
        self.assertEqual(reopened, chat)
        fork = self.workspace.conversations.fork(chat["thread"], chat["revision"], row["id"])
        self.assertEqual(fork["messages"][-1]["delivery"], row["delivery"])
        answer = self.submit(request="b"*32, policy="shared")
        self.assertEqual(answer["chat"]["messages"][-1]["delivery"]["history"], 2)
        prompt = self.network.call_args.kwargs["payload"]["messages"][0]["content"]
        self.assertIn("final answer", prompt)
        for field in ("run", "dispatch", "context", "assignment"):
            self.assertNotIn(row["delivery"][field], prompt)

    def test_template_requires_a_new_selection_after_provider_change_not_just_alias(self):
        self.providers.save([api_actor("Reader")], 1)
        self.workspace.open(update=True)
        self.workspace.choices = {"Reader": {"custom": "first provider private role"}}
        step = {"text": "read", "role": "reviewer", "alias": "Reader", "from": 0}
        save = {"action": "saveSequence", "name": "local", "steps": [step]}
        saved = self.workspace.handle(save, self.notify)
        self.assertEqual(saved["sequences"]["local"], [step])
        credentials.admit_native_credential(self.providers.paths, provider="kimi", value="unit-value-example", replace=False)
        self.providers.save([dict(api_actor("Reader"), provider="kimi", model="kimi-k3")], 2)
        changed = self.workspace.open(update=True)
        self.assertNotIn("first provider private role", json.dumps(changed))
        self.assertEqual(changed["selected"]["Reader"], "developer")
        stale = changed["sequences"]["local"]
        self.assertTrue(stale[0]["stale"])
        request = {"action": "sequence", "thread": changed["chat"]["thread"], "revision": 0,
                   "request": "a"*32, "steps": stale, "model": "", "effort": ""}
        self.assertEqual(self.workspace.handle(request, self.notify)["status"], "blocked")
        renamed = self.workspace.handle({**save, "name": "another"}, self.notify)
        self.assertEqual(renamed["sequences"]["local"], stale)
        self.assertEqual(self.workspace.handle(save, self.notify)["sequences"]["local"], [step])
        self.network.assert_not_called()

    def test_invalid_or_duplicate_delivery_never_becomes_a_verified_answer(self):
        response = self.submit()
        threads = self.workspace.conversations
        receipt = response["chat"]["messages"][-1]["delivery"]
        for payload in (receipt, {**receipt, "log": "extra"}, {**receipt, "step": -1},
                        {**receipt, "model": "bad model"}, {**receipt, "role": "sensitive information"}):
            with self.assertRaises(native.CompanionError):
                threads.record("DIP", "unconfirmed", binding="b", revision=1, delivery=payload)
        self.assertEqual(response["chat"], threads.data())

    def test_rebinding_changes_the_actor_without_fallback(self):
        result = self.workspace.handle({"action": "saveSlots", "slots": [api_actor("Reader")],
                                        "revision": 1}, self.notify)
        self.assertEqual(result["setup"]["actors"][0]["alias"], "Reader")
        self.assertEqual(self.submit()["status"], "blocked")
        self.network.assert_not_called()

    def test_catalogue_result_is_bound_to_the_requested_endpoint(self):
        target = dict(provider="qwen", region="Singapore", workspace="example")
        with mock.patch.object(self.providers, "discover", return_value=["example-chat"]) as discover:
            result = self.workspace.handle({"action": "discover", **target}, self.notify)
        discover.assert_called_once_with("qwen", "Singapore", "example")
        self.assertEqual({key: result[key] for key in target}, target)
        self.assertEqual(result["available"], ["example-chat"])
        self.network.assert_not_called()

    def test_running_desktop_allows_settings_inspection_and_discovery_only(self):
        helper = native.Workspace(self.base, self.state, "settings", {})
        self.addCleanup(helper.close)
        helper.inspect_only = True
        start = helper.open()
        self.assertTrue(start["settingsOnly"])
        self.assertIs(start["inspectOnly"], True)
        self.assertEqual(start["addresses"], helper.handle({"action": "settings"}, self.notify)["addresses"])
        self.assertTrue(start["profiles"])
        self.assertTrue(start["providers"])
        with mock.patch.object(self.providers, "discover", return_value=["example-chat"]) as discover:
            result = helper.handle({"action": "discover", "provider": "deepseek", "region": "Global",
                                    "workspace": ""}, self.notify)
        discover.assert_called_once_with("deepseek", "Global", "")
        self.assertEqual(result["available"], ["example-chat"])
        writer = self.enterContext(mock.patch.object(helper, "_writer"))
        enroll = self.enterContext(mock.patch.object(helper.profiles, "enroll"))
        read_key = self.enterContext(mock.patch.object(native, "_key_value"))
        for request in (
            {"action": "activate", "profile": start["profiles"][0]["id"]},
            {"action": "enroll", "label": "Second"},
            {"action": "storeKey", "provider": "kimi", "size": 20, "replace": False},
            {"action": "saveSlots", "slots": start["slots"], "revision": start["revision"]},
            {"action": "resetSlots", "defaults": "example", "revision": start["revision"]},
        ):
            with self.subTest(action=request["action"]):
                result = helper.handle(request, self.notify)
                self.assertEqual(result["status"], "blocked")
                self.assertEqual(result["machine_error_code"], "WBP_CUSTOM_INSPECT_ONLY")
        writer.assert_not_called()
        enroll.assert_not_called()
        read_key.assert_not_called()
        self.network.assert_not_called()

    def test_settings_helper_can_still_save_when_opened_normally(self):
        helper = native.Workspace(self.base, self.state, "settings", {})
        self.addCleanup(helper.close)
        start = helper.open()
        self.assertIs(start["inspectOnly"], False)
        result = helper.handle({"action": "saveSlots", "slots": start["slots"],
                                "revision": start["revision"]}, self.notify)
        self.assertEqual(result["status"], "ok", result.get("machine_error_code"))
        self.assertGreater(result["revision"], start["revision"])

    def _open_three_actor_team(self):
        self.workspace.close()
        self.providers.save([api_actor(), api_actor("Review"), api_actor("Test")], 1)
        bot = self.base
        model = "gpt-other"
        def launch():
            bot._model, bot._thread, bot._session = model, "empty", "separate"
            bot._models = [{"id": model, "title": "New Model", "efforts": ["max"]}]
            bot._rpc = mock.Mock()
            return {"session": bot._session, "profile_bound": True, "models": bot._models, "model": model}

        def start(**kwargs):
            bot._thread = "new"
            return model

        self.enterContext(mock.patch.object(bot, "_launch", side_effect=launch))
        self.enterContext(mock.patch.object(bot, "_verify_profile"))
        self.enterContext(mock.patch.object(bot, "_verify_account"))
        self.enterContext(mock.patch.object(bot, "_start_thread", side_effect=start))
        orders = [{"action": "delegate", "task": text} for text in ("One", "Two", "Three")]
        turns = self.enterContext(mock.patch.object(bot, "_complete_turn", side_effect=[
            {"dispatch_id": f"unit-{i}", "output_text": json.dumps(answer)}
            for i, answer in enumerate([*orders, "reviewed"])]))
        choices = {"Codex": "orchestrator", "DIP": "developer", "Review": "reviewer", "Test": "tester"}
        self.workspace = native.Workspace(bot, self.state, "chatgpt_plus_api", choices)
        self.addCleanup(self.workspace.close)
        opened = self.workspace.open()
        self.assertEqual([actor["alias"] for actor in opened["actors"]], list(choices))
        self.assertTrue(opened["delegate"])
        return turns, dict(alias="Codex", choices=choices, targets=["Test", "DIP", "Review"],
                           model=model, effort="max")

    def test_non_luna_model_hands_off_to_three_in_the_confirmed_order(self):
        turns, intent = self._open_three_actor_team()
        for invalid in (["Test", "DIP", "Review", "Extra"], ["Test", "Test"], ["Missing"]):
            self.assertEqual(self.submit(**dict(intent, targets=invalid))["status"], "blocked")
        self.network.assert_not_called()
        result = self.submit(**intent)
        self.assertEqual(result["status"], "ok", result.get("machine_error_code"))
        self.assertEqual(self.network.call_count, 3)
        self.assertEqual(turns.call_count, 4)
        for alias, call in zip(intent["targets"], self.network.call_args_list, strict=True):
            task = call.kwargs["payload"]["messages"][0]["content"]
            self.assertIn(f"«{alias}»", task)
            for other in set(intent["targets"]) - {alias}:
                self.assertNotIn(f"«{other}»", task)
        self.assertIn("«Codex»", turns.call_args_list[0].args[0])
        rows = result["chat"]["messages"][1:]
        self.assertEqual([row["delivery"]["step"] for row in rows], list(range(1, 8)))
        self.assertTrue(all(row["delivery"]["total"] == 7 for row in rows))
        self.assertEqual([row["delivery"]["role"] for row in rows[1::2]], ["tester", "developer", "reviewer"])
        self.assertTrue(all(row["delivery"]["model"] == "gpt-other" for row in rows[::2]))
        self.assertEqual(rows[-1]["delivery"]["operation"], "review")
        self.assertIn("New Model", json.dumps(rows, ensure_ascii=False))

    def test_reopening_the_same_team_focuses_one_window_and_never_switches_a_profile(self):
        _, intent = self._open_three_actor_team()
        panel = custom_client.NativeClient(self.base, self.state)
        panel.workspace = self.workspace
        panel.process = mock.Mock()
        panel.process.poll.return_value = None
        panel.configuration = ("chatgpt_plus_api", intent["choices"])
        panel.window = {"status": "ok", "window": 101}
        revision = panel.desktop_metadata()["launch_revision"]
        with (mock.patch.object(panel, "_emit") as focus,
              mock.patch.object(custom_client, "_packaged_helper") as launch):
            packet = panel.launch(*panel.configuration, launch_revision=revision)
            self.assertTrue(packet["reused"])
            self.assertEqual(packet["window"], 101)
            focus.assert_called_once_with(panel.process, {"event": "focus"})
            other = dict(intent["choices"], DIP="tester")
            self.assertEqual(panel.launch("chatgpt_plus_api", other, launch_revision=revision)["status"], "blocked")
            write_record(self.workspace.profiles.selector, {"profile": self.alternate_profile()})
            self.assertEqual(panel.launch(*panel.configuration, launch_revision=revision)["machine_error_code"],
                             "WBP_CUSTOM_LAUNCH_CHANGED")
            new_revision = panel.desktop_metadata()["launch_revision"]
            self.assertEqual(panel.launch(*panel.configuration, launch_revision=new_revision)["machine_error_code"],
                             "WBP_CUSTOM_PROFILE_CHANGED")
            launch.assert_not_called()
            self.assertEqual(focus.call_count, 1)
            self.network.assert_not_called()

    def test_partial_team_failure_never_dispatches_remaining_recipients(self):
        turns, intent = self._open_three_actor_team()
        self.network.side_effect = [self.network.return_value, SimpleNamespace(status_code=401, payload={})]
        result = self.submit(**intent)
        self.assertEqual(result["status"], "blocked")
        self.assertEqual(self.network.call_count, 2)
        self.assertEqual(turns.call_count, 2)
        self.assertFalse(any(row.get("delivery", {}).get("operation") == "review"
                             for row in self.workspace.conversations.data()["messages"]))

    def _history_after_handoff(self, intent, policy):
        threads = self.workspace.conversations
        chat = threads.data()
        history, _ = threads.prepare(thread=chat["thread"], revision=chat["revision"], text="next question",
                                     binding=self.workspace._binding(intent["alias"], intent["model"]),
                                     binding_revision=self.workspace.registry["registry_revision"],
                                     policy=policy, request_id=("a" if policy == "continue" else "b") * 32)
        return history

    def test_failed_handoff_stays_visible_but_never_enters_a_later_history_request(self):
        _, intent = self._open_three_actor_team()
        self.network.side_effect = [self.network.return_value, SimpleNamespace(status_code=401, payload={})]
        result = self.submit(**intent)
        self.assertEqual(result["status"], "blocked")
        self.assertEqual(len(result["chat"]["messages"]), 4)
        for policy in ("continue", "shared"):
            with self.subTest(policy=policy):
                self.assertEqual(self._history_after_handoff(intent, policy), "")
        self.assertEqual(self.network.call_count, 2)

    def test_completed_handoff_is_scoped_and_fork_before_review_is_not_complete(self):
        _, intent = self._open_three_actor_team()
        result = self.submit(**intent)
        self.assertEqual(result["status"], "ok")
        history = self._history_after_handoff(intent, "continue")
        self.assertIn("reviewed", history)
        self.assertIn("first", history)
        self.assertNotIn("final answer", history)
        self.assertIn("final answer", self._history_after_handoff(intent, "shared"))
        threads = self.workspace.conversations
        chat = threads.data()
        branch = threads.fork(chat["thread"], chat["revision"], result["chat"]["messages"][-2]["id"])
        self.assertEqual(len(branch["messages"]), 7)
        self.assertEqual(self._history_after_handoff(intent, "shared"), "")

    def test_account_change_while_writing_brief_blocks_first_paid_call(self):
        turns, intent = self._open_three_actor_team()
        alternative = self.alternate_profile()
        def change_during_brief(*args, **kwargs):
            write_record(self.workspace.profiles.selector, {"profile": alternative})
            return {"dispatch_id": "one", "output_text": '{"action":"delegate","task":"Check"}'}
        turns.side_effect = change_during_brief
        result = self.submit(**intent)
        self.assertEqual(result["machine_error_code"], "WBP_CUSTOM_PROFILE_CHANGED")
        self.network.assert_not_called()

    def test_only_confirmed_team_gets_selected_files_and_only_final_can_propose_an_edit(self):
        self.workspace.close()
        self.providers.save([api_actor(), api_actor("Check")], 1)
        bot = self.base
        model = "gpt-6-luna"
        def launch():
            bot._model, bot._thread, bot._session = model, "empty", "separate"
            bot._models = [{"id": model, "efforts": []}]
            bot._rpc = mock.Mock()
            return {"session": bot._session, "profile_bound": True, "models": bot._models, "model": model}

        def start(**kwargs):
            bot._thread = "new"
            return model

        self.enterContext(mock.patch.object(bot, "_launch", side_effect=launch))
        self.enterContext(mock.patch.object(bot, "_verify_profile"))
        self.enterContext(mock.patch.object(bot, "_verify_account"))
        self.enterContext(mock.patch.object(bot, "_start_thread", side_effect=start))
        order = {"action": "delegate", "task": "Check the selected code"}
        proposal = {"summary": "patch ready", "changes": [
            {"operation": "replace", "path": "example.py", "before": "n = 22", "after": "n = 23"}]}
        turns = self.enterContext(mock.patch.object(bot, "_complete_turn", side_effect=[
            {"dispatch_id": f"unit-{i}", "output_text": json.dumps(answer)}
            for i, answer in enumerate((order, order, proposal))]))
        choices = {"Codex": "orchestrator", "DIP": "developer", "Check": "reviewer"}
        self.workspace = native.Workspace(bot, self.state, "chatgpt_plus_api", choices)
        self.addCleanup(self.workspace.close)
        self.workspace.open()
        path = self.temp / "demo"
        (path / ".git").mkdir(parents=True)
        (path / ".git/HEAD").write_text("ref: refs/heads/example\n")
        target = path / "example.py"
        target.write_text("n = 22\n")
        (path / "private_example.py").write_text("never_attach = True\n")
        self.workspace.project.select(str(path))
        self.workspace.project.attach(["example.py"])
        intent = {"alias": "Codex", "coding": True, "choices": choices, "targets": ["DIP", "Check"],
                  "attachments": ["example.py"], "model": model}
        for recipients in ([], ["DIP"], ["Check", "DIP"], ["DIP", "Unknown"]):
            result = self.submit(**intent, fileRecipients=recipients)
            self.assertEqual(result["machine_error_code"], "WBP_CUSTOM_GRANT")
        self.network.assert_not_called()
        turns.assert_not_called()
        result = self.submit(**intent, fileRecipients=["DIP", "Check"])
        self.assertEqual(result["status"], "ok", result.get("machine_error_code"))
        self.assertEqual(self.network.call_count, 2)
        self.assertIn("n = 22", turns.call_args_list[0].args[0])
        self.assertEqual(turns.call_args.kwargs["output_schema"]["required"], ["summary", "changes"])
        for call in self.network.call_args_list:
            prompt = call.kwargs["payload"]["messages"][0]["content"]
            self.assertIn("n = 22", prompt)
            self.assertNotIn("never_attach", prompt)
        rows = result["chat"]["messages"][1:]
        self.assertEqual([row["delivery"]["operation"] for row in rows],
                         ["brief", "handoff", "brief", "handoff", "proposal"])
        self.assertTrue(all(row["delivery"]["files"] == 1 for row in rows))
        self.assertEqual(rows[-1]["delivery"]["policy"], "results")
        self.assertNotIn("n = 22", json.dumps(rows))
        self.assertIn("+n = 23", result["project"]["diff"])
        self.assertEqual(target.read_text(), "n = 22\n")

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
        for receivers in ([], ["Other"], ["DIP", "Other"]):
            self.assertEqual(self.submit(coding=True, attachments=["example.py"],
                                         fileRecipients=receivers)["machine_error_code"], "WBP_CUSTOM_GRANT")
        self.network.assert_not_called()
        result = self.submit(coding=True, attachments=["example.py"], fileRecipients=["DIP"])
        self.assertEqual(result["status"], "ok", result.get("machine_error_code"))
        self.assertIn("+x = 42", result["project"]["diff"])
        self.assertEqual(target.read_text(), "x = 0\n")
        self.assertEqual(self.workspace.handle({"action": "openThread", "id": ""}, self.notify)["status"], "blocked")
        applied = self.workspace.handle({"action": "apply", "change": result["project"]["change"]}, self.notify)
        self.assertTrue(applied["project"]["undo"])
        self.assertEqual(target.read_text(), "x = 42\n")
