# SPDX-FileCopyrightText: 2026 Kirill Ponomarev
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Update, process and configuration boundaries. All profiles are short-lived fixtures."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import socket
import tempfile
import tomllib
import unittest
from unittest.mock import Mock, patch

from wild_boar_proxy import desktop_bridge as bridge, desktop_profile as profile
from wild_boar_proxy.custom_local import read_record, write_record
from wild_boar_proxy.desktop_skill import SkillLease
from wild_boar_proxy import official_desktop as desktop
from wild_boar_proxy.workflow_companion import CompanionError, WorkflowCompanion

WORKSPACE = "683b5fbf-c6ba-48de-a6bc-bd86eea348ce"
BROWSER = "159.0.10.1"
INITIAL = {"build": "26.101.1234", "digest": "a" * 40, "framework": BROWSER, "version": 1}


class AdmissionTests(unittest.TestCase):
    def setUp(self):
        top = self.enterContext(tempfile.TemporaryDirectory())
        self.root = Path(top).resolve() / "standalone"
        self.root.mkdir(mode=0o700)
        for part in ("home", "runtime", "electron-user-data", "codex-home"):
            (self.root / part).mkdir(mode=0o700)
        self.data = self.root / "electron-user-data"
        (self.data / "Last Version").write_text(BROWSER)
        self.store = self.root / "codex-home"
        for name in ("auth.json", "auth.json.lock", "auth.lock", "installation_id"):
            (self.store / name).touch(mode=0o600)
        self.cfg = self.store / "config.toml"
        self.cfg.touch(0o600)
        self.cfg.write_text('[mcp_servers.node_repl]\nenabled = false\ncommand = "/usr/bin/false"\n')
        info = (self.store / "auth.json").stat()
        self.base = WorkflowCompanion(self.root, "Secondary", hashlib.sha256(b"local").hexdigest(),
                                      {k: getattr(info, k) for k in ("st_mtime_ns", "st_size", "st_ino")})
        self.base.custom = True
        self.key = profile.identity(self.base)[0]
        self.approval = self.root.parent / profile.APPROVAL
        self.initial = {**INITIAL, "profile": self.key}
        write_record(self.approval, self.initial)
        self.sign = self.enterContext(patch.object(profile, "signature",
            return_value=(INITIAL["digest"], INITIAL["build"], BROWSER)))
        self.code = self.enterContext(patch.object(profile, "build_number", create=True, return_value=125))
        self.config = self.enterContext(patch.object(profile, "vendor_settings", create=True))

    def upgrade(self):
        self.sign.return_value = ("b" * 40, "26.101.1245", BROWSER)

    def test_update_is_observed_never_implied_by_existing_approval(self):
        self.assertFalse(profile.inspection(self.base).changed)
        self.upgrade()
        state = profile.inspection(self.base)
        self.assertTrue(state.changed)
        self.assertEqual(state.code, "OFFICIAL_CODEX_VERSION_DRIFT_REPROOF_REQUIRED")
        self.assertEqual(read_record(self.approval), self.initial)
        with self.assertRaises(CompanionError):
            profile.approved(self.base)

    def test_no_reproof_with_unknown_binding_or_downgrade(self):
        for bad in ({"profile": "0"*64}, {"build": "26.101.1270"}, {"version": True}, {"extra": "data"},
                    {"build": "26.101.1234", "digest": "b"*40}, {"build": "unknown"},
                    {"version": 2, "number": 170, "workspace": "4"*64}):
            with self.subTest(bad=bad):
                write_record(self.approval, {**self.initial, **bad})
                with self.assertRaises((ValueError, CompanionError)):
                    profile.inspection(self.base)
        self.approval.unlink()
        with self.assertRaises((OSError, ValueError, CompanionError)):
            profile.inspection(self.base)

    def test_confirmed_release_replaces_only_approval_and_preserves_rollback(self):
        self.upgrade()
        before = self.cfg.read_bytes()
        state = profile.inspection(self.base)
        self.assertTrue(state.changed)
        with patch.object(profile, "confirm", return_value=WORKSPACE) as check, patch.object(
                profile, "catalogue_check") as models:
            proof = profile.reprove(self.base, state)
            self.assertEqual(check.call_count, 2)
            self.assertEqual(check.call_args.args[1], WORKSPACE)
            models.assert_called_once()
        self.assertFalse(proof.changed)
        self.assertEqual(self.cfg.read_bytes(), before)
        self.assertIsNone(self.base._desktop_config)
        self.assertEqual(read_record(self.approval.parent / profile.PREVIOUS), self.initial)
        now = read_record(self.approval)
        self.assertEqual(now["profile"], self.key)
        self.assertEqual(now["build"], "26.101.1245")
        self.assertEqual(now["number"], 125)
        self.assertNotIn(WORKSPACE, json.dumps(now))
        self.assertEqual(self.approval.stat().st_mode & 0o777, 0o600)
        self.assertEqual(profile.approved(self.base), now)

    def test_each_forward_build_needs_its_own_check_and_preserves_last_success(self):
        app = desktop.OfficialDesktop(Mock(companion=self.base, process=None))
        previous = self.approval.parent / profile.PREVIOUS
        before = self.cfg.read_bytes()
        last = self.initial
        with patch.object(profile, "confirm", return_value=WORKSPACE) as check, \
             patch.object(profile, "catalogue_check") as models, patch.object(desktop.subprocess, "Popen") as run:
            for number, release, digest in ((125, "26.101.1245", "b"), (126, "26.101.1245", "c"),
                                            (127, "26.101.1246", "d")):
                with self.subTest(number=number):
                    self.sign.return_value = (digest * 40, release, BROWSER)
                    self.code.return_value = number
                    self.assertEqual(app.update(release)["machine_error_code"], "WBP_DESKTOP_UPDATE_STALE")
                    self.assertEqual(app.status()["desktopState"], "update")
                    self.assertEqual(read_record(self.approval), last)
                    self.assertEqual(app.update(release)["status"], "ok")
                    self.assertEqual(read_record(previous), last)
                    last = profile.approved(self.base)
                    self.assertEqual((last["build"], last["number"], last["digest"]), (release, number, digest * 40))
                    self.assertEqual(self.cfg.read_bytes(), before)
                    self.assertFalse(app.opened)
            self.assertEqual((check.call_count, models.call_count), (6, 3))
            run.assert_not_called()

    def test_final_inspection_failure_restores_exact_approval_and_consumes_request(self):
        app = desktop.OfficialDesktop(Mock(companion=self.base, process=None))
        self.upgrade()
        version = app.status()["desktopVersion"]
        original = self.approval.read_bytes(), self.cfg.read_bytes()
        observed = []
        inspect = profile.inspection

        def verify_after_swap(base):
            state = inspect(base)
            if not state.changed:
                observed.append(state.record["build"])
                raise OSError("fixture: application changed during the last inspection")
            return state

        with patch.object(profile, "confirm", return_value=WORKSPACE), patch.object(profile, "catalogue_check"), \
             patch.object(profile, "inspection", side_effect=verify_after_swap):
            self.assertEqual(app.update(version)["machine_error_code"], "WBP_DESKTOP_UPDATE_BLOCKED")
        self.assertEqual(observed, [version])
        self.assertEqual((self.approval.read_bytes(), self.cfg.read_bytes()), original)
        self.assertIsNone(self.base._desktop_config)
        self.assertFalse(app.opened)
        self.assertEqual(app.update(version)["machine_error_code"], "WBP_DESKTOP_UPDATE_STALE")
        self.assertEqual(app.status()["desktopState"], "update")

    def test_replacement_during_catalogue_check_does_not_admit_either_build(self):
        app = desktop.OfficialDesktop(Mock(companion=self.base, process=None))
        self.upgrade()
        version = app.status()["desktopVersion"]
        before = self.cfg.read_bytes()

        def replace_again(base):
            self.assertIs(base, self.base)
            self.assertIsNotNone(base._desktop_config)
            self.sign.return_value = ("c" * 40, "26.101.1246", BROWSER)
            self.code.return_value = 126

        with patch.object(profile, "confirm", return_value=WORKSPACE), \
             patch.object(profile, "catalogue_check", side_effect=replace_again):
            self.assertEqual(app.update(version)["machine_error_code"], "WBP_DESKTOP_UPDATE_BLOCKED")
        self.assertFalse(app.opened)
        self.assertEqual(self.cfg.read_bytes(), before)
        self.assertIsNone(self.base._desktop_config)
        self.assertEqual(read_record(self.approval), self.initial)
        self.assertFalse((self.approval.parent / profile.PREVIOUS).exists())
        self.assertEqual(app.status()["desktopVersion"], "26.101.1246")
        self.assertEqual(app.update(version)["machine_error_code"], "WBP_DESKTOP_UPDATE_STALE")
        self.assertEqual(app.update("26.101.1246")["machine_error_code"], "WBP_DESKTOP_UPDATE_STALE")

    def test_incomplete_or_stale_reproof_never_authorizes(self):
        self.upgrade()
        before = self.cfg.read_bytes()
        state = profile.inspection(self.base)
        with patch.object(profile, "confirm", side_effect=[WORKSPACE, CompanionError("stop", "")]):
            with self.assertRaises(CompanionError):
                profile.reprove(self.base, state)
        self.assertEqual(self.cfg.read_bytes(), before)
        self.assertEqual(read_record(self.approval), self.initial)
        with patch.object(profile, "confirm", return_value=WORKSPACE), patch.object(
                profile, "catalogue_check", side_effect=ValueError):
            with self.assertRaises(ValueError):
                profile.reprove(self.base, state)
        self.assertEqual(self.cfg.read_bytes(), before)
        self.assertEqual(read_record(self.approval), self.initial)
        self.sign.return_value = ("c"*40, "26.101.1246", BROWSER)
        with patch.object(profile, "confirm") as check:
            with self.assertRaises(CompanionError):
                profile.reprove(self.base, state)
            check.assert_not_called()
        self.assertEqual(read_record(self.approval), self.initial)
        self.assertEqual(self.cfg.read_bytes(), before)

    def test_workspace_and_uid_not_rebound_after_renewal(self):
        self.upgrade()
        with patch.object(profile, "confirm", return_value=WORKSPACE), patch.object(profile, "catalogue_check"):
            profile.reprove(self.base, profile.inspection(self.base))
        approved = read_record(self.approval)
        self.sign.return_value = ("c"*40, "26.101.1246", BROWSER)
        self.code.return_value = 126
        with patch.object(profile, "confirm", return_value=WORKSPACE.replace("6", "5")), patch.object(
                profile, "catalogue_check"):
            with self.assertRaises(CompanionError):
                profile.reprove(self.base, profile.inspection(self.base))
        self.assertEqual(approved, read_record(self.approval))
        (self.store / "auth.json").write_text("replaced fixture")
        with self.assertRaises(CompanionError):
            profile.inspection(self.base)

    def test_launcher_environment_and_in_place_reversibility(self):
        before = self.cfg.read_bytes()
        with patch.dict(os.environ, {"HOST_ONLY": "should-not-inherit", "HOME": "host", "CODEX_HOME": "host"}):
            argv, env = profile.session_environment(self.root)
        self.assertEqual(argv, [str(profile.BINARY), "--user-data-dir=" + str(self.data)])
        self.assertEqual(env["CODEX_HOME"], str(self.store))
        self.assertEqual(env["CFFIXED_USER_HOME"], env["HOME"])
        self.assertNotIn("HOST_ONLY", env)
        socket_path = self.root / "runtime/bridge.sock"
        layer = profile.Overlay(self.base, WORKSPACE, socket_path)
        layer.install()
        self.base._verify_profile()
        cfg = tomllib.loads(self.cfg.read_text())
        self.assertEqual(cfg["forced_chatgpt_workspace_id"], WORKSPACE)
        self.assertEqual(cfg["cli_auth_credentials_store"], "file")
        self.assertEqual(cfg["forced_login_method"], "chatgpt")
        self.assertEqual(cfg["mcp_servers"]["wbp"]["default_tools_approval_mode"], "prompt")
        self.assertNotIn("model", cfg)
        layer.restore()
        self.assertEqual(self.cfg.read_bytes(), before)
        layer.install()
        altered = self.cfg.read_text().replace(WORKSPACE, WORKSPACE.replace("6", "5"))
        self.cfg.write_text(altered)
        with self.assertRaises(CompanionError):
            layer.restore()
        self.assertEqual(self.cfg.read_text(), altered)

    def test_native_model_and_project_selections_survive_window_close(self):
        baseline = self.cfg.read_text()
        layer = profile.Overlay(self.base, WORKSPACE, self.root / "runtime/bridge.sock")
        layer.install()
        prefix = 'model = "gpt-6-example"\nmodel_reasoning_effort = "high"\n'
        tail = '\n[projects."/project/example"]\ntrust_level = "trusted"\n'
        self.cfg.write_text(prefix + self.cfg.read_text() + tail)
        self.base._verify_profile()
        layer.restore()
        self.base._verify_profile()
        self.assertEqual(self.cfg.read_text(), prefix + baseline + tail)
        for invalid in ('model = "/another/path"', 'model_reasoning_effort = "other"',
                        'projects = ["a"]', 'projects."/work".command = "external"',
                        'projects."/work/../other".trust_level = "trusted"', 'model_provider = "other"',
                        'cli_auth_credentials_store = "keyring"', 'forced_login_method = "api"'):
            with self.subTest(field=invalid), self.assertRaises(CompanionError):
                self.cfg.write_text(invalid + "\n" + baseline)
                self.base._verify_profile()

    def test_temporary_skill_only_in_dedicated_home_and_preserves_neighbor(self):
        lease = SkillLease(self.base)
        lease.install()
        lease.verify()
        self.assertEqual(lease.path, self.store / "skills/wbp/SKILL.md")
        self.assertEqual(lease.path.stat().st_mode & 0o777, 0o600)
        self.assertIn("name: wbp", lease.path.read_text())
        self.assertFalse((self.root / "home/skills").exists())
        sibling = lease.skills / "other"
        sibling.mkdir(mode=0o700)
        lease.restore()
        lease.restore()
        self.assertEqual(list(lease.skills.iterdir()), [sibling])
        lease.install()
        lease.path.write_text("changed by operator")
        with self.assertRaises(ValueError):
            lease.restore()
        self.assertEqual(lease.path.read_text(), "changed by operator")

    def test_skill_conflict_does_not_replace_preexisting_file_or_follow_links(self):
        lease = SkillLease(self.base)
        other = self.root / "foreign"
        other.mkdir(mode=0o700)
        lease.skills.symlink_to(other)
        with self.assertRaises(ValueError):
            lease.install()
        self.assertFalse(list(other.iterdir()))
        lease.skills.unlink()
        lease.skills.mkdir(mode=0o755)
        lease.directory.mkdir(mode=0o700)
        lease.path.write_text("existing custom skill")
        with self.assertRaises(FileExistsError):
            lease.install()
        lease.restore()
        self.assertEqual(lease.path.read_text(), "existing custom skill")

    def test_version_change_during_owned_window_revokes_bridge_and_focus(self):
        client = Mock(companion=self.base, process=None)
        app = desktop.OfficialDesktop(client)
        app.active = profile.inspection(self.base)
        app.child = Mock(pid=25)
        app.child.poll.return_value = None
        app.bridge = Mock()
        app.bridge.team.answer_count = 83
        app.skill = Mock()
        app.stamp = ("approved",)
        with patch.object(profile, "image_stamp", return_value=app.stamp) as stamp, \
             patch.object(profile, "check_window", return_value=True), \
             patch.object(desktop, "process", return_value=(os.getpid(), str(profile.BINARY))), \
             patch.object(desktop, "owns_peer", return_value=True):
            self.assertTrue(app._peer(143))
            self.assertEqual(app.focus()["window"], 25)
            self.assertEqual(app.focus()["answers"], 83)
            self.assertEqual(app.status()["desktopState"], "running")
            stamp.return_value = ("other",)
            self.assertFalse(app._peer(143))
            self.assertEqual(app.focus()["status"], "blocked")
            self.assertEqual(app.status()["desktopState"], "blocked")
            self.assertNotIn("window", app.focus())
            app.bridge.team.stopped.set.assert_called()
            app.child.terminate.assert_not_called()
            self.assertEqual(app.update("new")["status"], "blocked")

    def test_failed_launch_rolls_back_settings_and_skill_without_opening_a_window(self):
        app = desktop.OfficialDesktop(Mock(companion=self.base, process=None))
        before = self.cfg.read_bytes()
        with patch.object(desktop, "DesktopTeam"), patch.object(desktop, "Bridge") as prepared, \
             patch.object(profile, "image_stamp", return_value=("baseline",)), \
             patch.object(profile, "confirm", return_value=WORKSPACE), \
             patch.object(desktop.subprocess, "Popen", side_effect=OSError) as child:
            prepared.return_value.endpoint = self.root / "runtime/bridge.sock"
            self.assertEqual(app.status()["desktopState"], "ready")
            self.assertEqual(app.launch("chatgpt_only", {}, "rev")["status"], "blocked")
            self.assertFalse(app.opened)
            self.assertFalse(app.problem)
            child.assert_called_once()
            prepared.return_value.close.assert_called_once()
            self.assertIsNone(self.base._desktop_config)
            self.assertFalse((self.store / "skills").exists())
            self.assertEqual(self.cfg.read_bytes(), before)
            self.assertEqual(app.launch("chatgpt_only", {}, "rev")["status"], "blocked")
            child.assert_called_once()

    def test_live_foreign_and_stale_chromium_singletons(self):
        foreign = Path(self.enterContext(tempfile.TemporaryDirectory(dir="/tmp"))).resolve()
        lock = self.data / "SingletonLock"
        stream = self.data / "SingletonSocket"
        peer = foreign / "SingletonSocket"
        self.assertTrue(profile.check_window(self.root))
        lock.symlink_to(os.uname().nodename + "-11111")
        stream.symlink_to(peer)
        for place in (self.data, foreign):
            (place / "SingletonCookie").symlink_to("1541142215441666777")
        with patch.object(profile, "_temporary_socket", return_value=True, create=True), patch.object(
                profile.os, "kill", side_effect=ProcessLookupError):
            with socket.socket(socket.AF_UNIX) as listener:
                listener.bind(str(peer))
                listener.listen(2)
                self.assertFalse(profile.check_window(self.root))
                self.assertTrue(profile.check_window(self.root, 11111))
                self.assertFalse(profile.check_window(self.root, 11112))
            self.assertTrue(profile.check_window(self.root))
            self.assertTrue(lock.is_symlink())
            self.assertTrue(stream.is_symlink())
            (foreign / "SingletonCookie").unlink()
            (foreign / "SingletonCookie").symlink_to("32")
            self.assertFalse(profile.check_window(self.root))
        with patch.object(profile.os, "kill", return_value=None):
            self.assertFalse(profile.check_window(self.root))

    def test_signed_helper_is_the_only_optional_hop(self):
        child = Mock(pid=51)
        child.poll.return_value = None
        helper = "/signed/inside/Helper"
        for owner, hop, expected in ((51, helper, True), (52, helper, False), (51, helper + " other", False)):
            pids = {2: (17, "/python"), 17: (50, str(bridge.EXECUTABLE)), 50: (owner, hop),
                    os.getpid(): (10, "/python")}
            with patch.object(bridge.sys, "platform", "darwin"), patch.object(
                    bridge, "process", side_effect=pids.__getitem__):
                self.assertEqual(bridge.owns_peer(2, child, helper), expected)

if __name__ == "__main__":
    unittest.main()
