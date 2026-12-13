<!-- SPDX-FileCopyrightText: 2026 Kirill Ponomarev -->
<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->

# WBP 0.8.7 dedicated profile status on removable APFS storage

## Goal

Restore the update check for the original dedicated login after macOS
assigned a new device number to the same external volume. Keep the
existing identity checks and manual approval boundary.

## Result

- status: The local 0.8.7 launcher was built, installed and checked.
- final verdict: The installed controller returned an eligible signed update for the dedicated Free profile. The launcher can offer the verification step without opening a window.
- closure state: CLOSED

## Contour Capsule

- goal: Correct a false profile mismatch on a verified APFS remount.
- branch: codex/current-codex-desktop-compat
- head: 1cef5366af5b5699f3633016d4b5890cefbc1d40
- touched files: README.md, wild_boar_proxy/desktop_profile.py, wild_boar_proxy/official_desktop.py, wild_boar_proxy/MacLauncher/BoarPanel.swift, wild_boar_proxy/packaging.py, tests/test_desktop_admission.py, tests/native/StartControls.swift and this record.
- tests run: Three regression reproductions, admission and native fixtures, signed offline engine, make check, test-core, test-custom-stability, test-web-e2e, smoke, package verification and installed controller status.
- blocked risks: Computer Use did not have access to the actual launcher. No real update acceptance, client launch, private turn or live provider response was verified.
- closure state: CLOSED
- resume from here: CLOSED

## Verification

The vendor signature passed. The previous application refused the legacy
profile fingerprint before it checked the new build. Four unchanged files
on the same volume established the previous device number independently.
Using that one earlier number reproduced the original fingerprint exactly
across the five dedicated directories. The observation is private, bound
to the original approval and insufficient to authorize a launch.

Three new cases failed against the previous implementation. The extended
suite passed 22 tests and 33 subtests. It covered a second remount, an
interrupted check, an active window, malformed volume information, a
changed workspace or login pin and a replaced directory. The isolated
profile on the physical encrypted volume advanced to verification with
matching evidence. The offline signed engine refused the empty login and
the controller refused to open a window. The fixture was removed.

- Local collection found 5,329 tests. Core passed 640, stability passed 27 and the web tests passed 620 with one existing Pillow deprecation warning in the logo test. Four temporary runtime commands returned successful JSON.
- Separate local runs passed 88 desktop and provider tests, 89 companion and client tests and 115 controls, workspace and routing tests. Several suites overlap.
- All 260 packaged module files matched their sources. The staged, installed and rollback bundles passed their respective 294-file integrity checks, including the launcher and helper signatures. The staged and installed launchers passed isolated smoke checks.
- The installed modules passed 52 tests including the native control fixture and 30 mode and role combinations. All eight isolated signed-engine scenarios passed before and after installation. These scenarios used local simulated responses.
- The installed native status command returned OK, a closed window, nine roles and a configured joint team. It reported OFFICIAL_CODEX_VERSION_DRIFT_REPROOF_REQUIRED for version 26.1209.41427. The original approval was byte-identical after the check.
- An in-memory AppKit view used the sanitized status fields and a synthetic revision. It showed an enabled **Проверить обновление**. A simulated successful verification changed it to **Открыть Codex** and preserved both role selections. The view sent no actions to a live controller.

## Artifacts

The external scope record, package receipts, private volume observation,
offline fixture results and installation checks remain on the local
deployment. The rollback copy contains only the previous WBP application.

## Git

- branch: codex/current-codex-desktop-compat
- commit: 1cef5366af5b5699f3633016d4b5890cefbc1d40
- pushed: Implementation verified on the existing draft PR branch.

## Scope Check

- unrelated work mixed in: none.
- private-data risk reviewed: No vendor application, login, account session or history was copied. No private deployment records, identifiers or credentials were committed.

## Notes

- blockers encountered: A running launcher deferred installation until it was closed. Desktop access remained unavailable for a physical button test. This record covers the status repair and installation only.
- resume from here: CLOSED
