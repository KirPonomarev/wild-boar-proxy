# SPDX-FileCopyrightText: 2026 Kirill Ponomarev
# SPDX-License-Identifier: AGPL-3.0-or-later
import hashlib
import json
from pathlib import Path
import tempfile
from threading import Event
from unittest import TestCase, mock

from wild_boar_proxy import custom_profiles as accounts
from wild_boar_proxy import workflow_companion as engine


class ProfileTests(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.base = engine.WorkflowCompanion(self.root / "pinned", "First Free", "0" * 64, {})
        self.profiles = accounts.Profiles(self.base)
        self.rpc = mock.Mock()
        self.login = {"type": "chatgptDeviceCode", "verificationUrl": accounts._DEVICE_URL,
                      "loginId": "login", "userCode": "CODE-1234"}
        self.event = {"method": "account/login/completed", "params": {"success": True, "loginId": "login"}}
        self.rpc.receive.return_value = self.event
        self.emit = mock.Mock()

    def enroll(self, label="Моя работа", *, existing=None):
        def channel(profile, scratch, *, enroll):
            self.assertTrue(enroll)
            self.assertNotEqual(profile, self.base.root / "codex-home")
            self.assertEqual(profile.parent, scratch)
            self.assertEqual([p.name for p in profile.iterdir()], ["config.toml"])
            (profile / "auth.json").write_text("only-a-fixture")
            self.rpc.request.side_effect = [
                {}, {"account": existing}, self.login,
                {"account": {"type": "chatgpt", "planType": "plus"}, "userId": "fixture-user"},
            ]
            return self.rpc

        with (mock.patch.object(accounts, "verify_executable"),
              mock.patch.object(accounts, "_Channel", side_effect=channel)):
            return self.profiles.enroll(label, self.emit, Event())

    def test_replaced_profile_cannot_be_activated_from_an_older_menu_or_during_a_probe(self):
        profile = self.enroll()
        offered = self.profiles.bindings()[profile]
        path = self.profiles.root / profile / "binding.json"
        record = json.loads(path.read_text())
        record["account_sha256"] = "9" * 64
        accounts.write_record(path, record)
        with mock.patch.object(engine.WorkflowCompanion, "open") as probe:
            with self.assertRaises(engine.CompanionError):
                self.profiles.activate(profile, expected=offered)
            probe.assert_not_called()

        def drift():
            record["sign_in"]["st_size"] += 1
            accounts.write_record(path, record)
            return {"status": "ok", "profile_bound": True, "plan": "plus", "model": "x", "models": [{"id": "x"}]}

        with (mock.patch.object(engine.WorkflowCompanion, "open", side_effect=drift),
              self.assertRaises(engine.CompanionError)):
            self.profiles.activate(profile, expected=self.profiles.bindings()[profile])
        self.assertIs(self.profiles.active(), self.base)

    def test_device_login_stays_separate_until_selected_and_verified(self):
        profile = self.enroll()
        self.rpc.close.assert_called_once()
        self.emit.assert_called_once_with({"event": "device", "url": accounts._DEVICE_URL, "code": "CODE-1234"})
        self.assertIs(self.profiles.active(), self.base)
        user = self.profiles.get(profile)
        user._verify_profile()
        self.assertEqual(user.account_sha256, hashlib.sha256(b"fixture-user").hexdigest())
        self.assertEqual(user.plan, "plus")
        self.assertEqual((user.root / "codex-home/auth.json").stat().st_mode & 0o777, 0o600)
        self.assertFalse(self.base.root.exists())
        with mock.patch.object(engine.WorkflowCompanion, "open", return_value={"status": "blocked"}):
            with self.assertRaises(engine.CompanionError):
                self.profiles.activate(profile)
        self.assertIs(self.profiles.active(), self.base)
        bound = {"status": "ok", "profile_bound": True, "plan": "plus", "model": "gpt-x",
                 "models": [{"id": "gpt-x"}]}
        for invalid in ({**bound, "models": []}, {**bound, "plan": "free"}, {**bound, "model": "other"}):
            with (mock.patch.object(engine.WorkflowCompanion, "open", return_value=invalid),
                  self.assertRaises(engine.CompanionError)):
                self.profiles.activate(profile)
            self.assertIs(self.profiles.active(), self.base)
        with mock.patch.object(engine.WorkflowCompanion, "open", autospec=True, return_value=bound) as probe:
            self.profiles.activate(profile)
            self.assertTrue(probe.call_args.args[0].custom)
        self.assertEqual(accounts.Profiles(self.base).active().root, user.root)
        visible = json.dumps(self.profiles.items()) + self.profiles.selector.read_text()
        for value in (user.account_sha256, "fixture-user", "only-a-fixture", "CODE-1234"):
            self.assertNotIn(value, visible)
        (user.root / "codex-home/auth.json").write_text("another")
        with self.assertRaises(engine.CompanionError):
            self.profiles.active()._verify_profile()

    def test_invalid_selection_does_not_fall_back(self):
        for value in ("../profile", "p-" + "0" * 32, "other"):
            accounts.write_record(self.profiles.selector, {"profile": value})
            with self.assertRaises((ValueError, FileNotFoundError)):
                self.profiles.active()

    def test_enrollment_cannot_inherit_or_redirect(self):
        with self.assertRaises(engine.CompanionError):
            self.enroll(existing={"planType": "free"})
        self.emit.assert_not_called()
        self.login["verificationUrl"] += ".other"
        with self.assertRaises(engine.CompanionError):
            self.enroll()
        self.emit.assert_not_called()
        self.login["verificationUrl"] = accounts._DEVICE_URL
        self.event["params"]["loginId"] = "different"
        with self.assertRaises(engine.CompanionError):
            self.enroll()
        self.assertEqual(list(self.profiles.root.iterdir()), [])
        with self.assertRaises(engine.CompanionError):
            self.enroll(self.base.label)
        with self.assertRaises(ValueError):
            engine._Channel(self.root / "pinned", self.root, enroll=True)

    def test_account_and_plan_bound_even_when_paid(self):
        user = self.profiles.get(self.enroll())
        user._rpc = self.rpc
        self.rpc.request.side_effect = None
        self.rpc.request.return_value = {"userId": "fixture-user", "account": {"type": "chatgpt", "planType": "plus"}}
        user._verify_account()
        for plan, uid in (("plus", "someone-else"), ("free", "fixture-user")):
            self.rpc.request.return_value = {"userId": uid, "account": {"type": "chatgpt", "planType": plan}}
            with self.assertRaises(engine.CompanionError):
                user._verify_account()

    def test_models_and_efforts_are_server_owned(self):
        self.base._rpc = self.rpc
        self.rpc.request.side_effect = [
            {"data": [{"model": "bad/m", "isDefault": True}, {"model": "secret", "hidden": True}],
             "nextCursor": "next"},
            {"data": [{"model": "gpt-x", "displayName": "GPT X", "isDefault": True,
                       "supportedReasoningEfforts": [{"reasoningEffort": "high"}, {"reasoningEffort": "none"}]}]},
        ]
        self.base._models = self.base._available_models()
        self.base._session = "s"
        self.assertEqual([m["id"] for m in self.base._models], ["gpt-x"])
        self.base.select_model("s", "gpt-x", "high")
        self.assertEqual(self.base._effort, "high")
        for args in (("s", "gpt-x", "unsupported"), ("x", "gpt-x", "high"), ("s", "unknown", "none")):
            with self.assertRaises(engine.CompanionError):
                self.base.select_model(*args)
