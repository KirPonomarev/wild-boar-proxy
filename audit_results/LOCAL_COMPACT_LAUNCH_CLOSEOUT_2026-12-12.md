<!-- SPDX-FileCopyrightText: 2026 Kirill Ponomarev -->
<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->

# WBP 0.4.7 local launch panel

## Goal and result

Make the selected profile, provider and role legible together. The local
panel now has one status check and one Custom launch action. The status
check reloads both the roster and local health. The offline rehearsal is
available under Diagnostics. The running panel and client stayed open
during installation.

## Contour Capsule

- goal: Simplify Start while preserving profile binding and participant selection.
- branch: codex/current-codex-desktop-compat
- head: 091238a3, including the interface and test change in 8e391c51.
- touched files: Web panel HTML, overview CSS and JavaScript, workflow UI tests, release version and README.
- tests run: 637 tests with 100 subtests, isolated panel interaction checks, package verification and workflow-only smoke.
- blocked risks: No switch to the ordinary desktop, profile transfer, provider dispatch or live process restart.
- closure state: CLOSED
- resume from here: CLOSED

## Verification

The web, workflow, lifecycle and profile tests passed. The existing image
test emitted one deprecation warning. The browser layout test required a
test browser outside the filesystem sandbox. Both the source and installed
panel were exercised with intercepted requests and synthetic responses.
Eight viewport sizes covered widths from 320 to 1360 pixels. All three
modes sent exactly the active participants and the displayed revision.
Missing credentials, unavailable health, failed roster reads, a stale
binding, custom instructions, recovery and workflow-only mode were checked.
The settings and rehearsal controls sent their respective actions. No
real account or provider call was used to test these paths.

## Artifacts and scope

The two commits were pushed to the existing branch. All 270 packaged files
matched the checkout. The package check reported verified, and the isolated
shell smoke reported loopback only, rejected unauthorized POST and blocked
account reads. The installed 0.4.7 bundle and preserved 0.4.6 bundle each
matched their respective archives and passed nested signature checks.
Only the WBP application bundle changed in Applications. No private records,
credentials, binaries or screenshots are included in this report.
