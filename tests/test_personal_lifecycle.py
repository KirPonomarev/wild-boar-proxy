# SPDX-FileCopyrightText: 2026 Kirill Ponomarev
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Dedicated account UI protocol. All endpoints, users and data are fixtures."""
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from tests import test_personal_install as fixture
from wild_boar_proxy import desktop_profile as desktop, native_launcher, personal_install as store
from wild_boar_proxy import personal_lifecycle as life, workflow_companion as engine

OUT = "profile_logout"
RENEW = "profile_renew"
REMOVE = "profile_remove"


class Dialog(fixture.Session):
    def __init__(self, *, approved=True, on_action=None, **options):
        super().__init__(**options)
        self.approved = approved
        self.on_action = on_action

    def request(self, seconds):
        event = self.events[-1]
        if event["event"] == "accountAction":
            if self.on_action:
                self.on_action()
            return {"action": "approve", "operation": event["operation"],
                    "nonce": event["nonce"] if self.approved else "stale"}
        return super().request(seconds)


class LifecycleTests(unittest.TestCase):
    def setUp(self):
        self.test = fixture.InstallTests()
        self.test.setUp()
        self.addCleanup(self.test.doCleanups)
        self.parent = self.test.parent
        self.base = self.test.create(external=True)
        self.root = self.base.root.parent
        self.selector = self.parent / store.SELECTOR
        self.auth = self.base.root / "codex-home" / "auth.json"

    def act(self, action, dialog=None, **kw):
        ui = dialog or Dialog(**kw)
        life.manage(self.parent, self.roster.revision, action, ui)
        self.assertEqual(ui.events[0]["operation"], action)
        return ui.events

    @property
    def roster(self):
        return store._selection(self.parent)

    def state(self):
        return life.mode(self.parent, self.roster)

    def test_logout_preserves_history_and_renew_rechecks_same_user_with_changed_plan(self):
        paths = [self.root / "managed" / "local-team", self.auth.parent / "local-history"]
        for path in paths:
            path.write_text("fixture")
        self.act(OUT)
        self.assertEqual(self.test.lifecycle, ["account/logout"])
        self.assertEqual(self.state(), "out")
        self.assertFalse(self.auth.exists())
        with self.assertRaises(ValueError):
            store.load(self.parent)
        with self.assertRaises(ValueError):
            store.check(self.base)
        self.test.current["account"]["planType"] = "pro"
        seen = self.act(RENEW)
        self.assertEqual([msg["event"] for msg in seen], ["accountAction", "device", "review"])
        new = store.load(self.parent)
        self.assertFalse(new.personal.external)
        self.assertEqual((new.root, new.account_sha256, new.plan),
                         (self.base.root, self.base.account_sha256, "pro"))
        self.assertFalse(desktop.inspection(new).changed)
        self.assertNotEqual(self.base.personal.receipt, new.personal.receipt)
        for path in paths:
            self.assertEqual(path.read_text(), "fixture")
        self.assertFalse((self.root / life._JOURNAL).exists())
        self.act(OUT)
        self.act(RENEW, external=True)
        self.assertTrue(store.load(self.parent).personal.external)

    def test_forbidden_rebind_and_cancel_never_restore_api_or_discourse(self):
        self.act(OUT)
        initial = self.test.user
        for override in ({"userId": "foreign"}, {"workspaceRouting": {"chatgptAccountId": "foreign"}}, {}):
            self.test.current = dict(initial, **override)
            dialog = Dialog(approve=False)
            with self.assertRaises(engine.CompanionError):
                self.act(RENEW, dialog)
            self.assertEqual(self.state(), "out")
            self.assertEqual(len(dialog.events), 2 if override else 3)
            self.assertFalse(self.auth.exists())
            self.assertFalse(self.roster.entries[0]["external"])
        self.test.current = initial
        self.act(RENEW)
        self.assertFalse(store.load(self.parent).personal.external)

    def test_expired_login_is_recoverable_only_after_explicit_confirmation(self):
        self.auth.unlink()
        self.assertEqual(self.state(), "expired")
        with self.assertRaises(engine.CompanionError):
            self.act(RENEW)
        self.act(OUT)
        self.assertEqual(self.test.lifecycle, [])
        self.act(RENEW)
        self.assertEqual(store.load(self.parent).root, self.base.root)

    def test_replay_busy_and_cancel_never_change_selected_login(self):
        saved = self.selector.read_bytes()
        rev = self.roster.revision
        for root in (self.parent, self.root):
            with native_launcher.controller_lease(root), self.assertRaises(BlockingIOError):
                self.act(OUT)
        with self.assertRaises(engine.CompanionError):
            self.act(OUT, approved=False)
        with patch.object(desktop, "check_window", return_value=False), self.assertRaises(engine.CompanionError):
            self.act(OUT)
        with self.assertRaises(engine.CompanionError):
            self.act(REMOVE)
        self.assertEqual(self.test.lifecycle, [])
        self.assertEqual(self.selector.read_bytes(), saved)
        self.act(OUT)
        with self.assertRaises(engine.CompanionError):
            life.manage(self.parent, rev, REMOVE, Dialog())
        self.assertTrue(self.root.is_dir())

    def test_unknown_account_cannot_be_logged_out_or_adopted(self):
        self.test.current = dict(self.test.user, userId="different")
        with self.assertRaises(engine.CompanionError):
            self.act(OUT)
        self.assertEqual(self.test.lifecycle, [])
        self.assertTrue(self.auth.exists())
        self.assertEqual(self.state(), "locked")

    def test_expiry_with_panel_open_ends_all_workspace_actions(self):
        state = SimpleNamespace(live_dispatch_authorized=True)
        client = SimpleNamespace(companion=self.base, state=state, process=None, bind_metrics=lambda binding: "")
        app = native_launcher.Launcher(client, SimpleNamespace(opened=False, problem=False))
        app.presented = "previous"
        self.auth.unlink()
        answer = app.handle({"action":"status"})
        self.assertEqual(answer["accountState"], "expired")
        self.assertFalse(state.live_dispatch_authorized or app.presented)
        for action in ("open", "settings", "workspace", "focus", "api_consent"):
            self.assertEqual(app.handle({"action":action})["status"], "blocked")

    def test_switch_from_signed_out_to_confirmed_and_back(self):
        other = self.test.another(self.base)
        self.act(OUT)
        self.test.current = self.test.user
        offline = life.Offline(self.parent, self.roster)
        status = offline.handle({"action":"status"})
        reply = offline.handle({"action":"profile_switch", "selection":status["selection"],
                                "revision":status["revision"], "position":0})
        self.assertEqual(reply["status"], "ok")
        self.assertTrue(store.load(self.parent).personal.external)
        store.choose(self.base, self.roster.revision, 1)
        self.assertEqual(self.state(), "out")
        self.assertEqual(self.roster.profile(self.parent, 1).root, other.root)
        self.assertFalse(self.roster.entries[1]["external"])

    def test_selecting_an_expired_profile_drops_its_old_consent(self):
        other = self.test.another(self.base, external=True)
        self.auth.unlink()
        store.choose(other, self.roster.revision, 0)
        self.assertEqual(self.state(), "locked")
        self.assertFalse(self.roster.entries[0]["external"])
        self.assertTrue(self.roster.entries[1]["external"])
        with self.assertRaises(ValueError):
            store.load(self.parent)

    def test_switch_after_expiry_requires_both_leases_and_locks_departing_user(self):
        other = self.test.another(self.base, external=True)
        (other.root / "codex-home" / "auth.json").unlink()
        self.test.current = self.test.user
        offline = life.Offline(self.parent, self.roster)

        def switch():
            status = offline.handle({"action": "status"})
            return offline.handle({"action": "profile_switch", "selection": status["selection"],
                                   "revision": status["revision"], "position": 0})["status"]

        for root in (self.root, other.root.parent):
            with native_launcher.controller_lease(root):
                self.assertEqual(switch(), "blocked")
                self.assertEqual(self.roster.current, 1)
        self.assertEqual(switch(), "ok")
        self.assertEqual(self.roster.entries[1]["state"], "locked")
        self.assertFalse(self.roster.entries[1]["external"])
        self.assertTrue(store.load(self.parent).personal.external)

    def test_adding_while_expired_never_restores_prior_consent(self):
        self.auth.unlink()
        self.test.another(self.base)
        self.assertEqual(self.roster.current, 1)
        self.assertEqual(self.roster.entries[0]["state"], "locked")
        self.assertFalse(self.roster.entries[0]["external"])

    def test_recover_after_interrupted_metadata_replacement(self):
        self.act(OUT)
        original = life.write_record

        def interrupt(path, data):
            if path.name == desktop.APPROVAL:
                raise KeyboardInterrupt
            return original(path, data)
        with patch.object(life, "write_record", side_effect=interrupt), self.assertRaises(KeyboardInterrupt):
            self.act(RENEW)
        self.assertEqual(self.state(), "locked")
        self.assertTrue((self.root / life._JOURNAL).exists())
        self.assertFalse(life.Offline(self.parent, self.roster).handle({"action":"status"})["canAddPersonal"])
        self.act(OUT)
        self.assertEqual(self.state(), "out")
        self.assertFalse((self.root / life._JOURNAL).exists())
        self.act(RENEW)
        self.assertEqual(store.load(self.parent).root, self.base.root)

    def test_cancelled_before_renewal_cannot_be_replayed_by_another_action(self):
        self.act(OUT)
        original = self.selector.read_bytes()
        dialog = Dialog()
        dialog.request = lambda seconds: {"action":"approve", "operation":REMOVE, "nonce":dialog.events[0]["nonce"]}
        with self.assertRaises(engine.CompanionError):
            self.act(RENEW, dialog)
        self.assertEqual(original, self.selector.read_bytes())
        self.assertFalse(self.auth.exists())

    def test_storage_changes_after_confirmation_prevent_removal(self):
        self.act(OUT)
        folder = self.base.root / "electron-user-data"
        def different_window():
            folder.rename(folder.with_name("old"))
            folder.mkdir(mode=0o700)
        with self.assertRaises(engine.CompanionError):
            self.act(REMOVE, on_action=different_window)
        self.assertTrue(self.root.is_dir())
        self.assertEqual(self.state(), "out")

    def test_logout_failure_stays_locked_after_restart(self):
        with patch.object(life, "_end", side_effect=OSError), self.assertRaises(OSError):
            self.act(OUT)
        self.assertEqual(self.state(), "locked")
        with self.assertRaises(ValueError):
            store.load(self.parent)
        for action in (REMOVE, RENEW):
            with self.assertRaises(engine.CompanionError):
                self.act(action)
        self.act(OUT)
        self.assertEqual(self.state(), "out")

    def test_locked_profile_controller_rejects_all_turns_and_separate_settings(self):
        self.act(OUT)
        app = life.Offline(self.parent, self.roster)
        status = app.handle({"action": "status"})
        self.assertFalse(status["apiReady"] or status["opened"] or status["primaryReady"])
        for value in (str(self.root), self.base.personal.workspace, self.test.user["userId"]):
            self.assertNotIn(value, json.dumps(status))
        for name in ("open", "settings", "api_consent", "workspace", "restore_profile", "metrics",
                     "focus", "verify_update", "apply_roles", OUT):
            self.assertEqual(app.handle({"action": name})["status"], "blocked")
        status = app.handle({"action": "status"})
        request = {"action": RENEW, "revision": status["revision"], "selection": status["selection"]}
        self.assertEqual(app.handle(dict(request, path="foreign"))["status"], "blocked")
        self.assertEqual(app.handle(request)["changeProfile"], RENEW)
        self.assertEqual(app.handle(request)["status"], "blocked")

    def test_delete_requires_own_confirmation_and_does_not_follow_links(self):
        self.act(OUT)
        outside = self.test.home / "outside"
        outside.mkdir()
        (outside / "note").write_text("unchanged")
        (self.root / "managed" / "link").symlink_to(outside, target_is_directory=True)
        with self.assertRaises(engine.CompanionError):
            self.act(REMOVE, approved=False)
        self.assertTrue(self.root.exists())
        self.act(REMOVE)
        self.assertFalse(self.selector.exists())
        self.assertFalse(self.root.exists())
        self.assertEqual((outside / "note").read_text(), "unchanged")
        self.test.create()

    def test_failure_during_erase_never_retargets_or_reactivates(self):
        self.act(OUT)
        with patch.object(life.shutil, "rmtree", side_effect=OSError, avoids_symlink_attacks=True), \
                patch.object(life, "_confirm_out"), self.assertRaises(OSError):
            self.act(REMOVE)
        self.assertEqual(self.state(), "removing")
        self.assertFalse(life.Offline(self.parent, self.roster).handle({"action": "status"})["canAddPersonal"])
        previous = self.root.with_name("interrupted")
        self.root.rename(previous)
        self.root.mkdir(mode=0o700)
        with self.assertRaises(engine.CompanionError):
            self.act(REMOVE)
        self.root.rmdir()
        previous.rename(self.root)
        self.act(REMOVE)
        self.assertFalse(self.selector.exists())

    def test_delete_never_auto_selects_another_profile_even_if_names_match(self):
        other = self.test.another(self.base)
        self.act(OUT)
        self.act(REMOVE)
        self.assertTrue(self.root.exists())
        self.assertFalse(other.root.parent.exists())
        self.assertEqual(self.state(), "select")
        with self.assertRaises(ValueError):
            store.load(self.parent)
        app = life.Offline(self.parent, self.roster)
        status = app.handle({"action": "status"})
        self.assertEqual(status["personalIndex"], -1)
        self.test.current = self.test.user
        req = {"action": "profile_switch", "revision": status["revision"],
               "selection": status["selection"], "position": 0}
        self.assertEqual(app.handle(req)["status"], "ok")
        self.assertEqual(store.load(self.parent).root, self.base.root)
        self.assertTrue(store.load(self.parent).personal.external)

    def test_renew_commit_error_restores_only_previous_wbp_metadata(self):
        self.act(OUT)
        records = {p: p.read_bytes() for p in (self.root / store._RECEIPT, self.root / store._FIRST,
                                               self.root / desktop.APPROVAL)}
        original = store._save

        def fail_final(parent, roster, entries, i):
            if "state" not in entries[i]:
                raise OSError("no space")
            return original(parent, roster, entries, i)
        with patch.object(store, "_save", side_effect=fail_final), self.assertRaises(OSError):
            self.act(RENEW)
        self.assertEqual(self.state(), "out")
        self.assertEqual(records, {p: p.read_bytes() for p in records})
        self.assertFalse(self.auth.exists())
        self.act(RENEW)
        self.assertEqual(self.state(), "")

    def test_confirm_can_be_cancelled_before_writes_and_wrong_shape_never_advances(self):
        for action in (OUT, RENEW, REMOVE):
            out = io.BytesIO()
            messages = iter([{"action":action,"selection":self.roster.revision,"id":self.root.name}])
            with patch.object(fixture.release, "_pipes", return_value=True), \
                    patch.object(store._SetupPipe, "__init__", return_value=None), \
                    patch.object(store._SetupPipe, "request", side_effect=lambda seconds: next(messages)), \
                    patch.object(store._SetupPipe, "emit", side_effect=lambda packet: out.write(json.dumps(packet).encode())):
                self.assertEqual(store.setup(self.parent, None, out), 2)
            result = json.loads(out.getvalue())
            self.assertEqual(result["status"], "blocked")
            self.assertNotIn(self.root.name, str(result))
        self.assertEqual(self.test.lifecycle, [])


@unittest.skipUnless(sys.platform == "darwin", "Requires macOS sandbox and Xcode command line tools")
class AccountChannelTests(unittest.TestCase):
    def test_isolated_account_worker_with_synthetic_atomic_store(self):
        # The executable works only in the temporary directory compiled into
        # this test. No SDK, browser, host credential store or network is used.
        with tempfile.TemporaryDirectory() as work:
            folder = Path(work).resolve()
            window = folder / ("p-" + "0" * 32) / "window"
            profile = window / "codex-home"
            scratch = window / "runtime" / "temporary"
            for p in (window.parent, window, profile, scratch.parent, scratch):
                p.mkdir(mode=0o700)
            config = profile / "config.toml"
            config.write_text(engine._LOGIN_CONFIG)
            config.chmod(0o600)
            dummy = profile / "auth.json"
            exe = folder / "test-peer"
            peer = r'''
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
int main(void) {
    char request[512];
    const char *home = getenv("CODEX_HOME");
    if (!home || strcmp(home, TEST_DIRECTORY) || chdir(home) != 0) return 1;
    if (!fgets(request,sizeof request,stdin)) return 2;
    if (strstr(request,"account/login/start")) {
        char file[] = ".auth-XXXXXX";
        int fd = mkstemp(file);
        if (fd < 0 || write(fd, "fixture", 7) != 7 || close(fd) || rename(file, "auth.json")) return 3;
    } else if (strstr(request,"account/logout")) {
        if (strstr(request,"params") || unlink("auth.json")) return 4;
    } else return 5;
    puts("{\"id\":1,\"result\":{}}");
    return 0;
}
'''
            subprocess.run(["/usr/bin/xcrun", "clang", "-x", "c", "-",
                            "-DTEST_DIRECTORY=" + json.dumps(str(profile)), "-o", str(exe)], input=peer,
                           text=True, timeout=30, check=True)
            with patch.object(engine, "EXECUTABLE", exe):
                for operation in ("renew", "logout"):
                    rpc = engine._Channel(profile, scratch, personal=True, account_action=operation)
                    try:
                        with self.assertRaises(engine.CompanionError):
                            rpc.request("turn/start")
                        if operation == "renew":
                            self.assertEqual(rpc.request("account/login/start", type="chatgptDeviceCode"), {})
                        else:
                            self.assertEqual(rpc.request("account/logout"), {})
                        self.assertEqual(dummy.exists(), operation == "renew")
                    finally:
                        rpc.close()
                    self.assertEqual(config.read_text(), engine._LOGIN_CONFIG)
