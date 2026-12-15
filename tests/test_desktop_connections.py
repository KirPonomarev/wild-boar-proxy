# SPDX-FileCopyrightText: 2026 Kirill Ponomarev
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Only synthetic keys, private temporary homes and an in-memory Security double."""
import json
import os
from pathlib import Path
import tempfile
from unittest import TestCase, mock

from wild_boar_proxy import custom_providers as providers, custom_workspace as native
from wild_boar_proxy.web_workflow_control import WorkflowControlState
from wild_boar_proxy.workflow_companion import WorkflowCompanion, CompanionError


class MemoryItems:
    def __init__(self):
        self.items = {}
        self.reads = []

    def add(self, account, value):
        if account in self.items:
            raise ValueError
        self.items[account] = value

    def replace(self, account, value):
        if account not in self.items:
            raise ValueError
        self.items[account] = value

    def delete(self, account):
        self.items.pop(account, None)

    def read(self, account):
        self.reads.append(account)
        return self.items[account]


def actor(name="Moon", region="Global"):
    return dict(provider="kimi", region=region, workspace="", alias=name, model="kimi-k3",
                transport="api", thinking="off")


class ConnectionsTests(TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.store = MemoryItems()
        self.base = WorkflowCompanion(self.root / "window", "Sandbox", "1" * 64, {})
        self.base.custom = True
        self.pipe, self.out = os.pipe()
        self.addCleanup(os.close, self.out)
        self.addCleanup(os.close, self.pipe)
        self.net = self.enterContext(mock.patch.object(providers, "request_json", side_effect=AssertionError))
        self.legacy = self.enterContext(mock.patch.object(providers, "_provider_headers", side_effect=AssertionError))
        self.restart()

    def restart(self):
        self.api = providers.DesktopProviders.for_native(self.root)
        self.api.use_keychain(self.base, self.store)
        state = WorkflowControlState(adapter=self.api, registry_loader=self.api.registry,
                                     live_dispatch_authorized=True, lease_root=self.root / "managed/lease")
        self.ws = native.Workspace(self.base, state, "settings", {})
        self.ws.secure_fd = self.pipe
        self.addCleanup(self.ws.close)

    def change(self, operation="add", value="", **opts):
        provider = opts.pop("provider", "kimi")
        region = opts.pop("region", "Global")
        workspace = opts.pop("workspace", "")
        args = dict(action="connectionKey", provider=provider, region=region, workspace=workspace,
                    base=providers._base(provider, region, workspace), operation=operation,
                    revision=self.ws.settings()["keyRevision"], size=len(value))
        if value:
            os.write(self.out, value.encode("ascii"))
        reply = self.ws.handle({**args, **opts}, mock.Mock())
        if value:
            self.assertNotIn(value, json.dumps(reply))
        return reply

    def test_scoped_bindings_survive_restart_without_credential_in_settings_or_disk(self):
        reply = self.change(value="fixture-key-first")
        self.assertEqual(reply["status"], "ok", reply)
        self.api.save([actor(), actor("Comet")], 1)
        self.restart()
        meta = self.ws.settings()
        self.assertEqual(meta["keyBindings"][0]["affected"], ["Moon", "Comet"])
        self.assertEqual(len(self.store.items), 1)
        self.assertNotIn(next(iter(self.store.items)), json.dumps(meta))
        for path in self.root.rglob("*"):
            if path.is_file():
                self.assertNotIn(b"fixture-key-first", path.read_bytes())
        self.assertTrue(all(c["ready"] for c in self.api.connections()))
        self.assertEqual(self.store.reads, [])
        self.net.assert_not_called()
        self.assertEqual(self.change("check")["status"], "ok")
        self.assertEqual(len(self.store.reads), 1)
        self.api.save([], 2)
        self.assertEqual(self.ws.settings()["keyBindings"][0]["affected"], [])
        self.assertEqual(self.change("check")["status"], "ok")

    def test_all_presets_and_both_region_pairs_can_coexist_without_any_chat_request(self):
        roster = self.ws.settings()["providers"]
        expected = {}
        for info in roster:
            for region, base in info["bases"].items():
                service = info["id"]
                secret = f"synthetic-{service}-{region}"
                with self.subTest(service=service, region=region):
                    result = self.change(value=secret, provider=service, region=region)
                    self.assertEqual(result["status"], "ok")
                    expected[service, base] = secret
        self.restart()
        self.assertEqual(len(expected), 12)
        self.assertEqual(len(self.ws.settings()["keyBindings"]), len(expected))
        self.assertEqual(self.store.reads, [])
        self.assertEqual(self.ws.settings()["slots"], [])
        for target, secret in expected.items():
            self.assertEqual(self.api.keys.headers(*target), {"Authorization": "Bearer " + secret})
        self.net.assert_not_called()

    def test_failed_storage_never_falls_back_to_an_existing_provider_file(self):
        with mock.patch("wild_boar_proxy.desktop_connections.write_record", side_effect=OSError):
            self.assertEqual(self.change(value="fixture-new-key")["status"], "blocked")
        self.assertEqual(self.store.items, {})
        self.assertEqual(self.change(value="fixture-new-key")["status"], "ok")
        with mock.patch.object(self.store, "read", side_effect=PermissionError):
            self.assertEqual(self.change("check")["machine_error_code"], "WBP_KEY_ACCESS")
            with self.assertRaises(CompanionError):
                self.api.discover("kimi", "Global", "")
        self.net.assert_not_called()
        self.legacy.assert_not_called()

    def test_native_submit_uses_only_bound_item_even_with_preexisting_legacy_file(self):
        from tests.test_custom_workspace import WorkspaceTests
        case = WorkspaceTests()
        self.addCleanup(case.doCleanups)
        case.setUp()
        case.providers.use_keychain(case.base, self.store)
        case.providers.keys.change(dict(provider="deepseek", region="Global", workspace="",
                                        base="https://api.deepseek.com", operation="add",
                                        revision=case.workspace.settings()["keyRevision"]), "fixture-bound-only",
                                   case.providers.snapshot()[2])
        result = case.submit(choices={"DIP":"free"}, text="Сравни варианты.")
        self.assertEqual(result["status"], "ok", result.get("machine_error_code"))
        case.network.assert_called_once()
        call = case.network.call_args.kwargs
        self.assertEqual(call["headers"]["Authorization"], "Bearer fixture-bound-only")
        self.assertEqual(call["payload"]["messages"], [{"role":"user", "content":"Сравни варианты."}])
        self.assertNotIn("fixture-bound-only", json.dumps(result))

    def test_confirmation_does_not_cover_changes_to_team_profile_region_or_workspace(self):
        previous = self.ws.settings()["keyRevision"]
        self.assertEqual(self.change(value="fixture-key-1")["status"], "ok")
        self.assertEqual(self.change("replace", "fixture-key-2", revision=previous)["status"], "blocked")
        expected = self.ws.settings()["keyRevision"]
        self.api.save([actor()], 1)
        self.assertEqual(self.change("delete", revision=expected)["status"], "blocked")
        self.assertEqual(self.change(value="fixture-key-3", region="China", base="https://api.moonshot.ai/v1")["status"],
                         "blocked")
        with self.assertRaises(CompanionError):
            self.api.save([actor(region="China")], 2)
        with self.assertRaises(CompanionError):
            self.api.discover("kimi", "China", "")
        self.assertEqual(self.change(value="fixture-key-4", provider="qwen", region="Beijing",
                                     workspace="first")["status"], "ok")
        with self.assertRaises(CompanionError):
            self.api.discover("qwen", "Beijing", "second")
        self.assertEqual(self.store.reads, [])
        expected = self.ws.settings()["keyRevision"]
        self.base.account_sha256 = "2" * 64
        self.restart()
        self.assertEqual(self.ws.settings()["keyBindings"], [])
        self.assertEqual(self.change(value="fixture-key-5", revision=expected)["status"], "blocked")
        self.assertEqual(sorted(self.store.items.values()), ["fixture-key-1", "fixture-key-4"])

    def test_only_approved_route_and_explicit_catalogue_can_read_the_same_item(self):
        self.assertEqual(self.change(value="fixture-key-one")["status"], "ok")
        self.api.save([actor()], 1)
        route = self.api.snapshot()[1][0]
        for edit in (dict(base_url="https://api.moonshot.cn/v1"), dict(endpoint_path="/other"),
                     dict(auth={}), dict(upstream_model="another")):
            with self.assertRaises(CompanionError):
                self.api._completion_headers({**route, **edit})
        self.assertEqual(self.store.reads, [])
        self.assertEqual(self.change("replace", "fixture-key-two")["status"], "ok")
        result = self.api._completion_headers(route)
        self.assertEqual(result["Authorization"], "Bearer fixture-key-two")
        with mock.patch.object(self.api, "_models", return_value=["kimi-k3"]) as catalogue:
            self.api.discover("kimi", "Global", "")
            self.assertEqual(catalogue.call_args.args[2], result)
        self.legacy.assert_not_called()
        self.assertEqual(self.change("disable")["status"], "ok")
        self.assertFalse(self.api.connections()[0]["ready"])
        with self.assertRaises(CompanionError):
            self.api._completion_headers(route)
        self.assertEqual(self.change("enable")["status"], "ok")
        self.assertTrue(self.api.connections()[0]["ready"])
        self.assertEqual(self.change("delete")["status"], "ok")
        self.assertEqual(self.store.items, {})
        self.assertFalse(self.api.connections()[0]["ready"])

    def test_denial_busy_writer_and_stale_pipe_cannot_replace_or_reuse_draft(self):
        self.ws.inspect_only = True
        self.assertEqual(self.change(value="fixture-ignored-1")["status"], "blocked")
        self.ws.inspect_only = False
        with mock.patch.object(self.ws.state.writer_lock, "acquire", return_value={"status": "blocked"}):
            self.assertEqual(self.change(value="fixture-ignored-2")["status"], "blocked")
        self.assertEqual(self.change(value="fixture-accepted1")["status"], "ok")
        previous = self.ws.settings()["keyRevision"]
        with mock.patch.object(self.store, "replace", side_effect=OSError("fixture-private-error")):
            reply = self.change("replace", "fixture-rejected1")
        self.assertEqual(reply["status"], "blocked")
        self.assertNotIn("fixture-private-error", json.dumps(reply))
        self.assertEqual(list(self.store.items.values()), ["fixture-accepted1"])
        with mock.patch.object(self.store, "delete", side_effect=PermissionError):
            self.assertEqual(self.change("delete", revision=previous)["status"], "blocked")
        self.assertEqual(self.ws.settings()["keyRevision"], previous)
        self.assertTrue(self.ws.settings()["keyBindings"][0]["enabled"])
        os.write(self.out, b"wrong-legacy")
        reply = self.ws.handle(dict(action="storeKey", size=12, replace=False, provider="kimi"), mock.Mock())
        self.assertEqual(reply["status"], "blocked")
        self.assertFalse(self.api.paths.secrets_file.exists())
        self.assertEqual(self.change("replace", "fixture-accepted2")["status"], "ok")
        self.assertEqual(list(self.store.items.values()), ["fixture-accepted2"])
