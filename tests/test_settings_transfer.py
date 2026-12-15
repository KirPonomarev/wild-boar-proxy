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
