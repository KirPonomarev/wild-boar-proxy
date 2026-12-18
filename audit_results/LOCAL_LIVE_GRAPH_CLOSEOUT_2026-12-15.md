<!-- SPDX-FileCopyrightText: 2026 Kirill Ponomarev -->
<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->

# WBP 0.9.6 native API graph and local package

## Goal

Measure native API completions through WBP, preserve separate profile histories and show the same results in the launcher and settings.

## Result

- status: Implemented, tested with local fixtures, packaged and staged. This record covers the source and verified local package.
- final verdict: The native charts consume measured API outcomes. A controller read provides the visible time window without requesting a model response. Ordinary Codex traffic stays outside the chart.
- closure state: CLOSED

## Contour Capsule

- goal: Replace demonstration points with observed native API calls and profile-scoped statistics on both screens.
- branch: codex/current-codex-desktop-compat
- head: 73c6bb664ff54daf90a92e7449330fee4f4a2523
- touched files: Desktop metrics, transport and delivery verification, native controller, workspace, launcher, settings, Graphite, packaging, README, test modules, Swift fixtures and the relocated example data.
- tests run: Eighteen modules, including two AppKit control suites and the cross-process graph fixture. Verified the package manifest, integrity, local signature and isolated smoke result.
- blocked risks: The installed launcher still owned an active dedicated window. No production replacement or live external API call is certified. AppKit coverage came from the offline test harness.
- closure state: CLOSED
- resume from here: CLOSED

## Verification

- tests: 299 passed and 313 subtests passed. The native pipe test used the real launcher controller and a simulated provider. A pending call preceded three confirmed answers at 200, 400 and 600 ms and two HTTP failures. All four periods reported five completions, two errors, 60 percent success and a 400 ms mean. The suite also checked cancellation, duplicate rejection, direct follow-ups, sequential calls, a changed profile, restart, expiry, failed storage, stale data and preserved controls.
- build: The 0.9.6 build, manifest verification and isolated smoke packets all returned ok with machine code OK. The artifact and metadata checksums matched. Strict deep signature verification and staging comparison passed. Both example graph filenames were absent from the app. A separate pipe run loaded the packaged Python modules.
- manual: Inspected native bitmap renders at 976 × 560 and 1180 × 620 including a selected interval, and the settings graph at 976 × 560. Both widths initially clipped timestamp labels. The corrected renders showed complete local dates and times. The control fixture exercised 449 clicks and 782 target checks in a hidden window.
- live verification: A status refresh on installed WBP 0.9.4 showed an open dedicated desktop. The 0.9.6 replacement was staged for a clean launcher exit, superseding the earlier pending update. The exit observer passed its synthetic test. The installed app still matched the saved 0.9.4 rollback bundle at verification time.

## Artifacts

- spec: The local execution scope and acceptance criteria were recorded outside Git.
- packet: The signed local package, manifest and verification result for artifact SHA-256 `539a032607adf5f6e3d5455c6ca0f74a544dc6544d56067ab345e432ebcad0ea`.
- report: Local test counts, synthetic launcher and settings captures, this record and the updated usage and rollback sections in README.

## Git

- branch: codex/current-codex-desktop-compat
- commit: 73c6bb664ff54daf90a92e7449330fee4f4a2523
- pushed: Remote branch verified at the implementation commit.

## Scope Check

- unrelated work mixed in: None. The old graph data was moved to a test fixture.
- private-data risk reviewed: The chart writes minute aggregates, last outcome and time under an opaque per-profile filename. It stores no prompts, replies, credentials or conversation identifiers. Polls use private local pipes. No primary application or login migration was performed.

## Notes

- blockers encountered: Access to the standalone QA window via Computer Use was denied. The offscreen native tests verified the controller and rendering. Physical clicks on the updated installation, real-time animation on the user's display and a live provider response remain unverified. Inactive histories are pruned on selection or completion without a background sweep.
- resume from here: CLOSED
