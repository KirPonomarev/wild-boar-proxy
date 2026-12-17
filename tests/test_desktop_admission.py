# SPDX-FileCopyrightText: 2026 Kirill Ponomarev
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Update, process and configuration boundaries. All profiles are short-lived fixtures."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import plistlib
import socket
import stat
import subprocess
import tempfile
import tomllib
import unittest
from unittest.mock import Mock, patch

from wild_boar_proxy import desktop_bridge as bridge, desktop_profile as profile
from wild_boar_proxy.custom_local import read_record, write_record
from wild_boar_proxy.desktop_skill import SkillLease
from wild_boar_proxy import official_desktop as desktop
from wild_boar_proxy.workflow_companion import _Channel, CompanionError, WorkflowCompanion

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

    def test_check_disables_existing_servers_without_creating_a_transportless_entry(self):
        original = self.cfg.read_bytes()
        for endpoint in (None, self.root / "runtime" / "fixture.sock"):
            with self.subTest(launch=endpoint is not None):
                guard = profile.Overlay(self.base, WORKSPACE, endpoint)
                guard.install()
                try:
                    servers = tomllib.loads(self.cfg.read_text())["mcp_servers"]
                    with patch.object(subprocess, "Popen") as run:
                        _Channel(self.store, self.root / "runtime", desktop_check=True)
                    args = run.call_args.args[0]
                    switches = {value for value in args if value.startswith("mcp_servers.")}
                    self.assertEqual(switches, {f"mcp_servers.{key}.enabled=false" for key in servers})
                    self.assertEqual("wbp" in servers, endpoint is not None)
                    self.assertIn("cli_auth_credentials_store=\"file\"", args)
                    self.assertEqual(run.call_args.kwargs["env"]["CODEX_HOME"], str(self.store))
                finally:
                    guard.restore()
                self.assertEqual(self.cfg.read_bytes(), original)

    def test_check_refuses_an_unrecognized_server_before_starting_the_engine(self):
        self.cfg.write_text(self.cfg.read_text() + '\n[mcp_servers.extra]\ncommand = "/usr/bin/false"\n')
        with patch.object(subprocess, "Popen") as run, self.assertRaises(CompanionError) as failed:
            _Channel(self.store, self.root / "runtime", desktop_check=True)
        run.assert_not_called()
        self.assertEqual(failed.exception.code, "WBP_COMPANION_CONFIG")

    def test_update_failure_names_only_the_safe_stage_and_consumes_the_request(self):
        self.upgrade()
        app = desktop.OfficialDesktop(Mock(companion=self.base, process=None))
        before = self.cfg.read_bytes(), self.approval.read_bytes()
        failure = EOFError("untrusted private diagnostic")
        for stage, checks, models, fragment in (
                ("account", [failure], None, "аккаунт"),
                ("workspace", [WORKSPACE, failure], None, "настройки"),
                ("models", [WORKSPACE, WORKSPACE], failure, "модел")):
            with self.subTest(stage=stage), patch.object(profile, "confirm", side_effect=checks), \
                 patch.object(profile, "catalogue_check", side_effect=models):
                version = app.status()["desktopVersion"]
                result = app.update(version)
                self.assertEqual(result["machine_error_code"], "WBP_DESKTOP_UPDATE_BLOCKED")
                self.assertEqual(result["verificationStep"], stage)
                self.assertIn(fragment, result["human_message"])
                self.assertIn("Проверить статус", result["human_message"])
                self.assertNotIn("untrusted", json.dumps(result))
                self.assertEqual((self.cfg.read_bytes(), self.approval.read_bytes()), before)
                self.assertEqual(app.update(version)["machine_error_code"], "WBP_DESKTOP_UPDATE_STALE")
                self.assertIsNone(self.base._desktop_config)
                self.assertFalse(app.opened)

    def test_failed_restore_stops_retries_without_claiming_recovery(self):
        self.upgrade()
        app = desktop.OfficialDesktop(Mock(companion=self.base, process=None))
        version = app.status()["desktopVersion"]
        before = self.approval.read_bytes()
        with patch.object(profile, "confirm", return_value=WORKSPACE), \
             patch.object(profile, "catalogue_check", side_effect=ValueError("private")), \
             patch.object(profile.Overlay, "restore", side_effect=OSError("private")):
            answer = app.update(version)
        self.assertEqual(answer["verificationStep"], "restore")
        self.assertNotIn("private", json.dumps(answer))
        self.assertNotIn("Проверить статус", answer["human_message"])
        self.assertEqual(self.approval.read_bytes(), before)
        self.assertFalse(app.opened)
        self.assertEqual(app.status()["desktopState"], "blocked")
        self.assertEqual(app.launch("chatgpt_only", {}, "test")["machine_error_code"], "WBP_DESKTOP_CONFIG_CHANGED")

    def mount_record(self, volume, previous=777):
        binding, _ = profile.Profiles(self.base).capture()
        paths = (self.root, self.root / "home", self.store, self.data, self.root / "runtime")
        # Generate the original v1 format independently of the new reader.
        original = [binding.profile, binding.account, binding.plan, binding.label, str(self.root),
                    [(previous, x.stat().st_ino) for x in paths]]
        old = {**self.initial, "profile": hashlib.sha256(json.dumps(original).encode()).hexdigest()}
        write_record(self.approval, old)
        observation = {"schema": 1, "volume": volume, "device": previous,
                       "approval_sha256": hashlib.sha256(self.approval.read_bytes()).hexdigest()}
        path = self.approval.parent / profile.MOUNT_RECORD
        write_record(path, observation)
        return old, path, observation

    def test_external_remount_and_upgrade_requires_exact_profile_then_signed_check(self):
        old, observation, _ = self.mount_record(WORKSPACE)
        self.upgrade()
        app = desktop.OfficialDesktop(Mock(companion=self.base, process=None))
        before = self.cfg.read_bytes()
        with patch.object(profile, "_volume_uuid", return_value=WORKSPACE), \
             patch.object(profile, "confirm", return_value=WORKSPACE) as confirm, \
             patch.object(profile, "catalogue_check") as models, patch.object(desktop.subprocess, "Popen") as run:
            status = app.status()
            self.assertEqual(status["desktopState"], "update")
            self.assertEqual(status["desktopCode"], "OFFICIAL_CODEX_VERSION_DRIFT_REPROOF_REQUIRED")
            self.assertEqual(read_record(self.approval), old)
            self.assertEqual(app.launch("chatgpt_only", {}, "demo")["machine_error_code"], "WBP_DESKTOP_CHECK_REQUIRED")
            self.assertFalse(confirm.called)
            self.assertEqual(app.update(status["desktopVersion"])["status"], "blocked")
            self.assertEqual(app.update(app.status()["desktopVersion"])["status"], "ok")
            self.assertEqual((confirm.call_count, models.call_count), (2, 1))
            self.assertEqual(read_record(self.approval.parent / profile.PREVIOUS), old)
            self.assertEqual(self.cfg.read_bytes(), before)
            current = profile.approved(self.base)
            self.assertEqual(current["version"], 3)
            self.assertNotEqual(current["profile"], old["profile"])
            self.assertNotIn(WORKSPACE, json.dumps(current))
            observation.unlink()
            self.assertEqual(app.status()["desktopState"], "ready")
            self.assertFalse(app.opened)
            run.assert_not_called()
        for volume in ("", "b3bdd2cf-aad5-45eb-9c43-402c6bc723dd"):
            with patch.object(profile, "_volume_uuid", return_value=volume):
                self.assertEqual(app.status()["desktopState"], "blocked")
        self.assertEqual(read_record(self.approval), current)

    def test_external_no_automatic_open_if_only_mount_number_changed(self):
        self.mount_record(WORKSPACE)
        with patch.object(profile, "_volume_uuid", return_value=WORKSPACE):
            state = profile.inspection(self.base)
            self.assertTrue(state.changed)
            self.assertEqual(state.code, "WBP_DESKTOP_VOLUME_REPROOF_REQUIRED")
            with self.assertRaises(CompanionError):
                profile.approved(self.base)
            with patch.object(profile, "confirm", return_value=WORKSPACE), patch.object(profile, "catalogue_check"):
                proof = profile.reprove(self.base, state)
            self.assertFalse(proof.changed)
            self.assertEqual(proof.record["version"], 3)
            self.assertEqual(proof.record["build"], self.initial["build"])

    def test_wrong_volume_device_witness_or_directory_never_matches_legacy(self):
        initial, path, valid = self.mount_record(WORKSPACE)
        self.upgrade()
        app = desktop.OfficialDesktop(Mock(companion=self.base, process=None))
        with patch.object(profile, "_volume_uuid", return_value=WORKSPACE), \
             patch.object(profile, "confirm") as check:
            self.assertEqual(app.status()["desktopState"], "update")
            for change in ({"schema": True}, {"device": True}, {"device": 778}, {"device": -1},
                           {"approval_sha256": "0"*64}, {"volume": "other"}, {"extra": "value"}):
                with self.subTest(field=next(iter(change))):
                    write_record(path, {**valid, **change})
                    self.assertEqual(app.status()["desktopState"], "blocked")
            path.unlink()
            self.assertEqual(app.status()["desktopState"], "blocked")
            write_record(path, valid)
            path.chmod(0o644)
            self.assertEqual(app.status()["desktopState"], "blocked")
            path.chmod(0o600)
            self.assertEqual(app.status()["desktopState"], "update")
            self.base.label = "Another"
            self.assertEqual(app.status()["desktopState"], "blocked")
            self.base.label = "Secondary"
            self.assertEqual(app.status()["desktopState"], "update")
            path.rename(path.with_suffix(".old"))
            path.symlink_to(path.with_suffix(".old"))
            self.assertEqual(app.status()["desktopState"], "blocked")
            path.unlink()
            path.with_suffix(".old").rename(path)
            self.assertEqual(app.status()["desktopState"], "update")
            (self.root / "home").rename(self.root / "previous-home")
            (self.root / "home").mkdir(0o700)
            self.assertEqual(app.status()["desktopState"], "blocked")
            self.assertFalse(check.called)
            self.assertEqual(read_record(self.approval), initial)

    def test_external_volume_requires_the_current_unlocked_encrypted_apfs_mount(self):
        folder = Path("/Volumes/Fixture/private/profile")
        mount = folder.parent.parent
        info = dict(DeviceNode="/dev/disk4s2", VolumeUUID=WORKSPACE, FileVault=True, Locked=False,
                    Writable=True, FilesystemType="apfs", MountPoint=str(mount))
        disk = Mock(st_mode=stat.S_IFBLK, st_rdev=782)
        with patch.object(profile.sys, "platform", "darwin"), \
             patch.object(Path, "stat", lambda p: Mock(st_dev=1 if p == mount.parent else 782)), \
             patch.object(Path, "resolve", lambda p, strict: p), patch.object(os, "lstat", return_value=disk), \
             patch.object(profile.subprocess, "check_output", return_value=plistlib.dumps(info)) as read:
            self.assertEqual(profile._volume_uuid(folder, 782), WORKSPACE.upper())
            read.assert_called_once_with(["/usr/sbin/diskutil", "info", "-plist", str(mount)],
                                         stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5)
            for change in (dict(VolumeUUID="missing"), dict(VolumeUUID="0"*32), dict(Locked=True),
                           dict(FileVault=False), dict(Writable=False), dict(FilesystemType="hfs"),
                           dict(MountPoint="/Volumes/Other"), dict(DeviceNode="/dev/disk3")):
                with self.subTest(field=next(iter(change))):
                    read.return_value = plistlib.dumps({**info, **change})
                    with self.assertRaises(CompanionError) as failed:
                        profile._volume_uuid(folder, 782)
                    self.assertEqual(failed.exception.code, "WBP_DESKTOP_VOLUME")
            for raw in (b"", b'<?xml version="1.0"?><plist><dict>', plistlib.dumps({}), plistlib.dumps([])):
                read.return_value = raw
                with self.assertRaises(CompanionError):
                    profile._volume_uuid(folder, 782)
            read.return_value = plistlib.dumps(info)
            disk.st_rdev = 783
            with self.assertRaises(CompanionError):
                profile._volume_uuid(folder, 782)
            read.side_effect = subprocess.TimeoutExpired("diskutil", 5)
            with self.assertRaises(CompanionError):
                profile._volume_uuid(folder, 782)

    def test_later_remount_preserves_v3_but_invalidates_live_window_and_stale_check(self):
        _, path, _ = self.mount_record(WORKSPACE)
        app = desktop.OfficialDesktop(Mock(companion=self.base, process=None))
        with patch.object(profile, "_volume_uuid", return_value=WORKSPACE), \
             patch.object(profile, "confirm", return_value=WORKSPACE) as confirm, \
             patch.object(profile, "catalogue_check"):
            proof = profile.reprove(self.base, profile.inspection(self.base))
            path.unlink()
            self.upgrade()
            self.code.return_value += 1
            before = profile.inspection(self.base)
            self.assertTrue(before.changed)
            real_stat = Path.stat

            def reconnected(p, *args, **kwargs):
                entry = real_stat(p, *args, **kwargs)
                if stat.S_ISDIR(entry.st_mode) and (p == self.root.parent or p.is_relative_to(self.root)):
                    fields = list(entry)
                    fields[stat.ST_DEV] = proof.device + 1
                    return os.stat_result(fields)
                return entry

            with patch.object(Path, "stat", reconnected):
                current = profile.inspection(self.base)
                self.assertEqual(current.stable_key, proof.stable_key)
                self.assertNotEqual(before.device, current.device)
                confirm.reset_mock()
                with self.assertRaises(CompanionError):
                    profile.reprove(self.base, before)
                confirm.assert_not_called()
                app.child, app.active, app.bridge = Mock(), proof, Mock()
                app.child.poll.return_value = None
                self.assertEqual(app.status()["desktopState"], "blocked")
                app.bridge.team.stopped.set.assert_called_once()
            self.assertEqual(read_record(self.approval), proof.record)
            self.base.pin["st_size"] += 1
            with self.assertRaises(CompanionError):
                profile.inspection(self.base)

    def test_v2_migration_does_not_rebind_workspace(self):
        prior, path, observation = self.mount_record(WORKSPACE)
        old = {**prior, "version": 2, "number": 124, "workspace": hashlib.sha256(WORKSPACE.encode()).hexdigest()}
        write_record(self.approval, old)
        write_record(path, {**observation, "approval_sha256": hashlib.sha256(self.approval.read_bytes()).hexdigest()})
        self.upgrade()
        with patch.object(profile, "_volume_uuid", return_value=WORKSPACE), \
             patch.object(profile, "confirm", return_value="b3bdd2cf-aad5-45eb-9c43-402c6bc723dd") as confirm, \
             patch.object(profile, "catalogue_check") as models:
            presented = profile.inspection(self.base)
            with self.assertRaises(CompanionError):
                profile.reprove(self.base, presented)
            models.assert_not_called()
            self.assertEqual(read_record(self.approval), old)
            confirm.return_value = WORKSPACE
            new = profile.reprove(self.base, presented)
            self.assertEqual((new.record["version"], new.record["workspace"]), (3, old["workspace"]))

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

    def test_native_speed_survives_both_native_modes_and_can_be_cleared(self):
        baseline = self.cfg.read_bytes()
        fast = b'service_tier = "fast" # native choice\n'
        model = b'model = "gpt-6-example"\nmodel_reasoning_effort = "low"\n'
        for bridge_path in (None, self.root / "runtime/bridge.sock"):
            for before, after in ((b"", fast), (fast, fast), (fast, b"")):
                with self.subTest(mixed=bool(bridge_path), before=before, after=after):
                    self.cfg.write_bytes(before + model + baseline)
                    self.base._verify_profile()
                    layer = profile.Overlay(self.base, WORKSPACE, bridge_path)
                    layer.install()
                    self.assertEqual(tomllib.loads(self.cfg.read_text()).get("service_tier"),
                                     "fast" if before else None)
                    content = self.cfg.read_bytes()
                    self.cfg.write_bytes(after + content.replace(before, b"", 1))
                    self.base._verify_profile()
                    layer.restore()
                    self.assertEqual(self.cfg.read_bytes(), after + model + baseline)
                    self.base._verify_profile()

    def test_new_speed_values_and_alternate_sources_remain_blocked(self):
        baseline = self.cfg.read_text()
        for invalid in ('service_tier = "private-example"', 'service_tier = ""',
                        'service_tier = ["fast"]', 'service_tier = true',
                        'features.fast_mode = true', 'features.fast_mode = false'):
            with self.subTest(field=invalid):
                self.cfg.write_text(invalid + "\n" + baseline)
                with self.assertRaises(CompanionError) as issue:
                    self.base._verify_profile()
                self.assertEqual(issue.exception.code, "WBP_COMPANION_SPEED_UNSUPPORTED")
                self.assertNotIn("private-example", str(issue.exception))
                self.assertEqual(self.cfg.read_text(), invalid + "\n" + baseline)
        for invalid in ('features.other = true', 'mcp_servers.other.command = "elsewhere"',
                        'model_provider = "other"', 'service_tier = "fast"',
                        'models.new_thread.service_tier = "fast"'):
            with self.subTest(field=invalid), self.assertRaises(CompanionError):
                self.cfg.write_text('service_tier = "fast"\n' + invalid + "\n" + baseline)
                self.base._verify_profile()

    def test_interrupted_team_is_offered_only_for_an_exact_idle_lease(self):
        from wild_boar_proxy import desktop_skill

        before = self.cfg.read_bytes()
        endpoint = Path("/private/tmp/wbp-team-1234abcd/bridge.sock")
        overlay = profile.Overlay(self.base, WORKSPACE, endpoint)
        overlay.install()
        lease = SkillLease(self.base)
        lease.install()
        self.base._desktop_config = None  # a freshly started WBP controller
        native_edit = b'\n[desktop]\nconversationDetailMode = "STEPS_COMMANDS"\n'
        interrupted = self.cfg.read_bytes().removesuffix(b"# End WBP\n") + native_edit + b"# End WBP\n"
        self.cfg.write_bytes(interrupted)
        proof = profile.Inspection({"version": 3, "workspace": hashlib.sha256(WORKSPACE.encode()).hexdigest(),
                                    "number": 125}, "digest", "26.1", "fixture", 125, False, "", 3, "key")
        probe = desktop_skill.InterruptedTeam.inspect
        with patch.object(profile, "inspection", return_value=proof) as inspect, \
                patch.object(profile, "check_window", return_value=True) as idle, \
                patch.object(os, "kill", return_value=None) as pid:
            with self.assertRaises(CompanionError):
                probe(self.base, [])  # controller still running
            pid.side_effect = ProcessLookupError
            ticket = probe(self.base, [])
            self.assertNotIn(WORKSPACE, repr(ticket))
            self.assertIsNone(self.base._desktop_config)
            self.assertEqual(self.cfg.read_bytes(), interrupted)
            idle.return_value = False
            with self.assertRaises(CompanionError):
                ticket.restore(self.base, [])
            idle.return_value = True
            for other in (interrupted + b"# concurrent edit\n", interrupted.replace(b"wbp-team-", b"other-"),
                          interrupted.replace(b"startup_timeout_sec = 10", b"startup_timeout_sec = 11")):
                self.cfg.write_bytes(other)
                with self.assertRaises(CompanionError):
                    ticket.restore(self.base, [])
                self.assertEqual(self.cfg.read_bytes(), other)
            self.cfg.write_bytes(interrupted)
            original = lease.path.read_bytes()
            lease.path.write_bytes(b"other guide")
            with self.assertRaises(CompanionError):
                ticket.restore(self.base, [])
            self.assertEqual(lease.path.read_bytes(), b"other guide")
            lease.path.write_bytes(original)
            ticket = probe(self.base, [])
            inspect.side_effect = [proof, ValueError()]
            with self.assertRaises(ValueError):
                ticket.restore(self.base, [])
            self.assertEqual(self.cfg.read_bytes(), interrupted)
            self.assertEqual(lease.path.read_bytes(), original)
            inspect.side_effect = None
            probe(self.base, []).restore(self.base, [])
            self.assertEqual(self.cfg.read_bytes(), before + native_edit)
            self.assertFalse(lease.directory.exists())
            archived = list((self.root / "runtime").glob("wbp-recovered-*/wbp/SKILL.md"))
            self.assertEqual(len(archived), 1)
            self.assertEqual(archived[0].read_bytes(), original)
            self.assertEqual((archived[0].parents[1] / "config.toml").read_bytes(), interrupted)
            self.assertIsNone(self.base._desktop_config)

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

    def test_direct_catalog_failure_closes_listener_restores_model_and_skips_gui(self):
        app = desktop.OfficialDesktop(Mock(companion=self.base, process=None))
        original = self.cfg.read_bytes()
        team = Mock(direct=True)
        team.descriptions = [{"model": "deepseek-flash", "name": "DIP"}]
        with patch.object(desktop, "DesktopTeam", return_value=team), \
             patch.object(profile, "image_stamp", return_value=("baseline",)), \
             patch.object(profile, "confirm", return_value=WORKSPACE) as confirm, \
             patch.object(desktop, "DirectBridge") as gateway, \
             patch.object(desktop.DirectOverlay, "check_route", side_effect=ValueError("private")), \
             patch.object(desktop.subprocess, "Popen") as run:
            gateway.return_value.host = "127.0.0.1:12345"
            gateway.return_value.turns.entries = {"deepseek-flash": team.descriptions[0]}
            self.assertEqual(app.status()["desktopState"], "ready")
            packet = app.launch("api_only", {"DIP": "developer"}, "rev")
            self.assertEqual(packet["machine_error_code"], "WBP_DESKTOP_DIRECT_UNAVAILABLE")
            self.assertNotIn("private", str(packet))
            self.assertEqual(confirm.call_count, 2)
            self.assertFalse(app.opened or app.problem)
            self.assertEqual(self.cfg.read_bytes(), original)
            self.assertIsNone(self.base._desktop_config)
            self.assertFalse(list((self.root / "runtime").iterdir()))
            gateway.return_value.close.assert_called_once()
            run.assert_not_called()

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
