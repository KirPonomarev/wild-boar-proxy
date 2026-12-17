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
        args = dict(action="serviceKey" if "name" in opts else "connectionKey", provider=provider,
                    region=region, workspace=workspace,
                    base=opts.get("base") or providers._base(provider, region, workspace), operation=operation,
                    revision=self.ws.settings()["keyRevision"], size=len(value))
        if value:
            os.write(self.out, value.encode("ascii"))
        reply = self.ws.handle({**args, **opts}, mock.Mock())
        if value:
            self.assertNotIn(value, json.dumps(reply))
        return reply

    def test_secret_shaped_public_fields_cannot_become_destinations_or_labels(self):
        examples = ("sk-" + "0" * 24, "vck_" + "1" * 24, "gsk_" + "2" * 24, "AIza" + "3" * 24)
        workspace = examples[0]
        result = self.change(provider="qwen", region="Singapore", workspace=workspace,
                             base=f"https://{workspace}.ap-southeast-1.maas.aliyuncs.com",
                             value="synthetic-key")
        self.assertNotEqual(result["status"], "ok")
        self.assertNotIn(workspace, str(result))
        for marker in examples:
            with self.subTest(prefix=marker[:3]):
                response = self.change(provider="compatible", name=marker,
                                       base="https://models.example.org/v1", value="synthetic-key")
                self.assertNotEqual(response["status"], "ok")
                self.assertNotIn(marker, str(response))
                self.assertNotIn(marker, str(self.ws.settings()))
                for file in self.root.rglob("*"):
                    if file.is_file():
                        self.assertNotIn(marker.encode(), file.read_bytes())
        self.assertFalse(self.store.items)
        self.net.assert_not_called()
        workspace = "desk-assistant"
        self.assertEqual(providers._base("qwen", "Singapore", workspace),
                         f"https://{workspace}.ap-southeast-1.maas.aliyuncs.com")

    def test_remove_unavailable_shared_key_members_one_at_a_time(self):
        self.assertEqual(self.change(value="fixture-shared")["status"], "ok")
        self.assertEqual(self.change(value="fixture-remaining", region="China")["status"], "ok")
        a = actor()
        b = dict(actor("Comet"), nicknames=["Star"], automaticName=True, thinking="high")
        c = actor("Orbit", "China")
        self.api.save([a, b, c], 1)
        self.assertEqual(self.change("delete")["status"], "ok")
        self.restart()
        before = self.api.path.read_bytes()
        keys = self.store.items.copy()

        def edit(rows, revision=2):
            return self.ws.handle(dict(action="saveSlots", slots=rows, revision=revision), mock.Mock())

        for rows in ([c, b], [a, dict(b, alias="New")], [dict(b, thinking="off"), c],
                     [dict(b, automaticName=False), c], [dict(b, nicknames=[]), c], [b], [a, b, c]):
            self.assertEqual(edit(rows)["status"], "blocked")
            self.assertEqual(self.api.path.read_bytes(), before)
        with self.assertRaises(CompanionError):
            self.api.save([b, c], 2)
        first = edit([b, c])
        self.assertEqual(first["status"], "ok", first)
        self.assertEqual(first["slots"], [b, c])
        self.assertEqual([r["ready"] for r in self.api.connections()], [False, True])
        self.assertEqual(edit([c])["status"], "blocked")
        self.assertEqual(self.api.snapshot()[2], [b, c])
        second = edit([c], first["revision"])
        self.assertEqual(second["status"], "ok", second)
        self.assertEqual(second["slots"], [c])
        self.assertEqual([r["ready"] for r in self.api.connections()], [True])
        self.assertEqual(self.store.items, keys)
        self.assertEqual(self.store.reads, [])
        self.net.assert_not_called()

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

    def test_first_deepseek_key_and_participant_remain_ready_after_settings_close(self):
        key = "sk-synthetic-only"
        self.assertEqual(self.ws.settings()["slots"], [])
        stored = self.change(provider="deepseek", value=key)
        self.assertEqual(stored["status"], "ok", stored)
        self.assertTrue(stored["keyBindings"][0]["enabled"])
        self.assertTrue(stored["keyBindings"][0]["hasItem"])
        self.assertEqual(self.api.connections(), [])
        slot = dict(actor("DIP"), provider="deepseek", model=providers.PROVIDERS["deepseek"].models[0])
        saved = self.ws.handle(dict(action="saveSlots", slots=[slot], revision=stored["revision"]), mock.Mock())
        self.assertEqual(saved["status"], "ok", saved)
        self.restart()
        self.assertEqual(self.ws.settings()["slots"], [slot])
        ready, = self.api.connections()
        self.assertTrue(ready["ready"])
        self.assertEqual((ready["alias"], ready["provider"]), ("DIP", "deepseek"))
        self.assertEqual(list(self.store.items.values()), [key])
        self.net.assert_not_called()

    def test_explicit_compatible_service_catalogue_manual_id_and_no_surprise_authorization(self):
        target = dict(provider="compatible", name="My service", base="https://models.example.org/api/v1")
        for bad in ("http://models.example.org", "https://127.0.0.1", "https://localhost",
                    "https://models.example.org?token=no", "https://models.example.org/../v1",
                    "https://models.example.org:80", "https://user@models.example.org", "https://api.deepseek.com",
                    "https://test.internal", "https://models.example.org/v1/chat/completions"):
            with self.subTest(address=bad):
                reply = self.change("register", **{**target, "base":bad})
                self.assertEqual(reply["status"], "blocked")
        self.assertEqual(self.ws.settings()["keyBindings"], [])
        self.assertEqual(self.change("register", **target)["status"], "ok")
        self.assertEqual(self.store.items, {})
        self.assertEqual(self.change(value="fixture-compatible", **target)["status"], "ok")
        self.restart()
        info = next(s for s in self.ws.settings()["providers"] if s.get("name") == target["name"])
        self.assertEqual(info["bases"]["Global"], target["base"])
        self.assertEqual(info["models"], [])
        self.net.assert_not_called()
        query = dict(action="discoverService", **target, workspace="", region="Global",
                     revision=self.ws.settings()["keyRevision"])
        from types import SimpleNamespace
        self.net.side_effect = None
        self.net.return_value = SimpleNamespace(status_code=404, payload={})
        self.assertEqual(self.ws.handle(query, mock.Mock())["status"], "blocked")
        self.net.assert_called_once()
        self.assertEqual(self.net.call_args.kwargs["url"], target["base"] + "/models")
        self.net.return_value = SimpleNamespace(status_code=200, payload={"data":[{"id":"chat-alpha"}]})
        reply = self.ws.handle(query, mock.Mock())
        self.assertEqual(reply["available"], ["chat-alpha"])
        row = dict(actor("Scout"), provider="compatible", model="chat-manual",
                   service={"name":target["name"], "base":target["base"]})
        self.api.save([row], 1)
        self.restart()
        route = self.api.snapshot()[1][0]
        self.assertEqual(route["endpoint_path"], "/chat/completions")
        self.assertEqual(route["upstream_model"], "chat-manual")
        self.assertEqual(self.api._completion_headers(route)["Authorization"], "Bearer fixture-compatible")
        other = dict(row, service=dict(row["service"], base="https://another.example.org/v1"))
        with self.assertRaises((ValueError, CompanionError)):
            self.api.save([other], 2)
        self.assertEqual(self.change("delete", **target)["status"], "ok")
        self.assertFalse(self.api.connections()[0]["ready"])
        self.assertEqual(self.ws.settings()["slots"][0]["alias"], "Scout")
        self.assertEqual(self.net.call_count, 2)

    def test_two_keys_same_model_choose_independent_accounts_and_keep_names_across_restart(self):
        self.assertEqual(self.change(value="fixture-standard")["status"], "ok")
        opts = dict(name="Studio", base="https://api.moonshot.ai/v1")
        self.assertEqual(self.change("register", **opts)["status"], "ok")
        self.assertEqual(self.change(value="fixture-studio", **opts)["status"], "ok")
        self.api.save([actor(), dict(actor("Second"), service=opts)], 1)
        self.restart()
        a, b = self.api.snapshot()[1]
        self.assertEqual(self.api._completion_headers(a)["Authorization"], "Bearer fixture-standard")
        self.assertEqual(self.api._completion_headers(b)["Authorization"], "Bearer fixture-studio")
        self.assertEqual([row["affected"] for row in self.ws.settings()["keyBindings"]], [["Moon"], ["Second"]])
        self.assertEqual(self.change("disable", **opts)["status"], "ok")
        self.assertEqual([row["ready"] for row in self.api.connections()], [True, False])
        self.assertEqual(self.change("delete", **opts)["status"], "ok")
        self.assertEqual(list(self.store.items.values()), ["fixture-standard"])
        with self.assertRaises(CompanionError):
            self.api._completion_headers(b)

    def test_manual_compatible_model_dispatch_in_the_native_workflow(self):
        from types import SimpleNamespace
        from wild_boar_proxy.external_models import http_client
        dest = dict(name="Studio", base="https://models.example.org/v1")
        for operation, value in [("register",""), ("add","fixture-studio")]:
            self.assertEqual(self.change(operation, value, provider="compatible", **dest)["status"], "ok")
        self.api.save([dict(actor("Sherlock"), provider="compatible", service=dest,
                            model="vendor/chat-text", nicknames=["Шерлок"])], 1)
        self.restart()
        response = SimpleNamespace(status_code=200, payload={"choices":[{"message":{"content":"mock answer"}}]})
        with mock.patch.object(http_client, "request_json", return_value=response) as request:
            ws = native.Workspace(self.base, self.ws.state, "api_only", {"Sherlock":"free"})
            self.addCleanup(ws.close)
            ws.open()
            request.assert_not_called()
            for index in range(2):
                chat = ws.conversations.data()
                packet = {"action":"send", "alias":"Sherlock", "text":"Test text.", "choices":{"Sherlock":"free"},
                          "coding":False, "targets":[], "thread":chat["thread"], "revision":chat["revision"],
                          "request":str(index)*32, "policy":"fresh", "model":"", "effort":"",
                          "attachments":[], "fileRecipients":[]}
                if index:
                    response.payload = {"not-chat-completions":"unsupported"}
                reply = ws.handle(packet, mock.Mock())
                self.assertEqual(reply["status"], "blocked" if index else "ok", reply.get("machine_error_code"))
                self.assertEqual(request.call_count, index + 1)
                self.assertNotIn("fixture-studio", json.dumps(reply))
                sent = request.call_args.kwargs
                self.assertEqual(sent["url"], dest["base"] + "/chat/completions")
                self.assertIs(sent["public_only"], True)
                self.assertEqual(sent["headers"]["Authorization"], "Bearer fixture-studio")
                self.assertEqual(sent["payload"]["model"], "vendor/chat-text")
                self.assertEqual(sent["payload"]["messages"], [{"role":"user", "content":"Test text."}])

    def test_external_service_connects_only_to_the_verified_public_address(self):
        import socket
        from wild_boar_proxy.external_models import http_client
        with (mock.patch.object(socket, "getaddrinfo") as resolve, mock.patch.object(socket, "socket") as dial):
            public = (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("8.8.8.8", 443))
            private = (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.0.0.2", 443))
            resolve.return_value = [public, private]
            with self.assertRaises(ValueError):
                http_client._public_connection(("models.example.org", 443), 3)
            dial.assert_not_called()
            resolve.return_value = [public]
            http_client._public_connection(("models.example.org", 443), 3)
            dial.return_value.connect.assert_called_once_with(public[-1])

    def test_selected_key_replacement_stops_stale_official_team_and_requires_new_selection(self):
        from tests.test_desktop_team import TeamTests, ask
        fx = TeamTests()
        self.addCleanup(fx.doCleanups)
        fx.setUp()
        fx.engine.custom = True
        fx.providers.use_keychain(fx.engine, self.store)
        dest = dict(name="Studio", base="https://models.example.org/v1")

        def change(op, value=""):
            settings = fx.providers.catalogue()
            return fx.providers.keys.change(dict(provider="compatible", region="Global", workspace="",
                                                  revision=settings["keyRevision"], operation=op, **dest),
                                            value, settings["slots"])

        change("register")
        change("add", "fixture-team-first")
        fx.providers.save([dict(actor("Sherlock"), provider="compatible", service=dest,
                                model="vendor/chat-text", nicknames=["Шерлок"])], 1)
        choices = {"Codex":"orchestrator", "Sherlock":"free"}
        team = fx.make(choices=choices)
        self.assertEqual(team.request(ask("@Шерлок"))["status"], "ok")
        fx.network.assert_called_once()
        self.assertEqual(fx.network.call_args.kwargs["headers"]["Authorization"], "Bearer fixture-team-first")
        change("replace", "fixture-team-second")
        self.assertEqual(team.request(ask("Sherlock", "Вторая задача"))["status"], "blocked")
        fx.network.assert_called_once()
        new_team = fx.make(choices=choices)
        self.assertEqual(new_team.request(ask("Sherlock", "Вторая задача"))["status"], "ok")
        self.assertEqual(fx.network.call_args.kwargs["headers"]["Authorization"], "Bearer fixture-team-second")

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

    def test_confirmed_replacement_restores_only_the_missing_keychain_item(self):
        self.assertEqual(self.change(value="fixture-original-key")["status"], "ok")
        self.api.save([actor()], 1)
        self.assertEqual(self.change(value="fixture-neighbour-key", region="China")["status"], "ok")
        previous_revision = self.ws.settings()["keyRevision"]
        orphan = next(item for item in self.store.items if self.store.items[item] == "fixture-original-key")
        self.store.items.pop(orphan)
        self.restart()
        missing = CompanionError("WBP_KEY_MISSING", "Synthetic missing item")
        with mock.patch.object(self.store, "replace", side_effect=missing) as replace:
            result = self.change("replace", "fixture-recovered-key")
        self.assertEqual(result["status"], "ok", result)
        replace.assert_called_once_with(orphan, "fixture-recovered-key")
        self.assertEqual(self.store.items[orphan], "fixture-recovered-key")
        self.assertIn("fixture-neighbour-key", self.store.items.values())
        self.assertEqual(self.ws.settings()["slots"], [actor()])
        self.assertNotEqual(self.ws.settings()["keyRevision"], previous_revision)
        self.net.assert_not_called()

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
