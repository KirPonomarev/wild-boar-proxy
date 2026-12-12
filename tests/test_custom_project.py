# SPDX-FileCopyrightText: 2026 Kirill Ponomarev
# SPDX-License-Identifier: AGPL-3.0-or-later
from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile
from threading import Event
import tomllib
from unittest import TestCase, mock

from wild_boar_proxy import custom_project as desktop
from wild_boar_proxy import custom_original
from wild_boar_proxy.workflow_companion import CompanionError


class OriginalTests(TestCase):
    def test_only_throwaway_configs_and_no_live_grant(self):
        with (mock.patch("subprocess.Popen", side_effect=AssertionError),
              mock.patch("socket.socket", side_effect=AssertionError),
              mock.patch("pathlib.Path.home", side_effect=AssertionError)):
            result = custom_original.rehearse()
        self.assertEqual(len(result["checks"]), 10)
        self.assertTrue(all(result["checks"].values()))
        self.assertNotIn("config.toml", json.dumps(result))
        self.assertTrue(result["fixture_restored"])
        self.assertFalse(result["live_admitted"])
        self.assertFalse(result["original_launched"])
        self.assertFalse(result["original_profile_accessed"])
        with mock.patch.object(custom_original, "_exercise", return_value=False):
            self.assertEqual(custom_original.rehearse()["status"], "blocked")

    def test_candidate_keeps_permissions_policy_tables_and_existing_routes(self):
        before = (b'# origin\r\nmodel_provider = "openai" # local\r\napproval_policy = "on-request"\r\n'
                  b'[model_providers.old]\nname = "old"\n[profiles.work]\nmodel_provider = "other"')
        with tempfile.TemporaryDirectory() as tmp:
            inert = Path(tmp).resolve() / "inert"
            body = custom_original._candidate(before, inert)
            self.assertIn(b'# origin\r\nmodel_provider = "wbp" # local\r\n', body)
            data = tomllib.loads(body.decode())
            self.assertNotIn("sandbox_mode", data)
            self.assertEqual(data["approval_policy"], "on-request")
            self.assertEqual(data["profiles"]["work"]["model_provider"], "other")
            self.assertEqual(data["model_providers"]["old"]["name"], "old")
            route = data["model_providers"]["wbp"]
            self.assertFalse(route["requires_openai_auth"])
            self.assertEqual(route["auth"], {"command": str(inert)})
            self.assertFalse(inert.exists())
            for ambiguous in (b'model_provider = "openai"\n[profiles.work]\nmodel_provider = "openai"',
                              b'model_providers = {}', b'[model_providers.wbp]', b'model_provider = "local"'):
                with self.assertRaises(ValueError):
                    custom_original._candidate(ambiguous, inert)

    def test_simulation_refuses_changed_provider_or_accidentally_open_launch_gate(self):
        with mock.patch.object(custom_original.probe, "build_provider_config",
                               return_value="[model_providers.wbp]\nrequires_openai_auth = true\n"):
            self.assertFalse(custom_original.rehearse()["fixture_restored"])
        with mock.patch.object(custom_original, "build_native_original_preflight_packet",
                               return_value={"status": "ok", "admitted": True}):
            proof = custom_original.rehearse()
            self.assertEqual(proof["status"], "blocked")
            self.assertFalse(proof["live_admitted"])
        with self.assertRaises(TypeError):
            custom_original.rehearse(config_path="untrusted")


class ProjectTests(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.temp = Path(tmp.name).resolve()
        self.store = self.temp / "wbp"
        self.store.mkdir(mode=0o700)
        self.root = self.temp / "example"
        (self.root / ".git").mkdir(parents=True)
        (self.root / ".git/HEAD").write_text("ref: refs/heads/example\n")
        self.target = self.root / "sample.py"
        self.target.write_text("x = 2\n")
        self.target.chmod(0o750)
        self.project = desktop.Project(self.store, self.store, self.store / "lease")
        self.project.select(str(self.root))
        self.change = {"operation": "replace", "path": "sample.py", "before": "x = 2", "after": "x = 3"}
        self.new = {"operation": "create", "path": "second.py", "before": "", "after": "y = 4\n"}

    def test_native_picker_system_aliases_do_not_enable_other_links(self):
        prefix = Path("/tmp")
        with tempfile.TemporaryDirectory(dir=prefix) as tmp:
            selected = Path(tmp) / "demo"
            selected.mkdir()
            (selected / "main.py").write_text("ok = True\n")
            packet = self.project.select(str(selected))
            self.assertEqual(self.project.root, selected.resolve())
            self.assertEqual(packet["files"], ["main.py"])
            link = Path(tmp) / "elsewhere"
            link.symlink_to(selected, target_is_directory=True)
            with self.assertRaises(CompanionError):
                self.project.select(str(link))
            with self.assertRaises(CompanionError):
                self.project.select(str(selected.parent / ".." / selected.parent.name / "demo"))

    def test_edit_test_in_copy_apply_and_undo(self):
        self.project.attach(["sample.py"])
        summary, info = self.project.parse_answer(json.dumps({"summary": "fix", "changes": [self.change, self.new]}))
        self.assertIn("-x = 2", info["diff"])
        self.assertEqual(summary, "fix")
        self.assertEqual(self.target.read_text(), "x = 2\n")
        def isolated(recipe, work, mirror, cancel):
            self.assertEqual((mirror / "sample.py").read_text(), "x = 3\n")
            self.assertEqual((mirror / "second.py").read_text(), "y = 4\n")
            self.assertFalse((mirror / ".git").exists())
            return {"exit": 0}
        with mock.patch.object(desktop, "_run_in_copy", side_effect=isolated):
            self.assertTrue(self.project.check("unittest", Event())["preview"])
        with self.assertRaises(CompanionError):
            self.project.apply("other")
        status = self.project.apply(info["change"])
        self.assertTrue(status["undo"])
        self.assertEqual(self.target.read_text(), "x = 3\n")
        self.assertEqual(self.target.stat().st_mode & 0o777, 0o750)
        self.assertEqual((self.root / "second.py").read_text(), "y = 4\n")
        self.assertEqual(self.project.backup.stat().st_mode & 0o777, 0o600)
        self.project.close()
        self.project.select(str(self.root))
        self.project.undo()
        self.assertEqual(self.target.read_text(), "x = 2\n")
        self.assertFalse((self.root / "second.py").exists())

    def test_safe_paths_secret_filter_and_exclusive_lease(self):
        hidden = self.root / ".private.py"
        hidden.write_text("hello")
        (self.root / "auth.json").write_text("{}")
        (self.root / "config.py").write_text('{"access_token":"unit-only-value"}')
        (self.root / "else.py").symlink_to(self.target)
        other = self.temp / "work"
        other.mkdir()
        (other / "plain.py").write_text("example")
        os.link(other / "plain.py", self.root / "hardlink.py")
        (self.root / "dir").symlink_to(other)
        self.assertEqual(self.project.refresh()["files"], ["config.py", "sample.py"])
        for name in ("config.py", "auth.json", ".private.py", "else.py", "dir/plain.py", "../plain.py"):
            with self.assertRaises(CompanionError):
                self.project.attach([name])
        active = self.project.lease.acquire(holder="other", operation="repo_read", worktree="test")
        with self.assertRaises(CompanionError):
            self.project.preview("sample.py")
        self.project.lease.release(fencing_token=active["fencing_token"])
        self.assertEqual(self.project.preview("sample.py"), "x = 2\n")
        with self.assertRaises(CompanionError):
            self.project.select(str(self.store))
        with self.assertRaises(CompanionError):
            self.project.select(str(self.root / ".git"))

    def test_uncertain_edits_rejected(self):
        with self.assertRaises(CompanionError):
            self.project.review([self.change])
        self.project.attach(["sample.py"])
        for change in (dict(self.new, path="../outside.py"), dict(self.new, path=".env"),
                       dict(self.new, path="sample.py"), dict(self.change, before="missing"),
                       dict(self.change, after=""), dict(self.change, operation="remove")):
            with self.assertRaises(CompanionError):
                self.project.review([change])
        new = self.project.review([self.change])["change"]
        self.target.write_text("my later edit\n")
        with self.assertRaises(CompanionError):
            self.project.apply(new)
        self.assertEqual(self.target.read_text(), "my later edit\n")
        with self.assertRaises(CompanionError):
            self.project.source()

    def test_undo_keeps_unrelated_edits(self):
        self.project.attach(["sample.py"])
        self.project.apply(self.project.review([self.change, self.new])["change"])
        (self.root / "second.py").write_text("newer change\n")
        with self.assertRaises(CompanionError):
            self.project.undo()
        self.assertEqual(self.target.read_text(), "x = 3\n")
        self.assertEqual((self.root / "second.py").read_text(), "newer change\n")

    def test_failure_after_first_write_restores_it(self):
        self.project.attach(["sample.py"])
        item = self.project.review([self.change, self.new])
        replace = self.project._replace
        def fail(fd, name, before, after, **kwargs):
            if name == "second.py":
                raise OSError("test")
            replace(fd, name, before, after, **kwargs)
        with mock.patch.object(self.project, "_replace", side_effect=fail), self.assertRaises(OSError):
            self.project.apply(item["change"])
        self.assertEqual(self.target.read_text(), "x = 2\n")
        self.assertFalse((self.root / "second.py").exists())

    def test_failed_second_edit_does_not_destroy_last_good_undo(self):
        self.project.attach(["sample.py"])
        self.project.apply(self.project.review([self.change])["change"])
        original_backup = self.project.backup.read_bytes()
        self.project.attach(["sample.py"])
        next_edit = dict(self.change, before="x = 3", after="x = 4")
        proposal = self.project.review([self.new, next_edit])
        replace = self.project._replace
        def fail(fd, name, before, after, **kwargs):
            if name == "sample.py":
                raise OSError("second edit failed")
            return replace(fd, name, before, after, **kwargs)
        with mock.patch.object(self.project, "_replace", side_effect=fail), self.assertRaises(OSError):
            self.project.apply(proposal["change"])
        self.assertEqual(self.target.read_text(), "x = 3\n")
        self.assertFalse((self.root / "second.py").exists())
        self.assertEqual(self.project.backup.read_bytes(), original_backup)
        self.project.close()
        self.project.select(str(self.root))
        self.project.undo()
        self.assertEqual(self.target.read_text(), "x = 2\n")

    def test_sync_failure_after_rename_restores_all_files(self):
        self.project.attach(["sample.py"])
        proposal = self.project.review([self.new, self.change])
        original = os.fsync
        failed = False
        def sync(fd):
            nonlocal failed
            if not failed and self.target.read_text() == "x = 3\n":
                failed = True
                raise OSError("sync failed")
            return original(fd)
        with mock.patch.object(os, "fsync", side_effect=sync), self.assertRaises(OSError):
            self.project.apply(proposal["change"])
        self.assertTrue(failed)
        self.assertEqual(self.target.read_text(), "x = 2\n")
        self.assertFalse((self.root / "second.py").exists())

    def test_interrupted_write_can_be_recovered_in_a_new_window(self):
        self.project.attach(["sample.py"])
        self.project.apply(self.project.review([self.change])["change"])
        self.project.attach(["sample.py"])
        next_edit = dict(self.change, before="x = 3", after="x = 4")
        proposal = self.project.review([next_edit, self.new])
        with mock.patch.object(self.project, "_sync_parent", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.project.apply(proposal["change"])
        self.assertEqual(self.target.read_text(), "x = 4\n")
        self.assertFalse((self.root / "second.py").exists())
        self.project = desktop.Project(self.store, self.store, self.store / "lease")
        status = self.project.select(str(self.root))
        self.assertTrue(status["undo"])
        self.assertTrue(status["recovery"])
        with self.assertRaises(CompanionError):
            self.project.review([self.new])
        self.project.undo()
        self.assertEqual(self.target.read_text(), "x = 3\n")
        self.assertFalse(self.project.status()["recovery"])
        self.project.undo()
        self.assertEqual(self.target.read_text(), "x = 2\n")

    def test_no_read_of_unselected_content_during_proposal(self):
        with mock.patch.object(self.project, "_read", side_effect=AssertionError):
            for operation in ("create", "replace", "delete"):
                with self.assertRaises(CompanionError):
                    self.project.review([dict(self.new, operation=operation, path="sample.py")])

    def test_interruption_before_create_never_authorizes_removing_another_file(self):
        proposal = self.project.review([self.new])
        with mock.patch.object(self.project, "_replace", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.project.apply(proposal["change"])
        later = self.root / "second.py"
        later.write_text("y = 4\n")
        later.chmod(0o644)
        self.project.close()
        self.project.select(str(self.root))
        with self.assertRaises(CompanionError):
            self.project.undo()
        self.assertEqual(later.read_text(), "y = 4\n")
        self.assertTrue(self.project.status()["recovery"])

    def test_unicode_alias_and_oversized_new_file_rejected_before_review(self):
        with self.assertRaises(CompanionError):
            self.project.review([dict(self.new, path="é.py"), dict(self.new, path="e\u0301.py")])
        with self.assertRaises(CompanionError):
            self.project.review([dict(self.new, after="ж" * 60_000)])

    def test_undo_rejects_replaced_file_even_if_content_is_identical(self):
        self.project.attach(["sample.py"])
        self.project.apply(self.project.review([self.change, self.new])["change"])
        update = self.root / "another.py"
        update.write_text("y = 4\n")
        update.chmod(0o644)
        update.replace(self.root / "second.py")
        with self.assertRaises(CompanionError):
            self.project.undo()
        self.assertTrue((self.root / "second.py").exists())
        self.assertEqual(self.target.read_text(), "x = 3\n")

    def test_undo_rejects_permission_drift(self):
        self.project.attach(["sample.py"])
        self.project.apply(self.project.review([self.change])["change"])
        self.target.chmod(0o600)
        with self.assertRaises(CompanionError):
            self.project.undo()
        self.assertEqual(self.target.read_text(), "x = 3\n")
        self.assertEqual(self.target.stat().st_mode & 0o777, 0o600)

    def test_requires_git_for_writes_and_no_shell_from_model(self):
        (self.root / ".git/HEAD").unlink()
        self.assertFalse(self.project.refresh()["writable"])
        self.project.attach(["sample.py"])
        item = self.project.review([self.change])
        with self.assertRaises(CompanionError):
            self.project.apply(item["change"])
        self.project.discard(item["change"])
        with mock.patch.object(desktop.subprocess, "Popen") as run:
            with self.assertRaises(CompanionError):
                self.project.check("echo test", Event())
            run.assert_not_called()
