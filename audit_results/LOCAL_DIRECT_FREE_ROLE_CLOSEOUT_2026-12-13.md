<!-- SPDX-FileCopyrightText: 2026 Kirill Ponomarev -->
<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->

# WBP 0.9.2 direct DeepSeek conversations

## Goal

Start DeepSeek in the free role in the API-only Codex window. Preserve
the user's choices in joint mode and keep follow-ups free of additional
directions from WBP.

## Result

- status: Installed and verified locally on macOS.
- final verdict: The native launcher selected free for direct DeepSeek without a manual role change. The signed engine completed two offline turns with exactly the original user and assistant messages at the simulated provider boundary.
- closure state: CLOSED

## Contour Capsule

- goal: Keep direct DeepSeek free of WBP role and history prompts while retaining verified conversation context.
- branch: codex/current-codex-desktop-compat
- head: 79f5adb4a20e7724e93a132cf2faf8703b02004c
- touched files: README, BoarPanel, desktop responses and team, provider adapter, packaging and three native or direct test files.
- tests run: Native AppKit, direct role and history regressions, signed engine offline, installed provider matrix, core, custom stability, web end-to-end, package and smoke checks.
- blocked risks: No paid calls, account changes, live chat automation or running client restarts. The open instance retained its prior code and selections.
- closure state: CLOSED
- resume from here: CLOSED

## Verification

- tests: 247 focused tests, 640 core tests, 27 custom stability tests and 620 web end-to-end tests passed. The web suite retained one image API deprecation warning. The expanded default launch click also passed separately. Test groups overlap.
- build: Build, manifest and isolated smoke packets reported success. Packaged and installed checks each matched 194 Python modules and passed 121 tests. All 296 files of the installed application and 296 files of its 0.9.1 rollback matched the respective release copies by digest and permissions. Both signatures verified.
- manual: Inspected the two failing reproductions and captured messages. AppKit tests exercised the mode switch, direct start button, explicit role choice, refresh and unsent joint-mode instruction in an isolated panel. The original live window was left open.
- live verification: Only the WBP application bundle was exchanged. The dedicated window lock and the WBP process chain remained intact across installation. Both the saved 0.9.1 and the still-running 0.9.0 bundles were rechecked after the installed tests.

The direct adapter preserved up to six confirmed exchanges from the same
thread and participant. Altered, oversize or unrelated history was excluded.
Tests covered a question containing a heading, model changes, message
boundary mismatches and cleanup after a blocked request. The installed
adapter also passed two simulated turns for each of nine API presets with
network connections disabled. No upstream availability claim was made.

## Artifacts

- spec: Private scope record WBP-2026-12-13-direct-free.
- packet: Isolated reproductions, test logs, build, verification, installation and matrix packets in local 0.9.2 QA storage.
- report: This record and the desktop usage and rollback instructions in README.md.

## Git

- branch: codex/current-codex-desktop-compat
- commit: 79f5adb4a20e7724e93a132cf2faf8703b02004c
- pushed: Implementation pushed to the existing draft PR branch.

## Scope Check

- unrelated work mixed in: none.
- private-data risk reviewed: No primary account action, credential transfer, vendor modification or private runtime artifacts in Git. The public ask schema and existing admission rules remained unchanged.

## Notes

- blockers encountered: Direct mode inherited a developer preset and flattened verified follow-ups into one labelled task. The launcher now holds independent DeepSeek choices and the adapter checks the complete text before restoring native message boundaries.
- resume from here: CLOSED
