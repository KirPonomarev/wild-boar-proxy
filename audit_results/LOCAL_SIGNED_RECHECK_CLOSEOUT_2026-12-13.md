<!-- SPDX-FileCopyrightText: 2026 Kirill Ponomarev -->
<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->

# WBP 0.8.8 signed desktop update check and launch

## Goal

Resolve an update check that stopped before admission of the dedicated
profile. Verify the installed launcher against the signed macOS client.

## Result

- status: Installed and verified on this Mac.
- final verdict: The native verification action accepted the signed build. A distinct click launched the dedicated first-party window. The WBP panel reported that roles connected.
- closure state: CLOSED

## Contour Capsule

- goal: Restore workspace verification without creating an incomplete MCP entry and preserve the separate launch gate.
- branch: codex/current-codex-desktop-compat
- head: a56aa935556c5324e109fc4774dfe1a55eaae51c
- touched files: README.md, wild_boar_proxy/workflow_companion.py, wild_boar_proxy/desktop_profile.py, wild_boar_proxy/official_desktop.py, wild_boar_proxy/packaging.py, tests/native/SignedCodex.py, tests/test_desktop_admission.py and this record.
- tests run: Native signed regression before and after the fix, focused tests, make check, test-core, test-custom-stability, smoke, staged and installed package checks, native update, role selection and live WBP window ownership.
- blocked risks: The desktop control interface exposed one application target for both accounts. No live chat message or provider response was tested in the shared vendor application.
- closure state: CLOSED
- resume from here: CLOSED

## Verification

The previous build passed initial status and failed on explicit update.
In the empty signed-engine fixture the workspace check alone exited at
initialization. The launch configuration and the control without the
missing-server override succeeded. A dotted disable override had created
an incomplete MCP entry before the bridge existed.

The fixed verifier disables the configured servers and rejects unknown
server sets. A real bridge remains disabled for the probe. The signed
engine in a disposable home with networking denied accepted both
configurations and returned the expected workspace and file store.
Tests also covered failure at account, workspace, catalogue and restore
steps. A failed restoration prevents reuse. The UI receives predefined
stage messages without engine output.

- Collection found 5,333 tests. Core passed 640, stability passed 27 and a focused suite passed 127 tests including native controls. All four temporary runtime smoke packets succeeded.
- Build and verify returned OK. The staged and installed packages each passed nine isolated signed-engine scenarios. The 260 source modules matched. Each application bundle passed its own 294-file integrity check. The saved 0.8.7 application was verified after the swap.
- The installed status packet reported an available update, a Free profile and the configured API team. The operator-facing verification button accepted 26.1209.41427, build 40556. The saved v3 decision passed a separate read-only check, the previous decision was preserved and the dedicated window was still closed.
- The native launcher selected all nine presets and the custom option for each participant. Empty instructions were rejected on both rows. Entry and clearing worked. All three routing modes were selected. The joint mode, orchestrator and developer selections survived a status refresh.
- The native open button launched the dedicated window. Refresh showed connected roles. The return button kept the same active state. A separate check validated the dedicated window lease, signed executable and parent chain back to WBP. No API turn was dispatched by this check.

## Artifacts

Local scope record, package verification, signed test receipts, installed
controller status, approval result, rollback and ownership checks. Private
deployment data remains outside the repository.

## Git

- branch: codex/current-codex-desktop-compat
- commit: a56aa935556c5324e109fc4774dfe1a55eaae51c
- pushed: Implementation pushed to the existing draft PR branch.

## Scope Check

- unrelated work mixed in: none.
- private-data risk reviewed: No primary account interaction, profile copying, credential export or vendor modification.

## Notes

- blockers encountered: A missing transport prevented the previous update. A separate test with an uninitialized empty home also required ordinary first-use setup inside the disposable fixture. The production sandbox was unchanged.
- resume from here: CLOSED
