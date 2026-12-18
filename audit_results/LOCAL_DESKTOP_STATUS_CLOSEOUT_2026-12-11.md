<!-- SPDX-FileCopyrightText: 2026 Kirill Ponomarev -->
<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->

# Local desktop status repair in 0.3.4

The installed workflow panel now reads its actor registry and API route state
for health. Refresh reports failed reads, and the health check reports
disabled routes and missing keys. The API screen checks key presence locally.
An explicit Live workflow verifies the provider response.

## Contour Capsule

- goal: Restore desktop status checks and verify the installed workflow controls.
- branch: codex/current-codex-desktop-compat
- head: 430d14195141475c0a7d2919ad2ec0f0a642d64a is the source of the installed bundle.
- touched files: Workflow-only HTTP handlers, desktop smoke, web views, package version, regression tests and README.
- tests run: Web E2E, desktop and workflow tests, package verification, Finder smoke, browser interaction and live provider receipts.
- blocked risks: The protected panel enforces its Codex and account boundaries. Route toggles ran in an isolated WBP fixture, and diagnostics exports contain only bounded status fields.
- closure state: CLOSED
- resume from here: CLOSED

## Verification

- `make test-web-e2e` passed 620 tests. The desktop and workflow verification set passed 181 tests.
- Package verification passed. All 254 packaged source files matched the clean implementation revision. The installed bundle matched SHA-256 `b5f9403a0bdf6a394ea571900b6b1c708d1fffe8293af357ff0f8e8286da277c`.
- Finder launched 0.3.4 from system Applications. Reopening kept the same running panel.
- The browser passed 49 checks in the installed application and 60 against the isolated provider fixture. Separate coverage included a missing key, a disabled route, a failed refresh, route re-enablement, role selection and redacted diagnostic export.
- An installed two-step Live workflow returned two successful DeepSeek Flash receipts. The browser issued requests only to the workflow panel during the interaction checks.

## Rollback

Both previous WBP bundles and the prior process's WBP run receipts were
preserved in the private rollback directory. The active deployment uses the
existing WBP data directory and credential broker.
