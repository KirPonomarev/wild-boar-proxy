<!-- SPDX-FileCopyrightText: 2026 Kirill Ponomarev -->
<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->

# Local 0.5.0 profile and team implementation

## Goal and result

The local AppKit client uses the verified account's model catalogue and
supports up to three named external participants. The installed release
passed package, profile, native routing and live backend checks. Physical
interaction with the installed panel and window was unavailable. This
report covers implementation and installation only.

## Contour Capsule

- goal: Use the active profile's default model, bind each external catalogue and preserve the approved handoff order.
- branch: codex/current-codex-desktop-compat
- head: 3e1e4726 with the base implementation in a82ee18d and reuse regression in 6280bbde.
- touched files: Desktop Swift controls, workflow companion and web controls, workspace, providers, transport, credentials, ledger, packaging, tests, README and state schema.
- tests run: Core, Custom stability, web suite, static layout, Swift routing, profile, workspace, package and isolated shell checks.
- blocked risks: Desktop and browser interaction were denied. No physical button coverage, full first-party client parity or live multi-provider claim.
- closure state: CLOSED
- resume from here: CLOSED

## Verification

The core suite passed 640 tests and Custom stability passed 27. The web
suite passed 619 with a Pillow deprecation warning. The layout test skipped
in the isolated environment passed separately with the fixture dependencies.
The targeted suite passed 269 tests. After adding a same-window regression,
the workspace suite passed 29 tests. These suites overlap.

Synthetic tests covered default selection with and without Luna, missing and
repeated catalogue cursors, direct and ordered three-actor dispatch, role
selection, a profile change during a brief, failure on the second provider,
and blocking stale window reuse. The tests used local data and simulated
credentials. Other provider presets had no live acceptance.

The package verifier confirmed both checksums. The smoke test bound only to
loopback and rejected an unauthorized POST with HTTP 401. The installed
bundle matched all 275 files in the release build. The prior 0.4.7 bundle
matched the rollback copy. Both nested clients passed signature and sandbox
checks. The separate account binding remained unchanged.

The packaged workspace backend completed a direct external arithmetic task
and a primary brief, DeepSeek Flash response and final primary review in
one fresh thread. Each step had a distinct receipt. The final package
included subsequent Swift-only adjustments. The installed engine answered
with both models offered by the separate profile, and provider discovery
listed the configured model. No real UI action is inferred from these checks.

A final review caught a case where an ordinary sentence starting with
the product name changed the selected recipient. The corrected Swift
parser keeps ordinary text on the selected tab. It still recognizes an
explicit greeting or delegation command. All 69 targeted tests passed
after this change, including the Swift parser on external and API-only
tabs. The rebuilt package passed verification and isolated smoke. All 275
installed files matched the corrected package and the profile pin was
unchanged. Only the local panel server was restarted for this correction.

## Scope and Git

The implementation and regression test were pushed to the existing branch.
No primary desktop launch, account import, OS provisioning, or change to
the original application was performed. Private records, identifiers,
credentials, binaries and response payloads are excluded from this report.
