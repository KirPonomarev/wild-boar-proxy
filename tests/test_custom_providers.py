# SPDX-FileCopyrightText: 2026 Kirill Ponomarev
# SPDX-License-Identifier: AGPL-3.0-or-later
from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
from unittest import TestCase, mock

from wild_boar_proxy import custom_providers as providers
from wild_boar_proxy import web_workflow_control as control
from wild_boar_proxy.external_models import credentials, http_client, routes
from wild_boar_proxy.workflow_companion import WorkflowCompanion, CompanionError


def slot(provider="deepseek", alias="DIP", **overrides):
    spec = providers.PROVIDERS[provider]
    return {"provider": provider, "alias": alias, "transport": "api", "region": next(iter(spec.regions)),
            "workspace": "", "model": spec.models[0], "thinking": "off", **overrides}


def command(provider, alias):
    return slot(provider, alias, transport="cli", region="", model="", thinking="")


class ProviderTests(TestCase):
    def test_domain_preview_matches_fixed_network_destination_without_private_data_or_requests(self):
        from urllib.parse import urlsplit

        services = self.providers.catalogue()["providers"]
        self.assertEqual({row["id"] for row in services}, set(providers.PROVIDERS))
        for row in services:
            self.assertEqual(set(row["regions"]), set(row["domains"]))
            for region in row["regions"]:
                with self.subTest(service=row["id"], region=region):
                    host = row["domains"][region]
                    self.assertRegex(host, r"^[a-z0-9.-]+$")
                    self.assertEqual(host, urlsplit(providers._base(row["id"], region, "")).hostname)
                    if row["id"] == "qwen":
                        expected = urlsplit(providers._base("qwen", region, "alpha")).hostname
                        self.assertEqual("alpha." + row["workspaceDomains"][region], expected)
                    else:
                        self.assertNotIn("workspaceDomains", row)
        self.network.assert_not_called()

    def test_primary_only_native_launcher_needs_no_external_health_or_credential(self):
        from wild_boar_proxy import desktop_team, native_launcher

        roster = providers.DesktopProviders.for_native(self.root)
        base = WorkflowCompanion(self.root / "dedicated", "Fixture", "1" * 64, {})
        base.custom = True
        self.enterContext(mock.patch.object(base, "_verify_profile"))
        health = self.enterContext(mock.patch.object(native_launcher, "build_workflow_health_snapshot"))
        state = control.WorkflowControlState(adapter=roster, registry_loader=roster.registry,
                                              live_dispatch_authorized=True, lease_root=self.root / "managed/lease")
        client = native_launcher.NativeClient(base, state)
        desktop = mock.Mock(opened=False)
        desktop.status.return_value = {"desktopState": "ready"}
        desktop.launch.return_value = {"status": "ok", "window": 2, "machine_error_code": "OK"}
        panel = native_launcher.Launcher(client, desktop)
        status = panel.handle({"action": "status"})
        self.assertEqual(status["status"], "ok")
        self.assertTrue(status["primaryReady"])
        self.assertFalse(status["apiReady"])
        request = dict(action="open", mode="chatgpt_only", roles={"Codex": "orchestrator"},
                       revision=status["revision"])
        for mode in ("api_only", "chatgpt_plus_api"):
            self.assertEqual(panel.handle(dict(request, mode=mode))["machine_error_code"], "WBP_CHAT_MODE_UNAVAILABLE")
        desktop.launch.assert_not_called()
        self.assertEqual(panel.handle(request)["status"], "ok")
        desktop.launch.assert_called_once_with("chatgpt_only", request["roles"], request["revision"])
        team = desktop_team.DesktopTeam(client, "chatgpt_only", request["roles"], request["revision"])
        self.assertEqual([a["name"] for a in team.request({"op": "team"})["value"]["participants"]], ["Codex"])
        self.assertNotIn("ask", {t["name"] for t in team.catalogue()})
        self.assertEqual(team.request({"op": "ask", "recipient": "DIP", "task": "test"})["status"], "blocked")
        health.assert_not_called()
        self.network.assert_not_called()
        self.keychain.assert_not_called()

    def test_native_first_team_is_codex_only_until_an_api_agent_is_added(self):
        roster = providers.DesktopProviders.for_native(self.root)
        doc, records, slots = roster.snapshot()
        self.assertEqual([a["alias"] for a in control.chat_actors(doc)], ["Codex"])
        self.assertEqual((records, slots, roster.public_connections()), ([], [], []))
        self.assertEqual(roster.snapshot()[0], doc)
        self.assertFalse(self.store.exists())
        self.assertFalse(roster.path.exists())
        settings = roster.catalogue()
        self.assertFalse(settings["slots"])
        self.assertFalse(any(row["key"] for row in settings["providers"]))
        self.allow("deepseek")
        roster.save([slot()], settings["revision"])
        self.assertEqual([row["alias"] for row in roster.connections()], ["DIP"])
        with self.assertRaises(CompanionError):
            roster.save([], settings["revision"])
        previous = self.store.stat()
        roster.save([], settings["revision"] + 1)
        fresh = providers.DesktopProviders.for_native(self.root)
        self.assertEqual(fresh.connections(), [])
        self.assertEqual([a["alias"] for a in control.chat_actors(fresh.registry())], ["Codex"])
        self.assertEqual(fresh.catalogue()["revision"], settings["revision"] + 2)
        self.assertEqual(self.store.stat(), previous)
        self.network.assert_not_called()
        self.keychain.assert_not_called()

    def test_invalid_installed_roster_never_becomes_a_first_team(self):
        roster = providers.DesktopProviders.for_native(self.root)
        path = providers.registry.agent_bindings_path_or_default(self.root / "managed")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("invalid")
        self.assertFalse(control.chat_actors(roster.registry()))
        path.unlink()
        path.symlink_to("missing-file")
        self.assertFalse(control.chat_actors(roster.registry()))
        path.unlink()
        self.assertFalse(control.chat_actors(roster.registry()))
        self.assertFalse(roster.path.exists())
        self.network.assert_not_called()

    def test_removing_the_last_agent_keeps_the_native_model_unpinned(self):
        self.allow("deepseek")
        roster = providers.DesktopProviders.for_native(self.root)
        roster.save([slot()], roster.registry()["registry_revision"])
        roster.save([], roster.registry()["registry_revision"])
        doc, records, slots = roster.snapshot()
        self.assertEqual((records, slots), ([], []))
        self.assertEqual(doc["agent_bindings"][0]["model_id"], "")
        self.network.assert_not_called()

    def test_auto_name_is_only_a_presentation_flag_and_legacy_slots_do_not_change(self):
        self.allow("deepseek")
        self.allow("kimi")
        original = [slot(automaticName=True), slot("kimi", "Шерлок", nicknames=["Sherlock"])]
        self.providers.save(original, 0)
        document = json.loads(self.providers.path.read_text())
        self.assertEqual(document["slots"], [slot(), slot("kimi", "Шерлок")])
        settings = self.providers.catalogue()
        self.assertEqual(settings["slots"], original)
        self.assertEqual(settings["nameOwners"]["дипу"], "deepseek")
        self.assertEqual(settings["nameOwners"]["кодекс"], "primary")
        self.assertIn("скауту", settings["nameForms"]["скаут"])
        self.providers.save([slot(alias="Лис"), original[1]], 1)
        self.assertNotIn("automatic_names", json.loads(self.providers.path.read_text()))
        self.assertEqual(self.providers.catalogue()["slots"][0], slot(alias="Лис"))
        with self.assertRaises((ValueError, CompanionError)):
            self.providers.save([slot(automaticName="yes")], 2)
        self.assertEqual(self.providers.catalogue()["revision"], 2)
        self.network.assert_not_called()

    def test_declared_name_must_not_collide_with_another_agents_spoken_address(self):
        self.allow("deepseek")
        self.allow("kimi")
        self.providers.save([slot(nicknames=["Скаут"])], 0)
        before = self.providers.path.read_bytes()
        for duplicate in ("Скауту", "СКАУТА"):
            with self.subTest(duplicate=duplicate):
                with self.assertRaises(CompanionError) as failure:
                    self.providers.save([slot(nicknames=["Скаут"]), slot("kimi", duplicate)], 1)
                self.assertEqual(failure.exception.code, "WBP_CUSTOM_ALIAS")
                self.assertEqual(self.providers.path.read_bytes(), before)
        self.network.assert_not_called()

    def test_scoped_short_names_round_trip_and_keep_legacy_slot_storage_readable(self):
        self.allow("deepseek")
        self.allow("kimi")
        team = [slot(nicknames=["Scout", "Скаут"]), slot("kimi", "Moon", nicknames=["Ким"])]
        self.providers.save(team, 0)
        persisted = json.loads(self.providers.path.read_text())
        self.assertEqual(persisted["slots"], [slot(), slot("kimi", "Moon")])
        self.assertEqual(self.providers.catalogue()["slots"], team)
        addresses = {row["alias"]: row["names"] for row in self.providers.catalogue()["addresses"]}
        self.assertIn("дип", addresses["DIP"])
        self.assertIn("scout", addresses["DIP"])
        doc = self.providers.registry()
        for alias, index in (("DIP", 1), ("SCOUT", 1), ("Скаут", 1), ("Ким", 2), ("Agent 3", 2)):
            self.assertEqual(providers.registry.resolve_binding_reference(doc, alias=alias)["slot_id"], f"agent_{index}")
        for names in (["DIP"], ["sCout", "scout"], ["Scout", "Ким"], ["Qwen"], ["Agent_1"],
                      ["ГПТ"], ["Сodex"], ["hi\nthere"], ["DIP:"], ["@@User"], ["a", "b", "c", "d"]):
            with self.subTest(names=names), self.assertRaises(CompanionError) as failure:
                self.providers.save([slot(nicknames=names), team[1]], 1)
            self.assertEqual(failure.exception.code, "WBP_CUSTOM_ALIAS")
            self.assertEqual(doc, self.providers.registry())
        self.providers.save([slot()], 1)
        self.assertNotIn("Scout", json.dumps(self.providers.registry()))
        self.network.assert_not_called()

    def test_chat_names_normalize_on_save_and_reject_equivalent_spelling_atomically(self):
        self.allow("deepseek")
        original = [slot(alias=" ＠ Е\u0308ж   Дозор ", nicknames=["@User", "hi   there", "Ｚ"], automaticName=True)]
        before = json.dumps(original)
        self.providers.save(original, 0)
        self.assertEqual(json.dumps(original), before)
        doc, _, stored = self.providers.snapshot()
        self.assertEqual(stored, [slot(alias="Ёж Дозор", nicknames=["User", "hi there", "Z"], automaticName=True)])
        self.assertEqual(providers.registry.resolve_binding_reference(doc, alias="е\u0308Ж  ДОЗОР")["slot_id"], "agent_1")
        old = self.providers.path.read_bytes()
        for alias in ("Е\u0308Ж  дозор", "Ｕｓｅｒ", "z", "Ｌｕｎａ", "Сoва", "Агент ２", "A\tB",
                      "Ａｇｅｎｔ_１", "𝐂𝐨𝐝𝐞𝐱", "＊", "Дип\u200b", "X\u2028Y", "a" * 31):
            with self.subTest(alias=alias), self.assertRaises(CompanionError) as failed:
                self.providers.save([*original, slot(alias=alias)], 1)
            self.assertEqual(failed.exception.code, "WBP_CUSTOM_ALIAS")
            self.assertEqual(self.providers.path.read_bytes(), old)
        self.network.assert_not_called()

    def test_legacy_width_variants_keep_one_spelling_without_rewriting_old_files(self):
        self.allow("deepseek")
        doc, records = providers._configuration([slot(alias="Owl", nicknames=["Luz"])], 5, "old")
        def wide(data):
            return json.loads(json.dumps(data).replace("Owl", "Ｏｗｌ").replace("Luz", "Ｌｕｚ"))
        inherited = wide(doc)
        self.providers.initial_registry = lambda: inherited
        routes.write_routes_file(self.providers.paths.routes_file, {"schema_version": 1, "routes": records})
        normalized, _, slots = self.providers.snapshot()
        self.assertEqual(inherited, wide(doc))
        self.assertEqual(control.chat_actors(normalized)[1]["alias"], "Owl")
        self.assertEqual(slots, [slot(alias="Owl", nicknames=["Luz"])])
        self.providers.save(slots, 5)
        self.providers.path.write_text(json.dumps(wide(json.loads(self.providers.path.read_text()))))
        before = self.providers.path.read_bytes()
        self.assertEqual(self.providers.snapshot()[2], slots)
        self.assertEqual(self.providers.path.read_bytes(), before)
        self.network.assert_not_called()

    def test_reserved_addresses_cannot_be_reassigned_to_a_different_provider(self):
        for alias in ("GPT", "гпт", "Primary", "Agent_1", "agent_2", "agent_3", "Deep", "дипсику", "глм", "gpt-x",
                      "ＤＩＰ", "ＧＰＴ", "Ｃｏｄｅｘ", "@Агент 2"):
            with self.subTest(alias=alias), self.assertRaises(CompanionError) as failure:
                self.providers.save([slot("kimi", alias)], 0)
            self.assertEqual(failure.exception.code, "WBP_CUSTOM_ALIAS")
            self.assertFalse(self.providers.path.exists())

    def test_existing_numbered_short_names_still_load_but_are_reserved_in_new_edits(self):
        self.allow("deepseek")
        for alias in ("Agent7", "Agent-2", "Агент_2", "Агент1"):
            with self.subTest(alias=alias):
                data = {"slots": [slot(alias="Scout")], "nicknames": [[alias]], "revision": 4, "timestamp": "old"}
                providers.write_record(self.providers.path, data)
                previous = self.providers.path.read_bytes()
                _, _, loaded = self.providers.snapshot()
                self.assertEqual(loaded, [slot(alias="Scout", nicknames=[alias])])
                with self.assertRaises(CompanionError) as failed:
                    self.providers.save(loaded, 4)
                self.assertEqual(failed.exception.code, "WBP_CUSTOM_ALIAS")
                self.assertEqual(previous, self.providers.path.read_bytes())
        self.network.assert_not_called()

    def test_editing_a_default_team_retains_its_independent_actor_names(self):
        self.allow("deepseek")
        initial = [slot(nicknames=["Scout", "Скаут"])]
        doc, records = providers._configuration(initial, 5, "2026-12-12T00:00:00Z")
        self.providers.initial_registry = lambda: doc
        routes.write_routes_file(self.providers.paths.routes_file, {"schema_version": 1, "routes": records})
        slots = self.providers.catalogue()["slots"]
        self.assertEqual(slots, initial)
        slots[0]["model"] = "deepseek-pro"
        self.providers.save(slots, 5)
        for name in ("DIP", "Скаут", "SCOUT", "Agent 2", "2"):
            binding = providers.registry.resolve_binding_reference(self.providers.registry(), alias=name)
            self.assertEqual(binding["slot_id"], "agent_1")
        self.network.assert_not_called()

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        managed = self.root / "managed"
        external = managed / "external-models"
        external.mkdir(parents=True, mode=0o700)
        self.enterContext(mock.patch.dict(os.environ, WBP_MANAGED_DIR=str(managed), WBP_EXTERNAL_MODELS_DIR=str(external)))
        self.providers = providers.DesktopProviders(self.root, lambda: {})
        self.store = self.providers.paths.secrets_file
        self.state = control.WorkflowControlState(adapter=self.providers, registry_loader=self.providers.registry,
                                                   live_dispatch_authorized=True, lease_root=managed / "lease")
        self.network = self.enterContext(mock.patch.object(http_client, "request_json"))
        self.network.return_value = SimpleNamespace(status_code=200, payload={
            "choices": [{"message": {"content": "answer"}}]})
        self.keychain = self.enterContext(mock.patch("wild_boar_proxy.api_transport_adapter.lookup_keychain_credential",
                                                     side_effect=AssertionError))

    def allow(self, provider):
        credentials.admit_native_credential(self.providers.paths, provider=provider, value="unit-only-value", replace=False)

    def test_all_api_providers_through_actual_workflow_adapter(self):
        for i, key in enumerate(providers.PROVIDERS):
            with self.subTest(provider=key):
                self.allow(key)
                self.providers.save([slot(key, "Answer")], i)
                doc = self.providers.registry()
                self.assertEqual(self.state.registry_document(), doc)
                result = control.run_chat_turn(self.state, doc, "Answer", "Question", "Review")
                self.assertEqual(result["status"], "ok", result.get("machine_error_code"))
                self.assertEqual(result["provider"], key)
                self.assertEqual(result["output_text"], "answer")
                self.assertEqual(self.network.call_count, i + 1)
                sent = self.network.call_args.kwargs
                self.assertEqual(sent["payload"]["model"], providers.PROVIDERS[key].models[0])
                self.assertIn("Question", sent["payload"]["messages"][0]["content"])
                self.assertIn("Review", sent["payload"]["messages"][0]["content"])
                self.assertTrue(sent["url"].endswith("/chat/completions"))
                self.assertNotIn("unit-only-value", json.dumps(self.providers.catalogue()))
        self.keychain.assert_not_called()

    def test_two_independent_slots_alias_and_no_fallback(self):
        self.allow("deepseek")
        self.allow("kimi")
        self.providers.save([slot(), slot("kimi", "Kin")], 0)
        instance = WorkflowCompanion(self.root / "unused", "Separate", "0" * 64, {})
        self.addCleanup(instance.close)
        opened = instance.open_chat(self.state, "api_only")
        self.assertEqual([a["alias"] for a in opened["actors"]], ["DIP", "Kin"])
        sid = opened["session"]
        self.assertEqual(instance.message(self.state, sid, "DIP", "Kin: test", "")["status"], "blocked")
        self.network.return_value = SimpleNamespace(status_code=401, payload={})
        self.assertEqual(instance.message(self.state, sid, "Kin", "test", "")["status"], "blocked")
        self.network.assert_called_once()
        self.assertEqual(self.network.call_args.kwargs["url"], "https://api.moonshot.ai/v1/chat/completions")
        self.providers.save([slot()], 1)
        self.assertEqual(instance.message(self.state, sid, "DIP", "test", "")["machine_error_code"],
                         "WBP_CHAT_REGISTRY_CHANGED")
        self.network.assert_called_once()

    def test_gateway_public_catalogue_never_uses_credentials_or_claims_access(self):
        language = {"id": "moonshotai/kimi-k2.6", "type": "language",
                    "modalities": {"input": ["text", "video"], "output": ["text"]}}
        data = [language, language, {"type": "language", "id": "google/gemini-2.5-flash"},
                {"type": "embedding", "id": "co/embed"}, {"type": "image", "id": "co/image"},
                {"id": "x/no-type"}, {**language, "modalities": {"input": ["image"]}, "id": "x/pic"},
                {**language, "modalities": {"output": ["audio"]}, "id": "x/audio"},
                {**language, "id": "bad-id"}, {**language, "id": "one/two/three"}]
        cache = self.providers.path.with_name("vercel-models.json")
        with (mock.patch.object(providers, "_provider_headers", side_effect=AssertionError),
              mock.patch.object(self.providers, "has_key", side_effect=AssertionError),
              mock.patch.object(providers, "request_json", return_value=SimpleNamespace(
                  status_code=200, payload={"data": data})) as catalog):
            preview = self.providers.model_catalogue("vercel", "Global", "", cache_allowed=False)
            self.assertFalse(cache.exists())
            result = self.providers.model_catalogue("vercel", "Global", "")
            self.assertEqual(preview, result)
            self.assertEqual(result["available"], ["google/gemini-2.5-flash", "moonshotai/kimi-k2.6"])
            self.assertEqual(result["catalogueSource"], "public")
            for call in catalog.call_args_list:
                self.assertEqual(call.kwargs["headers"], {"Accept": "application/json"})
                self.assertEqual(call.kwargs["method"], "GET")
                self.assertEqual(call.kwargs["url"], "https://ai-gateway.vercel.sh/v1/models")
            catalog.side_effect = TimeoutError
            offline = self.providers.model_catalogue("vercel", "Global", "")
            self.assertEqual(offline, {**result, "catalogueSource": "cache"})
            with self.assertRaises((ValueError, CompanionError)):
                self.providers.model_catalogue("vercel", "China", "")
            self.assertEqual(catalog.call_count, 3)
            cache.write_text('{"date":"2026-01-01","available":["bad"]}')
            with self.assertRaises(CompanionError):
                self.providers.model_catalogue("vercel", "Global", "")
        self.assertFalse(self.store.exists())
        with self.assertRaises(CompanionError):
            self.providers.save([slot("vercel", "Арчи")], 0)
        self.network.assert_not_called()

    def test_two_gateway_agents_and_one_direct_provider_use_their_own_routes(self):
        team = [slot("vercel", "Арчи", gatewayOnly="moonshotai", nicknames=["Арч"]),
                slot("vercel", "Ирис", model="google/gemini-2.5-flash"), slot("deepseek", "DIP")]
        for key in ("vercel", "deepseek"):
            credentials.admit_native_credential(self.providers.paths, provider=key,
                                               value="fixture-" + key, replace=False)
        self.providers.save(team, 0)
        doc, records, stored = self.providers.snapshot()
        self.assertEqual(stored, team)
        self.assertEqual(len(set(r["route_id"] for r in records)), 3)
        instance = WorkflowCompanion(self.root / "unused", "Separate", "0" * 64, {})
        self.addCleanup(instance.close)
        opened = instance.open_chat(self.state, "api_only")
        for index, member in enumerate(team):
            result = instance.message(self.state, opened["session"], member["alias"], "Question", "")
            self.assertEqual(result["status"], "ok", result.get("machine_error_code"))
            sent = self.network.call_args.kwargs
            provider = member["provider"]
            self.assertEqual(sent["headers"], {"Authorization": "Bearer fixture-" + provider})
            base = "https://ai-gateway.vercel.sh/v1" if provider == "vercel" else "https://api.deepseek.com/v1"
            self.assertEqual(sent["url"], base + "/chat/completions")
            self.assertEqual(sent["payload"]["model"], member["model"])
            if index == 0:
                self.assertEqual(sent["payload"]["providerOptions"], {"gateway": {"only": ["moonshotai"]}})
            else:
                self.assertNotIn("providerOptions", sent["payload"])
        self.assertEqual(self.network.call_count, 3)
        self.assertNotIn("fixture-", json.dumps(self.providers.catalogue()))
        team[0].pop("gatewayOnly")
        self.providers.save(team, 1)
        self.assertNotEqual(self.providers.snapshot()[1][0]["route_id"], records[0]["route_id"])
        with self.assertRaises(ValueError):
            self.providers.build_provider_request(route=records[0], text="Old route")
        self.assertEqual(self.network.call_count, 3)

    def test_gateway_rejects_bad_filters_before_dispatch(self):
        self.allow("vercel")
        for item in [slot("deepseek", "DIP", gatewayOnly="moonshotai"),
                     slot("vercel", "Арчи", model="without-family"),
                     slot("vercel", "Арчи", model="auto/"),
                     *[slot("vercel", "Арчи", gatewayOnly=p) for p in ("", "a,b", "https://other.invalid", [], "a b")]]:
            with self.subTest(item=item), self.assertRaises(CompanionError):
                self.providers.save([item], 0)
        self.assertFalse(self.providers.path.exists())
        self.network.assert_not_called()

    def test_pre_gateway_roster_remains_readable_when_name_becomes_reserved(self):
        legacy = [slot("deepseek", "Vercel")]
        providers.write_record(self.providers.path, {"revision": 1, "slots": legacy,
                                                    "timestamp": "2026-01-01T00:00:00Z"})
        self.assertEqual(self.providers.snapshot()[2], legacy)
        with self.assertRaises(CompanionError) as denied:
            self.providers.save(legacy, 1)
        self.assertEqual(denied.exception.code, "WBP_CUSTOM_ALIAS")
        self.assertEqual(self.providers.snapshot()[2], legacy)

    def test_api_only_team_routes_all_three_slots_and_rejects_stale_session(self):
        slots = [slot("groq", "Scan"), slot("mistral", "Plan"), slot("gemini", "Check")]
        for item in slots:
            credentials.admit_native_credential(self.providers.paths, provider=item["provider"],
                                                value="unit-value-" + item["provider"], replace=False)
        self.providers.save(slots, 0)
        doc, records, stored = self.providers.snapshot()
        self.assertEqual(stored, slots)
        self.assertEqual(doc["actors"][0]["model_id"], "")
        self.assertEqual(len({record["route_id"] for record in records}), 3)
        instance = WorkflowCompanion(self.root / "unused", "Separate", "0" * 64, {})
        self.addCleanup(instance.close)
        opened = instance.open_chat(self.state, "api_only")
        self.assertEqual([a["alias"] for a in opened["actors"]], ["Scan", "Plan", "Check"])
        for index, item in enumerate(slots, 1):
            provider, alias = item["provider"], item["alias"]
            for name in (alias, f"Agent {index+1}", str(index+1)):
                ref = providers.registry.resolve_binding_reference(doc, alias=name)
                self.assertEqual(ref["slot_id"], f"agent_{index}")
            result = instance.message(self.state, opened["session"], alias, "Input", "Review")
            self.assertEqual(result["status"], "ok", result.get("machine_error_code"))
            self.assertEqual(result["provider"], provider)
            sent = self.network.call_args.kwargs
            self.assertEqual(sent["headers"], {"Authorization": "Bearer unit-value-" + provider})
            self.assertEqual(sent["url"], providers.PROVIDERS[provider].regions["Global"] + "/chat/completions")
            self.assertEqual(sent["payload"]["model"], item["model"])
            self.assertNotIn("thinking", sent["payload"])
            self.assertEqual(self.network.call_count, index)
        self.providers.save(slots[:2], 1)
        stale = instance.message(self.state, opened["session"], "Check", "Next", "")
        self.assertEqual(stale["machine_error_code"], "WBP_CHAT_REGISTRY_CHANGED")
        self.assertEqual(self.network.call_count, 3)
        self.keychain.assert_not_called()

    def test_chat_errors_are_actionable_scoped_and_do_not_leak_the_provider_body(self):
        self.allow("deepseek")
        self.providers.save([slot()], 0)
        document = self.providers.registry()
        for status, expected in [(401, "ключ"), (404, "Модель"), (408, "время"), (429, "лимит"), (502, "сеть")]:
            with self.subTest(http=status):
                self.network.reset_mock()
                self.network.return_value = SimpleNamespace(status_code=status, payload={"error": "private-payload"})
                failed = control.run_chat_turn(self.state, document, "DIP", "text", "")
                self.assertEqual(failed["status"], "blocked")
                self.assertIn(expected, failed["human_message"])
                self.assertNotIn("private-payload", json.dumps(failed))
                self.assertNotIn("output_text", failed)
                self.network.assert_called_once()

    def test_disabled_target_stays_blocked_after_customization_and_reopen(self):
        from wild_boar_proxy.web_design_live_server import build_workflow_health_snapshot
        external = providers.PROVIDERS["deepseek"]
        base = external.builder(enabled=False, upstream_model=external.models[0])

        def persist():
            routes.write_routes_file(self.providers.paths.routes_file, {"schema_version": 1, "routes": [base]})
        persist()
        self.allow("deepseek")
        self.providers.save([slot(alias="Scan", thinking="high")], 0)
        connections = self.providers.public_connections()
        self.assertEqual(connections[0]["state"], "disabled")
        self.assertFalse(connections[0]["ready"])
        self.assertNotIn("unit-only-value", json.dumps(connections))
        snapshot = build_workflow_health_snapshot(self.state, mock.Mock(side_effect=AssertionError))
        self.assertFalse(snapshot["workflow_health"]["live_configuration_ready"])
        self.assertIn("отключён", snapshot["runtime"]["human_message"])
        reply = control.run_chat_turn(self.state, self.providers.registry(), "Scan", "ok", "")
        self.assertNotEqual(reply["status"], "ok")
        self.network.assert_not_called()
        base["enabled"] = True
        persist()
        self.assertTrue(self.providers.connections()[0]["ready"])
        self.assertTrue(build_workflow_health_snapshot(self.state, mock.Mock())["workflow_health"]["live_configuration_ready"])

    def test_malformed_or_ambiguous_slot_never_changes_registry(self):
        self.allow("deepseek")
        self.providers.save([slot()], 0)
        before = self.providers.path.read_bytes()
        for bad in ([slot(), slot(alias="dip")], [slot(alias="Codex")], [slot(region="other")],
                    [slot(workspace="host")], [slot(alias="Luna")], [slot("qwen", "Qwen")],
                    [slot(url="other")], [], [slot(), slot(alias="two"), slot(alias="three"), slot(alias="four")],
                    [slot("kimi", "DIP")], [command("glm", "GLM")]):
            with self.assertRaises((ValueError, CompanionError)):
                self.providers.save(bad, 1)
        with self.assertRaises(CompanionError):
            self.providers.save([slot()], 0)
        self.assertEqual(before, self.providers.path.read_bytes())
        self.network.assert_not_called()

    def test_confirmed_default_team_reset_removes_only_the_overlay(self):
        self.allow("deepseek")
        base = providers.build_deepseek_route_definition(enabled=True)
        bindings = providers.default_agent_bindings(primary_model_id="gpt-6-luna", api_route_id=base["route_id"])
        doc = providers.registry.build_actor_registry_document(bindings, route_records=[base])
        initial = {k: doc[k] for k in ("schema_version", "registry_revision", "actors", "slot_bindings",
                                        "role_assignments", "agent_bindings", "packet_kind")}
        self.providers.initial_registry = lambda: initial
        route_file = self.providers.paths.routes_file
        routes.write_routes_file(route_file, {"schema_version": 1, "routes": [base]})
        before = self.providers.catalogue()
        self.assertFalse(before["defaults"])
        self.providers.save([slot(), slot(alias="Second", model="deepseek-pro")], before["revision"])
        private, owned = self.store.read_bytes(), route_file.read_bytes()
        choices = self.providers.catalogue()
        self.assertEqual(len(choices["slots"]), 2)
        self.assertEqual(choices["defaults"]["labels"], ["DIP · deepseek-flash"])
        token = choices["defaults"]["id"]
        for rev, value in [(before["revision"], token), (choices["revision"], "stale")]:
            with self.assertRaises(CompanionError):
                self.providers.reset(rev, value)
        self.assertTrue(self.providers.path.is_file())
        self.providers.reset(choices["revision"], token)
        self.assertEqual(self.providers.catalogue(), before)
        self.assertEqual(private, self.store.read_bytes())
        self.assertEqual(owned, route_file.read_bytes())
        self.assertFalse(self.providers.path.exists())
        self.network.assert_not_called()

    def test_reset_restores_three_pinned_defaults_without_truncating_the_registry(self):
        originals = [slot("groq", "Scan"), slot("mistral", "Plan"), slot("cerebras", "Check")]
        doc, records = providers._configuration(originals, 5, "2026-12-12T00:00:00Z")
        self.providers.initial_registry = lambda: doc
        route_file = self.providers.paths.routes_file
        routes.write_routes_file(route_file, {"schema_version": 1, "routes": records})
        self.allow("deepseek")
        self.providers.save([slot()], 5)
        defaults = self.providers.catalogue()["defaults"]
        self.assertEqual(len(defaults["labels"]), 3)
        self.providers.reset(6, defaults["id"])
        self.assertEqual(self.providers.snapshot(), (doc, records, originals))
        doc["slot_bindings"].append({**doc["slot_bindings"][-1], "slot_id": "agent_4"})
        with self.assertRaises(ValueError):
            self.providers.snapshot()
        self.assertEqual(self.providers.public_connections(), [])
        self.network.assert_not_called()

    def test_credential_rotation_is_explicit_and_never_uses_ambient_values(self):
        with mock.patch.dict(os.environ, {"DEEPSEEK_API_KEY": "ambient-key"}):
            self.assertFalse(self.providers.has_key("deepseek"))
        self.allow("deepseek")
        self.assertEqual(self.store.stat().st_mode & 0o777, 0o600)
        for candidate, replace in (("unit-next-value", False), ("one\ntwo=3", True), ("a b c d e f", True)):
            with self.assertRaises(ValueError):
                credentials.admit_native_credential(self.providers.paths, provider="deepseek",
                                                    value=candidate, replace=replace)
        self.allow("qwen")
        credentials.admit_native_credential(self.providers.paths, provider="deepseek", value="unit-next-value", replace=True)
        self.assertTrue(self.providers.has_key("qwen"))
        self.assertNotIn("DEEPSEEK_API_KEY=unit-only-value", self.store.read_text())
        self.assertNotIn("unit-next-value", json.dumps(self.providers.catalogue()))
        self.keychain.assert_not_called()
        os.link(self.store, self.root / "duplicate")
        with self.assertRaises(ValueError):
            self.providers.has_key("qwen")

    def test_discovery_only_allows_fixed_host_and_returns_model_ids(self):
        self.allow("qwen")
        with mock.patch.object(providers, "request_json") as fetch:
            fetch.return_value = SimpleNamespace(status_code=200, payload={
                "output": {"models": [{"model_name": "qwen-plus"}, {"id": "no space"}, {"id": "qwen-plus"}]}})
            self.assertEqual(self.providers.discover("qwen", "Singapore", "ws-test"), ["qwen-plus"])
            self.assertEqual(fetch.call_args.kwargs["url"],
                             "https://ws-test.ap-southeast-1.maas.aliyuncs.com/api/v1/models"
                             "?capabilities=TG&page_no=1&page_size=100")
            with self.assertRaises(CompanionError):
                self.providers.discover("qwen", "Singapore", "other.invalid/")
            fetch.assert_called_once()

    def test_discovery_walks_text_pages_and_dispatches_the_selected_qwen_id(self):
        self.allow("qwen")
        first = {"success": True, "output": {"page_no": 1, "page_size": 2, "total": 3, "models": [
            {"model": "tts", "inference_metadata": {"response_modality": ["Audio"]}},
            {"model": "text-first", "capabilities": ["TG"]}]},
            "next": "https://ignored.invalid/models"}
        last = {"success": True, "output": {"page_no": 2, "page_size": 2, "total": 3, "models": [
            {"id": "display", "model": "text-last", "inference_metadata": {
                "request_modality": ["Image", "Text"], "response_modality": ["Text"]}}]}}
        prefix = "https://ws-test.cn-beijing.maas.aliyuncs.com"
        with mock.patch.object(providers, "request_json", side_effect=[
                SimpleNamespace(status_code=200, payload=p) for p in (first, last)]) as fetch:
            names = self.providers.discover("qwen", "Beijing", "ws-test")
            self.assertEqual(names, ["text-first", "text-last"])
            self.assertEqual(fetch.call_count, 2)
            for i, size in enumerate((100, 2), 1):
                sent = fetch.call_args_list[i - 1].kwargs
                self.assertEqual(sent["url"], prefix + f"/api/v1/models?capabilities=TG&page_no={i}&page_size={size}")
                self.assertEqual(sent["headers"], {"Authorization": "Bearer unit-only-value"})
                self.assertEqual(sent["method"], "GET")
                self.assertNotIn("payload", sent)
                self.assertGreater(sent["timeout_seconds"], 0)
                self.assertLessEqual(sent["timeout_seconds"], 18)
                self.assertEqual(sent["max_body_bytes"], 1_000_000)
        self.network.assert_not_called()
        self.providers.save([slot("qwen", "East", region="Beijing", workspace="ws-test", model=names[-1])], 0)
        self.assertEqual(self.providers.connections()[0]["model"], "text-last")
        reply = control.run_chat_turn(self.state, self.providers.registry(), "East", "question", "Review")
        self.assertEqual(reply["status"], "ok")
        self.network.assert_called_once()
        sent = self.network.call_args.kwargs
        self.assertEqual(sent["url"], prefix + "/compatible-mode/v1/chat/completions")
        self.assertEqual(sent["payload"]["model"], "text-last")
        self.assertIn("Review", sent["payload"]["messages"][0]["content"])
        self.keychain.assert_not_called()

    def test_discovery_refuses_incomplete_changed_and_unbounded_catalogues_without_a_retry(self):
        self.allow("qwen")

        def page(number=1, **change):
            data = {"page_no": number, "page_size": 1, "total": 2, "models": [{"model": f"one-{number}"}]}
            return SimpleNamespace(status_code=200, payload={"output": {**data, **change}})

        denied = SimpleNamespace(status_code=401, payload={"error": "unit-only-value"})
        no_page = SimpleNamespace(status_code=200, payload={"data": [{"id": "other"}]})
        unsuccessful = SimpleNamespace(status_code=200, payload={"success": False, "data": [{"id": "other"}]})
        for i, replies in enumerate(([page(page_size=0)], [page(total=1_000_000)], [page(total=21)],
                                     [page(total=True)], [page(False)],
                                     [page(page_size=2)], [page(models=[])], [unsuccessful],
                                     [page(), page()], [page(), page(2, page_size=2)], [page(), page(2, total=3)],
                                     [page(), no_page], [page(), denied], [page(), OSError("unit-only-value")])):
            with self.subTest(case=i), mock.patch.object(providers, "request_json", side_effect=replies) as get:
                with self.assertRaises(CompanionError) as failure:
                    self.providers.discover("qwen", "Singapore", "")
                self.assertIn(failure.exception.code, ("WBP_CUSTOM_CATALOG", "WBP_CUSTOM_NETWORK"))
                self.assertNotIn("unit-only-value", str(failure.exception))
                self.assertEqual(get.call_count, len(replies))
        self.network.assert_not_called()

    def test_catalogue_status_gives_safe_action_without_replaying_or_testing_a_key(self):
        self.allow("mistral")
        for status, hint in ((401, "ключ"), (403, "регион"), (402, "баланс"), (404, "ID модели"),
                             (429, "лимит"), (503, "сеть"), (200, "ID модели")):
            reply = SimpleNamespace(status_code=status, payload={"error": "private-body"})
            with self.subTest(status=status), mock.patch.object(providers, "request_json", return_value=reply) as get:
                with self.assertRaises(CompanionError) as failure:
                    self.providers.discover("mistral", "Global", "")
                self.assertIn(hint, str(failure.exception))
                self.assertNotIn("private-body", str(failure.exception))
                self.assertEqual(get.call_count, 1)
                self.assertEqual(get.call_args.kwargs["method"], "GET")

        reply = SimpleNamespace(status_code=403, payload={"error": "private-body"})
        with mock.patch.object(providers, "request_json", return_value=reply) as get:
            with self.assertRaises(CompanionError) as denied:
                self.providers.discover("vercel", "Global", "")
            self.assertNotIn("ключ", str(denied.exception))
            self.assertNotIn("Authorization", get.call_args.kwargs["headers"])
            get.assert_called_once()
        self.network.assert_not_called()

    def test_discovery_has_one_deadline_for_all_pages(self):
        self.allow("qwen")
        now = [0.0]

        def get_page(**kwargs):
            now[0] += 10.0
            i = int(now[0] // 10)
            return SimpleNamespace(status_code=200, payload={"output": {
                "page_no": i, "page_size": 1, "total": 3, "models": [{"model": f"one-{i}"}]}})

        with (mock.patch.object(providers, "request_json", side_effect=get_page) as get,
              mock.patch.object(providers, "monotonic", side_effect=lambda: now[0])):
            with self.assertRaises(CompanionError) as failure:
                self.providers.discover("qwen", "Singapore", "")
            self.assertEqual(failure.exception.code, "WBP_CUSTOM_NETWORK")
            self.assertEqual([call.kwargs["timeout_seconds"] for call in get.call_args_list], [18, 8])
        self.network.assert_not_called()

    def test_discovery_returns_large_complete_catalogue_even_when_first_page_has_no_text(self):
        self.allow("qwen")
        pages = []
        for number in range(1, 5):
            names = [{"model": f"m{i:03d}", "capabilities": ["TTS" if i < 100 else "TG"]}
                     for i in range(100 * (number - 1), min(number * 100, 373))]
            pages.append(SimpleNamespace(status_code=200, payload={"output": {
                "page_no": number, "page_size": 100, "total": 373, "models": names}}))
        with mock.patch.object(providers, "request_json", side_effect=pages) as get:
            found = self.providers.discover("qwen", "Singapore", "")
            self.assertEqual(found, [f"m{i:03d}" for i in range(100, 373)])
            self.assertEqual(get.call_count, 4)
        self.network.assert_not_called()

    def test_discovery_respects_chat_metadata_and_keeps_models_with_only_ids(self):
        cases = {
            "mistral": [{"capabilities": {"completion_chat": False}}, {"archived": True}],
            "openrouter": [{"architecture": {"output_modalities": ["image"]}},
                           {"architecture": {"input_modalities": ["audio"]}}],
            "qwen": [{"capabilities": ["TTS"]}, {"inference_metadata": {"request_modality": ["Video"]}}],
            "groq": [{"active": False}],
        }
        for key, unavailable in cases.items():
            self.allow(key)
            rows = [{"id": "skip", **r} for r in unavailable] + [{"id": "keep"}]
            response = SimpleNamespace(status_code=200, payload={"data": rows})
            region = next(iter(providers.PROVIDERS[key].regions))
            with self.subTest(provider=key), mock.patch.object(providers, "request_json", return_value=response):
                self.assertEqual(self.providers.discover(key, region, ""), ["keep"])
        self.network.assert_not_called()

    def test_deepseek_suggestions_match_current_ids_without_changing_saved_models(self):
        self.allow("deepseek")
        self.providers.save([slot(model="deepseek-pro")], 0)
        data = self.providers.catalogue()
        self.assertEqual(data["slots"][0]["model"], "deepseek-pro")
        offered = next(item for item in data["providers"] if item["id"] == "deepseek")
        self.assertEqual(offered["models"], ["deepseek-flash", "deepseek-v4-pro"])
        self.network.assert_not_called()

    def test_three_catalogue_ids_round_trip_through_independent_team_routes(self):
        team = []
        samples = [
            ("deepseek", "DIP", {"id": "deepseek-v4-pro"}),
            ("mistral", "Reviewer", {"id": "text-2", "capabilities": {"completion_chat": True}}),
            ("openrouter", "Third", {"id": "studio/text-3", "architecture": {
                "input_modalities": ["text", "image"], "output_modalities": ["text"]}}),
        ]
        for key, alias, model in samples:
            self.allow(key)
            result = SimpleNamespace(status_code=200, payload={"data": [model]})
            with mock.patch.object(providers, "request_json", return_value=result) as fetch:
                self.assertEqual(self.providers.discover(key, "Global", ""), [model["id"]])
                self.assertEqual(fetch.call_args.kwargs["url"], providers.PROVIDERS[key].regions["Global"] + "/models")
                fetch.assert_called_once()
            team.append(slot(key, alias, model=model["id"]))
        self.network.assert_not_called()
        self.providers.save(team, 0)
        self.assertEqual(self.providers.catalogue()["slots"], team)
        for i, (key, alias, model) in enumerate(samples, 1):
            reply = control.run_chat_turn(self.state, self.providers.registry(), alias, "task", "Test")
            self.assertEqual((reply["status"], reply["provider"]), ("ok", key))
            self.assertEqual(self.network.call_count, i)
            self.assertEqual(self.network.call_args.kwargs["payload"]["model"], model["id"])
        self.keychain.assert_not_called()

    def test_compatible_routes_use_only_approved_endpoints_and_the_selected_credential(self):
        bases = {"mistral": "https://api.mistral.ai/v1", "groq": "https://api.groq.com/openai/v1",
                 "cerebras": "https://api.cerebras.ai/v1", "gemini": "https://generativelanguage.googleapis.com/v1beta/openai"}
        with mock.patch.object(providers, "request_json") as fetch:
            for index, (key, base) in enumerate(bases.items(), 1):
                with self.subTest(provider=key):
                    self.assertFalse(providers.ApiTransportAdapter._admitted_provider(key))
                    value = "synthetic-" + key
                    credentials.admit_native_credential(self.providers.paths, provider=key, value=value, replace=False)
                    fetch.return_value = SimpleNamespace(status_code=200, payload={
                        "data": [{"id": name} for name in ("b", "a", "a", "x/" + value, "..", "a://b", "x/../y")]})
                    self.assertEqual(self.providers.discover(key, "Global", ""), ["a", "b"])
                    self.assertEqual(fetch.call_count, index)
                    sent = fetch.call_args.kwargs
                    self.assertEqual(sent["method"], "GET")
                    self.assertEqual(sent["url"], base + "/models")
                    self.assertEqual(sent["headers"], {"Authorization": "Bearer " + value})
                    record = providers._route(slot(key, "Work"), 1)
                    self.assertEqual(providers._initial_route(record), record)
                    for changed in ({"base_url": base + ".example.org"}, {"endpoint_path": "/unknown"},
                                    {"auth": {"type": "bearer", "secret_ref": "DEEPSEEK_API_KEY"}}):
                        with self.assertRaises(ValueError):
                            providers._initial_route({**record, **changed})
                    with self.assertRaises(CompanionError):
                        self.providers.save([slot(key, "Work", thinking="high")], 0)
            with self.assertRaises(ValueError):
                self.providers.discover("groq", "https://example.org", "")
            with self.assertRaises(CompanionError):
                self.providers.discover("groq", "Global", "other")
            with self.assertRaises(ValueError):
                credentials.admit_native_credential(self.providers.paths, provider="unknown", value="unit-value",
                                                    replace=False)
            self.assertEqual(fetch.call_count, len(bases))
        self.assertNotIn("synthetic-", json.dumps(self.providers.catalogue()))
        self.network.assert_not_called()

    def test_catalogue_and_chat_fail_closed_on_malformed_or_credential_echoes(self):
        self.allow("mistral")
        with mock.patch.object(providers, "request_json") as fetch:
            for index, (status, payload) in enumerate(((200, []), (200, {"data": 3}), (200, {"data": [
                    {"id": "unit-only-value"}]}), (302, {}), (401, {"error": "unit-only-value"})), 1):
                fetch.return_value = SimpleNamespace(status_code=status, payload=payload)
                with self.assertRaises(CompanionError) as error:
                    self.providers.discover("mistral", "Global", "")
                self.assertNotIn("unit-only-value", str(error.exception))
                self.assertEqual(fetch.call_count, index)
        self.providers.save([slot("mistral", "Test")], 0)
        self.network.return_value = SimpleNamespace(status_code=200, payload={
            "choices": [{"message": {"content": "result unit-only-value"}}]})
        failed = control.run_chat_turn(self.state, self.providers.registry(), "Test", "question", "")
        self.assertEqual(failed["status"], "blocked")
        self.assertNotIn("unit-only-value", json.dumps(failed))
        self.network.assert_called_once()

    def test_cli_must_have_exact_identity_and_proof(self):
        facade = mock.Mock()
        self.enterContext(mock.patch.object(self.providers, "_facade", return_value=facade))
        self.allow("deepseek")
        for rev, name in enumerate(("kimi", "qwen")):
            ready = {"status": "ok", "provider_id": name, "tool_id": name + "-cli", "auth_present": True,
                     "production_admission_revalidated": True, "manifest_sha256": "a"*64, "secret_value_exposed": False,
                     "repo_write_policy": "denied", "resume_supported": False}
            facade.session.return_value = ready
            self.providers.save([slot(), command(name, "Check")], rev)
            parsed = {"records": [{"role": "assistant", "content": "result"}],
                      "document": [{"type": "result", "subtype": "success", "is_error": False, "result": "result"}]}
            facade.run_prompt.return_value = {**ready, "provider_network_allowed": True,
                                              "binary_sha256": "b"*64, "parsed_output": parsed}
            doc = self.providers.registry()
            result = control.run_chat_turn(self.state, doc, "Check", "question", "validate")
            self.assertEqual(result.get("output_text"), "result")
            self.assertEqual(facade.run_prompt.call_args.args[0], name + "-cli")
            for drift in ({"provider_id": "other"}, {"manifest_sha256": "c"*64}, {"binary_sha256": "partial"}):
                with mock.patch.dict(facade.run_prompt.return_value, drift):
                    self.assertEqual(control.run_chat_turn(self.state, doc, "Check", "question", "")["status"], "blocked")
            self.network.assert_not_called()
        facade.session.return_value = {"status": "blocked"}
        with self.assertRaises(CompanionError):
            self.providers.save([command("kimi", "K")], 2)

    def test_api_cli_and_two_cli_are_ready_only_for_native_dispatch(self):
        from wild_boar_proxy.web_design_live_server import build_workflow_health_snapshot
        facade = mock.Mock()
        self.enterContext(mock.patch.object(self.providers, "_facade", return_value=facade))
        def proof(key):
            return {"status": "ok", "provider_id": key, "tool_id": key + "-cli", "auth_present": True,
                    "production_admission_revalidated": True, "manifest_sha256": "a"*64, "secret_value_exposed": False,
                    "repo_write_policy": "denied", "resume_supported": False}
        facade.session.side_effect = proof
        def run(tool, prompt):
            key = tool.removesuffix("-cli")
            parsed = {"records": [{"role": "assistant", "content": "first"}],
                      "document": [{"type": "result", "subtype": "success", "is_error": False, "result": "second"}]}
            return {**proof(key), "provider_network_allowed": True, "binary_sha256": "b"*64, "parsed_output": parsed}
        facade.run_prompt.side_effect = run
        self.allow("deepseek")
        for revision, first in enumerate([slot(), command("kimi", "Author")]):
            self.providers.save([first, command("qwen", "Check")], revision)
            summary = build_workflow_health_snapshot(self.state, mock.Mock(side_effect=AssertionError))
            self.assertTrue(summary["workflow_health"]["live_configuration_ready"])
            self.assertEqual(summary["runtime"]["effective_mode"], "API + CLI · Live" if not revision else "CLI · Live")
            status = control.handle_admitted_workflow_request(state=self.state, method="GET", path="/api/workflow/status")
            self.assertEqual(len(status["actor_slots"]), 1 - revision)
        bot = WorkflowCompanion(self.root / "unused", "Separate", "0" * 64, {})
        self.addCleanup(bot.close)
        opened = bot.open_chat(self.state, "api_only")
        self.assertEqual([a["transport"] for a in opened["actors"]], ["cli", "cli"])
        for alias, text in [("Author", "first"), ("Check", "second")]:
            response = bot.message(self.state, opened["session"], alias, "question", "role")
            self.assertEqual(response.get("output_text"), text)
        facade.session.side_effect = lambda key: {**proof(key), "auth_present": key != "qwen"}
        self.assertFalse(build_workflow_health_snapshot(self.state, mock.Mock())["workflow_health"]["live_configuration_ready"])
        self.assertEqual(bot.message(self.state, opened["session"], "Check", "question", "")["status"], "blocked")
        self.assertEqual(facade.run_prompt.call_count, 2)
        self.network.assert_not_called()
