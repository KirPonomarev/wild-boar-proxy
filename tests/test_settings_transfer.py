# SPDX-FileCopyrightText: 2026 Kirill Ponomarev
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Settings transport with synthetic roster data. No credentials or external calls."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from wild_boar_proxy import custom_providers as providers
from wild_boar_proxy import native_launcher as panel
from wild_boar_proxy import settings_transfer as transfer
from wild_boar_proxy import web_workflow_control as control
from wild_boar_proxy.workflow_companion import CompanionError, WorkflowCompanion


def slot(name="Шерлок", provider="deepseek", **changes):
    spec = providers.PROVIDERS[provider]
    return {"alias": name, "provider": provider, "region": next(iter(spec.regions)),
            "model": spec.models[0], "transport": "api", "workspace": "", "thinking": "off", **changes}


def example(*slots, role="free"):
    return transfer.export(slots, {"Codex": "orchestrator", **{s["alias"]: role for s in slots}}, 19)


class SettingsTransferTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name).resolve()
        managed = root / "managed"
        external = managed / "external-models"
        external.mkdir(parents=True, mode=0o700)
        self.enterContext(patch.dict(os.environ, WBP_MANAGED_DIR=str(managed), WBP_EXTERNAL_MODELS_DIR=str(external)))
        self.providers = providers.DesktopProviders.for_native(root)
        self.key = self.enterContext(patch.object(self.providers, "has_key", return_value=True))
        state = control.WorkflowControlState(adapter=self.providers, registry_loader=self.providers.registry,
                                              live_dispatch_authorized=True, lease_root=managed / "lease")
        self.client = Mock(state=state, process=None, companion=SimpleNamespace(personal=None))
        self.official = Mock(opened=False, problem=False)
        self.official.status.return_value = {"desktopState": "ready", "desktopVersion": "stand"}
        self.profile = SimpleNamespace(label="Private account", plan="free")
        self.engine = Mock()
        self.enterContext(patch.object(panel, "Profiles")).return_value.capture.return_value = self.profile, self.engine
        self.enterContext(patch.object(panel, "build_workflow_health_snapshot",
                                       return_value={"status": "ok", "workflow_health": {"live_configuration_ready": True}}))
        self.selection = "A"
        self.client._launch_snapshot.side_effect = lambda: (
            self.profile, self.providers.registry(), self.providers.connections(),
            self.selection + str(self.providers.registry()["registry_revision"]))
        self.start = panel.Launcher(self.client, self.official)
        self.refresh()

    def tearDown(self):
        self.client.launch.assert_not_called()
        self.official.launch.assert_not_called()
        self.official.change_roles.assert_not_called()

    def refresh(self):
        reply = self.start.handle({"action": "status"})
        self.assertEqual(reply["status"], "ok", reply)
        self.revision = reply["revision"]

    def ask(self, op, **args):
        return self.start.handle({"action": "settings_" + op, "revision": self.revision, **args})

    def review(self, contents):
        reply = self.ask("preview", contents=contents)
        self.assertEqual(reply["status"], "ok", reply)
        return reply["confirm"]

    def named(self, row, operation, value=""):
        if self.providers.keys is None:
            local = WorkflowCompanion(self.providers.root / "window", "Sandbox", "1" * 64, {})
            local.custom = True
            self.providers.use_keychain(local, Mock())
            self.enterContext(patch.object(self.providers.keys, "_scope", return_value="b" * 64))
        keys = self.providers.keys
        current = self.providers.snapshot()[2]
        keys.change(dict(row["service"], operation=operation, region=row["region"], workspace="",
                         provider=row["provider"], revision=keys.summary(current)["keyRevision"]), value, current)

    def test_confirm_local_destination_before_importing_compatible_or_second_key(self):
        extra = slot("Лес", "kimi")
        extra["service"] = {"name":"Рабочий", "base":providers._base("kimi", extra["region"], "")}
        other = dict(slot(nicknames=["Sher"]), provider="compatible", region="Global", model="chat-1",
                     service={"name":"Второй", "base":"https://service.example.org/text/v1"})
        for row in (other, extra):
            self.named(row, "register")
            self.named(row, "add", "synthetic-source")
        self.providers.save([other, extra], 1)
        self.refresh()
        original = self.providers.path.read_bytes()
        reply = self.ask("export", roles={"Codex":"orchestrator", "Шерлок":"free", "Лес":"reviewer"}, graph=31)
        self.assertEqual(reply["status"], "ok", reply)
        raw = reply["contents"]
        self.assertEqual(json.loads(raw)["schema"], 2)
        for private in ("https:", "example.org", "synthetic-source", "item", "generation", "workspace"):
            self.assertNotIn(private, raw)
        self.providers.keys.store.read.assert_not_called()
        target = SettingsTransferTests()
        try:
            target.setUp()
            self.assertEqual(target.ask("preview", contents=raw)["machine_error_code"], "WBP_TRANSFER_CONNECTION")
            target.named(other, "register")
            target.named(other, "add", "synthetic-target")
            target.named(extra, "register")
            self.assertEqual(target.ask("preview", contents=raw)["status"], "blocked")
            target.named(extra, "add", "synthetic-target-two")
            for change in ({"base_sha256":"a" * 64}, {"name":"New"}, {"base":"https://extra.example.org"}):
                bad = json.loads(raw)
                bad["participants"][0]["connection"].update(change)
                self.assertEqual(target.ask("preview", contents=json.dumps(bad))["status"], "blocked")
            first = target.ask("preview", contents=raw)
            self.assertIn(other["service"]["base"], first["summary"])
            target.named(other, "replace", "synthetic-next")
            self.assertEqual(target.ask("apply", confirm=first["confirm"])["status"], "blocked")
            self.assertFalse(target.providers.path.exists())
            target.named(other, "disable")
            self.assertEqual(target.ask("preview", contents=raw)["status"], "blocked")
            target.named(other, "enable")
            for _ in range(2):
                target.refresh()
                accepted = target.ask("apply", confirm=target.review(raw))
                self.assertEqual(accepted["status"], "ok", accepted)
                self.assertEqual(accepted["importedRoles"]["Шерлок"], "free")
                self.assertEqual([x.get("serviceName") for x in accepted["actors"][1:]], ["Второй", "Рабочий"])
            self.assertEqual(len(target.providers.snapshot()[2]), 2)
            target.providers.keys.store.read.assert_not_called()
            self.assertEqual(self.providers.path.read_bytes(), original)
            target.tearDown()
        finally:
            target.doCleanups()

    def test_round_trip_roles_names_graph_and_repeated_import_is_a_noop(self):
        raw = example(slot(nicknames=["Шер", "Sherlock"]))
        confirm = self.review(raw)
        self.assertFalse(self.providers.path.exists())
        result = self.ask("apply", confirm=confirm)
        self.assertEqual(result["status"], "ok", result)
        self.assertEqual(result["importedRoles"], {"Codex": "orchestrator", "Шерлок": "free"})
        self.assertEqual(result["importedGraph"], 19)
        self.refresh()
        before = self.providers.path.read_bytes()
        exported = self.ask("export", roles=result["importedRoles"], graph=19)
        self.assertEqual(exported["contents"], raw)
        self.assertNotIn("Private account", raw)
        self.assertEqual(self.ask("apply", confirm=self.review(raw))["status"], "ok")
        self.assertEqual(before, self.providers.path.read_bytes())

    def test_names_can_conflict_without_replacing_people_or_creating_duplicates(self):
        first = slot(provider="kimi")
        self.providers.save([first], 1)
        self.refresh()
        raw = example(slot())
        for _ in range(2):
            token = self.review(raw)
            result = self.ask("apply", confirm=token)
            self.assertEqual(result["status"], "ok", result)
            self.assertEqual(result["importedRoles"]["Шерлок-2"], "free")
            slots = self.providers.snapshot()[2]
            self.assertEqual(len(slots), 2)
            self.assertEqual(slots[0], first)
            self.assertEqual(slots[1]["provider"], "deepseek")
            self.refresh()

    def test_equivalent_name_reuses_local_spelling_role_and_private_options(self):
        local = slot("Сова", nicknames=["Owl"], automaticName=True, thinking="max")
        self.providers.save([local], 1)
        self.refresh()
        before = self.providers.path.read_bytes()
        raw = example(slot("сОВА", nicknames=["OWL"]), role="tester")
        result = self.ask("apply", confirm=self.review(raw))
        self.assertEqual(result["importedRoles"], {"Codex": "orchestrator", "Сова": "tester"})
        self.assertEqual(self.providers.path.read_bytes(), before)

    def test_two_imports_cannot_reuse_one_local_assignment_after_suffixing(self):
        self.providers.save([slot("Сова", "kimi")], 1)
        self.refresh()
        data = json.loads(example(slot("Сова"), slot("СОВА-2")))
        data["participants"][1]["role"] = "tester"
        raw = json.dumps(data)
        for _ in range(2):
            reply = self.ask("apply", confirm=self.review(raw))
            self.assertEqual(reply["importedRoles"],
                             {"Codex": "orchestrator", "Сова-2": "free", "СОВА-2-2": "tester"})
            self.assertEqual([s["alias"] for s in self.providers.snapshot()[2]], ["Сова", "Сова-2", "СОВА-2-2"])
            self.refresh()

    def test_normalize_full_team_selection_and_repeat_without_a_second_replacement(self):
        local = [slot("Север", nicknames=["José"], automaticName=True, thinking="max"),
                 slot("Лира", "kimi"), slot("Маяк", "glm")]
        self.providers.save(local, 1)
        self.refresh()
        before = self.providers.path.read_bytes()
        data = json.loads(example(slot("Гость", "kimi")))
        data["participants"][0].update(alias="@Е\u0308ж   Дозор", nicknames=["@Jose\u0301", "Верный  друг"])
        raw = json.dumps(data)
        choice = self.ask("preview", contents=raw, interactive=True)
        self.assertEqual(choice["status"], "ok", choice)
        self.assertIn("Ёж Дозор", choice["importChoices"][0])
        review = self.ask("select", confirm=choice["confirm"], keep=[0, 2], take=[0])
        self.assertEqual(review["status"], "ok", review)
        for name in ("Лира", "Ёж Дозор", "José-2", "Верный друг"):
            self.assertIn(name, review["summary"])
        self.assertEqual(self.providers.path.read_bytes(), before)
        applied = self.ask("apply", confirm=review["confirm"])
        self.assertEqual(applied["importedRoles"], {"Codex": "orchestrator", "Ёж Дозор": "free"})
        self.assertEqual(self.ask("apply", confirm=review["confirm"])["status"], "blocked")
        expected = [local[0], local[2], slot("Ёж Дозор", "kimi", nicknames=["José-2", "Верный друг"])]
        self.assertEqual(self.providers.snapshot()[2], expected)
        committed = self.providers.path.read_bytes()
        data["participants"][0].update(alias="ёЖ Дозор", nicknames=["Ｊｏｓé", "верный друг"])
        for contents in (raw, json.dumps(data)):
            self.refresh()
            preview = self.ask("preview", contents=contents, interactive=True)
            self.assertIn("summary", preview)
            self.assertNotIn("localChoices", preview)
            repeated = self.ask("apply", confirm=preview["confirm"])
            self.assertEqual(repeated["importedRoles"], applied["importedRoles"])
            self.assertEqual(self.providers.path.read_bytes(), committed)

    def test_long_compound_address_keeps_a_stable_suffix_at_a_space_boundary(self):
        name = "Т" * 27 + " Юг"  # Cutting at 28 would leave a trailing space.
        self.providers.save([slot(name, "kimi")], 1)
        self.refresh()
        raw = example(slot(name))
        expected = "Т" * 27 + "-2"
        for _ in range(2):
            applied = self.ask("apply", confirm=self.review(raw))
            self.assertEqual(applied["importedRoles"], {"Codex": "orchestrator", expected: "free"})
            self.assertEqual([s["alias"] for s in self.providers.snapshot()[2]], [name, expected])
            self.refresh()

    def test_collisions_inside_one_portable_roster_stop_before_preview(self):
        data = json.loads(example(slot("Ёж"), slot("Лиса", "kimi")))
        for update in ({"alias": "@Е\u0308ж"}, {"nicknames": ["е\u0308Ж"]},
                       {"nicknames": ["Nord Team", "@Ｎｏｒｄ  Team"]}, {"alias": "@@Лиса"}):
            with self.subTest(update=update):
                duplicate = [data["participants"][0], {**data["participants"][1], **update}]
                preview = self.ask("preview", contents=json.dumps({**data, "participants": duplicate}))
                self.assertEqual(preview["status"], "blocked")
                self.assertNotIn("confirm", preview)
                self.assertFalse(self.providers.path.exists())

    def test_restore_normalizes_a_copy_only_after_profile_and_integrity_checks(self):
        self.profile.profile = "fixture"
        self.profile.account = "a" * 64
        self.providers.save([slot("Текущий", "kimi")], 1)
        self.refresh()
        before = self.providers.path.read_bytes()
        settings = json.loads(example(slot("Сова"), role={"custom": "Проверь сумму"}))
        settings["participants"][0].update(alias="Ｏｗｌ", nicknames=["Ｌｕｚ"])
        doc = {"version": "0.9.27", "created": transfer.utc_now(), "settings": settings,
               "options": [{"thinking": "max", "automaticName": True}]}
        parent, scope = transfer._backup_scope(self.client)
        ident = transfer._backup_id(scope, doc)
        path = transfer._copy_path(parent, scope, ident)
        transfer.write_record(path, doc)
        original = path.read_bytes()
        self.profile.profile = "other"
        self.assertEqual(self.ask("backups")["backups"], [])
        self.assertEqual(self.ask("restore", backup=ident)["status"], "blocked")
        self.profile.profile = "fixture"
        preview = self.ask("restore", backup=ident)
        self.assertEqual(preview["status"], "ok", preview)
        self.assertIn("Owl", preview["summary"])
        self.assertEqual(self.providers.path.read_bytes(), before)
        restored = self.ask("apply", confirm=preview["confirm"])
        self.assertEqual(restored["importedRoles"]["Owl"], {"custom": "Проверь сумму"})
        self.assertEqual(self.providers.snapshot()[2],
                         [slot("Owl", nicknames=["Luz"], thinking="max", automaticName=True)])
        self.assertEqual(path.read_bytes(), original)

    def test_no_permissions_or_automatic_import_when_profile_changes_or_is_busy(self):
        token = self.review(example(slot()))
        self.selection = "B"
        self.assertEqual(self.ask("apply", confirm=token)["status"], "blocked")
        self.refresh()
        for obj, attr, value in [(self.client.state, "live_dispatch_authorized", False),
                                 (self.official, "opened", True), (self.client, "process", object())]:
            token = self.review(example(slot()))
            with patch.object(obj, attr, value):
                self.assertEqual(self.ask("apply", confirm=token)["status"], "blocked")
            self.assertEqual(self.ask("apply", confirm=token)["status"], "blocked")
        self.assertFalse(self.providers.path.exists())

    def test_cancel_changed_team_wrong_confirmation_and_missing_key_do_not_save(self):
        token = self.review(example(slot()))
        self.assertEqual(self.ask("cancel", confirm=token)["status"], "ok")
        self.assertIsNone(self.start.proposal)
        self.assertEqual(self.ask("apply", confirm=token)["status"], "blocked")
        token = self.review(example(slot()))
        self.refresh()
        self.assertEqual(self.ask("apply", confirm=token)["status"], "blocked")
        self.review(example(slot()))
        self.assertEqual(self.ask("apply", confirm="wrong")["status"], "blocked")
        token = self.review(example(slot()))
        self.key.return_value = False
        self.assertEqual(self.ask("apply", confirm=token)["machine_error_code"], "WBP_CUSTOM_KEY")
        self.assertFalse(self.providers.path.exists())
        self.key.return_value = True
        token = self.review(example(slot()))
        self.providers.save([slot("Эхо")], 1)
        self.assertEqual(self.ask("apply", confirm=token)["status"], "blocked")
        self.assertEqual(self.providers.snapshot()[2], [slot("Эхо")])

    def test_closed_schema_and_text_filter(self):
        data = json.loads(example(slot()))
        for prefix in ("sk-", "gsk_", "vck_", "AIza"):
            marker = prefix + "7" * 24
            for content in [dict(data, codex={"custom": marker}),
                            dict(data, participants=[dict(data["participants"][0], alias=marker)])]:
                with self.subTest(prefix=prefix, field="role" if content["codex"] != data["codex"] else "alias"):
                    response = self.ask("preview", contents=json.dumps(content))
                    self.assertEqual(response["status"], "blocked")
                    self.assertNotIn(marker, str(response))
        for value in [{"schema": True}, {"schema": 2}, {"graph": -1}, {"graph": True}, {"graph": 32},
                      {"account": "private"}, {"codex": "free"}, {"participants": ["unknown"]},
                      {"codex": {"custom": "Читай /Users/fixture/private"}},
                      {"codex": {"custom": "Позвони someone@example.invalid"}}]:
            raw = json.dumps({**data, **value})
            reply = self.ask("preview", contents=raw)
            self.assertEqual(reply["status"], "blocked", value)
            self.assertNotIn("fixture", str(reply))
        raw = json.dumps(data)
        for value in [raw.replace('"schema":', '"schema": 1, "schema":'), " " * 50000, "[" * 5000,
                      raw + "?", '{"format":"other"}', None]:
            self.assertEqual(self.ask("preview", contents=value)["status"], "blocked")
        for key in ["path", "history", "gatewayOnly", "workspace", "permissions", "transport"]:
            bad = {**data, "participants": [dict(data["participants"][0], **{key: "x"})]}
            self.assertEqual(self.ask("preview", contents=json.dumps(bad))["status"], "blocked")
        self.assertFalse(self.providers.path.exists())

    def test_capacity_short_name_and_private_endpoint(self):
        self.providers.save([slot("Эхо", nicknames=["Sher"]), slot("Кот", "kimi"), slot("Пёс", "glm")], 1)
        self.refresh()
        before = self.providers.path.read_bytes()
        self.assertEqual(self.ask("preview", contents=example(slot()))["machine_error_code"], "WBP_TRANSFER_FULL")
        self.assertEqual(before, self.providers.path.read_bytes())
        self.providers.save([slot("Эхо", automaticName=True, nicknames=["Sher"])], 2)
        self.refresh()
        raw = example(slot(nicknames=["Sher"]))
        for _ in range(2):
            preview = self.ask("preview", contents=raw)
            self.assertIn("Sher-2", preview["summary"])
            self.assertEqual(self.ask("apply", confirm=preview["confirm"])["status"], "ok")
            self.refresh()
        first, second = self.providers.snapshot()[2]
        self.assertEqual(first["nicknames"], ["Sher"])
        self.assertTrue(first["automaticName"])
        self.assertEqual(second["nicknames"], ["Sher-2"])
        for actor in [slot("Кот", "qwen", workspace="private"), slot("Икс", "vercel", gatewayOnly="another")]:
            with self.assertRaises((ValueError, CompanionError)):
                example(actor)

    def test_choose_part_of_a_full_roster_requires_new_confirmation(self):
        self.providers.save([slot("Альфа"), slot("Бета", "kimi"), slot("Гамма", "glm")], 1)
        self.refresh()
        before = self.providers.path.read_bytes()
        raw = example(slot("Дельта"), slot("Эпсилон", "kimi"))
        prompt = self.ask("preview", contents=raw, interactive=True)
        self.assertEqual(prompt["status"], "ok", prompt)
        self.assertEqual((len(prompt["localChoices"]), len(prompt["importChoices"])), (3, 2))
        self.assertIn("Бета", prompt["localChoices"][1])
        self.assertIn("Эпсилон", prompt["importChoices"][1])
        self.assertEqual(self.ask("apply", confirm=prompt["confirm"])["status"], "blocked")
        for keep, take in (([0, 1, 2], [1]), ([], []), ([False], [0]), ([2, 0], [1]),
                           ([1, 1], [1]), ([3], [0]), ([1], [-1]), ([1], [0, 0]), ("0", [1])):
            prompt = self.ask("preview", contents=raw, interactive=True)
            self.assertEqual(self.ask("select", confirm=prompt["confirm"], keep=keep, take=take)["status"],
                             "blocked", (keep, take))
        self.assertEqual(self.providers.path.read_bytes(), before)
        for action in ("cancel", "apply"):
            prompt = self.ask("preview", contents=raw, interactive=True)
            check = self.ask("select", confirm=prompt["confirm"], keep=[0, 2], take=[1])
            self.assertEqual(check["status"], "ok", check)
            self.assertNotEqual(check["confirm"], prompt["confirm"])
            self.assertIn("Бета", check["summary"])
            self.assertIn("Гамма", check["summary"])
            self.assertIn("Эпсилон", check["summary"])
            self.assertNotIn("Дельта", check["summary"])
            self.assertEqual(self.providers.path.read_bytes(), before)
            self.assertEqual(self.ask(action, confirm=check["confirm"])["status"], "ok")
        self.assertEqual([x["alias"] for x in self.providers.snapshot()[2]], ["Альфа", "Гамма", "Эпсилон"])
        self.assertEqual(self.ask("apply", confirm=check["confirm"])["status"], "blocked")

    def test_missing_service_can_only_be_omitted_by_an_explicit_choice(self):
        extra = slot("Лес", "kimi")
        extra["service"] = {"name": "Рабочий", "base": providers._base("kimi", extra["region"], "")}
        raw = example(extra, slot("Сова"))
        self.assertEqual(self.ask("preview", contents=raw)["machine_error_code"], "WBP_TRANSFER_CONNECTION")
        self.assertEqual(self.ask("preview", contents=example(extra), interactive=True)["status"], "blocked")
        prompt = self.ask("preview", contents=raw, interactive=True)
        self.assertEqual(prompt["unavailable"], ["Рабочий"])
        self.assertEqual(prompt["localChoices"], [])
        self.assertEqual(len(prompt["importChoices"]), 1)
        self.assertIn("Сова", prompt["importChoices"][0])
        self.assertNotIn("summary", prompt)
        self.assertEqual(self.ask("apply", confirm=prompt["confirm"])["status"], "blocked")
        self.assertFalse(self.providers.path.exists())
        prompt = self.ask("preview", contents=raw, interactive=True)
        result = self.ask("select", confirm=prompt["confirm"], keep=[], take=[0])
        self.assertNotIn("Лес", result["summary"])
        self.assertTrue(result["confirm"] != prompt["confirm"])
        self.assertEqual(self.ask("apply", confirm=result["confirm"])["status"], "ok")
        self.assertEqual(self.providers.snapshot()[2], [slot("Сова")])

    def test_selection_rejects_mixed_cli_and_api_without_losing_anyone(self):
        cli = slot("Moon", "kimi", transport="cli", region="", model="", thinking="")
        with patch.object(self.providers, "cli_ready", return_value=True):
            self.providers.save([cli, slot("Alpha"), slot("Gamma")], 1)
            self.refresh()
            before = self.providers.path.read_bytes()
            raw = example(slot("Сова"))
            prompt = self.ask("preview", contents=raw, interactive=True)
            bad = self.ask("select", confirm=prompt["confirm"], keep=[0, 1], take=[0])
            self.assertEqual(bad["machine_error_code"], "WBP_TRANSFER_CLI")
            self.assertEqual(before, self.providers.path.read_bytes())
            prompt = self.ask("preview", contents=raw, interactive=True)
            preview = self.ask("select", confirm=prompt["confirm"], keep=[1, 2], take=[0])
            self.assertIn("Moon", preview["summary"])
            result = self.ask("apply", confirm=preview["confirm"])
            self.assertTrue(result["desktopTeamSupported"])
            self.assertEqual(result["importedRoles"]["Сова"], "free")

    def test_local_copy_explains_changed_reasoning_and_name_mode(self):
        self.profile.profile = "fixture"
        self.profile.account = "a" * 64
        self.providers.save([slot("Сова", thinking="max", automaticName=True)], 1)
        self.refresh()
        preview = self.ask("backup", roles={"Codex": "", "Сова": "free"}, graph=0)
        self.assertIn("max", preview["summary"])
        self.assertTrue(self.ask("apply", confirm=preview["confirm"])["backupSaved"])
        ident = self.ask("backups")["backups"][0]["id"]
        self.providers.save([slot("Сова", thinking="high")], 2)
        self.refresh()
        preview = self.ask("restore", backup=ident)
        for token in ("max", "high", "автоимя"):
            self.assertIn(token, preview["summary"])
        self.assertEqual(self.ask("apply", confirm=preview["confirm"])["status"], "ok")
        restored = self.providers.snapshot()[2][0]
        self.assertEqual(restored["thinking"], "max")
        self.assertTrue(restored["automaticName"])

    def test_local_restore_replaces_only_after_review_and_checks_origin(self):
        self.profile.profile = "fixture"
        self.profile.account = "a" * 64
        self.assertEqual(self.ask("backups")["backups"], [])
        self.providers.save([slot("Сова", nicknames=["Owl"], automaticName=True)], 1)
        self.refresh()
        source = self.providers.snapshot()[2]
        initial = self.providers.path.read_bytes()
        choices = {"Codex": "reviewer", "Сова": {"custom": "Проверь сумму"}}
        preview = self.ask("backup", roles=choices, graph=17)
        self.assertEqual(preview["status"], "ok", preview)
        self.assertNotIn("contents", preview)
        self.assertIn("Проверь сумму", preview["summary"])
        self.assertEqual(self.ask("cancel", confirm=preview["confirm"])["status"], "ok")
        self.assertEqual(self.ask("backups")["backups"], [])
        for graph in (17, 18):
            preview = self.ask("backup", roles=choices, graph=graph)
            saved = self.ask("apply", confirm=preview["confirm"])
            self.assertIs(saved["backupSaved"], True)
            self.assertEqual(self.ask("apply", confirm=preview["confirm"])["status"], "blocked")
        self.assertEqual(self.providers.path.read_bytes(), initial)
        copies = self.ask("backups")["backups"]
        self.assertEqual(len(copies), 2)
        self.assertNotIn("Проверь сумму", str(copies))
        self.assertNotIn("Private account", str(copies))
        self.assertIn("WBP", copies[0]["caption"])
        ident = copies[-1]["id"]
        self.assertEqual(self.ask("restore", backup="../actors.json")["status"], "blocked")
        self.profile.account = "b" * 64
        self.assertEqual(self.ask("backups")["backups"], [])
        self.assertEqual(self.ask("restore", backup=ident)["status"], "blocked")
        self.profile.account = "a" * 64
        self.providers.save([slot("Другой", "kimi")], 2)
        self.refresh()
        current = self.providers.path.read_bytes()
        for action in ("cancel", "apply"):
            preview = self.ask("restore", backup=ident)
            self.assertEqual(preview["status"], "ok", preview)
            for name in ("Сова", "Owl", "Другой", "Проверь сумму"):
                self.assertIn(name, preview["summary"])
            self.assertEqual(current, self.providers.path.read_bytes())
            reply = self.ask(action, confirm=preview["confirm"])
            self.assertEqual(reply["status"], "ok", reply)
        self.assertEqual(reply["importedRoles"], choices)
        self.assertEqual(reply["importedGraph"], 17)
        self.assertEqual(self.providers.snapshot()[2], source)

    def test_restore_refuses_modified_file_key_loss_and_changed_profile(self):
        self.profile.profile = "fixture"
        self.profile.account = "a" * 64
        self.providers.save([slot("Сова")], 1)
        self.refresh()
        args = dict(roles={"Codex": "", "Сова": "free"}, graph=0)
        preview = self.ask("backup", **args)
        self.profile.account = "b" * 64
        self.assertEqual(self.ask("apply", confirm=preview["confirm"])["status"], "blocked")
        self.assertEqual(self.ask("backups")["backups"], [])
        self.profile.account = "a" * 64
        preview = self.ask("backup", **args)
        self.selection = "B"
        self.assertEqual(self.ask("apply", confirm=preview["confirm"])["status"], "blocked")
        self.refresh()
        self.assertEqual(self.ask("backups")["backups"], [])
        preview = self.ask("backup", **args)
        self.assertEqual(self.ask("apply", confirm=preview["confirm"])["status"], "ok")
        ident = self.ask("backups")["backups"][0]["id"]
        original = self.providers.path.read_bytes()
        preview = self.ask("restore", backup=ident)
        self.assertNotIn("Убрать из команды", preview["summary"])
        self.assertEqual(self.ask("apply", confirm=preview["confirm"])["status"], "ok")
        self.assertEqual(self.providers.path.read_bytes(), original)
        self.providers.save([], 2)
        self.refresh()
        current = self.providers.path.read_bytes()
        preview = self.ask("restore", backup=ident)
        self.key.return_value = False
        self.assertEqual(self.ask("apply", confirm=preview["confirm"])["status"], "blocked")
        self.key.return_value = True
        self.refresh()
        preview = self.ask("restore", backup=ident)
        file, = self.providers.path.parent.rglob("*" + ident + ".json")
        self.assertEqual(file.stat().st_mode & 0o777, 0o600)
        original = file.read_text()
        for private in (self.profile.label, self.profile.account, str(self.providers.root), "auth.json", "route_id"):
            self.assertNotIn(private, original)
        file.write_text(original.replace("Сова", "Ворон"))
        self.assertEqual(self.ask("apply", confirm=preview["confirm"])["status"], "blocked")
        self.assertEqual(self.ask("restore", backup=ident)["status"], "blocked")
        self.assertEqual(current, self.providers.path.read_bytes())

    def test_each_mode_keeps_its_role_after_preview_and_import(self):
        source = slot("Сова", nicknames=["Owl"], thinking="max", automaticName=True)
        custom = {"custom": "Проверь сумму"}
        raw = transfer.export([source], {"Codex": "orchestrator", "Сова": "free"}, 17,
                              {"Сова": custom})
        doc = json.loads(raw)
        self.assertEqual(doc["schema"], 3)
        preview = self.ask("preview", contents=raw)
        self.assertIn("Проверь сумму", preview["summary"])
        self.assertIn("Только API", preview["summary"])
        result = self.ask("apply", confirm=preview["confirm"])
        self.assertEqual(result["status"], "ok", result.get("human_message"))
        self.assertEqual(result["importedRoles"]["Сова"], "free")
        self.assertEqual(result["importedDirectRoles"], {"Сова": custom})
        self.assertEqual(result["importedGraph"], 17)
        self.assertEqual(self.providers.snapshot()[2], [source])
        self.refresh()
        exported = self.ask("export", roles=result["importedRoles"], graph=17, directRoles={"Сова": "tester"})
        self.assertEqual(json.loads(exported["contents"])["participants"][0]["directRole"], "tester")
        for field in ({"directRole": {"custom": "/Users/me/private"}}, {"directRole": "unknown"},
                      {"automaticName": 1}, {"thinking": "auto"}, {"gatewayOnly": "hidden"}):
            change = dict(doc, participants=[dict(doc["participants"][0], **field)])
            self.assertEqual(self.ask("preview", contents=json.dumps(change))["status"], "blocked")
        self.assertEqual(self.ask("preview", contents=json.dumps(dict(doc, schema=1)))["status"], "blocked")
        self.assertEqual(self.providers.snapshot()[2], [source])

    def test_free_text_only_on_explicit_export_preview(self):
        role = {"custom": "Только проверь арифметику."}
        raw = self.ask("export", roles={"Codex": role}, graph=31)
        self.assertIn(role["custom"], raw["summary"])
        token = self.review(raw["contents"])
        result = self.ask("apply", confirm=token)
        self.assertEqual(result["importedRoles"], {"Codex": role})
        self.assertFalse(self.providers.path.exists())

    def test_all_supported_public_models_and_no_account_or_route_fields(self):
        for provider in providers.PROVIDERS:
            with self.subTest(provider=provider):
                entry = transfer.decode(example(slot(provider=provider)))["participants"][0]
                self.assertEqual(set(entry), {"alias", "nicknames", "provider", "model", "region", "role"})
                self.assertEqual(entry["provider"], provider)

    def test_failed_final_verification_reverts_first_team(self):
        token = self.review(example(slot()))
        real = self.providers.save

        def change_during_save(*args):
            saved = real(*args)
            self.official.status.return_value = {"desktopState": "blocked"}
            return saved

        with patch.object(self.providers, "save", side_effect=change_during_save):
            reply = self.ask("apply", confirm=token)
        self.assertEqual(reply["machine_error_code"], "WBP_TRANSFER_RECHECK")
        self.assertEqual(self.start.presented, "")
        self.assertNotIn("importedRoles", reply)
        self.assertFalse(self.providers.path.exists())
        self.assertEqual(self.providers.snapshot()[2], [])

    def test_profile_drift_during_commit_restores_previous_roster_and_invalidates_preview(self):
        self.providers.save([slot("Эхо", nicknames=["Echo"], automaticName=True)], 1)
        self.refresh()
        before = self.providers.path.read_bytes()
        token = self.review(example(slot()))
        real = self.providers.save

        def switch(*args):
            saved = real(*args)
            self.selection = "B"
            self.profile = SimpleNamespace(label="Changed", plan="free")
            return saved

        with patch.object(self.providers, "save", side_effect=switch):
            reply = self.ask("apply", confirm=token)
        self.assertEqual(reply["machine_error_code"], "WBP_TRANSFER_RECHECK")
        self.assertNotIn("importedGraph", reply)
        self.assertEqual(self.providers.path.read_bytes(), before)
        self.assertEqual(self.ask("apply", confirm=token)["status"], "blocked")

    def test_different_roster_is_never_reverted_over_another_writer(self):
        token = self.review(example(slot()))
        real = self.providers.save
        other = slot("Кот", "kimi")

        def concurrent(*args):
            saved = real(*args)
            real([other], 2)
            return saved

        with patch.object(self.providers, "save", side_effect=concurrent):
            reply = self.ask("apply", confirm=token)
        self.assertEqual(reply["machine_error_code"], "WBP_TRANSFER_RECHECK")
        self.assertNotIn("importedRoles", reply)
        self.assertEqual(self.providers.snapshot()[2], [other])

    def test_import_between_independent_rosters_requires_local_key_and_cannot_replay(self):
        self.providers.save([slot(nicknames=["Sherlock"])], 1)
        self.refresh()
        raw = self.ask("export", roles={"Codex":"orchestrator", "Шерлок":"free"}, graph=31)["contents"]
        first = self.providers.path.read_bytes()
        destination = SettingsTransferTests()
        try:
            destination.setUp()
            self.assertNotEqual(destination.providers.path, self.providers.path)
            destination.key.return_value = False
            token = destination.review(raw)
            self.assertEqual(destination.ask("apply", confirm=token)["machine_error_code"], "WBP_CUSTOM_KEY")
            self.assertFalse(destination.providers.path.exists())
            destination.key.return_value = True
            self.assertEqual(destination.ask("apply", confirm=token)["status"], "blocked")
            accepted = destination.ask("apply", confirm=destination.review(raw))
            self.assertEqual(accepted["importedRoles"]["Шерлок"], "free")
            self.assertEqual(destination.providers.snapshot()[2], self.providers.snapshot()[2])
            self.assertEqual(first, self.providers.path.read_bytes())
            destination.tearDown()
        finally:
            destination.doCleanups()

    @unittest.skipUnless(sys.platform == "darwin", "Native transfer requires macOS")
    def test_native_export_preview_and_import_with_controller_packets(self):
        self.providers.save([slot(provider="kimi")], 1)
        self.refresh()
        raw = example(slot(nicknames=["Sher"]))
        initial = self.start.handle({"action": "status"})
        export = self.ask("export", roles={"Codex": "orchestrator", "Шерлок": ""}, graph=31)
        preview = self.ask("preview", contents=raw)
        result = self.ask("apply", confirm=preview["confirm"])
        data = {"data": raw, "initial": initial, "export": export, "preview": preview, "result": result}
        code = Path(__file__).resolve().parents[1] / "wild_boar_proxy"
        case = Path(__file__).parent / "native/TransferChecks.swift"
        with tempfile.TemporaryDirectory() as work:
            exe = Path(work) / "transfer"
            subprocess.run(["/usr/bin/xcrun", "swiftc", "-swift-version", "5", "-parse-as-library",
                            "-D", "LAUNCHER_TESTS", str(code / "CustomWidgets.swift"), str(code / "Graphite.swift"),
                            *map(str, sorted((code / "MacLauncher").glob("*.swift"))), str(case),
                            "-o", str(exe)], timeout=150, check=True)
            out = subprocess.check_output([str(exe), work], timeout=30, input=json.dumps(data)+"\n", text=True)
            self.assertIn("PASS 0600", out)
