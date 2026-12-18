# SPDX-FileCopyrightText: 2026 Kirill Ponomarev
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Native personal install. No desktop app, credential store or provider is opened."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import select
import sys
import tempfile
import time
from threading import Thread
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from wild_boar_proxy import custom_profiles as accounts, desktop_profile as desktop
from wild_boar_proxy import native_launcher as launcher, personal_install as setup
from wild_boar_proxy import workflow_desktop_release as release, workflow_companion as engine
from wild_boar_proxy.desktop_team import DesktopTeam
from wild_boar_proxy.official_desktop import OfficialDesktop


class Session:
    def __init__(self, approve=True, external=False, review=None):
        self.events = []
        self.approve = approve
        self.external = external
        self.review = review

    def emit(self, packet):
        self.events.append(packet)

    def is_set(self):
        return False

    def request(self, seconds):
        if self.review:
            self.review()
        if not self.approve:
            return {"action": "cancel"}
        return {"action": "confirm", "nonce": self.events[-1]["nonce"], "external": self.external}


class InstallTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.parent = (self.home / release.DEPLOYMENT_CONFIG).parent
        self.parent.parent.mkdir(mode=0o700, parents=True)
        self.signed = ("b" * 40, "26.101.1234", "152.0.0.1")
        self.signature = self.enterContext(patch.object(desktop, "signature", return_value=self.signed))
        self.enterContext(patch.object(desktop, "build_number", return_value=712))
        self.enterContext(patch.object(accounts, "verify_executable"))
        self.enterContext(patch.object(desktop, "verify_executable"))
        self.enterContext(patch.object(engine.subprocess, "Popen", side_effect=AssertionError("real child")))
        self.user = {"account": {"type": "chatgpt", "planType": "plus", "email": "sample@example.org"},
                     "userId": "fixture-user", "workspaceRouting": {"chatgptAccountId": "867846aa-baaa-4455-9f7a-f43b74a41f67"}}
        self.device = {"type": "chatgptDeviceCode", "verificationUrl": accounts._DEVICE_URL,
                       "userCode": "MOCK-1234", "loginId": "fixture-login"}
        self.current = self.user
        self.models = [{"model": "model-a"}, {"model": "model-b"}, {"model": "hidden", "hidden": True}]
        test = self
        self.lifecycle = []

        class Endpoint:
            def __init__(self, profile, scratch, *, enroll=False, desktop_check=False, personal=False,
                         account_action=""):
                test.assertTrue(profile.is_relative_to(test.parent))
                test.assertTrue(scratch.is_relative_to(test.parent))
                self.profile = profile
                self.operation = account_action
                self.empty = not (profile / "auth.json").exists()
                if not enroll:
                    test.assertTrue(personal)
                self.plan = ""

            def request(self, method, **kwargs):
                if method == "initialize":
                    test.assertEqual(kwargs["capabilities"], {"experimentalApi": True})
                    return {}
                if method == "account/read":
                    test.assertEqual(kwargs, {"refreshToken": False})
                    return {"account": None} if self.empty else test.current
                if method == "account/login/start":
                    test.assertTrue(self.empty)
                    test.assertEqual(kwargs, {"type": "chatgptDeviceCode"})
                    with (self.profile / "auth.json").open("x") as record:
                        record.write("only-a-fixture")
                    (self.profile / "auth.json").chmod(0o600)
                    self.empty = False
                    return test.device
                if method == "account/logout":
                    test.assertEqual(self.operation, "logout")
                    test.assertFalse(self.empty)
                    test.lifecycle.append(method)
                    (self.profile / "auth.json").unlink()
                    self.empty = True
                    return {}
                if method == "model/list":
                    test.assertEqual(self.plan, test.current["account"]["planType"])
                    return {"data": test.models}
                if method == "config/read":
                    import tomllib
                    return {"config": tomllib.loads((self.profile / "config.toml").read_text())}
                test.fail("Unexpected RPC " + method)

            def receive(self):
                return {"method": "account/login/completed", "params": {"loginId": "fixture-login", "success": True}}

            def send(self, packet):
                test.assertEqual(packet["method"], "initialized")

            def close(self):
                pass

        self.enterContext(patch.object(accounts, "_Channel", Endpoint))
        self.enterContext(patch.object(desktop, "_Channel", Endpoint))

    def create(self, **kw):
        ui = Session(**kw)
        setup._create(self.parent, "Мой профиль", ui)
        self.assertEqual([x["event"] for x in ui.events], ["device", "review"])
        review = ui.events[-1]
        self.assertEqual(review["models"], 2)
        self.assertEqual(review["account"], "s•••@example.org")
        self.assertEqual(review["workspace"], "…a41f67")
        for value in ("sample@example.org", self.user["userId"], self.device["userCode"],
                      self.user["workspaceRouting"]["chatgptAccountId"]):
            self.assertNotIn(value, json.dumps(review))
        base = setup.load(self.parent)
        base.custom = True
        return base

    def test_confirm_without_api_and_first_window_consumed_once(self):
        base = self.create()
        self.assertFalse(base.personal.external)
        self.assertEqual(base.plan, "plus")
        selector = self.parent / setup.SELECTOR
        self.assertEqual(selector.stat().st_mode & 0o777, 0o600)
        for path in (selector, base.root.parent / "profile.json", base.root.parent / desktop.APPROVAL):
            for value in ("fixture-user", "example.org", "MOCK-1234", "only-a-fixture", str(self.home)):
                self.assertNotIn(value, path.read_text())
        state = desktop.inspection(base)
        self.assertFalse(state.changed)
        window = base.root / "electron-user-data"
        self.assertFalse(list(window.iterdir()))
        ws = desktop.confirm(base)
        for endpoint in (None, self.home / "endpoint"):
            overlay = desktop.Overlay(base, ws, endpoint)
            overlay.install()
            try:
                self.assertEqual(desktop.confirm(base, ws), ws)
                self.assertEqual(desktop.inspection(base), state)
                self.assertEqual(desktop.catalogue_check(base), 2)
            finally:
                overlay.restore()
        self.assertEqual((base.root / "codex-home/config.toml").read_text(), engine._LOGIN_CONFIG)
        setup.before_launch(base, state)
        self.assertFalse((window / "Last Version").exists())
        with self.assertRaises((OSError, engine.CompanionError)):
            setup.before_launch(base, state)
        (window / "Last Version").write_text(self.signed[2])
        self.assertEqual(desktop.inspection(setup.load(self.parent)), state)
        setup.before_launch(base, state)

    def test_enrollment_creates_storage_in_an_empty_home(self):
        support = self.parent.parent
        support.rmdir()
        support.parent.rmdir()

        base = self.create()

        self.assertEqual(base.label, "Мой профиль")
        for folder in (support.parent, support, self.parent):
            self.assertEqual(folder.stat().st_mode & 0o777, 0o700)

    def test_enrollment_rejects_noncanonical_or_shared_storage(self):
        support = self.parent.parent
        support.rmdir()
        library = support.parent
        library.rmdir()
        other = self.home / "other"
        other.mkdir(mode=0o700)
        library.symlink_to(other, target_is_directory=True)
        with self.assertRaises(engine.CompanionError) as link:
            self.create()
        self.assertEqual(link.exception.code, "WBP_SETUP_STORAGE_ACCESS")
        self.assertFalse(list(other.iterdir()))
        library.unlink()
        library.mkdir(mode=0o755)
        support.mkdir()
        support.chmod(0o777)
        with self.assertRaises(engine.CompanionError) as shared:
            self.create()
        self.assertEqual(shared.exception.code, "WBP_SETUP_STORAGE_ACCESS")
        self.assertEqual(support.stat().st_mode & 0o777, 0o777)
        self.assertFalse(self.parent.exists())
        self.signature.assert_not_called()
        support.rmdir()
        self.create()
        self.assertEqual(library.stat().st_mode & 0o777, 0o755)

    def test_review_is_mandatory_and_exclusive(self):
        def pending():
            self.assertFalse((self.parent / setup.SELECTOR).exists())
            with self.assertRaises(BlockingIOError):
                setup._create(self.parent, "Second", Session())
        for options in ({"approve": False, "review": pending}, {"external": 1}):
            with self.assertRaises(engine.CompanionError):
                self.create(**options)
            self.assertEqual(list(self.parent.iterdir()), [])
        self.create(external=True)
        with self.assertRaises(ValueError):
            self.create()
        self.assertTrue(setup.load(self.parent).personal.external)

    def test_native_first_write_before_end_comment_keeps_running_profile_and_restores_settings(self):
        base = self.create()
        root = base.root.parent
        cfg = base.root / "codex-home/config.toml"
        with patch.dict(os.environ):
            release.configure_process(root)
            providers = launcher.DesktopProviders.for_native(root)
            state = launcher.WorkflowControlState(registry_loader=providers.registry, adapter=providers,
                                                  live_dispatch_authorized=False)
            client = launcher.NativeClient(base, state)
            official = OfficialDesktop(client)
            app = launcher.Launcher(client, official)
            first = app.handle({"action": "status"})
            team = DesktopTeam(client, "chatgpt_only", {"Codex": "orchestrator"}, first["revision"])
            layer = desktop.Overlay(base, desktop.confirm(base), self.home / "test.sock")
            layer.install()
            # The signed config writer inserts a new table before the trailing comment.
            native = '\n[desktop]\nconversationDetailMode = "STEPS_COMMANDS"\n'
            guarded = cfg.read_text()
            content = guarded.removesuffix("# End WBP\n") + native + "# End WBP\n"
            cfg.write_text(content)
            with (patch.object(OfficialDesktop, "opened", new=property(lambda _: True)),
                  patch.object(official, "status", return_value={"desktopState": "running",
                                                                  "liveMode": "chatgpt_only"})):
                current = app.handle({"action": "status"})
                self.assertEqual(current["status"], "ok", current)
                self.assertEqual(current["desktopState"], "running")
                self.assertEqual((current["profile"], current["revision"]), (first["profile"], first["revision"]))
                self.assertFalse(current["externalConsent"])
                team.verify()
                desktop.vendor_settings(base)
                cfg.write_text(content.replace('default_tools_approval_mode = "prompt"',
                                               'default_tools_approval_mode = "approve"'))
                denied = app.handle({"action": "status"})
                self.assertEqual(denied["machine_error_code"], "WBP_LAUNCHER_PROFILE")
                self.assertIn("закройте окно Custom", denied["human_message"])
                self.assertNotIn("revision", denied)
                cfg.write_text(content)
            for bad in (content.replace('approval_mode = "approve"', 'approval_mode = "prompt"', 1),
                        content.replace(native, 'unexpected = true\n' + native),
                        content + "# End WBP\n", content.removesuffix("# End WBP\n"),
                        content.replace(native, 'mcp_servers.other.command = "elsewhere"\n' + native)):
                with self.subTest(change=bad[-60:]), self.assertRaises((ValueError, engine.CompanionError)):
                    layer.plain(bad)
            layer.restore()
            self.assertEqual(cfg.read_text(), engine._LOGIN_CONFIG + native)
            self.assertEqual(app.handle({"action": "status"})["desktopState"], "ready")

    def test_idle_approved_profile_can_recover_an_unaccepted_launch_config(self):
        base = self.create()
        root = base.root.parent
        directory = base.root / "codex-home"
        config, auth = directory / "config.toml", directory / "auth.json"
        original_auth = auth.read_bytes(), auth.stat().st_ino
        original_selection = (self.parent / setup.SELECTOR).read_bytes()
        incompatible = config.read_bytes() + b'\n[desktop]\nconversationDetailMode = "future-fixture"\n'
        config.write_bytes(incompatible)
        with patch.dict(os.environ):
            release.configure_process(root)
            providers = launcher.DesktopProviders.for_native(root)
            state = launcher.WorkflowControlState(registry_loader=providers.registry, adapter=providers,
                                                  live_dispatch_authorized=False)
            client = launcher.NativeClient(base, state)
            official = OfficialDesktop(client)
            panel = launcher.Launcher(client, official)
            status = panel.handle({"action": "status"})
            self.assertEqual(status["machine_error_code"], "WBP_LAUNCHER_PROFILE")
            self.assertNotIn("revision", status)
            self.assertEqual(status["preview"]["recoveryKind"], "local_config", status)
            self.assertEqual(config.read_bytes(), incompatible)
            with patch.object(desktop, "check_window", return_value=False):
                busy = panel.handle({"action": "status"})
                self.assertFalse(busy["preview"].get("canRestore", False))
                self.assertEqual(panel.handle({"action": "restore_profile"})["status"], "blocked")
            panel.handle({"action": "status"})
            config.write_bytes(incompatible + b"# changed after review\n")
            self.assertEqual(panel.handle({"action": "restore_profile"})["status"], "blocked")
            self.assertEqual(config.read_bytes(), incompatible + b"# changed after review\n")
            config.write_bytes(incompatible)
            panel.handle({"action": "status"})
            self.assertTrue(panel.handle({"action": "restore_profile"})["restored"])
            self.assertEqual(panel.handle({"action": "restore_profile"})["status"], "blocked")
            self.assertEqual(panel.handle({"action": "status"})["desktopState"], "ready")
            self.assertFalse(official.opened)
            self.assertEqual(config.read_text(), engine._LOGIN_CONFIG)
            backup, = (base.root / "runtime").glob("wbp-recovered-*/config.toml")
            self.assertEqual(backup.read_bytes(), incompatible)
            self.assertEqual((auth.read_bytes(), auth.stat().st_ino), original_auth)
            self.assertEqual((self.parent / setup.SELECTOR).read_bytes(), original_selection)

    def test_personal_profile_survives_removal_of_transient_auth_locks(self):
        base = self.create()
        directory = base.root / "codex-home"
        locks = [directory / name for name in ("auth.json.lock", "auth.lock")]
        for path in locks:
            path.unlink()
        base._verify_profile()
        self.assertTrue(all(not path.exists() for path in locks))
        locks[0].symlink_to("auth.json")
        with self.assertRaises(engine.CompanionError):
            base._verify_profile()

    def test_client_or_workspace_changed_during_review(self):
        def drift():
            self.current = dict(self.user, workspaceRouting={"chatgptAccountId": "1" + self.user["workspaceRouting"]["chatgptAccountId"][1:]})
        def update():
            self.signature.return_value = ("f" * 40, *self.signed[1:])
        for hook in (drift, update):
            self.current = self.user
            with self.assertRaises(engine.CompanionError):
                self.create(review=hook)
            self.assertFalse(list(self.parent.iterdir()))

    def test_unknown_plan_empty_models_and_foreign_workspace(self):
        for member in ({"workspaceRouting": {}}, {"account": dict(self.user["account"], planType="unknown")}, {}):
            self.current = dict(self.user, **member)
            self.models = []
            with self.assertRaises(engine.CompanionError):
                self.create()
            self.assertFalse(list(self.parent.iterdir()))

    def test_legacy_and_links_never_create_or_replace(self):
        self.parent.symlink_to(self.home, target_is_directory=True)
        with self.assertRaises(ValueError):
            self.create()
        self.parent.unlink()
        self.parent.mkdir(mode=0o700)
        (self.parent / "desktop.json").symlink_to(self.home / "missing")
        with self.assertRaises(ValueError):
            self.create()
        self.signature.assert_not_called()

    def test_nonempty_prelaunch_and_changed_identity_or_storage(self):
        base = self.create(external=True)
        state = desktop.inspection(base)
        data = base.root / "electron-user-data"
        (data / "Last Version").write_text(self.signed[2])
        with self.assertRaises(engine.CompanionError):
            setup.before_launch(base, state)
        data.rename(base.root / "moved")
        data.mkdir(mode=0o700)
        with self.assertRaises(engine.CompanionError):
            desktop.inspection(base)
        (base.root.parent / "profile.json").write_text("{}")
        with self.assertRaises(ValueError):
            setup.check(base)

    def test_free_plan_and_actual_native_status_with_consent(self):
        self.user["account"]["planType"] = "free"
        base = self.create()
        root = base.root.parent
        with patch.dict(os.environ):
            release.configure_process(root)
            providers = launcher.DesktopProviders.for_native(root)
            state = launcher.WorkflowControlState(registry_loader=providers.registry, adapter=providers,
                                                    lease_root=root / "managed/workflow-leases")
            client = launcher.NativeClient(base, state)
            app = launcher.Launcher(client, OfficialDesktop(client))
            status = app.handle({"action": "status"})
            self.assertEqual(status["status"], "ok", status)
            self.assertEqual(status["desktopState"], "ready")
            self.assertEqual(status["profile"], "Мой профиль")
            self.assertFalse(status["apiReady"] or status["externalConsent"])
            revision = status["revision"]
            self.assertEqual(app.handle({"action": "settings"})["machine_error_code"], "WBP_SETUP_CONSENT")
            for mode in ("api_only", "chatgpt_plus_api"):
                self.assertEqual(app.handle({"action": "open", "mode": mode, "roles": {},
                                             "revision": revision})["machine_error_code"], "WBP_SETUP_CONSENT")
            self.assertEqual(len(status["actors"]), 1)
            alias = status["actors"][0]["alias"]
            team = DesktopTeam(client, "chatgpt_only", {alias: "orchestrator"}, revision)
            team.verify()
            for flag in (True, False):
                answer = app.handle({"action": "api_consent", "enabled": flag, "revision": revision})
                self.assertTrue(answer.get("consentSaved"), answer)
                self.assertIs(state.live_dispatch_authorized, flag)
                self.assertEqual(setup.load(self.parent).personal.external, flag)
                self.assertEqual(app.handle({"action": "api_consent", "enabled": not flag,
                                             "revision": revision})["status"], "blocked")
                status = app.handle({"action": "status"})
                self.assertNotEqual(status["revision"], revision)
                self.assertEqual(answer.get("selection"), status["selection"])
                revision = status["revision"]

    def test_device_pipe_confirmation_or_cancel(self):
        for stop in ("review", "wrong-nonce", "confirm", "cancel-add", "add"):
            with self.subTest(stop=stop):
                adding = stop in ("cancel-add", "add")
                if adding:
                    old = setup.load(self.parent)
                    self.current = dict(self.user, userId="fixture-second")
                read, write = os.pipe()
                response, out = os.pipe()
                codes = []
                def worker():
                    with os.fdopen(read, "rb") as source, os.fdopen(out, "wb") as target:
                        codes.append(setup.setup(self.parent, source, target))
                thread = Thread(target=worker, daemon=True)
                thread.start()
                with os.fdopen(write, "wb", buffering=0) as writer, os.fdopen(response, "rb", buffering=0) as stream:
                    def packet():
                        self.assertTrue(select.select([stream], [], [], 5)[0])
                        value = stream.readline()
                        self.assertTrue(value.endswith(b"\n"))
                        for private in (b"sample@example.org", b"fixture-user", b"only-a-fixture",
                                        b"fixture-login", str(self.parent).encode()):
                            self.assertNotIn(private, value)
                        return json.loads(value)
                    message = {"action": "begin", "label": "Test"}
                    if adding:
                        message.update(action="add", selection=setup.options(old)["selection"], label="Second")
                    writer.write(json.dumps(message).encode() + b"\n")
                    self.assertEqual(packet(), {"event": "device", "url": accounts._DEVICE_URL, "code": "MOCK-1234"})
                    review = packet()
                    self.assertEqual(review["event"], "review")
                    if adding:
                        setup.check(old)
                    else:
                        self.assertFalse((self.parent / setup.SELECTOR).exists())
                    writer.write(json.dumps({"action": "cancel"} if stop in ("review", "cancel-add") else {
                        "action": "confirm", "external": False,
                        "nonce": "wrong" if stop == "wrong-nonce" else review["nonce"],
                    }).encode() + b"\n")
                    result = packet()
                    approved = stop in ("confirm", "add")
                    self.assertEqual(result["status"], "ok" if approved else "blocked", result)
                    self.assertEqual((self.parent / setup.SELECTOR).exists(), adding or approved)
                    if adding:
                        self.assertEqual(setup.load(self.parent).label, "Second" if approved else "Test")
                thread.join(3)
                self.assertEqual(codes, [0 if approved else 2])

    def test_no_web_setup_or_ambient_activation(self):
        with patch.object(setup, "_create") as create, patch.dict(os.environ, WBP_BOOT_EVENTS="0"), \
                patch.object(release.pwd, "getpwuid", return_value=SimpleNamespace(pw_dir=str(self.home))):
            self.assertEqual(release.main(["--native-setup"]), 2)
            self.assertEqual(release.main(["--native-setup", "--workflow-only"]), 2)
            create.assert_not_called()
        self.assertFalse(self.parent.exists())

    def test_premature_confirmation_and_duplicate_fields_never_start_login(self):
        begin = b'{"action":"begin","label":"Test"}\n'
        for raw in (begin + b'{"action":"confirm"}\n', b'{"action":"begin","label":"one","label":"two"}\n'):
            incoming, send = os.pipe()
            receive, outgoing = os.pipe()
            with (os.fdopen(incoming, "rb") as source, os.fdopen(receive, "rb") as response,
                  os.fdopen(outgoing, "wb") as target, os.fdopen(send, "wb", buffering=0) as writer):
                writer.write(raw)
                self.assertEqual(setup.setup(self.parent, source, target), 2)
                packet = json.loads(response.readline())
                self.assertEqual(packet["status"], "blocked")
                self.assertNotIn("code", packet)
                self.assertFalse(self.parent.exists())
        self.signature.assert_not_called()

    def test_vendor_model_choice_allowed_only_with_file_store_and_verified_workspace(self):
        base = self.create()
        path = base.root / "codex-home/config.toml"
        path.write_text(engine._LOGIN_CONFIG + 'model = "model-b"\nservice_tier = "fast"\n')
        self.assertFalse(desktop.inspection(base).changed)
        self.current = dict(self.user, workspaceRouting={})
        with self.assertRaises(engine.CompanionError):
            desktop.catalogue_check(base)
        for invalid in ('cli_auth_credentials_store = "keyring"\n',
                        engine._LOGIN_CONFIG + '[mcp_servers.other]\ncommand = "unused"\n',
                        engine._LOGIN_CONFIG + 'model_provider = "unknown"\n'):
            path.write_text(invalid)
            with self.assertRaises(engine.CompanionError):
                desktop.inspection(base)

    def test_wrong_profile_never_uses_an_existing_selector(self):
        base = self.create()
        path = self.parent / setup.SELECTOR
        selected = json.loads(path.read_bytes())
        for key, value in (("id", "../elsewhere"), ("external", 1), ("v", True), ("receipt", "a" * 64)):
            path.write_text(json.dumps({**selected, key: value}))
            with self.assertRaises(ValueError):
                setup.load(self.parent)
        path.write_text(json.dumps(selected))
        (self.parent / "desktop.json").touch(mode=0o600)
        with self.assertRaises(ValueError):
            setup.check(base)

    def another(self, first, **kwargs):
        self.current = dict(self.user, userId="fixture-other",
                            account=dict(self.user["account"], planType="free"),
                            workspaceRouting={"chatgptAccountId": "667846aa-baaa-4455-9f7a-f43b74a41f67"})
        revision = setup.options(first)["selection"]
        setup._create(self.parent, first.label, Session(**kwargs), adding_to=revision)
        active = setup.load(self.parent)
        active.custom = True
        return active

    def test_two_profiles_return_independently_and_reject_replayed_selection(self):
        first = self.create(external=True)
        initial = setup.options(first)
        (first.root.parent / "managed" / "only-first").touch()
        second = self.another(first)
        self.assertNotEqual(first.root, second.root)
        self.assertFalse((second.root.parent / "managed" / "only-first").exists())
        self.assertFalse(second.personal.external)
        with self.assertRaises(engine.CompanionError):
            setup.check(first)
        choices = setup.options(second)
        self.assertEqual(choices["personalIndex"], 1)
        self.assertEqual(choices["personalChoices"], [
            {"label": first.label, "plan": "plus"}, {"label": first.label, "plan": "free"}])
        for value in (str(first.root), first.root.parent.name, first.personal.workspace, self.user["userId"]):
            self.assertNotIn(value, json.dumps(choices))
        with self.assertRaises(engine.CompanionError):
            setup.choose(second, initial["selection"], 0)
        with self.assertRaises(engine.CompanionError):
            setup.choose(second, choices["selection"], 0)  # Wrong user for the target.
        self.assertEqual(setup.load(self.parent).root, second.root)
        other = self.current
        self.current = self.user
        setup.choose(second, choices["selection"], 0)
        self.assertEqual(setup.load(self.parent).root, first.root)
        self.assertTrue(setup.load(self.parent).personal.external)
        self.current = other
        setup.choose(first, setup.options(first)["selection"], 1)
        self.assertEqual(setup.load(self.parent).root, second.root)
        self.assertFalse(setup.load(self.parent).personal.external)
        with self.assertRaises(engine.CompanionError):
            setup.choose(second, choices["selection"], 0)

    def test_declined_second_login_duplicate_and_controller_lease_keep_first(self):
        first = self.create()
        original = (self.parent / setup.SELECTOR).read_bytes()
        rev = setup.options(first)["selection"]
        with launcher.controller_lease(self.parent), self.assertRaises(BlockingIOError):
            setup._create(self.parent, "Повтор", Session(), adding_to=rev)
        with launcher.controller_lease(first.root.parent), self.assertRaises(BlockingIOError):
            setup._create(self.parent, "Повтор", Session(), adding_to=rev)
        with self.assertRaises(engine.CompanionError) as caught:
            setup._create(self.parent, "Повтор", Session(), adding_to=rev)
        self.assertEqual(caught.exception.code, "WBP_SETUP_DUPLICATE")
        with self.assertRaises(engine.CompanionError):
            self.another(first, approve=False)
        self.assertEqual((self.parent / setup.SELECTOR).read_bytes(), original)
        self.assertEqual(set(self.parent.iterdir()), {self.parent / setup.SELECTOR, first.root.parent})

    def test_switch_refuses_busy_stale_and_replaced_profiles_before_commit(self):
        first = self.create()
        second = self.another(first)
        self.current = self.user
        revision = setup.options(second)["selection"]
        for position in (-1, 1, 2, True, 0.0, "0"):
            with self.assertRaises(engine.CompanionError):
                setup.choose(second, revision, position)
        with launcher.controller_lease(first.root.parent), self.assertRaises(BlockingIOError):
            setup.choose(second, revision, 0)
        for busy in [first, second]:
            with (patch.object(desktop, "check_window", side_effect=lambda path: path != busy.root),
                  self.assertRaises(engine.CompanionError)):
                setup.choose(second, revision, 0)
        with patch.object(desktop, "catalogue_check", return_value=0), self.assertRaises(engine.CompanionError):
            setup.choose(second, revision, 0)
        with patch.object(setup, "write_record", side_effect=OSError), self.assertRaises(OSError):
            setup.choose(second, revision, 0)
        path = first.root.parent / "profile.json"
        path.write_text("{}")
        with self.assertRaises(ValueError):
            setup.choose(second, revision, 0)
        self.assertEqual(setup.options(second)["personalChoices"][0], {})
        self.assertEqual(setup.load(self.parent).root, second.root)

    def test_native_profile_selection_ends_controller_and_preserves_consent_per_profile(self):
        import io
        first = self.create()
        second = self.another(first)
        root = second.root.parent
        with patch.dict(os.environ):
            release.configure_process(root)
            providers = launcher.DesktopProviders.for_native(root)
            state = launcher.WorkflowControlState(registry_loader=providers.registry, adapter=providers,
                                                    lease_root=root / "managed/workflow-leases")
            client = launcher.NativeClient(second, state)
            app = launcher.Launcher(client, OfficialDesktop(client))
            status = app.handle({"action": "status"})
            answer = app.handle({"action": "api_consent", "enabled": True, "revision": status["revision"]})
            self.assertTrue(answer["consentSaved"])
            status = app.handle({"action": "status"})
            self.assertEqual(len(status["personalChoices"]), 2)
            self.assertTrue(status["externalConsent"])
            command = {"action": "profile_switch", "position": 0, "selection": status["selection"],
                       "revision": status["revision"]}
            self.assertEqual(app.handle(dict(command, position=None))["status"], "blocked")
            client.process = object()
            self.assertEqual(app.handle(command)["status"], "blocked")
            client.process = None
            self.assertEqual(setup.load(self.parent).root, second.root)
            self.current = self.user
            raw = (json.dumps(command) + '\n{"action":"status"}\n').encode()
            sink = io.BytesIO()
            launcher.serve(app, io.BytesIO(raw), sink)
            self.assertEqual(json.loads(sink.getvalue())["changeProfile"], "profile_switch")
            active = setup.load(self.parent)
            self.assertEqual(active.root, first.root)
            self.assertFalse(active.personal.external)
            self.assertTrue(setup._selection(self.parent).entries[1]["external"])

    def test_role_drafts_follow_one_window_and_one_roster_but_never_authorize_launch(self):
        import uuid

        base = self.create()
        window = str(uuid.uuid4())

        def reconnect(active, nonce=window):
            root = active.root.parent
            release.configure_process(root)
            providers = launcher.DesktopProviders.for_native(root)
            state = launcher.WorkflowControlState(registry_loader=providers.registry, adapter=providers,
                                                    live_dispatch_authorized=active.personal.external,
                                                    lease_root=root / "managed/workflow-leases")
            client = launcher.NativeClient(active, state)
            app = launcher.Launcher(client, OfficialDesktop(client), draft_window=nonce)
            status = app.handle({"action": "status"})
            self.assertEqual(status["desktopState"], "ready")
            self.assertNotIn(str(root), json.dumps(status))
            self.assertNotIn(window, json.dumps(status))
            return app, status

        with patch.dict(os.environ):
            _, first = reconnect(base)
            app, returned = reconnect(base)
            hint = first["draftScope"]
            self.assertRegex(hint, "^[0-9a-f]{64}$")
            self.assertEqual(hint, returned["draftScope"])
            self.assertNotEqual(first["revision"], returned["revision"])
            self.assertNotEqual(hint, reconnect(base, str(uuid.uuid4()))[1]["draftScope"])
            for value in ("", "unexpected", "0" * 32):
                self.assertNotIn("draftScope", reconnect(base, value)[1])
            self.assertEqual(app.handle({"action": "status", "draftScope": hint})["status"], "blocked")
            with patch.object(app.official, "launch", side_effect=AssertionError):
                for bad in (hint, first["revision"]):
                    app.handle({"action": "status"})
                    result = app.handle({"action": "open", "mode": "chatgpt_only", "roles": {"Codex": "developer"},
                                         "revision": bad})
                    self.assertEqual(result["status"], "blocked")
            current = app.handle({"action": "status"})
            self.assertTrue(app.handle({"action": "api_consent", "enabled": True,
                                        "revision": current["revision"]})["consentSaved"])
            active = setup.load(self.parent)
            active.custom = True
            _, changed = reconnect(active)
            self.assertNotEqual(changed["draftScope"], hint)
            other = self.another(active, external=True)
            _, new = reconnect(other)
            self.assertEqual(new["profile"], changed["profile"])
            self.assertNotEqual(new["draftScope"], changed["draftScope"])

    def test_native_finder_restart_without_owner_files(self):
        base = self.create()
        sentinel = object()
        original_home = os.environ.get("HOME")
        original_use = launcher.DesktopProviders.use_keychain
        steps = []

        @contextmanager
        def capture():
            self.assertEqual(os.environ.get("HOME"), original_home)
            steps.append("capture")
            yield sentinel
            steps.append("release")

        def bind(roster, companion, store=None):
            self.assertIs(store, sentinel)
            self.assertEqual(Path(os.environ["HOME"]), companion.root.parent / "home")
            steps.append("isolated")
            original_use(roster, companion, store)

        incoming, send = os.pipe()
        receive, outgoing = os.pipe()
        with (os.fdopen(incoming, "rb") as source, os.fdopen(receive, "rb") as response,
              os.fdopen(outgoing, "wb") as target, patch.dict(os.environ, WBP_BOOT_EVENTS="1"),
              patch.object(release.pwd, "getpwuid", return_value=SimpleNamespace(pw_dir=str(self.home))),
              patch.object(desktop, "APP", self.home / "ChatGPT.app"),
              patch.object(release, "load_deployment", side_effect=AssertionError),
              patch.object(release, "load_workflow_companion", side_effect=AssertionError),
              patch("wild_boar_proxy.mac_credentials.controller_store", capture),
              patch.object(launcher.DesktopProviders, "use_keychain", bind),
              patch.object(sys, "platform", "darwin"),
              patch.object(sys, "stdin", SimpleNamespace(buffer=source)),
              patch.object(sys, "stdout", SimpleNamespace(buffer=target))):
            desktop.APP.mkdir()
            with os.fdopen(send, "wb") as sender:
                sender.write(b'{"action":"status"}\n')
            os.environ["WBP_DRAFT_WINDOW"] = "635e734a-8bd1-4291-bdd0-c79ff1c72140"
            code = release.main(["--native-launcher"])
            self.assertEqual(steps, ["capture", "isolated", "release"])
            self.assertNotIn("WBP_DRAFT_WINDOW", os.environ)
            target.close()
            raw = response.read().decode()
            self.assertNotIn(str(self.parent), raw)
            self.assertNotIn("fixture", raw)
            self.assertEqual(code, 0)
            packets = [json.loads(row) for row in raw.splitlines()]
            self.assertEqual([x["boot"] for x in packets[:-1]], ["settings", "storage", "profile", "controller", "checking"])
            self.assertEqual(packets[-1]["desktopState"], "ready")
            self.assertRegex(packets[-1]["draftScope"], "^[0-9a-f]{64}$")
            self.assertEqual(packets[-1]["profile"], base.label)
            self.assertFalse(packets[-1]["opened"])
            self.assertFalse(packets[-1]["externalConsent"])

    @unittest.skipUnless(sys.platform == "darwin", "Native launch guard requires macOS")
    def test_official_launch_checks_private_home_up_to_process_boundary(self):
        base = self.create()
        with patch.dict(os.environ):
            root = base.root.parent
            release.configure_process(root)
            providers = launcher.DesktopProviders.for_native(root)
            state = launcher.WorkflowControlState(registry_loader=providers.registry, adapter=providers,
                                                    lease_root=root / "managed/workflow-leases")
            client = launcher.NativeClient(base, state)
            app = launcher.Launcher(client, OfficialDesktop(client))
            status = app.handle({"action": "status"})
            alias = status["actors"][0]["alias"]
            marker = root / "first-window.json"
            self.assertTrue(marker.exists())
            with patch.object(desktop, "image_stamp", return_value=(1, 2)), \
                    patch.object(engine.subprocess, "Popen", side_effect=OSError("simulated denial")) as popen:
                request = {"action": "open", "mode": "chatgpt_only", "roles": {alias: "orchestrator"},
                           "revision": status["revision"]}
                self.assertEqual(app.handle(request)["status"], "blocked")
                popen.assert_called_once()
                self.assertFalse(marker.exists())
                env = popen.call_args.kwargs["env"]
                self.assertEqual(env["CODEX_HOME"], str(base.root / "codex-home"))
                self.assertEqual(env["HOME"], str(base.root / "home"))
                self.assertEqual(env["CODEX_ELECTRON_USER_DATA_PATH"], str(base.root / "electron-user-data"))
                self.assertFalse(any("TOKEN" in k or "API_KEY" in k for k in env))
                self.assertEqual(app.handle({"action": "status"})["desktopState"], "blocked")
                self.assertEqual(app.handle(request)["status"], "blocked")
                popen.assert_called_once()
            self.assertEqual((base.root / "codex-home/config.toml").read_text(), engine._LOGIN_CONFIG)


def simulated_setup():
    """Private AppKit test peer. Nothing survives this process."""
    test = InstallTests()
    try:
        test.setUp()
        # Keep the challenge visible until the AppKit test has clicked its link.
        gate = Path(sys.argv[1])
        receive = accounts._Channel.receive

        def after_click(channel):
            deadline = time.monotonic() + 8
            while not gate.exists():
                if time.monotonic() >= deadline:
                    raise TimeoutError("The test did not activate the device link")
                time.sleep(0.01)
            gate.unlink()
            return receive(channel)

        test.enterContext(patch.object(accounts._Channel, "receive", after_click))
        with patch.object(release.pwd, "getpwuid", return_value=SimpleNamespace(pw_dir=str(test.home))):
            result = release.main(["--native-setup"])
            if result == 0:
                base = setup.load(test.parent)
                assert base.personal.external is False and base.label == "Native Fixture"
            return result
    finally:
        test.doCleanups()


def simulated_lifecycle():
    """Multiple real controller processes share only one empty test home."""
    test = InstallTests()
    try:
        test.setUp()
        home = Path(sys.argv[1]).resolve(strict=True)
        if (home.name != "synthetic-account-home" or home.parent != Path(sys.argv[2]).resolve(strict=True)
                or not (home.parent / "lifecycle simulator").is_file()):
            raise AssertionError("Invalid fixture")
        test.home, test.parent = home, (home / release.DEPLOYMENT_CONFIG).parent
        with (patch.object(release.pwd, "getpwuid", return_value=SimpleNamespace(pw_dir=str(home))),
              patch.object(desktop, "APP", home),
              patch.object(release, "load_deployment", side_effect=AssertionError),
              patch.object(release, "load_workflow_companion", side_effect=AssertionError)):
            assert sys.argv[3:] in (["--native-launcher"], ["--native-setup"])
            result = release.main(sys.argv[3:])
            assert not engine.subprocess.Popen.called
            return result
    finally:
        test.doCleanups()
