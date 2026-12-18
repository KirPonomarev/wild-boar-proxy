<!-- SPDX-FileCopyrightText: 2026 Kirill Ponomarev -->
<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->

# WBP 0.9.5 controls during an active desktop session

## Goal

Restore access to the launcher controls when a verified WBP desktop window is open. Keep the existing desktop, account binding and in-flight work intact.

## Result

- status: Implemented, tested and packaged. Installation is separate from this source and package closeout.
- final verdict: The launcher applies team role defaults between WBP calls. Mode selection prepares a later launch. An independent settings viewer can inspect the configuration and adjust the example graph without changing connections or the selected account.
- closure state: CLOSED

## Contour Capsule

- goal: Keep the native launcher usable during an owned desktop run and prevent unintended live reconfiguration.
- branch: codex/current-codex-desktop-compat
- head: 023196177dc6a8a55b74229417221aee84fec3ff
- touched files: README, seven test files, the native launcher and helper views, controller and desktop team, direct response handling and local package version.
- tests run: Thirteen test modules including native AppKit controls, settings, launcher transport, role application, direct conversations and desktop lifecycle. Local build, manifest verification, signature and smoke checks.
- blocked risks: Production handover and live calls with changed roles were excluded from the verified result. The existing dedicated desktop stayed open during the tests. No credentials were changed.
- closure state: CLOSED
- resume from here: CLOSED

## Verification

- tests: 218 passed and 306 subtests passed. The first UI fixture requested an API-only role in a roster without it. It now tests a listed role and the API fixture covers free mode. The synthetic process boundary was updated for the inspect-only parameter. Both failed checks and the full selection passed on rerun.
- build: Build, manifest verification and isolated smoke returned ok with machine code OK. The checksum matched. The release and local staging copy passed strict deep signature checks and a directory comparison.
- manual: Reproduced the disabled role menus, mode switch, settings and profile button on the running 0.9.4 launcher. Interacted with the 0.9.5 native UI in a temporary test bundle with a separate identifier and an offline controller fixture. Selected both alternate modes and restored the active mode. Applied reviewer and tester, refreshed, checked the returned roles, restored orchestrator and free and applied again. Checked the profile shortcut, all four settings panes, disabled write controls, graph switches and reset, return of the twelve-hour period, full and compact views, compact refresh and diagnostics. Closed the test windows.
- live verification: The existing production launcher still reported a connected dedicated client. The staged update waits for the launcher to quit and checks the old and new builds and helper inactivity before replacement. The waiting process was observed. This does not certify the installed version or a production role change.

## Artifacts

- spec: The local active-controls scope and acceptance conditions were recorded outside Git.
- packet: The private local 0.9.5 package, manifest, verified staging copy and 0.9.4 rollback bundle.
- report: This record and the desktop usage and rollback sections in README.

## Git

- branch: codex/current-codex-desktop-compat
- commit: 023196177dc6a8a55b74229417221aee84fec3ff
- pushed: The remote branch matched the implementation commit.

## Scope Check

- unrelated work mixed in: None. The graph accessibility value also clears when selection resets.
- private-data risk reviewed: No user profile files or authentication material were included. The inspection helper receives no credential input descriptor. Status carries role identifiers only.

## Notes

- blockers encountered: A running dedicated desktop prevents an immediate WBP replacement. The temporary test window used synthetic data. Graph metrics remain examples.
- resume from here: CLOSED
