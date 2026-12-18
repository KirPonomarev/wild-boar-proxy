# SPDX-FileCopyrightText: 2026 Kirill Ponomarev
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Offline tests for the DMG handoff. No installation, signing identity or account."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import plistlib
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from tools import build_macos_dmg as dmg
from wild_boar_proxy import mac_python, packaging

COMMIT = "e" * 40
VERSION = packaging.WORKFLOW_DESKTOP_RELEASE_VERSION


def valid_status():
    return {
        "status": "verified", "version": VERSION,
        "workflow_release": True, "native_launcher": True, "standalone_runtime_embedded": True,
        "runtime_dependency_strategy": "embedded_cpython_arm64", "runtime_path_executable": True,
        "starts_local_server": False, "public_bind_allowed": False, "checksum_match": True,
        "metadata_checksum_match": True, "boundary_check": {"status": "passed", "violating_entries": []},
        "runtime_archive_sha256": mac_python.ARCHIVE_SHA256, "runtime_tree_sha256": mac_python.TREE_SHA256,
        "artifact_sha256_observed": "b" * 64, "artifact_sha256_expected": "b" * 64,
    }


class DiskImageTests(unittest.TestCase):
    def test_only_native_launcher_declares_microphone_for_custom_dictation(self):
        from wild_boar_proxy.runtime import render_launchable_package_info_plist
        native = plistlib.loads(render_launchable_package_info_plist(
            workflow_release=True, native_launcher=True).encode())
        self.assertIn("диктов", native.get("NSMicrophoneUsageDescription", ""))
        self.assertEqual(native.get("LSMinimumSystemVersion"), packaging.MACOS_DEPLOYMENT_TARGET)
        for release in (False, True):
            other = plistlib.loads(render_launchable_package_info_plist(workflow_release=release).encode())
            self.assertNotIn("NSMicrophoneUsageDescription", other)

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.folder = self.root / "output"
        self.folder.mkdir()

    def private_app(self):
        app = self.root / dmg.APP
        for path in ("MacOS/WildBoarProxy", "Helpers/Codex Custom.app/Contents/MacOS/CodexCustom",
                     "Resources/Workflow.sh", "Resources/Python/bin/python3.14",
                     "Resources/app/wbp_codex_auth_command.py", "Info.plist"):
            item = app / "Contents" / path
            item.parent.mkdir(parents=True, exist_ok=True)
            item.write_bytes(b"fixture")
            item.chmod(0o600 if path == "Info.plist" else 0o700)
        for folder in (app, *app.rglob("*")):
            if folder.is_dir():
                folder.chmod(0o700)
        return app

    def make_image(self, app, change=None):
        def fake_hdi(cmd, cwd, env):
            if cmd[0] == "/usr/bin/ditto":
                shutil.copytree(cmd[1], cmd[2])
            elif cmd[1] == "attach":
                self.assertIn("-readonly", cmd)
                mount = self.root / "mounted"
                shutil.copytree(self.root / "media", mount, symlinks=True, dirs_exist_ok=True)
                if change:
                    change(mount / dmg.APP)

        with patch.object(dmg, "run", side_effect=fake_hdi):
            dmg.disk_image(dmg.ROOT, self.root, {}, app, valid_status(), self.folder / "test.dmg", "test")

    def test_private_build_produces_readable_media_and_executable_launchers(self):
        self.root.chmod(0o700)
        with patch.object(dmg, "verify_app") as verify:
            self.make_image(self.private_app())
            verify.assert_called_once()
        mount = self.root / "mounted"
        self.assertEqual((mount / "Applications").readlink(), Path("/Applications"))
        installed = verify.call_args.args[0]
        self.assertNotEqual(installed, mount / dmg.APP)
        self.assertEqual(installed.parent.name, "Applications")
        self.assertEqual((installed / dmg.LAUNCHER).read_bytes(),
                         (mount / dmg.APP / dmg.LAUNCHER).read_bytes())
        self.assertEqual(stat.S_IMODE((mount / dmg.APP / "Contents/MacOS/WildBoarProxy").stat().st_mode), 0o755)
        for item in (mount / dmg.APP).rglob("*"):
            executable = item.name in {"WildBoarProxy", "CodexCustom", "Workflow.sh", "python3.14",
                                       "wbp_codex_auth_command.py"}
            self.assertEqual(stat.S_IMODE(item.stat().st_mode), 0o755 if item.is_dir() or executable else 0o644,
                             str(item.relative_to(self.root)))
        self.assertEqual(stat.S_IMODE(self.root.stat().st_mode), 0o700)

    def test_retargeted_applications_shortcut_blocks_the_image(self):
        elsewhere = self.root / "other"
        elsewhere.mkdir(mode=0o700)
        def change(app):
            shortcut = app.parent / "Applications"
            shortcut.unlink(missing_ok=True)
            shortcut.symlink_to(elsewhere)
        with patch.object(dmg, "verify_app") as verify, self.assertRaisesRegex(ValueError, "Applications"):
            self.make_image(self.private_app(), change)
        verify.assert_not_called()
        self.assertEqual(stat.S_IMODE(elsewhere.stat().st_mode), 0o700)

    def test_mode_drift_on_remount_stops_before_app_probe(self):
        with patch.object(dmg, "verify_app") as verify, self.assertRaisesRegex(ValueError, "mode"):
            self.make_image(self.private_app(), lambda app: (app / "Contents/MacOS/WildBoarProxy").chmod(0o700))
        verify.assert_not_called()
        main = self.root / "mounted" / dmg.APP / "Contents/MacOS/WildBoarProxy"
        self.assertEqual(stat.S_IMODE(main.stat().st_mode), 0o700)

    def test_incomplete_program_set_stops_before_image_creation(self):
        app = self.private_app()
        (app / "Contents/Helpers/Codex Custom.app/Contents/MacOS/CodexCustom").unlink()
        with patch.object(dmg, "run") as run, self.assertRaisesRegex(ValueError, "Missing packaged program"):
            dmg.disk_image(dmg.ROOT, self.root, {}, app, valid_status(), self.folder / "test.dmg", "test")
        run.assert_not_called()

    def test_links_never_change_files_outside_staging(self):
        other = self.root / "outside"
        other.write_bytes(b"private")
        other.chmod(0o600)
        app = self.private_app()
        for name in ("LICENSE", "THIRD_PARTY_NOTICES.md", dmg.GUIDE):
            (self.root / name).write_bytes(b"fixture")
        for kind in ("hardlink_to", "symlink_to"):
            link = app / "Contents/Resources/link"
            getattr(link, kind)(other)
            with self.subTest(kind=kind), self.assertRaisesRegex(ValueError, "file type"):
                dmg.media_permissions(self.root, prepare=True)
            self.assertEqual(stat.S_IMODE(other.stat().st_mode), 0o600)
            link.unlink()

    def files(self, channel="beta"):
        image = self.folder / dmg.filename(VERSION, channel)
        image.write_bytes(b"fixture image")
        details = valid_status()
        details["manifest_path"] = "/Users/example/manifest.json"
        details["runtime_probe"] = {"path": "builder data"}
        return image, dmg.index(image, details, channel, COMMIT)

    def test_only_three_public_files_and_no_build_environment(self):
        image, info = self.files()
        dmg.verify_files(self.folder, info)
        self.assertEqual(len(list(self.folder.iterdir())), 3)
        self.assertEqual(info["sha256"], hashlib.sha256(image.read_bytes()).hexdigest())
        self.assertEqual(info["signature"], "ad-hoc")
        self.assertEqual(info["macos_deployment_target"], "14.0")
        self.assertFalse(info["notarized"])
        self.assertEqual(info["source_url"], dmg.SOURCE + "/tree/" + COMMIT)
        self.assertEqual(image.with_suffix(".dmg.sha256").read_text(),
                         f"{info['sha256']}  {image.name}\n")
        self.assertNotIn("/Users/", json.dumps(info))
        self.assertNotIn("builder data", json.dumps(info))

    def test_native_binaries_target_the_supported_os_instead_of_the_build_sdk(self):
        self.assertEqual(packaging.MACOS_DEPLOYMENT_TARGET, dmg.MIN_MACOS)
        with patch.object(packaging.platform, "machine", return_value="arm64"):
            self.assertEqual(packaging.swift_target(), "arm64-apple-macosx14.0")
        good = "    cmd LC_BUILD_VERSION\nplatform 1\n   minos 14.0\n   sdk 27.2\n"
        with patch.object(dmg, "run", side_effect=["arm64", good]) as command:
            dmg.verify_target(self.root / "example", self.root, {})
        self.assertEqual(command.call_count, 2)
        for arch, data in [("arm64 x86_64", good), ("arm64", ""), ("arm64", good * 2),
                           ("arm64", good.replace("minos 14.0", "minos 27.2")),
                           ("arm64", good.replace("platform 1", "platform 2"))]:
            with self.subTest(arch=arch, data=data), patch.object(dmg, "run", side_effect=[arch, data]):
                with self.assertRaises(ValueError):
                    dmg.verify_target(self.root / "example", self.root, {})

    def test_stable_and_beta_are_distinct(self):
        image, info = self.files("stable")
        self.assertEqual(image.name, f"WildBoarProxy-{VERSION}-arm64-stable.dmg")
        self.assertEqual(info["channel"], "stable")
        dmg.verify_files(self.folder, info)
        with self.assertRaises(ValueError):
            dmg.index(image, valid_status(), "beta", COMMIT)
        with self.assertRaises(ValueError):
            dmg.verify_files(self.folder, {**info, "channel": "beta"})
        for value in ("0", "01.2.3", "1.2.3-rc", "1.2.3\n", "0.2.1/other"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                dmg.filename(value, "stable")
        with self.assertRaises(ValueError):
            dmg.filename(VERSION, "nightly")

    def test_corruption_rename_and_extra_files_are_blocked(self):
        image, info = self.files()
        for item in list(self.folder.iterdir()):
            with self.subTest(suffix=item.suffix):
                data = item.read_bytes()
                item.write_bytes(b"x" * len(data))
                with self.assertRaises(ValueError):
                    dmg.verify_files(self.folder, info)
                item.write_bytes(data)
        image.rename(self.folder / "changed.dmg")
        with self.assertRaises(ValueError):
            dmg.verify_files(self.folder, info)
        (self.folder / "changed.dmg").rename(image)
        (self.folder / "debug.json").write_text("{}")
        with self.assertRaises(ValueError):
            dmg.verify_files(self.folder, info)

    def test_zero_bytes_and_symlink_are_rejected(self):
        image = self.folder / dmg.filename(VERSION, "beta")
        image.touch()
        with self.assertRaises(ValueError):
            dmg.index(image, valid_status(), "beta", COMMIT)
        valid, info = self.files()
        valid.rename(self.root / "elsewhere")
        valid.symlink_to(self.root / "elsewhere")
        with self.assertRaises(ValueError):
            dmg.verify_files(self.folder, info)
        with self.assertRaises(ValueError):
            dmg.index(image, valid_status(), "beta", COMMIT)

    def test_checks_cannot_accept_partial_success(self):
        status = valid_status()
        dmg.validate(status)
        for key in status:
            if key == "version":
                continue
            with self.subTest(field=key), self.assertRaises((ValueError, KeyError, TypeError)):
                dmg.validate({k: v for k, v in status.items() if k != key})
        for key, value in [("starts_local_server", True), ("public_bind_allowed", True),
                           ("boundary_check", {"status": "passed", "violating_entries": ["data"]}),
                           ("artifact_sha256_observed", "a" * 64), ("standalone_runtime_embedded", 1)]:
            with self.subTest(field=key), self.assertRaises(ValueError):
                dmg.validate({**status, key: value})
        for value in ("{}", '{"status":"ok","machine_error_code":"ERROR"}',
                      '{"status":"ok","machine_error_code":"OK","exit_code":1}'):
            with self.assertRaises(ValueError):
                dmg.packet(value)

    def test_dirty_head_or_wrong_commit_never_builds(self):
        with patch.object(dmg, "git", side_effect=[COMMIT, " M README.md"]):
            with self.assertRaisesRegex(ValueError, "clean"):
                dmg.check_revision(COMMIT)
        with patch.object(dmg, "git", return_value="b" * 40):
            for value in (COMMIT, "main", "HEAD", COMMIT[:7]):
                with self.subTest(value=value), self.assertRaisesRegex(ValueError, "exact"):
                    dmg.check_revision(value)

    def test_existing_directory_is_untouched(self):
        marker = self.folder / "manual.txt"
        marker.write_text("keep")
        with (patch.object(dmg.sys, "platform", "darwin"), patch.object(dmg.sys, "version_info", (3, 14)),
              patch.object(dmg.platform, "machine", return_value="arm64"),
              patch.object(dmg, "check_revision"), patch.object(dmg, "snapshot") as snapshot):
            with self.assertRaisesRegex(ValueError, "new directory"):
                dmg.build(COMMIT, self.root / "absent", self.folder, "beta")
            snapshot.assert_not_called()
        self.assertEqual(marker.read_text(), "keep")

    def test_guide_and_actions_have_no_publish_or_automatic_trigger(self):
        for channel, title in dmg.CHANNELS.items():
            body = dmg.guide(VERSION, channel, COMMIT)
            self.assertIn(COMMIT, body)
            self.assertIn(title, body)
            self.assertIn("LICENSE", body)
            self.assertIn("SHA-256", body)
            self.assertIn(dmg.MIN_MACOS, body)
            self.assertNotIn("GitHub Releases", body)
        workflow = (dmg.ROOT / ".github/workflows/macos-dmg.yml").read_text()
        self.assertIn("workflow_dispatch:", workflow)
        self.assertIn("contents: read", workflow)
        self.assertIn("persist-credentials: false", workflow)
        self.assertIn(mac_python.ARCHIVE.replace("+", "%2B"), workflow)
        self.assertIn("if-no-files-found: error", workflow)
        self.assertIn("--expected-commit \"$GITHUB_SHA\"", workflow)
        for token in ("push:", "pull_request:", "contents: write", "gh release", "secrets."):
            self.assertNotIn(token, workflow)

    @unittest.skipUnless(sys.platform == "darwin", "Native update sheets require macOS")
    def test_native_manual_update_checks(self):
        exe = self.root / "check-updates"
        source = dmg.ROOT / "wild_boar_proxy/MacLauncher/WBPUpdates.swift"
        test = dmg.ROOT / "tests/native/UpdateChecks.swift"
        subprocess.run(["/usr/bin/xcrun", "swiftc", "-swift-version", "5", "-parse-as-library",
                        str(source), str(test), "-o", str(exe)], check=True, timeout=120)
        output = subprocess.check_output([str(exe), str(self.root)], text=True, timeout=60)
        self.assertIn("PASS channels, version, checksum", output)
