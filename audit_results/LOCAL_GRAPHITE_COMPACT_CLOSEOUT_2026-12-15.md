<!-- SPDX-FileCopyrightText: 2026 Kirill Ponomarev -->
<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->

# WBP 0.9.4 Graphite Compact for macOS

## Goal

Deliver the approved compact launcher and its four native settings panes. Restore access to the controls after an interrupted API-only session without turning an unverified profile into a launchable session.

## Result

- status: Installed and verified locally in Applications.
- final verdict: The final installed launcher opened and focused its own signed client in joint mode. The controller reported connected roles. The graph remains an explicitly labelled example.
- closure state: CLOSED

## Contour Capsule

- goal: Deliver the compact Mac controls and a verified path out of the interrupted direct-session state.
- branch: codex/current-codex-desktop-compat
- head: 15c622bb27f265f1c03f6725c1bbe025c3d4946a
- touched files: README, eight native views and widgets, desktop direct settings and picker metadata, launcher controller, workflow companion, version and five test files.
- tests run: Native AppKit interactions, synthetic end-to-end sessions, roster and model selection, recovery and update guards, workflow and desktop regressions, local package checks.
- blocked risks: No paid response was requested in the live window. Credential replacement, adding another login, saving changed slots and alternate launch paths were not performed on live accounts. No claim of OS-level isolation.
- closure state: CLOSED
- resume from here: CLOSED

## Verification

- tests: 209 passed and 301 subtests passed across 13 test modules. AppKit checks use synthetic profiles, verify hit targets at the compact and expanded sizes and cover all role selections. A first compile overlapped an edit to a fixture. The clean reruns passed.
- build: Build, manifest verification and isolated smoke returned ok with machine code OK. The checksum matched. The installed bundle passed strict deep signature and directory comparison. The previous 0.9.3 bundle was verified before replacement.
- manual: Exercised three modes and all ten native Codex choices and eleven DeepSeek choices on the installed 0.9.4 series. Checked the empty-instruction refusal, role retention, refresh, diagnostics, expansion, collapse and four periods. The example request counts were 248, 592, 1131 and 2019. Checked the profile shortcut, four settings panes, recipient preview, edit and add cancellation, graph switches, reset and the return to a twelve-hour view.
- live verification: Cancelled and then confirmed exact WBP-only recovery in the native panel. Observed the separate signed update action, confirmed the existing dedicated Free binding, and reached the ready state. Checked the installed final UI, selected a chart sample by mouse, moved to the next by keyboard and cleared the visible legend selection. The accessibility snapshot still held the last sample value after Escape. The configured API connection returned two catalog entries. Verified model assignment in an unsaved draft and cancelled. The launcher defaulted to orchestrator and free. Open, subsequent status and focus all reported the owned signed client, with the team connected after initialization.

## Artifacts

- spec: Operator-approved compact rendering for a 1180 by 620 point window and matching settings, retained outside the checkout.
- packet: Local release manifest and verified application in the WBP builds directory. The dedicated deployment and its records remain outside Git.
- report: This closeout and the local desktop usage and rollback sections in README.

## Git

- branch: codex/current-codex-desktop-compat
- commit: 15c622bb27f265f1c03f6725c1bbe025c3d4946a
- pushed: Implementation verified on the existing remote branch.

## Scope Check

- unrelated work mixed in: None. No change to CLIProxyAPI or to the primary desktop installation.
- private-data risk reviewed: No credentials, account identifiers, deployment configuration or chat records included. WBP checks its private deployment locally and requires an existing pinned profile, a free window, precise generated settings and an unchanged inspection before cleanup. A cleanup cannot approve an update.

## Notes

- blockers encountered: A WBP direct overlay remained after client exit. Two desktop display preferences were also absent from the allowed schema. A blocked profile used to remove every actor and disable settings. The new restricted preview contains no launch revision. A stale or changed recovery request is rejected.
- resume from here: CLOSED
