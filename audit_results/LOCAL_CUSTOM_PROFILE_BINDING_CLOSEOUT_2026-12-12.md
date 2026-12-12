<!-- SPDX-FileCopyrightText: 2026 Kirill Ponomarev -->
<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->

# WBP 0.4.6 local profile binding

## Goal and result

A temporary multi-profile test reproduced a private role instruction
surviving a reconnect after an out-of-band selector change. The installed
update refuses implicit profile changes. A launch now also checks that
the panel still describes the same profile and team.

## Contour Capsule

- goal: Keep private instructions and chat state within the approved account when reconnecting, changing settings or launching from an older panel.
- branch: codex/current-codex-desktop-compat
- head: d2233a6f08b791ffd60b41e8482de3bf8505a18f supplied the installed package.
- touched files: Profile and workspace checks, native client launch, desktop metadata and request handling, panel, package version, tests and README.
- tests run: Synthetic identity drift and explicit activation checks, signed native controls, headed stale launch attempts, local package, core, web, desktop and history tests.
- blocked risks: No inherited profile selection, stale launch, unconfirmed switch, credentials in panel metadata, live alternate sign-in, external dispatch from a blocked action or regular desktop launch.
- closure state: CLOSED
- resume from here: CLOSED

## Verification

- Three stale panel clicks exercised a changed account, a changed pin with
  the same label and a model change behind the same alias. Each refused
  launch, refreshed the displayed selection and cleared private instructions.
  The fixture observed no helper launch, paid request or automatic retry.
- A signed test client used synthetic account and provider responses. The
  account picker required a deliberate switch. Returning restored only the
  original conversation. Neither a draft nor a private role carried over.
  A selector change outside the client blocked Send and Reconnect. A new
  explicit task succeeded after restoring the synthetic selector.
- On the same fixture, cancelling a team confirmation produced no external
  call. A confirmed five-stage run preserved participant order with two
  simulated external responses and a final review.
- Tests against installed modules used five synthetic profiles and four
  provider changes. They covered failed activation, return to the first
  profile, private templates, cleared file selection, idle recovery, a
  264-message workload with a 240-entry limit and a 120-entry branch.
- The installed app passed 52 panel checks, nine viewport checks and 63
  launch and role checks. Fifteen fresh page loads with both status actions
  completed without page errors or dispatch. The local mean was 0.514
  seconds and maximum was 0.654 seconds. All ten offline Original rehearsal
  checks passed. The ordinary desktop and its profile were left alone.
- The installed launcher selected the dedicated Free account and focused
  the existing Custom window on repeat. The archived live test conversation
  from 0.4.5 reopened with all three original delivery references and the
  matching external and final results. No paid request was repeated.
- Local selections passed 267 desktop, 25 loopback, 640 core, 27 stability,
  14 packaging and 619 web tests. The two environment skips passed in
  separate Python 3.12 runs. One image-library deprecation warning remains.
  The check target collected 5,231 tests. The selections overlap.

## Scope and artifacts

All 270 packaged source and asset files matched the Git tree. The installed
bundle and archived build matched the verified manifest. The prior bundle,
original rollback copy and dedicated sign-in metadata passed their checks.
The private guide and four-page case include the version of each example.
Runtime data, private records, local artifacts and credentials stay outside
Git. This local result makes no live claim for additional accounts,
other providers or the ordinary Codex desktop.
