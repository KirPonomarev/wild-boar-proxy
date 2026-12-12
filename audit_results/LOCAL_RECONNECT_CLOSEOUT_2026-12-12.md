<!-- SPDX-FileCopyrightText: 2026 Kirill Ponomarev -->
<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->

# Local 0.5.1 reconnect and delivery checks

## Goal and result

Keep the operator's confirmed participant, account and conversation across
an interruption. The scoped implementation, package and isolated engine
checks passed. This record covers local delivery and excludes physical UI
acceptance.

## Contour Capsule

- goal: Reject stale launches and late replies, retain compatible settings and exclude incomplete handoffs from automatic history.
- branch: codex/current-codex-desktop-compat
- head: b63e3455be65dab072cfb6fd90680101cfad4889
- touched files: Workspace, threads, Custom launcher, AppKit chat and controller, panel metadata and script, package version, tests and README.
- tests run: Core, Custom stability, web suite, static layout, targeted workspace, Swift and panel tests, build, verification, isolated smoke and installed engine handoff.
- blocked risks: Browser and desktop access were denied. No installed window click coverage or live multi-provider claim.
- closure state: CLOSED
- resume from here: CLOSED

## Verification

Synthetic cases reproduced an idle reconnect to an edited connection, late
success and failure after profile drift, reuse of an outdated roster and
partial handoffs appearing in later messages. Regression tests passed with
the new checks. A fork before the final review keeps the visible prefix
without silently forwarding it. An explicit account change clears private
drafts and starts a fresh conversation.

The Swift unit harness compiled the client and checked recovery decisions
with synthetic catalogues. JavaScript unit tests checked all three launch
modes, duplicate submissions and stale actions. Two disposable servers
used different panel generations. Old credentials were rejected before
dispatch. No private data is derived from the public generation marker.

The core suite passed 640 tests, Custom stability passed 27, and the web
suite passed 619 with one warning. A skipped layout test passed separately
with the static fixture dependencies. The targeted suite passed 282 tests.
The suites overlap. The final collection check found 5,258 tests.

Both package checksums matched. The isolated smoke test rejected an
unauthorized request with HTTP 401. The nested helper passed the signature
and sandbox checks. All 275 files in the prior 0.5.0 installation matched
the rollback copy before replacement. All 275 installed files then matched
the new release. Only the local panel server was restarted.

The installed workspace backend bound the authorized separate free
account. DeepSeek Flash answered an arithmetic request. Reconnecting kept
the same conversation, team and roles. A second model offered by the
account then briefed that provider and reviewed its correct answer.
Three distinct delivery receipts confirmed the brief, response and review.
The dedicated test conversation was archived. The profile binding was
unchanged.

## Artifacts, Git and scope

The release spec, local rollback bundle, verification packets and test
output remain outside Git. The README documents rollback without migrating
user state. This change uses the existing development branch. No main
desktop launch, account import, credential migration, OS provisioning or
automatic paid retry was performed.
