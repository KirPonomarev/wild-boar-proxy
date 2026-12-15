<!-- SPDX-FileCopyrightText: 2026 Kirill Ponomarev -->
<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->

# WBP 0.9.7 native API graph delivery

## Goal

Install the native graph on the operator's Mac, confirm an actual API response on both graph surfaces and preserve the separate desktop profile.

## Result

- status: Installed WBP 0.9.7 in Applications and verified the launcher and settings on this Mac.
- final verdict: One live API completion appeared automatically in 0.9.6. Its count and latency survived a restart and the upgrade to 0.9.7. The installed launcher was left ready in mixed mode with a 48-hour graph.
- closure state: CLOSED

## Contour Capsule

- goal: Deliver and check the measured graph, including cold launch, full view, period changes and recorded history across an application update.
- branch: codex/current-codex-desktop-compat
- head: bf41a2c0198b2b261ed08cb0c690b925db75ce5d
- touched files: README.md, tests/native/StartControls.swift, wild_boar_proxy/Graphite.swift, wild_boar_proxy/MacLauncher/BoarPanel.swift, wild_boar_proxy/MacLauncher/Monitor.swift and wild_boar_proxy/packaging.py.
- tests run: Eighteen modules, AppKit motion and label checks, native UI interactions, build, verification, isolated smoke and installed bundle checks.
- blocked risks: No outstanding delivery blocker. Fault, sleep and cancellation scenarios used controlled fixtures. The live request exercised the API-only workspace. Direct model traffic handled by the vendor client is outside this graph.
- closure state: CLOSED
- resume from here: CLOSED

## Verification

- tests: 299 passed and 313 subtests passed. The added assertions cover the initial wait, late responses during period changes and the intrinsic width of the return button. An offscreen AppKit motion check measured the changing column at 37, 200 and 296 pixels while the prior column stayed at 370. The pinned interval stayed selected and the hidden graph stayed static.
- build: Build, manifest verification and isolated smoke returned status ok and code OK. Strict deep signature verification passed on the installed 0.9.7. Recursive comparisons matched both the installed bundle to its verified build and the saved rollback bundle to 0.9.6.
- manual: In the installed launcher, 6, 12, 24 and 48 hours gave 2, 5, 10 and 15 minute columns. The period rollover retained the 871 ms completion in its original interval and showed no result in the new interval. Checked detail selection, diagnostics, expansion, compact mode, graph options and reset. In 0.9.7 the covered launch showed loading, the visible chart restored the measurement, and the full-view control displayed the complete “К пульту” label. Used it to return to the launcher. Settings showed the same completion, and resetting the graph restored 48 hours and all three display options.
- live verification: The previous application exited normally after its dedicated window was no longer active. One approved DeepSeek Flash arithmetic request from the native 0.9.6 API-only workspace returned the correct result. The launcher moved from zero completions to one success, 100 percent, 871 ms, zero errors and zero cancellations without a manual refresh. Archived only the synthetic test conversation. After a restart and the 0.9.7 upgrade, both screens still showed one completion. The upgrade did not change the Python measurement or dispatch code. No second paid call was issued.

## Artifacts

- spec: Local delivery scope recorded outside the repository.
- packet: Local 0.9.7 manifest with artifact SHA-256 `8986697a31e9359fcbacf4f2c7310801ba5ec8d6941e9e352bc5fd75a249fabd` and matching metadata.
- report: This record and the desktop usage and rollback instructions in README. The verified 0.9.6 package is available locally for rollback.

## Git

- branch: codex/current-codex-desktop-compat
- commit: bf41a2c0198b2b261ed08cb0c690b925db75ce5d
- pushed: The remote branch matched the implementation commit after push.

## Scope Check

- unrelated work mixed in: None. The patch addresses two defects observed during installation and retains the existing graph data format.
- private-data risk reviewed: The test used the WBP API workspace without project files or conversation history. The primary desktop, account and login were left untouched. No private records, identifiers, credentials or user screenshots were added to the repository.

## Notes

- blockers encountered: The original installation was deferred until the launcher could quit cleanly. The first installed build clipped the expanded-view return label and briefly reported unavailable statistics while awaiting the first visible poll. Both defects were fixed and checked in the installed 0.9.7.
- resume from here: CLOSED
