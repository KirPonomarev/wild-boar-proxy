# SPDX-FileCopyrightText: 2026 Kirill Ponomarev
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Local packaging tests. No downloads or user profile required."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from wild_boar_proxy import mac_python as embedded, runtime


class EmbeddedPythonTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.app = self.root / "Моя тестовая копия.app"
        self.python = self.app / embedded.EXECUTABLE
        self.python.parent.mkdir(parents=True)

    def test_only_the_runtime_and_notices_are_selected(self):
        for name in (
            "python/install/bin/python3.14", "python/licenses/LICENSE.cpython.txt",
            "python/install/lib/python3.14/lib-dynload/example.so",
            "python/install/lib/python3.14/asyncio/__init__.py",
        ):
            with self.subTest(name=name):
                self.assertIsNotNone(embedded._destination(name))
        for name in (
            "python/install/bin/pip", "python/install/bin/python",
            "python/install/lib/python3.14/test/stub.py",
            "python/install/lib/python3.14/site-packages/pip/main.py",
            "python/install/lib/python3.14/lib-dynload/_tkinter.demo.so",
            "python/install/lib/python3.14/ensurepip/seed.py", "python/build/extra",
            "python/install/lib/python3.14/auth.json", "other/metadata.py",
        ):
            with self.subTest(name=name):
                self.assertIsNone(embedded._destination(name))
        for name in ("python/install/../bad.py", "/python/install/bin/python3.14"):
            with self.assertRaises(ValueError):
                embedded._destination(name)

    def test_archive_must_match_size_digest_and_host(self):
        archive = self.root / "fake"
        data = b"fixture"
        archive.write_bytes(data)
        with (patch.object(embedded.sys, "platform", "darwin"),
              patch.object(embedded, "ARCHIVE_SIZE", len(data)),
              patch.object(embedded, "ARCHIVE_SHA256", hashlib.sha256(data).hexdigest()),
              patch.object(embedded.platform, "machine", return_value="x86_64") as arch):
            with self.assertRaisesRegex(ValueError, "Apple Silicon"):
                embedded.read_archive(archive)
            arch.return_value = "arm64"
            if sys.version_info < (3, 14):
                with self.assertRaises(ValueError):
                    embedded.read_archive(archive)
                return
            self.assertEqual(embedded.read_archive(archive), data)
            archive.write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError, "checksum"):
                embedded.read_archive(archive)
            archive.write_bytes(data + b".")
            with self.assertRaises(ValueError):
                embedded.read_archive(archive)
            other = self.root / "alias"
            other.symlink_to(archive)
            with self.assertRaises(ValueError):
                embedded.read_archive(other)

    def test_invalid_archive_never_overwrites_previous_application(self):
        previous = self.root / runtime.LAUNCHABLE_PACKAGE_APP_NAME / embedded.EXECUTABLE
        previous.parent.mkdir(parents=True)
        previous.write_text("untouched")
        for workflow, external in ((False, None), (True, "/unused"), (True, None)):
            with (self.subTest(workflow=workflow, external=external),
                  self.assertRaises(runtime.RuntimeErrorInfo) as error):
                runtime.run_package_launchable_build(
                    None, str(self.root), workflow_release=workflow,
                    runtime_executable_raw=external, bundled_python_archive=str(self.root / "missing"),
                )
            self.assertEqual(error.exception.machine_error_code, "PACKAGE_PYTHON_ARCHIVE_INVALID")
            self.assertFalse((self.root / runtime.LAUNCHABLE_PACKAGE_MANIFEST_NAME).exists())
            self.assertEqual(previous.read_text(), "untouched")

    def test_script_uses_only_the_relocated_interpreter(self):
        launcher = self.app / "Contents/Resources/Workflow.sh"
        launcher.write_text(runtime.render_launchable_package_launcher_script(
            embedded.EXECUTABLE, workflow_release=True, bundled=True,
        ))
        self.python.write_text('#!/bin/sh\nprintf "%s\\n" "$0" "$1" "$2" "$5" "$6"\n')
        self.python.chmod(0o755)
        command = ["/bin/sh", str(launcher), "--smoke-web-shell-json"]
        env = {"PATH": "/usr/bin:/bin", "PYTHONPATH": str(self.root)}
        actual = subprocess.check_output(command, cwd=self.root, env=env, text=True)
        self.assertEqual(actual.splitlines(), [
            str(self.python), "-I", "-B", str(launcher.parent / "app"), "--smoke-web-shell-json",
        ])
        self.python.unlink()
        self.assertNotEqual(subprocess.run(command, cwd=self.root, env=env, capture_output=True).returncode, 0)
        with self.assertRaises(ValueError):
            runtime.render_launchable_package_launcher_script(Path("/bin/other"), workflow_release=True, bundled=True)

    def test_pinned_payload_rejects_changes_independently_of_manifest(self):
        self.python.write_text("fixture")
        self.python.chmod(0o755)
        digest = embedded._digest(self.app / embedded.ROOT)
        with patch.object(embedded, "TREE_SHA256", digest):
            embedded.verify(self.app)
            self.python.write_text("changed")
            with self.assertRaises(ValueError):
                embedded.verify(self.app)
            self.python.write_text("fixture")
            extra = self.python.with_name("unexpected")
            extra.write_text("untracked")
            with self.assertRaises(ValueError):
                embedded.verify(self.app)
            extra.unlink()
            extra.symlink_to(self.python)
            with self.assertRaises(ValueError):
                embedded.verify(self.app)
            extra.unlink()
            os.link(self.python, self.root / "link")
            with self.assertRaises(ValueError):
                embedded.verify(self.app)

    def test_runtime_contract_distinguishes_local_builds(self):
        self.assertFalse(runtime.build_launchable_runtime_dependency_truth()["standalone_runtime_embedded"])
        payload = runtime.build_launchable_runtime_dependency_truth(bundled=True)
        self.assertTrue(payload["standalone_runtime_embedded"])
        self.assertEqual(payload["runtime_tree_sha256"], embedded.TREE_SHA256)
        self.assertEqual(payload["cross_machine_portability_claim"], "not_made")

    @unittest.skipUnless(os.environ.get("WBP_TEST_CPYTHON_ARCHIVE"), "requires the pinned local Apple Silicon archive")
    def test_real_embedded_bundle_relocation_and_integrity(self):
        source = self.root / "stage"
        result = runtime.run_package_launchable_build(
            None, str(source), runtime_executable_raw=None, workflow_release=True,
            bundled_python_archive=os.environ["WBP_TEST_CPYTHON_ARCHIVE"],
        )
        self.assertEqual(result["status"], "ok")
        moved = source.rename(self.root / "Перенос приложения")
        app = moved / runtime.LAUNCHABLE_PACKAGE_APP_NAME
        manifest_path = moved / runtime.LAUNCHABLE_PACKAGE_MANIFEST_NAME

        def verify():
            return runtime.run_package_launchable_verify(None, str(manifest_path), workflow_release=True)

        packet = verify()
        self.assertEqual((packet["status"], packet["machine_error_code"]), ("ok", "OK"))
        for field in ("standalone_runtime_embedded", "runtime_path_executable", "checksum_match"):
            self.assertTrue(packet["package_result"][field])
        smoke = subprocess.run(
            [str(app / "Contents/MacOS/WildBoarProxy"), "--smoke-web-shell-json"],
            env={"PATH": "/usr/bin:/bin", "HOME": str(self.root), "TMPDIR": str(self.root)},
            cwd=self.root, timeout=60, check=True, capture_output=True,
        )
        self.assertTrue(json.loads(smoke.stdout)["first_screen"]["account_reads_blocked"])
        self.assertEqual(verify()["status"], "ok")
        # A local checksum update alone must not admit new resources.
        (app / embedded.ROOT / "extra.py").write_text("extra=True\n")
        manifest = json.loads(manifest_path.read_bytes())
        manifest["artifact_sha256"] = runtime.hash_directory_files(app)
        manifest_path.write_text(json.dumps(manifest))
        denied = verify()
        self.assertEqual(denied["machine_error_code"], "PACKAGE_BOUNDARY_INVALID")
        self.assertIn("embedded Python tree", denied["package_result"]["violating_entries"])
