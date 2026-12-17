# SPDX-FileCopyrightText: 2026 Kirill Ponomarev
# SPDX-License-Identifier: AGPL-3.0-or-later
"""First Finder check with a fresh, synthetic home and a private status pipe."""
import io
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from wild_boar_proxy import desktop_profile, personal_install, workflow_desktop_release as release
from wild_boar_proxy.workflow_companion import COMPANION_CONFIG


class FirstCheckTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.config = self.home / release.DEPLOYMENT_CONFIG
        self.app = self.home / "Applications" / "Test.app"
        self.enterContext(patch.object(desktop_profile, "APP", self.app))
        self.signature = self.enterContext(patch.object(desktop_profile, "signature",
            return_value=("1" * 40, "26.101.1234", "152.0.0.1")))
        self.enterContext(patch.object(release.pwd, "getpwuid", return_value=SimpleNamespace(pw_dir=str(self.home))))
        self.enterContext(patch.object(release, "configure_process", side_effect=AssertionError))
        self.enterContext(patch.object(sys, "platform", "darwin"))

    def status(self, action="status"):
        incoming, send = os.pipe()
        receive, outgoing = os.pipe()
        with (os.fdopen(incoming, "rb") as source, os.fdopen(receive, "rb") as response,
              os.fdopen(outgoing, "wb") as target, patch.dict(os.environ, WBP_BOOT_EVENTS="1"),
              patch.object(sys, "stdin", SimpleNamespace(buffer=source)),
              patch.object(sys, "stdout", SimpleNamespace(buffer=target)),
              patch.object(sys, "stderr", io.StringIO()) as err):
            with os.fdopen(send, "wb") as sender:
                sender.write(json.dumps({"action": action}).encode() + b"\n")
            code = release.main(["--native-launcher"])
            target.close()
            raw = response.read().decode()
            self.assertNotIn(str(self.home), raw + err.getvalue())
            self.assertNotIn("never-emit", raw + err.getvalue())
            self.assertEqual(code, 2)
            packets = [json.loads(row) for row in raw.splitlines()]
            self.assertEqual(packets[0], {"boot": "settings"})
            if action != "status":
                self.assertEqual(len(packets), 1)
                return None
            result = packets[-1]
            self.assertEqual(result["status"], "blocked")
            self.assertTrue({"revision", "opened", "desktopPid", "actors", "profile"}.isdisjoint(result))
            return result

    def test_first_check_without_settings_or_client_is_read_only(self):
        with patch.object(release, "load_workflow_companion", side_effect=AssertionError):
            missing = self.status()
            self.assertEqual(missing["machine_error_code"], "WBP_SETUP_CLIENT_MISSING")
            self.assertIn("Обновить", missing["human_message"])
            self.signature.assert_not_called()
            self.assertFalse(self.config.parent.exists())
            self.assertIsNone(self.status("open"))
            self.app.mkdir(parents=True)
            result = self.status()
            self.assertEqual(result["machine_error_code"], "WBP_SETUP_PROFILE_REQUIRED")
            self.assertIn("26.101.1234", result["human_message"])
            self.assertFalse(self.config.parent.exists())
            self.signature.side_effect = ValueError("never-emit")
            self.assertEqual(self.status()["machine_error_code"], "WBP_SETUP_CLIENT_UNVERIFIED")
            self.app.rmdir()
            self.app.symlink_to(self.home / "missing-target")
            self.assertEqual(self.status()["machine_error_code"], "WBP_SETUP_CLIENT_UNVERIFIED")

    def test_invalid_or_offline_deployment_is_not_new(self):
        self.config.parent.mkdir(parents=True, mode=0o700)
        self.config.write_text("invalid")
        self.config.chmod(0o600)
        self.assertEqual(self.status()["machine_error_code"], "WBP_SETUP_CONFIG_INVALID")
        self.config.write_text(json.dumps({"data_root": str(self.home / "unavailable"), "port": 8765,
                                           "owner_authorization_phrase": "never-emit"}))
        self.assertEqual(self.status()["machine_error_code"], "WBP_SETUP_STORAGE_MISSING")
        self.assertFalse((self.home / "unavailable").exists())
        self.config.unlink()
        self.config.symlink_to("missing")
        self.assertEqual(self.status()["machine_error_code"], "WBP_SETUP_CONFIG_INVALID")
        self.signature.assert_not_called()

    def test_signed_out_profile_can_reinstall_the_client(self):
        self.config.parent.mkdir(parents=True, mode=0o700)
        selector = self.config.parent / personal_install.SELECTOR
        account = {"id": "p-" + "a" * 32, "receipt": "b" * 64, "external": False,
                   "state": "out", "site": "d" * 64}
        for active in (account["id"], None):
            with self.subTest(active=active):
                record = json.dumps({"v": 3, "profiles": [account], "active": active, "revision": "c" * 64})
                selector.write_text(record)
                selector.chmod(0o600)
                self.assertEqual(self.status()["machine_error_code"], "WBP_SETUP_CLIENT_MISSING")
                self.assertEqual(selector.read_text(), record)
        self.signature.assert_not_called()

    def test_existing_deployment_distinguishes_binding_errors_from_missing_client(self):
        self.config.parent.mkdir(parents=True, mode=0o700)
        root = self.home / "data"
        root.mkdir(mode=0o700)
        for folder in ("home", "profile", "managed"):
            (root / folder).mkdir(mode=0o700)
        self.config.write_text(json.dumps({"data_root": str(root), "port": 8765,
                                           "owner_authorization_phrase": "never-emit"}))
        self.config.chmod(0o600)
        self.assertEqual(self.status()["machine_error_code"], "WBP_SETUP_BINDING_MISSING")
        with patch.object(release, "load_workflow_companion", side_effect=ValueError("never-emit")):
            self.assertEqual(self.status()["machine_error_code"], "WBP_SETUP_BINDING_INVALID")
        binding = root / COMPANION_CONFIG
        binding.write_text(json.dumps({"profile_directory": "personal", "label": "Fixture",
            "sign_in": {"st_ino": 1, "st_mtime_ns": 2, "st_size": 3}, "account_sha256": "a" * 64}))
        binding.chmod(0o600)
        original = (binding.read_bytes(), self.config.read_bytes())
        self.assertEqual(self.status()["machine_error_code"], "WBP_SETUP_CLIENT_MISSING")
        self.assertEqual((binding.read_bytes(), self.config.read_bytes()), original)
        self.signature.assert_not_called()
