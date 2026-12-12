# SPDX-FileCopyrightText: 2026 Kirill Ponomarev
# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import plistlib
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from wild_boar_proxy import official_codex_app


class OfficialCodexAppTests(unittest.TestCase):
    def _app(
        self,
        root: Path,
        *,
        bundle_id: str = "com.openai.codex",
        bundled_cli: str = "Contents/Resources/codex",
    ) -> Path:
        app = root / "ChatGPT.app"
        (app / "Contents/MacOS").mkdir(parents=True)
        (app / "Contents/Resources").mkdir(parents=True)
        with (app / "Contents/Info.plist").open("wb") as handle:
            plistlib.dump(
                {
                    "CFBundleIdentifier": bundle_id,
                    "CFBundleExecutable": "ChatGPT",
                    "CFBundleShortVersionString": "1.2.3",
                    "CFBundleVersion": "123",
                },
                handle,
            )
        for path in (
            app / "Contents/MacOS/ChatGPT",
            app / bundled_cli,
        ):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
            path.chmod(0o755)
        return app

    def test_attestation_requires_bundle_team_signature_and_executables(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            app = self._app(Path(tmp))
            with (
                mock.patch.object(
                    official_codex_app,
                    "_codesign_team_id",
                    return_value=(official_codex_app.OFFICIAL_CODEX_TEAM_ID, ""),
                ),
                mock.patch.object(
                    official_codex_app,
                    "_codesign_valid",
                    return_value=(True, ""),
                ),
            ):
                packet = official_codex_app.attest_official_codex_app(app)

        self.assertEqual(packet["status"], "ok")
        self.assertEqual(packet["machine_error_code"], "OK")
        self.assertTrue(packet["bundle_id_proven"])
        self.assertTrue(packet["team_id_proven"])
        self.assertTrue(packet["codesign_valid"])
        self.assertTrue(packet["cli_executable"])
        self.assertEqual(packet["cli_path"], str(app.resolve() / "Contents/Resources/codex"))

    @mock.patch.object(official_codex_app, "_codesign_valid", return_value=(True, ""))
    @mock.patch.object(
        official_codex_app,
        "_codesign_team_id",
        return_value=(official_codex_app.OFFICIAL_CODEX_TEAM_ID, ""),
    )
    def test_current_wrapper_and_explicit_nested_cli_attest_the_outer_app(
        self, _team_id: mock.Mock, signature: mock.Mock
    ) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            app = self._app(root, bundled_cli="Contents/Resources/codex-cli/bin/codex")
            wrapper = app / "Contents/Resources/codex-cli/bin/codex"
            nested = app / "Contents/Resources/codex-cli/CodexCLI.app/Contents/MacOS/codex"
            nested.parent.mkdir(parents=True)
            nested.write_bytes(wrapper.read_bytes())
            nested.chmod(0o755)

            self.assertEqual(
                official_codex_app.resolve_official_codex_cli(
                    {"WBP_CODEX_APP_PATH": str(app)}
                ),
                wrapper,
            )
            signature.assert_called_once_with(app)
            signature.reset_mock()
            self.assertEqual(
                official_codex_app.resolve_official_codex_cli(
                    {"WBP_CODEX_BIN": str(nested)}
                ),
                nested,
            )
            signature.assert_called_once_with(app)

    @mock.patch.object(official_codex_app, "_codesign_valid", return_value=(True, ""))
    @mock.patch.object(
        official_codex_app,
        "_codesign_team_id",
        return_value=(official_codex_app.OFFICIAL_CODEX_TEAM_ID, ""),
    )
    def test_missing_in_bundle_executable_failure_survives_absent_fallback(
        self, _team_id: mock.Mock, _signature: mock.Mock
    ) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            app = self._app(root, bundled_cli="Contents/Resources/codex-cli/bin/codex")
            wrapper = app / "Contents/Resources/codex-cli/bin/codex"
            external_cli = root / "outside-codex"
            wrapper.rename(external_cli)
            wrapper.symlink_to(external_cli)
            packet = official_codex_app.resolve_official_codex_app(
                {}, candidates=(app, root / "Missing.app")
            )

        self.assertEqual(packet["status"], "blocked")
        self.assertEqual(packet["machine_error_code"], "OFFICIAL_CODEX_APP_EXECUTABLE_MISSING")
        self.assertEqual(packet["cli_path"], "")

    def test_bundle_id_collision_fails_before_signature_claim(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            app = self._app(Path(tmp), bundle_id="com.example.lookalike")
            packet = official_codex_app.attest_official_codex_app(app)

        self.assertEqual(packet["status"], "blocked")
        self.assertEqual(
            packet["machine_error_code"],
            "OFFICIAL_CODEX_APP_BUNDLE_ID_MISMATCH",
        )
        self.assertFalse(packet["team_id_proven"])
        self.assertFalse(packet["codesign_valid"])

    def test_wrong_team_id_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            app = self._app(Path(tmp))
            with mock.patch.object(
                official_codex_app,
                "_codesign_team_id",
                return_value=("WRONGTEAM", ""),
            ):
                packet = official_codex_app.attest_official_codex_app(app)

        self.assertEqual(packet["status"], "blocked")
        self.assertEqual(
            packet["machine_error_code"],
            "OFFICIAL_CODEX_APP_TEAM_ID_MISMATCH",
        )
        self.assertFalse(packet["team_id_proven"])

    def test_explicit_binary_outside_app_fails_closed(self) -> None:
        packet = official_codex_app.resolve_official_codex_app(
            {"WBP_CODEX_BIN": "/tmp/untrusted-codex"}
        )

        self.assertEqual(packet["status"], "blocked")
        self.assertEqual(
            packet["machine_error_code"],
            "OFFICIAL_CODEX_APP_PATH_INVALID",
        )
        self.assertEqual(packet["candidate_count"], 0)

    def test_explicit_app_does_not_fallback_after_failed_attestation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            app = self._app(Path(tmp), bundle_id="com.example.lookalike")
            packet = official_codex_app.resolve_official_codex_app(
                {"WBP_CODEX_APP_PATH": str(app)}
            )

        self.assertEqual(packet["status"], "blocked")
        self.assertEqual(packet["candidate_count"], 1)
        self.assertEqual(packet["attempted_paths"], [str(app.resolve())])


if __name__ == "__main__":
    unittest.main()
