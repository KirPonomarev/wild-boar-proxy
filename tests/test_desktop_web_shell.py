# SPDX-FileCopyrightText: 2026 Kirill Ponomarev
# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import socket
import tempfile
import threading
import unittest
from unittest import mock
from urllib import error, request

from wild_boar_proxy import desktop_web_shell
from wild_boar_proxy.packaging import WORKFLOW_DESKTOP_RELEASE_VERSION
from wild_boar_proxy.web_design_live_server import (
    FULL_ACTION_PHASE,
    LIVE_READONLY_ACTION_PHASE,
    SANDBOX_ACTION_PHASE,
    OWNER_STANDING_AUTHORIZATION_PHRASE,
    WORKFLOW_ONLY_UI_ACTIONS,
)
from wild_boar_proxy.web_token import WEB_TOKEN_FILENAME, create_web_token


class DesktopWebShellTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.profile_dir = self.root / "profile"
        self.managed_dir = self.profile_dir / "managed"
        self.env_patch = mock.patch.dict(
            os.environ,
            {
                "WBP_PROFILE_DIR": str(self.profile_dir),
                "WBP_MANAGED_DIR": str(self.managed_dir),
            },
            clear=False,
        )
        self.env_patch.start()

    def tearDown(self) -> None:
        self.env_patch.stop()
        self.temp_dir.cleanup()

    def test_workflow_only_blocks_authenticated_client_actions_before_dispatch(self) -> None:
        server, token = desktop_web_shell.build_desktop_web_shell_server(
            port=0,
            action_phase=FULL_ACTION_PHASE,
            owner_authorization_phrase=OWNER_STANDING_AUTHORIZATION_PHRASE,
            workflow_only=True,
        )
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join, 5)
        self.addCleanup(server.shutdown)
        base = f"http://127.0.0.1:{server.server_port}"
        with desktop_web_shell.NO_PROXY_OPENER.open(base + "/", timeout=5) as response:
            page = response.read().decode("utf-8")
        self.assertIn(f'class="window" data-desktop-version="{WORKFLOW_DESKTOP_RELEASE_VERSION}"', page)
        headers = {
            "Authorization": "Bearer " + token.token,
            "X-WBP-CSRF": token.csrf_token,
            "Origin": base,
            "Content-Type": "application/json",
        }
        paths = (
            "/api/action",
            "/api/operator/run",
            "/api/codex/original/launch",
            "/api/codex/app-copy/launch",
            "/api/codex/custom/native-launch",
            "/api/codex/custom/show-window",
            "/api/codex/custom/sessions",
        )
        with mock.patch.object(server.RequestHandlerClass, "_dispatch_post_route") as dispatch:
            for path in paths:
                with self.subTest(path=path):
                    payload = (
                        b'{"ui_action":"launch_custom_client_native"}'
                        if path == "/api/action"
                        else b"{}"
                    )
                    req = request.Request(base + path, data=payload, headers=headers)
                    with self.assertRaises(error.HTTPError) as rejected:
                        desktop_web_shell.NO_PROXY_OPENER.open(req, timeout=5)
                    with rejected.exception as response:
                        self.assertEqual(response.code, 403)
                        self.assertEqual(json.load(response)["machine_error_code"], "WEB_WORKFLOW_ONLY_ROUTE_BLOCKED")
            dispatch.assert_not_called()

        req = request.Request(
            base + "/api/action", headers=headers,
            data=b'{"ui_action":"delegate_workflow_chat","session":"s","alias":"Codex","dip_role":"","text":"x","sequence":1}',
        )
        with self.assertRaises(error.HTTPError) as rejected:
            desktop_web_shell.NO_PROXY_OPENER.open(req, timeout=5)
        with rejected.exception as response:
            self.assertEqual(response.code, 403)
            self.assertEqual(json.load(response)["machine_error_code"], "WEB_WORKFLOW_ONLY_ROUTE_BLOCKED")

        status = desktop_web_shell._fetch_json(base + "/api/workflow/status")
        self.assertNotEqual(status.get("machine_error_code"), "WEB_WORKFLOW_ONLY_ROUTE_BLOCKED")
        actions = desktop_web_shell._fetch_json(base + "/api/actions")
        self.assertEqual(actions["action_phase"], "workflow_only")
        self.assertEqual(set(actions["actions"]), WORKFLOW_ONLY_UI_ACTIONS)
        with mock.patch(
            "wild_boar_proxy.web_design_live_server.run_ui_action",
            return_value={"status": "ok"},
        ) as run_action:
            req = request.Request(
                base + "/api/action",
                data=b'{"ui_action":"api_route_profile","route_id":"wbp-deepseek-chat"}',
                headers=headers,
            )
            with desktop_web_shell.NO_PROXY_OPENER.open(req, timeout=5) as response:
                self.assertEqual(json.load(response)["status"], "ok")
            run_action.assert_called_once()
            self.assertEqual(run_action.call_args.args[1]["ui_action"], "api_route_profile")
        with self.assertRaises(error.HTTPError) as accounts:
            desktop_web_shell._fetch_json(base + "/api/accounts-readonly")
        with accounts.exception as response:
            self.assertEqual(response.code, 403)
            self.assertEqual(json.load(response)["machine_error_code"], "WEB_WORKFLOW_ONLY_ROUTE_BLOCKED")

    def test_smoke_proves_local_web_shell_and_web_guards(self) -> None:
        packet, exit_code = desktop_web_shell.run_desktop_web_shell_smoke()

        self.assertEqual(exit_code, 0, packet)
        self.assertEqual(packet["status"], "ok")
        self.assertEqual(packet["machine_error_code"], "OK")
        self.assertEqual(
            packet["desktop_shell"]["strategy"],
            desktop_web_shell.DESKTOP_WEB_SHELL_STRATEGY,
        )
        self.assertEqual(
            packet["desktop_shell"]["entrypoint"],
            desktop_web_shell.DESKTOP_WEB_SHELL_ENTRYPOINT,
        )
        self.assertTrue(packet["server"]["local_only_bind"])
        self.assertFalse(packet["server"]["public_bind_allowed"])
        self.assertEqual(packet["server"]["action_phase"], LIVE_READONLY_ACTION_PHASE)
        self.assertFalse(packet["server"]["full_action_phase_admitted_by_desktop_shell"])
        self.assertTrue(packet["first_screen"]["data_source_live"])
        self.assertTrue(packet["first_screen"]["custom_launch_action_present"])
        self.assertTrue(packet["first_screen"]["agent_alias_packet_present"])
        self.assertTrue(packet["first_screen"]["live_readonly_endpoint_ok"])
        self.assertTrue(packet["first_screen"]["status_truth_present"])
        self.assertTrue(packet["first_screen"]["accounts_readonly_endpoint_ok"])
        self.assertIn("accounts_machine_error_code", packet["first_screen"])
        self.assertTrue(packet["first_screen"]["api_connections_readonly_endpoint_ok"])
        self.assertIn("api_machine_error_code", packet["first_screen"])
        self.assertTrue(packet["web_security"]["web_token_bootstrap_meta_present"])
        self.assertTrue(packet["web_security"]["csrf_bootstrap_meta_present"])
        self.assertTrue(
            packet["web_security"]["web_bootstrap_tokens_delivered_to_browser"]
        )
        self.assertTrue(packet["web_security"]["unauthorized_post_rejected"])
        self.assertEqual(
            packet["action_metadata"]["action_phase"],
            LIVE_READONLY_ACTION_PHASE,
        )
        self.assertEqual(
            packet["action_metadata"]["r1_actions"]["api_route_connect"][
                "availability_state"
            ],
            "disabled_live_action",
        )
        self.assertFalse(packet["packet_contents"]["includes_live_readonly_payload"])
        self.assertFalse(packet["packet_contents"]["includes_accounts_payload"])
        self.assertFalse(packet["packet_contents"]["includes_api_connections_payload"])
        self.assertFalse(packet["packet_contents"]["includes_web_token_value"])
        self.assertFalse(packet["packet_contents"]["includes_csrf_token_value"])
        self.assertFalse(packet["package_boundary"]["evaluated_by_shell_smoke"])
        self.assertTrue(packet["package_boundary"]["requires_package_launchable_verify"])
        self.assertFalse((self.managed_dir / WEB_TOKEN_FILENAME).exists())

    def _companion_server(self):
        companion = mock.Mock(label="Separate account")
        companion.label = "Separate account"
        companion.open.return_value = {"status": "ok", "profile_bound": True, "session": "local-chat"}
        server, token = desktop_web_shell.build_desktop_web_shell_server(
            port=0, action_phase=FULL_ACTION_PHASE, workflow_companion=companion,
            owner_authorization_phrase=OWNER_STANDING_AUTHORIZATION_PHRASE,
        )
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join, 5)
        self.addCleanup(server.shutdown)
        base = f"http://127.0.0.1:{server.server_port}"
        headers = {
            "Authorization": "Bearer " + token.token,
            "X-WBP-CSRF": token.csrf_token,
            "Origin": base,
            "Content-Type": "application/json",
        }
        self.assertEqual(desktop_web_shell._fetch_json(base + "/api/actions")["action_phase"], "workflow_companion")
        return companion, base, headers

    def test_companion_mode_rejects_profile_and_route_overrides(self) -> None:
        companion, base, headers = self._companion_server()
        for path, data in (
            ("/api/action", b'{"ui_action":"open_workflow_companion","profile":"other"}'),
            ("/api/action", b'{"ui_action":"open_workflow_chat","mode":"chatgpt_only","profile":"other"}'),
            ("/api/action", b'{"ui_action":"message_workflow_chat","session":"s","alias":"DIP","role":"r",'
                            b'"text":"hello","route_id":"other"}'),
            ("/api/action", b'{"ui_action":"delegate_workflow_chat","session":"s","alias":"Codex","dip_role":"r",'
                            b'"text":"hello","sequence":1,"route_id":"other"}'),
            ("/api/action", b'{"ui_action":"launch_custom_client_native"}'),
            ("/api/codex/custom/native-launch", b"{}"),
        ):
            request_open = request.Request(base + path, data=data, headers=headers)
            with self.assertRaises(error.HTTPError) as rejected:
                desktop_web_shell.NO_PROXY_OPENER.open(request_open, timeout=5)
            with rejected.exception as response:
                self.assertEqual(response.code, 403)
                self.assertEqual(json.load(response)["machine_error_code"], "WEB_WORKFLOW_ONLY_ROUTE_BLOCKED")
        companion.open.assert_not_called()
        companion.open_chat.assert_not_called()
        companion.message.assert_not_called()
        companion.delegate.assert_not_called()

    def test_restarted_panel_has_a_fresh_public_generation_and_rejects_prior_actions(self):
        _, before, old = self._companion_server()
        _, after, _ = self._companion_server()
        identities = []
        for origin in (before, after):
            page = desktop_web_shell._fetch_text(origin + "/?screen=quick-start")
            packet = desktop_web_shell._fetch_json(origin + "/api/actions")
            identity = packet.get("panel_instance")
            self.assertRegex(identity or "", r"^[0-9a-f]{32}$")
            self.assertEqual(page.count(f'<meta name="wbp-panel-instance" content="{identity}">'), 1)
            self.assertEqual(desktop_web_shell._fetch_json(origin + "/api/actions")["panel_instance"], identity)
            self.assertNotIn(old["Authorization"].split()[-1], json.dumps(packet))
            self.assertNotIn(old["X-WBP-CSRF"], json.dumps(packet))
            identities.append(identity)
        self.assertNotEqual(*identities)
        req = request.Request(after + "/api/action", data=b'{"ui_action":"open_custom_settings"}',
                              headers={**old, "Origin": after})
        with mock.patch("wild_boar_proxy.custom_client.NativeClient.launch") as launch:
            with self.assertRaises(error.HTTPError) as rejected:
                desktop_web_shell.NO_PROXY_OPENER.open(req, timeout=5)
            with rejected.exception as response:
                self.assertEqual(response.code, 401)
                self.assertEqual(json.load(response)["machine_error_code"], "WEB_INGRESS_WEB_TOKEN_REJECTED")
            launch.assert_not_called()

    def test_companion_browser_only_opens_the_native_client(self) -> None:
        companion, base, headers = self._companion_server()
        roles = {"Codex": "reviewer"}
        with mock.patch("wild_boar_proxy.custom_client.NativeClient.launch", return_value={
            "status": "ok", "window": 21, "pid": 42,
        }) as launch:
            action = {"ui_action": "open_custom_codex", "mode": "chatgpt_only", "roles": roles}
            req = request.Request(base + "/api/action", data=json.dumps(action).encode(), headers=headers)
            with desktop_web_shell.NO_PROXY_OPENER.open(req, timeout=5) as response:
                self.assertEqual(json.load(response), {"status": "ok", "window": 21, "pid": 42})
            for invalid in (
                {**action, "profile": "other"}, {**action, "text": "test"},
                {"ui_action": "open_workflow_chat", "mode": "chatgpt_only"},
                {"ui_action": "message_workflow_chat", "session": "local", "alias": "Codex", "text": "test", "role": "r"},
                {"ui_action": "delegate_workflow_chat", "session": "local", "alias": "Codex", "text": "test",
                 "dip_role": "reviewer", "sequence": 1},
                {"ui_action": "open_workflow_companion"},
                {"ui_action": "ask_workflow_companion", "session": "local", "role": "tester", "text": "test"},
                {"ui_action": "close_workflow_companion", "session": "local"},
            ):
                req = request.Request(base + "/api/action", data=json.dumps(invalid).encode(), headers=headers)
                with self.assertRaises(error.HTTPError) as rejected:
                    desktop_web_shell.NO_PROXY_OPENER.open(req, timeout=5)
                self.assertEqual(rejected.exception.code, 403)
            launch.assert_called_once_with("chatgpt_only", roles)
        companion.ask.assert_not_called()
        companion.message.assert_not_called()
        companion.delegate.assert_not_called()
        with self.assertRaises(ValueError):
            desktop_web_shell.build_desktop_web_shell_server(
                port=0, action_phase=FULL_ACTION_PHASE, workflow_only=True, workflow_companion=companion,
                owner_authorization_phrase=OWNER_STANDING_AUTHORIZATION_PHRASE,
            )

    def test_workflow_only_health_check_reads_api_truth_instead_of_legacy_runtime(self) -> None:
        server, token = desktop_web_shell.build_desktop_web_shell_server(
            port=0, action_phase=FULL_ACTION_PHASE, workflow_only=True,
            owner_authorization_phrase=OWNER_STANDING_AUTHORIZATION_PHRASE,
        )
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join, 5)
        self.addCleanup(server.shutdown)
        base = f"http://127.0.0.1:{server.server_port}"
        request_health = request.Request(
            base + "/api/action",
            data=b'{"ui_action":"refresh_health_detail"}',
            headers={
                "Authorization": "Bearer " + token.token,
                "X-WBP-CSRF": token.csrf_token,
                "Origin": base,
                "Content-Type": "application/json",
            },
        )
        workflow = {
            "status": "ok",
            "actor_slots": [{"route_id": "test-deepseek"}],
            "workflow_execution_ready": True,
            "writer": {"status": "free"},
            "dispatch_modes_admitted": ["controlled", "live"],
        }
        route = {
            "route_id": "test-deepseek",
            "provider": "deepseek",
            "upstream_model": "deepseek-flash",
            "enabled": True,
            "secret_status_label": "available",
        }
        cases = (
            ({"primary_truth_ok": True, "routes": [route]}, "ok", "OK", "Настройка проверена"),
            ({"primary_truth_ok": True, "routes": []},
             "command_error", "WBP_WORKFLOW_SETUP_INCOMPLETE", "отсутствует"),
            ({"primary_truth_ok": True, "routes": [{**route, "enabled": False}]},
             "command_error", "WBP_WORKFLOW_SETUP_INCOMPLETE", "отключён"),
            ({"primary_truth_ok": True, "routes": [{**route, "secret_status_label": "missing"}]},
             "command_error", "WBP_WORKFLOW_SETUP_INCOMPLETE", "недоступен"),
            ({"primary_truth_ok": False, "summary": {"machine_error_code": "UNREADABLE_REGISTRY"}},
             "command_error", "UNREADABLE_REGISTRY", "Ошибка интеграции"),
        )
        server_module = "wild_boar_proxy.web_design_live_server"
        with (
            mock.patch(f"{server_module}.web_workflow_control.handle_admitted_workflow_request", return_value=workflow),
            mock.patch(f"{server_module}.build_live_readonly_snapshot") as legacy,
            mock.patch(f"{server_module}.build_api_connections_readonly_snapshot") as api,
        ):
            for catalog, status, code, message in cases:
                with self.subTest(message=message):
                    api.return_value = catalog
                    snapshot = desktop_web_shell._fetch_json(base + "/api/live-readonly")
                    with desktop_web_shell.NO_PROXY_OPENER.open(request_health, timeout=5) as response:
                        action = json.load(response)
                    self.assertEqual(snapshot["runtime"]["machine_error_code"], code)
                    self.assertIn(message, " ".join(
                        snapshot["runtime"][field] for field in ("status_label", "human_message")
                    ))
                    self.assertEqual(action["status"], status)
                    self.assertEqual(action["result"]["machine_error_code"], code)
                    self.assertEqual(action["result"]["changed_files"], [])
                    self.assertEqual(snapshot.get("workflow_health", {}).get("live_configuration_ready", False), status == "ok")
            legacy.assert_not_called()

    def test_smoke_can_admit_explicit_desktop_sandbox_actions(self) -> None:
        packet, exit_code = desktop_web_shell.run_desktop_web_shell_smoke(
            action_phase=SANDBOX_ACTION_PHASE
        )

        self.assertEqual(exit_code, 0, packet)
        self.assertEqual(packet["status"], "ok")
        self.assertEqual(packet["server"]["action_phase"], SANDBOX_ACTION_PHASE)
        self.assertFalse(packet["server"]["full_action_phase_admitted_by_desktop_shell"])
        self.assertEqual(
            packet["action_metadata"]["action_phase"],
            SANDBOX_ACTION_PHASE,
        )
        self.assertEqual(
            packet["action_metadata"]["sandbox_preflight_status"],
            "admitted",
        )
        self.assertEqual(
            packet["action_metadata"]["sandbox_preflight_machine_error_code"],
            "OK",
        )
        for ui_action in (
            "onboard_account_dry_run",
            "onboard_account",
            "api_route_connect",
            "api_route_credential_check",
            "quick_start_check_all",
        ):
            self.assertTrue(
                packet["action_metadata"]["r1_actions"][ui_action]["available"],
                ui_action,
            )
            self.assertEqual(
                packet["action_metadata"]["r1_actions"][ui_action][
                    "disabled_reason_code"
                ],
                "",
            )
        self.assertFalse(
            packet["action_metadata"]["r1_actions"]["launch_custom_client_native"][
                "available"
            ]
        )
        self.assertEqual(
            packet["action_metadata"]["r1_actions"]["launch_custom_client_native"][
                "disabled_reason_code"
            ],
            "UI_ACTION_PHASE_NOT_ADMITTED",
        )
        self.assertFalse((self.managed_dir / WEB_TOKEN_FILENAME).exists())
        self.assertFalse(desktop_web_shell._desktop_sandbox_root().exists())

    def test_main_smoke_json_uses_ephemeral_port_by_default(self) -> None:
        with (
            mock.patch.object(
                desktop_web_shell,
                "run_desktop_web_shell_smoke",
                return_value=({"status": "ok"}, 0),
            ) as smoke,
            mock.patch("builtins.print"),
        ):
            exit_code = desktop_web_shell.main(["--smoke-json"])

        self.assertEqual(exit_code, 0)
        smoke.assert_called_once_with(
            host=desktop_web_shell.DESKTOP_WEB_SHELL_DEFAULT_HOST,
            port=0,
            action_phase=LIVE_READONLY_ACTION_PHASE,
            owner_authorization_phrase=None,
        )

    def test_smoke_can_admit_explicit_full_phase_with_owner_authorization(self) -> None:
        packet, exit_code = desktop_web_shell.run_desktop_web_shell_smoke(
            action_phase=FULL_ACTION_PHASE,
            owner_authorization_phrase=OWNER_STANDING_AUTHORIZATION_PHRASE,
        )

        self.assertEqual(exit_code, 0, packet)
        self.assertEqual(packet["status"], "ok")
        self.assertEqual(packet["server"]["action_phase"], FULL_ACTION_PHASE)
        self.assertTrue(packet["server"]["full_action_phase_admitted_by_desktop_shell"])
        self.assertTrue(
            packet["action_metadata"]["r1_actions"]["launch_custom_client_native"][
                "available"
            ]
        )
        self.assertEqual(
            packet["action_metadata"]["r1_actions"]["launch_custom_client_native"][
                "disabled_reason_code"
            ],
            "",
        )

    def test_smoke_requests_share_one_remaining_total_budget(self) -> None:
        server = mock.MagicMock()
        server.server_port = 43123
        web_token_state = mock.MagicMock()

        with (
            mock.patch.object(
                desktop_web_shell,
                "build_desktop_web_shell_server",
                return_value=(server, web_token_state),
            ),
            mock.patch.object(
                desktop_web_shell.time,
                "monotonic",
                side_effect=[100.0, 101.0, 102.0, 103.0, 104.0, 105.0, 106.0],
            ),
            mock.patch.object(
                desktop_web_shell,
                "_fetch_text",
                side_effect=["<html></html>", "{}"],
            ) as fetch_text,
            mock.patch.object(
                desktop_web_shell,
                "_fetch_json",
                side_effect=[{}, {}, {}],
            ) as fetch_json,
            mock.patch.object(
                desktop_web_shell,
                "_post_json_without_auth",
                return_value={},
            ) as post_json,
            mock.patch.object(
                desktop_web_shell,
                "build_desktop_web_shell_packet",
                return_value={"status": "ok"},
            ),
            mock.patch.object(desktop_web_shell, "delete_web_token"),
            mock.patch.object(
                desktop_web_shell,
                "_cleanup_desktop_sandbox_root_if_needed",
            ),
        ):
            packet, exit_code = desktop_web_shell.run_desktop_web_shell_smoke()

        self.assertEqual(exit_code, 0, packet)
        observed_timeouts = [
            fetch_text.call_args_list[0].kwargs["timeout_seconds"],
            fetch_json.call_args_list[0].kwargs["timeout_seconds"],
            fetch_json.call_args_list[1].kwargs["timeout_seconds"],
            fetch_json.call_args_list[2].kwargs["timeout_seconds"],
            fetch_text.call_args_list[1].kwargs["timeout_seconds"],
            post_json.call_args.kwargs["timeout_seconds"],
        ]
        self.assertEqual(observed_timeouts, [29.0, 28.0, 27.0, 26.0, 25.0, 24.0])
        server.shutdown.assert_called_once_with()
        server.server_close.assert_called_once_with()

    def test_main_smoke_json_forwards_explicit_sandbox_action_phase(self) -> None:
        with (
            mock.patch.object(
                desktop_web_shell,
                "run_desktop_web_shell_smoke",
                return_value=({"status": "ok"}, 0),
            ) as smoke,
            mock.patch("builtins.print"),
        ):
            exit_code = desktop_web_shell.main(
                ["--smoke-json", "--action-phase", SANDBOX_ACTION_PHASE]
            )

        self.assertEqual(exit_code, 0)
        smoke.assert_called_once_with(
            host=desktop_web_shell.DESKTOP_WEB_SHELL_DEFAULT_HOST,
            port=0,
            action_phase=SANDBOX_ACTION_PHASE,
            owner_authorization_phrase=None,
        )

    def test_main_smoke_json_forwards_full_action_phase_owner_authorization(self) -> None:
        with (
            mock.patch.object(
                desktop_web_shell,
                "run_desktop_web_shell_smoke",
                return_value=({"status": "ok"}, 0),
            ) as smoke,
            mock.patch("builtins.print"),
        ):
            exit_code = desktop_web_shell.main(
                [
                    "--smoke-json",
                    "--action-phase",
                    FULL_ACTION_PHASE,
                    "--owner-authorization-phrase",
                    OWNER_STANDING_AUTHORIZATION_PHRASE,
                ]
            )

        self.assertEqual(exit_code, 0)
        smoke.assert_called_once_with(
            host=desktop_web_shell.DESKTOP_WEB_SHELL_DEFAULT_HOST,
            port=0,
            action_phase=FULL_ACTION_PHASE,
            owner_authorization_phrase=OWNER_STANDING_AUTHORIZATION_PHRASE,
        )

    def test_main_interactive_shell_keeps_default_fixed_port(self) -> None:
        with mock.patch.object(
            desktop_web_shell,
            "run_desktop_web_shell",
            return_value=0,
        ) as run_shell:
            exit_code = desktop_web_shell.main(["--no-open-browser"])

        self.assertEqual(exit_code, 0)
        run_shell.assert_called_once_with(
            host=desktop_web_shell.DESKTOP_WEB_SHELL_DEFAULT_HOST,
            port=desktop_web_shell.DESKTOP_WEB_SHELL_DEFAULT_PORT,
            open_browser=False,
            action_phase=LIVE_READONLY_ACTION_PHASE,
            owner_authorization_phrase=None,
        )

    def test_main_interactive_shell_forwards_explicit_sandbox_action_phase(self) -> None:
        with mock.patch.object(
            desktop_web_shell,
            "run_desktop_web_shell",
            return_value=0,
        ) as run_shell:
            exit_code = desktop_web_shell.main(
                ["--no-open-browser", "--action-phase", SANDBOX_ACTION_PHASE]
            )

        self.assertEqual(exit_code, 0)
        run_shell.assert_called_once_with(
            host=desktop_web_shell.DESKTOP_WEB_SHELL_DEFAULT_HOST,
            port=desktop_web_shell.DESKTOP_WEB_SHELL_DEFAULT_PORT,
            open_browser=False,
            action_phase=SANDBOX_ACTION_PHASE,
            owner_authorization_phrase=None,
        )

    def test_main_interactive_shell_forwards_full_action_phase_owner_authorization(self) -> None:
        with mock.patch.object(
            desktop_web_shell,
            "run_desktop_web_shell",
            return_value=0,
        ) as run_shell:
            exit_code = desktop_web_shell.main(
                [
                    "--no-open-browser",
                    "--action-phase",
                    FULL_ACTION_PHASE,
                    "--owner-authorization-phrase",
                    OWNER_STANDING_AUTHORIZATION_PHRASE,
                ]
            )

        self.assertEqual(exit_code, 0)
        run_shell.assert_called_once_with(
            host=desktop_web_shell.DESKTOP_WEB_SHELL_DEFAULT_HOST,
            port=desktop_web_shell.DESKTOP_WEB_SHELL_DEFAULT_PORT,
            open_browser=False,
            action_phase=FULL_ACTION_PHASE,
            owner_authorization_phrase=OWNER_STANDING_AUTHORIZATION_PHRASE,
        )

    def test_build_server_rejects_full_action_phase_without_owner_authorization(self) -> None:
        for phrase in (None, "", "   "):
            with self.subTest(phrase=phrase):
                with self.assertRaises(desktop_web_shell.DesktopWebShellError) as raised:
                    desktop_web_shell.build_desktop_web_shell_server(
                        action_phase="full",
                        owner_authorization_phrase=phrase,
                    )

                self.assertEqual(
                    raised.exception.machine_error_code,
                    "DESKTOP_WEB_SHELL_OWNER_AUTHORIZATION_REQUIRED",
                )

    def test_smoke_returns_packet_for_explicit_busy_port(self) -> None:
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        sock.listen(1)
        try:
            port = int(sock.getsockname()[1])
            packet, exit_code = desktop_web_shell.run_desktop_web_shell_smoke(
                port=port
            )
        finally:
            sock.close()

        self.assertEqual(exit_code, 1)
        self.assertEqual(packet["status"], "error")
        self.assertEqual(
            packet["machine_error_code"],
            desktop_web_shell.DESKTOP_WEB_SHELL_BIND_ERROR,
        )
        self.assertFalse((self.managed_dir / WEB_TOKEN_FILENAME).exists())

    def test_workflow_desktop_reopen_keeps_the_existing_panel_and_web_token(self) -> None:
        server, token = desktop_web_shell.build_desktop_web_shell_server(port=0, workflow_only=True)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join, 5)
        self.addCleanup(server.shutdown)

        with mock.patch.object(desktop_web_shell.webbrowser, "open") as open_url:
            code = desktop_web_shell.run_desktop_web_shell(port=server.server_port, workflow_only=True)

        self.assertEqual(code, 0)
        self.assertEqual(token.token_path.read_text(encoding="utf-8"), token.token)
        open_url.assert_called_once_with(f"http://127.0.0.1:{server.server_port}/?screen=workflows")

    def test_workflow_desktop_never_reopens_a_listener_with_the_wrong_proof(self) -> None:
        token = create_web_token(self.managed_dir)
        requests = []

        class OtherListener(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                requests.append((self.path, self.headers.get("Authorization")))
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b'{"action_phase":"workflow_only","reopen_proof":"wrong"}')

        server = ThreadingHTTPServer(("127.0.0.1", 0), OtherListener)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join, 5)
        self.addCleanup(server.shutdown)

        with (
            mock.patch.object(desktop_web_shell.webbrowser, "open") as open_url,
            self.assertRaises(desktop_web_shell.DesktopWebShellError) as raised,
        ):
            desktop_web_shell.run_desktop_web_shell(port=server.server_port, workflow_only=True)

        self.assertEqual(raised.exception.machine_error_code, desktop_web_shell.DESKTOP_WEB_SHELL_BIND_ERROR)
        self.assertEqual(token.token_path.read_text(encoding="utf-8"), token.token)
        self.assertEqual(len(requests), 1)
        path, authorization = requests[0]
        self.assertTrue(path.startswith("/api/actions?reopen_nonce="))
        self.assertNotIn(token.token, path)
        self.assertIsNone(authorization)
        open_url.assert_not_called()

    def test_smoke_returns_packet_for_fetch_failure(self) -> None:
        with mock.patch.object(
            desktop_web_shell,
            "_fetch_text",
            side_effect=OSError("connection closed"),
        ):
            packet, exit_code = desktop_web_shell.run_desktop_web_shell_smoke()

        self.assertEqual(exit_code, 1)
        self.assertEqual(packet["status"], "error")
        self.assertEqual(packet["machine_error_code"], "DESKTOP_WEB_SHELL_SMOKE_FAILED")
        self.assertIn("connection closed", packet["human_message"])
        self.assertFalse((self.managed_dir / WEB_TOKEN_FILENAME).exists())

    def test_smoke_rejects_public_bind(self) -> None:
        packet, exit_code = desktop_web_shell.run_desktop_web_shell_smoke(
            host="0.0.0.0"
        )

        self.assertEqual(exit_code, 1)
        self.assertEqual(packet["status"], "error")
        self.assertEqual(
            packet["machine_error_code"],
            desktop_web_shell.DESKTOP_WEB_SHELL_PUBLIC_BIND_ERROR,
        )

    def test_validate_desktop_bind_host_rejects_non_loopback_host(self) -> None:
        with self.assertRaises(desktop_web_shell.DesktopWebShellError) as raised:
            desktop_web_shell.validate_desktop_bind_host("192.168.1.10")

        self.assertEqual(
            raised.exception.machine_error_code,
            desktop_web_shell.DESKTOP_WEB_SHELL_PUBLIC_BIND_ERROR,
        )


if __name__ == "__main__":
    unittest.main()
