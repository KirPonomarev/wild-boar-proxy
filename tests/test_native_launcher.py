# SPDX-FileCopyrightText: 2026 Kirill Ponomarev
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Native WBP startup with isolated state. No application or account required."""
import io
import json
import os
import shlex
import shutil
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from wild_boar_proxy import native_launcher as panel
from wild_boar_proxy.custom_client import ROLES
from wild_boar_proxy.workflow_companion import CompanionError


class NativeStartTests(unittest.TestCase):
    def setUp(self):
        self.actors = [dict(alias="Codex", primary=True, provider="chatgpt"),
                       dict(alias="DIP", primary=False, provider="deepseek")]
        self.connections = [dict(alias="DIP", ready=True, model="test-flash", provider="deepseek",
                                 transport="api", state="configured", internal="never-emit")]
        self.binding = SimpleNamespace(label="Fixture", plan="free", profile="never-emit")
        self.registry = {"private": "never-emit"}
        self.client = Mock(process=None, workspace=None)
        self.client.companion.personal = None
        self.client.state.live_dispatch_authorized = True
        self.client._launch_snapshot.side_effect = lambda: (self.binding, self.registry, self.connections, self.revision)
        self.revision = "ab" * 32
        self.client.launch.return_value = {"status": "ok", "window": 40, "pid": 42, "machine_error_code": "OK"}
        self.engine = Mock(personal=None)
        self.status = {"status": "ok", "workflow_health": {"live_configuration_ready": True,
                                                         "provider_request_sent": False}}
        for name, value in (("chat_actors", self.actors), ("build_workflow_health_snapshot", self.status)):
            handle = patch.object(panel, name, return_value=value)
            handle.start()
            self.addCleanup(handle.stop)
        handle = patch.object(panel, "Profiles")
        self.capture = handle.start().return_value.capture
        self.capture.return_value = self.binding, self.engine
        self.addCleanup(handle.stop)
        self.panel = panel.Launcher(self.client)
        self.request = dict(action="open", mode="chatgpt_plus_api",
                            roles={"Codex": "orchestrator", "DIP": "developer"}, revision=self.revision)

    def test_unavailable_connection_discloses_only_a_local_display_hint(self):
        link = self.connections[0]
        for reason in ("key_missing", "disabled", "never-emit", None):
            with self.subTest(reason=reason):
                link.update(ready=False, state=reason)
                reply = self.panel.handle({"action": "status"})
                self.assertEqual(reply["status"], "ok")
                self.assertFalse(reply["apiReady"])
                self.assertTrue(reply["primaryReady"])
                self.assertNotIn("connectionHint", reply["actors"][0])
                expected = reason if reason in ("key_missing", "disabled") else None
                self.assertEqual(reply["actors"][1].get("connectionHint"), expected)
                self.assertNotIn("never-emit", str(reply))
                self.assertEqual(self.panel.handle(self.request)["machine_error_code"],
                                 "WBP_CHAT_MODE_UNAVAILABLE")
        for transport, ready in (("cli", False), ("api", True)):
            link.update(transport=transport, ready=ready, state="key_missing")
            self.actors[1]["transport"] = transport
            reply = self.panel.handle({"action": "status"})
            self.assertNotIn("connectionHint", reply["actors"][1])
        self.client.launch.assert_not_called()

    def test_visual_options_are_bounded_and_do_not_launch_a_chat(self):
        for extra in ({"pane": "unknown"}, {"graph": True}, {"graph": 32}, {"graph": -1},
                      {"graph": "1"}, {"graph": 2, "mode": "api_only"}):
            self.assertEqual(self.panel.handle({"action": "settings", **extra})["machine_error_code"],
                             "WBP_LAUNCHER_REQUEST")
        self.client.launch.assert_not_called()
        self.assertEqual(self.panel.handle({"action": "settings", "pane": "profiles", "graph": 7})["status"], "ok")
        self.assertEqual((self.client.settings_pane, self.client.graph_options), ("profiles", 7))
        self.client.launch.assert_called_once_with("settings", {})
        self.assertEqual(self.panel.handle({"action": "settings", "pane": "providers"})["status"], "ok")
        self.assertEqual(self.client.settings_pane, "providers")
        self.assertEqual(self.client.launch.call_count, 2)
        self.client.launch.assert_called_with("settings", {})

    def test_active_desktop_keeps_verified_target_during_preferences_and_role_changes(self):
        desktop = Mock(opened=True)
        launcher = panel.Launcher(self.client, desktop)
        active = dict(desktopState="running", desktopVersion="26.1.40", toolsConnected=True, answers=1,
                      liveMode=self.request["mode"], liveRoles=self.request["roles"])
        desktop.status.return_value = active
        change = dict(self.request, action="apply_roles", roles={"Codex": "reviewer", "DIP": "free"})
        self.assertEqual(launcher.handle(change)["machine_error_code"], "WBP_CUSTOM_LAUNCH_CHANGED")
        desktop.change_roles.assert_not_called()
        self.assertEqual(launcher.handle({"action": "status"})["liveRoles"], self.request["roles"])
        child = Mock(pid=42)
        child.poll.return_value = None
        self.client.process = child
        self.client.workspace = SimpleNamespace(mode="settings", inspect_only=True)
        viewer = launcher.handle({"action": "settings", "pane": "profiles"})
        self.client.launch.assert_called_once_with("settings", {}, inspect_only=True)
        self.assertEqual((viewer["helperPid"], viewer["inspectSettings"]), (42, True))
        current = launcher.handle({"action": "status"})
        self.assertTrue(current["inspectSettings"] and current["opened"])
        self.assertEqual(current["desktopState"], "running")
        desktop.focus.return_value = dict(active, status="ok", window=88)
        focused = launcher.handle({"action": "focus"})
        self.assertEqual(focused["desktopPid"], 88)
        self.assertEqual(focused["liveMode"], self.request["mode"])
        self.client.focus.assert_not_called()
        desktop.change_roles.return_value = dict(active, status="ok", opened=True, liveRoles=change["roles"])
        self.assertEqual(launcher.handle(change)["liveRoles"], change["roles"])
        self.assertEqual(launcher.handle(dict(change, extra=True))["machine_error_code"], "WBP_LAUNCHER_REQUEST")
        self.assertEqual(launcher.handle(dict(change, revision="stale"))["machine_error_code"],
                         "WBP_CUSTOM_LAUNCH_CHANGED")
        desktop.change_roles.assert_called_once_with(change["mode"], change["roles"], self.revision)
        desktop.launch.assert_not_called()

    def test_draft_binding_changes_on_rename_new_model_or_unavailable_client(self):
        from wild_boar_proxy.custom_profiles import ProfileBinding

        self.binding = ProfileBinding("example", "Local", "free", "a" * 64, ())
        self.capture.return_value = self.binding, self.engine
        self.client._launch_with_selection.side_effect = lambda: (self.client._launch_snapshot(), "b" * 64)
        desktop = Mock(opened=False)
        desktop.status.return_value = {"desktopState": "ready", "desktopVersion": "1.2.3"}
        app = panel.Launcher(self.client, desktop, draft_window="fe21c8e3-d369-4260-8d35-dc52338a9572")

        def tag():
            return app.handle({"action": "status"}).get("draftScope")

        original = tag()
        self.assertTrue(original)
        self.assertEqual(tag(), original)
        self.connections[0]["model"] = "changed"
        model = tag()
        self.registry["nickname"] = "Sherlock"
        renamed = tag()
        self.assertEqual(len({original, model, renamed}), 3)
        desktop.status.return_value = {"desktopState": "update"}
        self.assertIsNone(tag())
        desktop.status.return_value = {"desktopState": "ready"}
        desktop.opened = True
        self.assertIsNone(tag())

    def test_preset_scope_survives_new_panel_but_not_profile_roster_or_connection_changes(self):
        from wild_boar_proxy.custom_profiles import ProfileBinding

        self.binding = binding = ProfileBinding("example", "Local", "free", "a" * 64, ())
        self.capture.return_value = binding, self.engine
        generation = "b" * 64
        self.client._launch_with_selection.side_effect = lambda: (self.client._launch_snapshot(), generation)
        desktop = Mock(opened=False)
        desktop.status.return_value = {"desktopState": "ready", "desktopVersion": "1.2.3"}

        def reopen():
            status = panel.Launcher(self.client, desktop, draft_window=str(panel.uuid.uuid4())).handle({"action": "status"})
            self.assertEqual(status["status"], "ok", status.get("machine_error_code"))
            return status

        first = reopen()
        self.assertRegex(first.get("presetScope", ""), "^[0-9a-f]{64}$")
        self.revision = "cd" * 32
        desktop.status.return_value["desktopVersion"] = "1.2.4"
        again = reopen()
        self.assertNotEqual(first["draftScope"], again["draftScope"])
        self.assertEqual(first["presetScope"], again["presetScope"])
        self.assertNotIn("never-emit", json.dumps(again))
        generation = "c" * 64
        self.assertNotEqual(first["presetScope"], reopen()["presetScope"])
        generation = "b" * 64
        self.binding = binding._replace(account="d" * 64)
        self.capture.return_value = self.binding, self.engine
        self.assertNotEqual(first["presetScope"], reopen()["presetScope"])
        self.binding = binding
        self.capture.return_value = self.binding, self.engine
        self.connections[0]["model"] = "another"
        self.assertNotEqual(first["presetScope"], reopen()["presetScope"])
        self.connections[0]["model"] = "test-flash"
        self.registry["nickname"] = "another"
        self.assertNotEqual(first["presetScope"], reopen()["presetScope"])
        generation = None
        self.assertNotIn("presetScope", reopen())
        generation = "b" * 64
        desktop.status.return_value["desktopState"] = "blocked"
        self.assertNotIn("presetScope", reopen())

    def test_draft_scope_follows_the_active_binding_in_the_launch_snapshot(self):
        from wild_boar_proxy.custom_profiles import ProfileBinding
        from wild_boar_proxy.custom_providers import DesktopProviders

        binding = ProfileBinding("example", "Local", "free", "a" * 64, ())
        self.capture.return_value = binding, self.engine
        adapter = Mock(spec=DesktopProviders)
        adapter.keys = Mock()
        adapter.public_connections.return_value = self.connections
        adapter.snapshot.return_value = ({}, [], [{"alias": "DIP"}])
        state = Mock(live_dispatch_authorized=True, adapter=adapter)
        state.registry_document.return_value = self.registry
        desktop = Mock(opened=False)
        desktop.status.return_value = {"desktopState": "ready", "desktopVersion": "1.2.3"}
        app = panel.Launcher(panel.NativeClient(self.engine, state), desktop,
                             draft_window="fe21c8e3-d369-4260-8d35-dc52338a9572")

        def status():
            with patch("wild_boar_proxy.custom_profiles.Profiles") as profiles:
                profiles.return_value.capture.return_value = binding, self.engine
                reply = app.handle({"action": "status"})
            self.assertEqual(reply["status"], "ok", reply)
            return reply

        # A key replacement leaves the displayed name, model and readiness unchanged.
        adapter.keys.selection.side_effect = ["b" * 64, "b" * 64, "c" * 64]
        first, same, replaced = status(), status(), status()
        self.assertEqual(adapter.keys.selection.call_count, 3)
        self.assertEqual(first["draftScope"], same["draftScope"])
        self.assertNotEqual(first["revision"], replaced["revision"])
        self.assertNotEqual(first["draftScope"], replaced["draftScope"])
        self.assertNotIn("c" * 64, json.dumps(replaced))
        adapter.keys = None
        self.assertNotIn("draftScope", status())
        adapter.keys = Mock()
        adapter.keys.selection.return_value = "incomplete"
        self.assertNotIn("draftScope", status())
        adapter.keys.selection.return_value = "b" * 64
        self.connections[0]["transport"] = self.actors[1]["transport"] = "cli"
        self.assertNotIn("draftScope", status())

    def test_idle_status_and_all_roles(self):
        self.assertEqual(self.panel.handle(self.request)["status"], "blocked")
        result = self.panel.handle({"action": "status"})
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["profile"], "Fixture")
        self.assertEqual(result["plan"], "free")
        self.assertEqual(result["revision"], self.revision)
        self.assertEqual([x["id"] for x in result["roles"]], list(ROLES))
        self.assertTrue(result["apiReady"] and result["primaryReady"])
        self.assertNotIn("never-emit", json.dumps(result))
        self.engine._verify_profile.assert_called()
        self.client.launch.assert_not_called()
        for mode, aliases in (("chatgpt_only", ["Codex"]), ("api_only", ["DIP"]),
                              ("chatgpt_plus_api", ["Codex", "DIP"])):
            for role in [*ROLES, {"custom": "Проверь основной вывод."}]:
                with self.subTest(mode=mode, role=role):
                    choices = {a: role for a in aliases}
                    request = dict(self.request, mode=mode, roles=choices)
                    result = self.panel.handle(request)
                    self.assertEqual(result["status"], "ok")
                    self.assertTrue(result["opened"])
                    self.assertNotIn("pid", result)
                    self.client.launch.assert_called_with(mode, choices, launch_revision=self.revision)

    def test_no_assumption_of_delivery_or_silent_switch(self):
        self.panel.handle({"action": "status"})
        self.revision = "cd" * 32
        changed = self.panel.handle(self.request)
        self.assertEqual(changed["machine_error_code"], "WBP_CUSTOM_LAUNCH_CHANGED")
        self.assertEqual(self.panel.handle(dict(self.request, revision=self.revision))["status"], "blocked")
        self.status["workflow_health"]["live_configuration_ready"] = False
        result = self.panel.handle({"action": "status"})
        self.assertFalse(result["apiReady"])
        self.assertTrue(result["primaryReady"])
        self.assertEqual(self.panel.handle(dict(self.request, revision=self.revision))["status"], "blocked")
        self.client.launch.assert_not_called()
        self.assertEqual(self.panel.handle(dict(self.request, mode="chatgpt_only",
                                                roles={"Codex": ""}, revision=self.revision))["status"], "ok")

    def test_unavailable_speed_preference_explained_without_echo_or_fallback(self):
        self.assertEqual(self.panel.handle({"action": "status"})["status"], "ok")
        self.engine._verify_profile.side_effect = CompanionError("WBP_COMPANION_SPEED_UNSUPPORTED", "never-emit")
        packet = self.panel.handle({"action": "status"})
        self.assertEqual(packet["machine_error_code"], "WBP_LAUNCHER_PROFILE")
        self.assertIn("скорости", packet["human_message"])
        self.assertNotIn("never-emit", json.dumps(packet))
        self.assertFalse(self.panel.presented)
        self.assertEqual(self.panel.handle(self.request)["status"], "blocked")
        self.client.launch.assert_not_called()

    def test_profile_unavailable_and_bad_team(self):
        self.engine._verify_profile.side_effect = CompanionError("WBP_COMPANION_PROFILE_UNAVAILABLE", "never-emit")
        problem = self.panel.handle({"action": "status"})
        self.assertEqual(problem["machine_error_code"], "WBP_LAUNCHER_PROFILE")
        self.assertIn("Отдельный профиль", problem["human_message"])
        self.assertNotIn("never-emit", json.dumps(problem))
        self.assertNotIn("actors", problem)
        self.assertEqual(self.panel.handle(self.request)["status"], "blocked")
        self.client.launch.assert_not_called()
        self.engine._verify_profile.side_effect = CompanionError("PRIVATE", "never-emit")
        for request in ({"action":"status"}, self.request):
            packet = self.panel.handle(request)
            self.assertEqual(packet["status"], "blocked")
            self.assertNotIn("never-emit", json.dumps(packet))
        self.engine._verify_profile.side_effect = None
        self.capture.return_value = object(), self.engine
        self.assertEqual(self.panel.handle({"action":"status"})["status"], "blocked")
        self.capture.return_value = self.binding, self.engine
        self.connections[0]["alias"] = "Other"
        self.assertFalse(self.panel.handle({"action": "status"})["apiReady"])
        self.assertEqual(self.panel.handle(self.request)["status"], "blocked")
        self.client.launch.assert_not_called()

    def test_interrupted_team_confirmation_only_recovers_never_launches(self):
        desktop = Mock(opened=False, problem=False)
        self.client.companion = self.engine
        self.engine._verify_profile.side_effect = CompanionError("WBP_COMPANION_PROFILE_UNAVAILABLE", "private")
        launcher = panel.Launcher(self.client, desktop)
        with patch("wild_boar_proxy.desktop_direct.InterruptedDirect.inspect", side_effect=ValueError), \
                patch("wild_boar_proxy.desktop_skill.InterruptedTeam.inspect") as probe:
            offer = launcher.handle({"action": "status"})
            self.assertEqual(offer["status"], "blocked")
            self.assertTrue(offer["preview"]["canRestore"])
            self.assertFalse(offer["preview"]["primaryReady"] or offer["preview"]["apiReady"])
            self.assertNotIn("revision", offer)
            probe.return_value.restore.assert_not_called()
            self.assertTrue(launcher.handle({"action": "restore_profile"})["restored"])
            probe.return_value.restore.assert_called_once()
            self.assertEqual(launcher.handle({"action": "restore_profile"})["status"], "blocked")
            self.assertFalse(launcher.presented)
            desktop.launch.assert_not_called()
            self.client.launch.assert_not_called()

    def test_restricted_preview_is_fresh_and_cannot_authorize_launch(self):
        desktop = Mock(opened=False, problem=False)
        self.client.companion = self.engine
        launcher = panel.Launcher(self.client, desktop)
        self.engine._verify_profile.side_effect = CompanionError("WBP_COMPANION_PROFILE_UNAVAILABLE", "never-emit")
        with patch("wild_boar_proxy.desktop_direct.InterruptedDirect.inspect") as inspect:
            problem = launcher.handle({"action": "status"})
            self.assertEqual(problem["status"], "blocked")
            self.assertNotIn("never-emit", json.dumps(problem))
            self.assertNotIn("revision", json.dumps(problem))
            self.assertTrue(problem["preview"]["canRestore"])
            self.assertFalse(problem["preview"]["apiReady"])
            self.assertEqual(launcher.handle(self.request)["status"], "blocked")
            self.assertEqual(launcher.handle({"action": "restore_profile"})["status"], "blocked")
            launcher.handle({"action": "status"})
            self.revision = "fe" * 32
            self.assertEqual(launcher.handle({"action": "restore_profile"})["status"], "blocked")
            inspect.return_value.restore.assert_not_called()
            launcher.handle({"action": "status"})
            self.assertTrue(launcher.handle({"action": "restore_profile"})["restored"])
            self.assertEqual(launcher.handle({"action": "restore_profile"})["status"], "blocked")
            inspect.return_value.restore.assert_called_once()
            self.assertFalse(launcher.presented)
            inspect.side_effect = ValueError()
            preview = launcher.handle({"action": "status"})["preview"]
            self.assertNotIn("canRestore", preview)
            self.assertNotIn("profile", preview)
            self.assertEqual(launcher.handle({"action": "settings"})["status"], "ok")
            self.client.launch.assert_called_once_with("settings", {})
            desktop.launch.assert_not_called()
            desktop.update.assert_not_called()

    def test_no_wrong_commands_or_blank_roles(self):
        self.panel.handle({"action": "status"})
        for request in (None, [], {}, {"action": "settings", "profile":"p"}, {"action":"open_original"},
                        {"action":"status", "text":"hi"}, dict(self.request,revision=0), dict(self.request,roles=[]),
                        dict(self.request, mode="settings"), dict(self.request, mode="chatgpt_only"),
                        dict(self.request, roles={"Codex":"unknown","DIP":""}),
                        dict(self.request, roles={"Codex":"","DIP":{"custom":"  "}}),
                        dict(self.request, roles={"Codex":{"custom":"x"*4097},"DIP":""})):
            self.assertEqual(self.panel.handle(request)["status"], "blocked")
        self.client.launch.assert_not_called()
        self.assertEqual(self.panel.handle({"action":"settings"})["status"], "ok")
        self.client.launch.assert_called_once_with("settings", {})
        self.client.state.live_dispatch_authorized = False
        for request in (self.request, {"action":"settings"}, {"action":"status"}):
            self.assertEqual(self.panel.handle(request)["status"], "blocked")
        self.assertEqual(self.client.launch.call_count,1)

    def test_pipe_replies_one_for_one_without_leaking_arguments(self):
        source=io.BytesIO(b'{}\nnull\nbad\n{"action":"status"}\n')
        output=io.BytesIO()
        panel.serve(self.panel,source,output)
        packets=[json.loads(line) for line in output.getvalue().splitlines()]
        self.assertEqual([row["status"] for row in packets],["blocked","blocked","blocked","ok"])
        self.assertNotIn(b"never-emit",output.getvalue())
        source=io.BytesIO(b'x'*(panel.MAX_FRAME+1)+b'\n{"action":"settings"}\n')
        panel.serve(self.panel,source,io.BytesIO())
        self.client.launch.assert_not_called()

    def test_existing_workspace_is_focused_without_resubmitting_roles(self):
        self.panel.handle({"action":"status"})
        self.client.process=Mock()
        self.client.process.poll.return_value=None
        self.client.focus.return_value={"status":"ok","machine_error_code":"OK","window":18}
        self.assertTrue(self.panel.handle({"action":"status"})["opened"])
        self.assertEqual(self.panel.handle(self.request)["status"],"blocked")
        self.assertEqual(self.panel.handle({"action":"focus"})["status"],"ok")
        self.client.focus.assert_called_once()
        self.client.launch.assert_not_called()

    def test_only_a_confirmed_private_helper_can_be_observed(self):
        desktop = Mock(opened=False)
        desktop.status.return_value = {"desktopState": "update", "desktopVersion": "26.1.40"}
        launcher = panel.Launcher(self.client, desktop)
        child = Mock(pid=42)
        child.poll.return_value = None
        self.client.process = child
        self.client.workspace = SimpleNamespace(mode="settings")
        result = launcher.handle({"action": "settings"})
        self.assertEqual((result.get("helperMode"), result.get("helperPid")), ("settings", 42))
        self.assertNotIn("desktopPid", result)
        status = launcher.handle({"action": "status"})
        self.assertEqual(status["helperMode"], "settings")
        self.assertNotIn("helperPid", status)
        self.assertNotIn("desktopState", status)
        self.client.focus.return_value = self.client.launch.return_value.copy()
        self.client.workspace.mode = "api_only"
        target = launcher.handle({"action": "focus"})
        self.assertEqual((target.get("helperMode"), target.get("helperPid")), ("api_only", 42))
        for value in (None, 1, True, 42.0, "42", 43):
            with self.subTest(value=value):
                self.client.focus.return_value["pid"] = value
                self.assertNotIn("helperPid", launcher.handle({"action": "focus"}))
        self.client.focus.return_value["pid"] = 42
        child.poll.return_value = 0
        self.assertNotIn("helperPid", launcher.handle({"action": "focus"}))
        child.poll.return_value = None
        self.client.workspace.mode = "chatgpt_plus_api"
        self.assertNotIn("helperMode", launcher.handle({"action": "status"}))
        self.assertNotIn("helperPid", launcher.handle({"action": "focus"}))
        self.client.process = None
        self.client.workspace = None
        self.assertNotIn("helperPid", launcher.handle({"action": "focus"}))
        self.assertEqual(launcher.handle({"action": "status"})["desktopState"], "update")
        desktop.update.assert_not_called()
        desktop.launch.assert_not_called()

    def test_exclusive_owner_without_persistent_markers(self):
        with tempfile.TemporaryDirectory() as path:
            root=Path(path).resolve()
            with panel.controller_lease(root):
                with self.assertRaises(BlockingIOError), panel.controller_lease(root):
                    self.fail("overlapping desktop controllers")
            with panel.controller_lease(root):
                self.assertEqual(list(root.iterdir()),[])

    def test_first_party_team_requires_api_but_each_independent_mode_still_works(self):
        desktop = Mock(opened=False)
        desktop.status.return_value = {"desktopState": "ready", "desktopVersion": "26.1.40"}
        desktop.launch.return_value = {"status": "ok", "window": 72}
        launcher = panel.Launcher(self.client, desktop)
        self.assertTrue(launcher.handle({"action": "status"})["apiReady"])
        self.actors.append(dict(alias="Kim", primary=False, provider="kimi", transport="cli"))
        self.connections.append(dict(alias="Kim", ready=True, model="CLI", provider="kimi", transport="cli"))
        self.revision = "cd" * 32
        self.assertEqual(launcher.handle(self.request)["machine_error_code"], "WBP_CUSTOM_LAUNCH_CHANGED")
        for together in (True, False):
            with self.subTest(api_and_cli=together):
                if not together:
                    self.actors.pop(1)
                    self.connections.pop(0)
                    self.revision = "ef" * 32
                status = launcher.handle({"action": "status"})
                self.assertTrue(status["primaryReady"] and status["apiReady"])
                roles = {a["alias"]: "developer" for a in self.actors}
                request = dict(self.request, roles=roles, revision=self.revision)
                blocked = launcher.handle(request)
                self.assertEqual(blocked["machine_error_code"], "WBP_DESKTOP_API_ONLY")
                self.assertIn("CLI", blocked["human_message"])
                self.assertFalse(status["desktopTeamSupported"])
                desktop.launch.assert_not_called()
                self.client.launch.assert_not_called()
        codex = dict(request, mode="chatgpt_only", roles={"Codex": "developer"})
        self.assertTrue(launcher.handle(codex)["opened"])
        desktop.launch.assert_called_once_with("chatgpt_only", codex["roles"], self.revision)
        helpers = dict(request, mode="api_only", roles={"Kim": "developer"})
        self.assertTrue(launcher.handle(helpers)["opened"])
        self.client.launch.assert_called_once_with("api_only", helpers["roles"], launch_revision=self.revision)

    def test_free_is_a_distinct_api_role_in_the_official_pair(self):
        desktop = Mock(opened=False)
        desktop.status.return_value = {"desktopState": "ready"}
        desktop.launch.return_value = {"status": "ok", "window": 101, "toolsConnected": False, "answers": 0,
                                       "desktopState": "running", "desktopVersion": "26.1.40"}
        launcher = panel.Launcher(self.client, desktop)
        roles = launcher.handle({"action": "status"})["roles"]
        self.assertIn({"id": "free", "title": "Свободная"}, roles)
        self.assertIn({"id": "", "title": "Без роли"}, roles)
        invalid = dict(self.request, roles={"Codex": "free", "DIP": "developer"})
        self.assertEqual(launcher.handle(invalid)["status"], "blocked")
        desktop.launch.assert_not_called()
        launcher.handle({"action": "status"})
        pair = {"Codex": "orchestrator", "DIP": "free"}
        launcher.handle(dict(self.request, roles=pair))
        desktop.launch.assert_called_once_with("chatgpt_plus_api", pair, self.revision)
        self.client.launch.assert_not_called()

    def test_api_only_uses_signed_desktop_and_never_falls_back_to_helper(self):
        desktop = Mock(opened=False)
        launcher = panel.Launcher(self.client, desktop)
        direct = dict(self.request, mode="api_only", roles={"DIP": "orchestrator"})
        for state in ("blocked", "update"):
            desktop.status.return_value = {"desktopState": state}
            launcher.handle({"action": "status"})
            self.assertEqual(launcher.handle(direct)["machine_error_code"], "WBP_DESKTOP_CHECK_REQUIRED")
            desktop.launch.assert_not_called()
        desktop.status.return_value = {"desktopState": "ready"}
        launcher.handle({"action": "status"})
        desktop.launch.return_value = {"status": "blocked", "machine_error_code": "WBP_DESKTOP_PROFILE",
                                       "human_message": "Проверка не пройдена."}
        self.assertEqual(launcher.handle(direct)["machine_error_code"], "WBP_DESKTOP_PROFILE")
        desktop.launch.assert_called_once_with("api_only", direct["roles"], self.revision)
        self.client.launch.assert_not_called()
        desktop.launch.return_value = {"status": "ok", "window": 101, "toolsConnected": False, "answers": 0,
                                       "desktopState": "running", "desktopVersion": "26.1.40",
                                       "directModel": "test-flash"}
        desktop.launch.side_effect = lambda *a: setattr(desktop, "opened", True) or desktop.launch.return_value
        result = launcher.handle(direct)
        self.assertEqual((result["desktopPid"], result["directModel"]), (101, "test-flash"))
        self.client.launch.assert_not_called()

    def test_native_signed_window_required_and_update_never_opens(self):
        desktop = Mock(opened=False)
        launcher = panel.Launcher(self.client, desktop)
        desktop.status.return_value = {"desktopState": "update", "desktopVersion": "26.1.40"}
        self.assertEqual(launcher.handle({"action": "status"})["desktopState"], "update")
        self.assertEqual(launcher.handle(self.request)["machine_error_code"], "WBP_DESKTOP_CHECK_REQUIRED")
        verify = {"action": "verify_update", "revision": self.revision, "version": "26.1.40"}
        self.assertEqual(launcher.handle(dict(verify, account="other"))["status"], "blocked")
        desktop.update.assert_not_called()
        desktop.status.return_value = {"desktopState": "ready", "desktopVersion": "26.1.40"}
        desktop.update.return_value = {"status": "ok"}
        checked = launcher.handle(verify)
        self.assertEqual(checked["desktopState"], "ready")
        self.assertTrue(checked["desktopTeamSupported"])
        desktop.update.assert_called_once_with("26.1.40")
        desktop.launch.assert_not_called()
        desktop.launch.return_value = {"status": "blocked", "machine_error_code": "WBP_DESKTOP_PROFILE",
                                       "human_message": "Проверка не пройдена."}
        self.assertEqual(launcher.handle(self.request)["machine_error_code"], "WBP_DESKTOP_PROFILE")
        self.client.launch.assert_not_called()
        def launch(*args):
            desktop.opened = True
            return {"status": "ok", "window": 72, "desktopState": "running", "desktopVersion": "26.1.40",
                    "toolsConnected": False, "answers": 0}
        desktop.launch.side_effect = launch
        opened = launcher.handle(self.request)
        self.assertEqual(opened["desktopPid"], 72)
        self.assertFalse(opened["toolsConnected"])
        self.assertEqual(launcher.handle({"action": "settings"})["status"], "blocked")
        for mode in ("api_only", "chatgpt_only", "chatgpt_plus_api"):
            self.assertEqual(launcher.handle(dict(self.request, mode=mode))["machine_error_code"], "WBP_CUSTOM_OPEN")
        self.client.launch.assert_not_called()
        desktop.launch.assert_called()
        desktop.focus.return_value = {**launch(), "toolsConnected": True, "answers": 2}
        status = launcher.handle({"action": "focus"})
        self.assertTrue(status["toolsConnected"])
        self.assertEqual(status["answers"], 2)
        self.client.launch.assert_not_called()
        self.client.focus.assert_not_called()


class ControllerIntegrationTests(unittest.TestCase):
    def test_native_storage_problem_halts_before_controller_and_reports_only_local_stages(self):
        from wild_boar_proxy import workflow_desktop_release as release
        with tempfile.TemporaryDirectory() as work:
            home = Path(work).resolve()
            root = home / "data area"
            root.mkdir(mode=0o700)
            for name in ("home", "profile", "managed"):
                (root / name).mkdir()
            config = home / release.DEPLOYMENT_CONFIG
            config.parent.mkdir(parents=True)
            config.write_text(json.dumps({"data_root": str(root), "port": 8989,
                                          "owner_authorization_phrase": "never-emit"}))
            config.chmod(0o600)
            read, write = os.pipe()
            source, sink = os.pipe()
            with (os.fdopen(read, "rb") as stream, os.fdopen(write, "wb"),
                  os.fdopen(source, "rb") as replies, os.fdopen(sink, "wb") as target,
                  patch.object(release.pwd, "getpwuid", return_value=SimpleNamespace(pw_dir=work)),
                  patch.object(release, "configure_process") as configure,
                  patch.object(release, "load_workflow_companion", side_effect=PermissionError("never-emit")),
                  patch.object(sys, "platform", "darwin"),
                  patch.object(sys, "stdin", SimpleNamespace(buffer=stream)),
                  patch.object(sys, "stdout", SimpleNamespace(buffer=target)),
                  patch.object(sys, "stderr", io.StringIO()) as err,
                  patch.dict(os.environ, {"WBP_BOOT_EVENTS": "1"})):
                self.assertEqual(release.main(["--native-launcher"]), 4)
                self.assertNotIn("WBP_BOOT_EVENTS", os.environ)
                self.assertNotIn("never-emit", err.getvalue())
                target.close()
                self.assertEqual([json.loads(line) for line in replies], [
                    {"boot": stage} for stage in ("settings", "storage", "profile")])
                configure.assert_not_called()
            config.chmod(0o644)
            progress = Mock()
            with self.assertRaises(ValueError):
                release.load_deployment(config, progress=progress)
            progress.assert_not_called()

    def test_native_boot_reports_only_an_opted_in_pipe_and_fixed_stage_names(self):
        from wild_boar_proxy import workflow_desktop_release as release
        read, write = os.pipe()
        source, sink = os.pipe()
        with (os.fdopen(read, "rb") as stream, os.fdopen(write, "wb"),
              os.fdopen(source, "rb") as replies, os.fdopen(sink, "wb") as target):
            release.boot_progress(False, stream, target, "storage")
            release.boot_progress(True, stream, io.BytesIO(), "storage")
            with self.assertRaises(ValueError):
                release.boot_progress(True, stream, target, "not-a-stage")
            for stage in ("settings", "storage", "profile", "controller", "checking"):
                release.boot_progress(True, stream, target, stage)
            target.close()
            self.assertEqual([json.loads(line) for line in replies], [
                {"boot": stage} for stage in ("settings", "storage", "profile", "controller", "checking")])

    def test_only_the_owned_workspace_can_receive_focus(self):
        client = panel.NativeClient(Mock(), Mock())
        self.assertEqual(client.focus()["machine_error_code"], "WBP_CUSTOM_CLOSED")
        child = Mock()
        child.poll.return_value = None
        client.window = {"status": "ok", "window": 2}
        client.process = child
        client.workspace = Mock(mode="chatgpt_plus_api")
        with patch.object(client, "_emit") as send:
            client.workspace.require_profile.side_effect = CompanionError("WBP_CUSTOM_PROFILE_CHANGED", "")
            client.state.live_dispatch_authorized = True
            self.assertEqual(panel.Launcher(client).handle({"action": "focus"})["status"], "blocked")
            send.assert_not_called()
            client.workspace.require_profile.side_effect = None
            self.assertTrue(client.focus()["reused"])
            send.assert_called_once_with(child, {"event": "focus"})
            child.poll.return_value = 0
            self.assertEqual(client.focus()["status"], "blocked")
            send.assert_called_once()

    def test_private_status_roundtrip_uses_only_fixture_team_and_no_dispatch(self):
        from tests.test_desktop_connections import MemoryItems
        from tests.test_custom_workspace import WorkspaceTests
        fixture = WorkspaceTests()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        # A legacy provider file cannot authorize native dispatch. Add an
        # approved destination explicitly, then reopen with no key reads.
        with patch("wild_boar_proxy.mac_credentials.MacKeychain.read", side_effect=AssertionError):
            fixture.providers.use_keychain(fixture.base, MemoryItems())
            self.assertFalse(fixture.providers.connections()[0]["ready"])
            options = fixture.providers.catalogue()
            fixture.providers.keys.change(dict(provider="deepseek", region="Global", workspace="",
                                               base="https://api.deepseek.com", operation="add",
                                               revision=options["keyRevision"]), "fixture-service-key", options["slots"])
        with (patch.object(panel, "owner_authorization_phrase_present", return_value=True),
              patch.object(fixture.base, "_verify_profile"),
              patch("wild_boar_proxy.mac_credentials.MacKeychain.read", side_effect=AssertionError) as read_key,
              patch.object(panel.NativeClient, "launch") as start):
            root = fixture.base.root.parent
            read, write = os.pipe()
            source, sink = os.pipe()
            with (os.fdopen(read, "rb") as stream, os.fdopen(source, "rb") as replies,
                  os.fdopen(sink, "wb") as target):
                with os.fdopen(write, "wb") as send:
                    send.write(b'{"action":"status"}\n')
                self.assertEqual(panel.run(root, fixture.base, "", stream, target), 0)
                reply = json.loads(replies.readline())
                self.assertEqual(reply["status"], "ok")
                self.assertTrue(reply["primaryReady"] and reply["apiReady"])
                read_key.assert_not_called()
                self.assertNotIn("fixture-service-key", str(reply))
                self.assertEqual([a["alias"] for a in reply["actors"]], ["Codex", "DIP"])
                self.assertNotIn("unit-value-only", str(reply))
                self.assertNotIn(fixture.base.account_sha256, str(reply))
                start.assert_not_called()
                fixture.network.assert_not_called()

    def test_missing_authority_or_non_pipe_cannot_boot(self):
        root = Path("/nonexistent")
        companion = SimpleNamespace(custom=True, root=root / "dedicated")
        with patch.object(panel, "DesktopProviders") as provider:
            self.assertEqual(panel.run(root, companion, "", None, None), 2)
            self.assertEqual(panel.run(root, None, "", None, None), 2)
            with (patch.object(panel, "owner_authorization_phrase_present", return_value=True),
                  tempfile.TemporaryFile() as regular):
                self.assertEqual(panel.run(root, companion, "", regular, regular), 2)
                self.assertEqual(panel.run(root / "other", companion, "", None, None), 2)
            provider.assert_not_called()


def native_start_fixture():
    actors = [{"alias": "Codex", "provider": "chatgpt", "primary": True}]
    for alias, provider in (("DIP", "deepseek"), ("Kim", "kimi"), ("Check", "qwen")):
        actors.append({"alias": alias, "provider": provider, "primary": False, "ready": True,
                       "transport": "api", "model": provider + "-fixture"})
    return {
        "status": "ok", "profile": "Fixture Free", "plan": "free", "revision": "start",
        "apiReady": True, "primaryReady": True, "desktopTeamSupported": True, "actors": actors,
        "roles": [{"id": role, "title": titles[0]} for role, titles in ROLES.items()],
    }


def compile_start(exe):
    source = Path(panel.__file__).resolve().parent
    case = Path(__file__).parent / "native/StartControls.swift"
    shutil.copytree(source / "Graphite", exe.parent / "Graphite", dirs_exist_ok=True)
    subprocess.run(["/usr/bin/xcrun", "swiftc", "-swift-version", "5", "-parse-as-library", "-D",
                    "LAUNCHER_TESTS", str(source / "CustomWidgets.swift"), str(source / "Graphite.swift"),
                    *map(str, sorted((source / "MacLauncher").glob("*.swift"))), str(case),
                    "-o", str(exe)], timeout=150, check=True)


@unittest.skipUnless(sys.platform == "darwin", "Native start controls require AppKit")
class NativeMacTests(unittest.TestCase):
    def test_native_panel(self):
        with tempfile.TemporaryDirectory() as folder:
            exe = Path(folder) / "start"
            compile_start(exe)
            media, mount = Path(folder) / "image", Path(folder) / "mounted image"
            app = "WildBoarProxy.app"
            (media / app).mkdir(parents=True)
            mount.mkdir()
            image = Path(folder) / "fixture.dmg"
            installed = Path(folder) / "Local copy" / app
            hdi = "/usr/bin/hdiutil"
            subprocess.run([hdi, "create", "-quiet", "-format", "UDZO", "-fs", "HFS+", "-srcfolder", media, image],
                           check=True, timeout=30)
            subprocess.run([hdi, "attach", "-quiet", "-readonly", "-nobrowse", "-mountpoint", mount, image],
                           check=True, timeout=30)
            try:
                shutil.copytree(mount / app, installed)
                subprocess.run([exe, "--install-location", mount / app, installed], cwd=folder, check=True, timeout=15)
            finally:
                subprocess.run([hdi, "detach", "-quiet", mount], check=True, timeout=30)
            script = Path(folder) / "setup simulator"
            imports = [str(Path(panel.__file__).resolve().parents[1]), str(Path(__file__).resolve().parents[1])]
            fixture = ("import sys; sys.path[:0]=" + repr(imports) + "; "
                       "from tests.test_personal_install import simulated_setup; raise SystemExit(simulated_setup())")
            script.write_text("#!/bin/sh\n"
                              "test \"$#\" = 1 && test \"$1\" = --native-setup && test -z \"$FIXTURE_PARENT\" || exit 2\n"
                              "exec " + shlex.join([sys.executable, "-I", "-B", "-c", fixture,
                                                  str(script) + ".clicked"]) + "\n")
            script.chmod(0o700)
            subprocess.run([exe, "--personal", script], cwd=folder, timeout=30, check=True,
                           env=dict(os.environ, FIXTURE_PARENT="not-in-the-child"))
            lifecycle = Path(folder) / "lifecycle simulator"
            home = Path(folder) / "synthetic-account-home"
            home.mkdir(mode=0o700)
            peer = ("import sys; sys.path[:0]=" + repr(imports) + "; "
                    "from tests.test_personal_install import simulated_lifecycle; raise SystemExit(simulated_lifecycle())")
            lifecycle.write_text("#!/bin/sh\n"
                                 "test \"$#\" = 1 && test -z \"$FIXTURE_PARENT\" || exit 2\n"
                                 "exec " + shlex.join([sys.executable, "-I", "-B", "-c", peer, str(home),
                                                       str(home.parent)]) + ' "$1"\n')
            lifecycle.chmod(0o700)
            subprocess.run([exe, "--lifecycle", lifecycle], cwd=folder, timeout=60, check=True,
                           env=dict(os.environ, FIXTURE_PARENT="not-in-the-child"))
            from wild_boar_proxy.workflow_desktop_release import DEPLOYMENT_CONFIG
            self.assertEqual(list((home / DEPLOYMENT_CONFIG).parent.iterdir()), [])
            from tests.test_native_metrics import make_metrics_peer

            graph_peer = Path(folder) / "metrics controller"
            make_metrics_peer(graph_peer)
            subprocess.run([exe, "--metrics-pipe", graph_peer], cwd=folder, timeout=40, check=True)
            # The synthetic child must receive neither the caller environment
            # nor a web address. It should stay alive for a second request.
            peer = Path(folder) / "controller with spaces"
            peer.write_text(
                "#!/bin/sh\n"
                "test \"$#\" = 1 && test \"$1\" = --native-launcher && test -z \"$FIXTURE_PARENT\" || exit 2\n"
                "test \"$WBP_BOOT_EVENTS\" = 1 || exit 2\n"
                "printf '%s\\n' '{\"boot\":\"settings\"}' '{\"boot\":\"storage\"}'\n"
                "printf '%s\\n' '{\"boot\":\"profile\"}' '{\"boot\":\"controller\"}' '{\"boot\":\"checking\"}'\n"
                "read -r line && printf '%s\\n' '{\"status\":\"ok\",\"marker\":\"local\"}'\n"
                "read -r line && printf '%s\\n' '{\"status\":\"blocked\"}'\n"
            )
            peer.chmod(0o700)
            switching = Path(str(peer) + ".switch")
            switching.write_text(
                "#!/bin/sh\n"
                "test \"$1\" = --native-launcher || exit 2\n"
                "read -r line || exit 2\n"
                "printf '{\"status\":\"ok\",\"worker\":%s,\"window\":\"%s\"}\\n' \"$$\" \"$WBP_DRAFT_WINDOW\"\n"
                "read -r line || exit 0\n"
                "printf '%s\\n' '{\"status\":\"ok\",\"machine_error_code\":\"OK\","
                "\"changeProfile\":\"profile_switch\"}'\n"
                "/bin/sleep 0.1\n"
            )
            switching.chmod(0o700)
            for name, packet in (
                ("setup", {"status": "blocked", "machine_error_code": "WBP_SETUP_PROFILE_REQUIRED",
                           "human_message": "Нужен профиль."}),
                ("partial", {"status": "ok", "machine_error_code": "WBP_SETUP_PROFILE_REQUIRED",
                             "human_message": "invalid"}),
            ):
                sample = Path(str(peer) + "." + name)
                sample.write_text("#!/bin/sh\nread -r line\nprintf '%s\\n' '{\"boot\":\"settings\"}' '"
                                  + json.dumps(packet, ensure_ascii=False) + "'\nexit 2\n")
                sample.chmod(0o700)
            runtime = Path(str(peer) + ".missing")
            runtime.write_text("#!/bin/sh\nread -r line\nexit 127\n")
            runtime.chmod(0o700)
            late = Path(folder) / "late"
            # Closing the input pipe does not interrupt a file open. The
            # first process must be retired before another status can retry.
            for stage in ("storage", "profile"):
                stalled = late.with_suffix("." + stage)
                advance = "printf '%s\\n' '{\"boot\":\"profile\"}'\n" if stage == "profile" else ""
                stalled.write_text(
                    "#!/bin/sh\n"
                    "read -r line || exit 2\n"
                    "if test -f \"$0.once\"; then printf '%s\\n' '{\"status\":\"ok\",\"marker\":\"recovered\"}'; exit 0; fi\n"
                    ": > \"$0.once\"\n"
                    "printf '%s\\n' '{\"boot\":\"settings\"}' '{\"boot\":\"storage\"}'\n"
                    "/bin/sleep 0.60\n"
                    + advance + "exec /bin/sleep 6\n"
                )
                stalled.chmod(0o700)
            closed = Path(folder) / "closed"
            closed.write_text("#!/bin/sh\nread -r line || exit 2\nexec 1>&-\nexec /bin/sleep 6\n")
            closed.chmod(0o700)
            active = Path(folder) / "active"
            # An established controller can own a real window. A timeout on
            # another status cannot kill it or initiate a replacement.
            active.write_text(
                "#!/bin/sh\nread -r line || exit 2\n"
                "printf '%s\\n' '{\"status\":\"ok\",\"opened\":true}'\n"
                "read -r line || exit 2\n"
                "/bin/sleep 1\n: > \"$0.intact\"\n"
            )
            active.chmod(0o700)
            deployment = (Path(folder) / "test disk" / "desktops" / "fixture").resolve()
            deployment.mkdir(parents=True, mode=0o700)
            for name in ("home", "profile", "managed"):
                (deployment / name).mkdir(mode=0o700)
            binding = deployment / "workflow-companion.json"
            binding.write_text("{}")
            binding.chmod(0o600)
            settings = (Path(folder) / "deployment.json").resolve()
            settings.write_text(json.dumps({"data_root": str(deployment), "port": 8989,
                                             "owner_authorization_phrase": "fixture"}))
            settings.chmod(0o600)
            result = json.loads(subprocess.check_output(
                [exe, peer, late, closed, active, settings, deployment], cwd=folder,
                timeout=90, env={**os.environ, "FIXTURE_PARENT": "private"},
                input=json.dumps(native_start_fixture()).encode(),
            ))
            self.assertTrue(Path(str(active) + ".intact").is_file())
        self.assertFalse(result["visible"])
        self.assertGreater(result["targets"], 150)
        expected = {"start-mode","start-open","start-refresh","start-settings","start-storage"}
        expected.update({"start-profile-settings", "graph-period", "graph-toggle", "graph-expand",
                         "graph-details", "compact-refresh", "start-recheck"})
        expected.update(f"start-{k}-{i}" for k in ("instruction","role") for i in range(4))
        self.assertEqual(set(result["controls"]), expected)
        aliases = ["Codex", "DIP", "Kim", "Check"]
        self.assertEqual(len(result["launches"]), 30)
        for group, names in enumerate([aliases, aliases[:1], aliases[1:]]):
            for i, role in enumerate([*ROLES, "custom"]):
                launch = result["launches"][group * 10 + i]
                self.assertEqual(launch["roles"], {k: {"custom": f"Задание для {k}"} if role == "custom"
                                                   else role for k in names})
