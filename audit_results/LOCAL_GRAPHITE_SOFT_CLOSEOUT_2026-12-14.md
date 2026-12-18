<!-- SPDX-FileCopyrightText: 2026 Kirill Ponomarev -->
<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->

# WBP 0.9.3 Graphite Soft desktop UI

## Goal

Apply the approved Graphite Soft design to the native launcher and its
settings on this Mac. Preserve launch checks, separate account handling and
existing role selection. Keep the plot and all three aggregates illustrative.

## Result

- status: UI installed. The existing separate profile failed launch verification.
- final verdict: The native UI and isolated control checks passed. Live chat and settings access remain unverified on this deployment.
- closure state: CLOSED

## Contour Capsule

- goal: Ship the native launcher and four settings panes with an explicitly labelled example chart.
- branch: codex/current-codex-desktop-compat
- head: af8a8ff5bc588a5448c7c03e25d1bdc123a72950
- touched files: README, native launcher and helper views, Graphite assets, public name lookup, settings transport, local packaging and four test files.
- tests run: Native AppKit controls, Swift helpers, native launcher, providers, client, workspace, team and design gate tests. Local build, manifest, smoke and signature checks.
- blocked risks: The dedicated profile retained direct API settings. Its launch check failed before the roster was presented. No login, profile repair, lock changes, vendor launch or paid calls were attempted.
- closure state: CLOSED
- resume from here: CLOSED

## Verification

- tests: 117 passed, 166 subtests passed. The native tests use synthetic state and exercise the controls without opening a vendor window.
- build: Build, manifest verification and isolated smoke returned status ok and code OK. The manifest digest matched. Strict deep signature verification and directory comparison passed for the installed build and for the prior 0.9.2 rollback.
- manual: Inspected the launcher and four settings panes on fixtures at 1400 × 790 and 976 × 628. Verified the previous graph choice on return from settings. Corrected the blocked-state layout so the reason replaces the empty roster.
- live verification: Opened only WBP. The initial local check timed out at the binding stage. Confirming the already configured WBP folder allowed the controller to read it. The separate profile then failed its existing validation. The installed final build displayed the blocked state, disabled settings and launch, and allowed graph expansion, collapse and period selection. The example returned 248, 592, 1131 and 2019 requests for 6, 12, 24 and 48 hours.

## Artifacts

- spec: Graphite Soft reference and owner instructions for the native launcher, settings and static graph. Colors, mark, font and sample series are embedded in WBP.
- packet: Local 0.9.3 Graphite QA directory with build, verification and isolated smoke responses, test summary and fixture image sheets.
- report: This record and the desktop usage and rollback sections of README.md.

## Git

- branch: codex/current-codex-desktop-compat
- commit: af8a8ff5bc588a5448c7c03e25d1bdc123a72950
- pushed: Implementation pushed to the existing branch and checked against its tracking ref.

## Scope Check

- unrelated work mixed in: none.
- private-data risk reviewed: No user profile, credentials, history, deployment records or app bundle in the commit. The profile validator and direct provider overlay code are unchanged.
- source hygiene: Staged hygiene passed. The upstream Iosevka license is preserved byte for byte, including its two whitespace warnings. The rest of the implementation passed the whitespace check.

## Notes

- blockers encountered: A read-only check located the existing profile rejection in the configuration check. The profile still contained temporary direct provider settings before this build opened any client. Launch remained blocked. The UI result does not certify provider or account readiness.
- resume from here: CLOSED
