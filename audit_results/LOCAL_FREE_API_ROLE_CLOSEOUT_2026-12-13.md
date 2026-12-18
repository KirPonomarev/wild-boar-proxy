<!-- SPDX-FileCopyrightText: 2026 Kirill Ponomarev -->
<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->

# WBP 0.9.1 free API role verification

## Goal

Let Codex orchestrate a task while an API participant receives the user's
question or the requested brief without role or formatting instructions
from WBP. Preserve existing roles, routing and approval behavior.

## Result

- status: Installed and verified locally on macOS.
- final verdict: The free DIP received the brief as the sole user message at the simulated provider boundary. Codex retained its own role. The current running session remained on 0.9.0.
- closure state: CLOSED

## Contour Capsule

- goal: Support an independent free role for API participants at launch and for a single step.
- branch: codex/current-codex-desktop-compat
- head: c4293257ef3b18f9b3f89e6dc85f444c9436f3ed
- touched files: README, launcher, team and panel, skill, API workspace, history validation, workflow dispatch, packaging and role regression tests.
- tests run: Native AppKit and signed engine fixtures, transport payload assertions, panel event scenarios, core, workflow, isolated smoke and installed package checks.
- blocked risks: No primary account action, paid provider request or live window restart. The signed engine fixture used a scripted model and a simulated provider.
- closure state: CLOSED
- resume from here: CLOSED

## Verification

- tests: 218 focused tests passed. The core suite passed 640 tests, custom stability passed 27 and web end-to-end passed 620. The latter reported one existing image API deprecation warning. The separate DOM harness checked 480 draft interactions with zero transmissions. These suites overlap.
- build: Build, verification and isolated smoke packets reported success. The packaged and installed runs each matched 194 Python modules and passed 91 tests. All 296 files in the new application and 296 files in the saved prior version matched their corresponding builds by digest and permissions. Both signatures verified.
- manual: Reviewed the synthetic request and role receipts. The isolated AppKit test chose the free role, refreshed status, clicked launch and confirmed the independent selections in joint and direct modes.
- live verification: The WBP bundle was exchanged as a unit with a local rollback copy. The existing launcher, controller and dedicated window retained their process chain and dedicated window lock. The running session was left intact. No live desktop conversation was used for this check.

The signed engine test delivered one approved task through the team tool.
The captured API messages contained only the requested brief. The ordinary
unassigned role retained its formatting reminder. A one-step override
preserved the following step's preset. Unknown recipients, duplicate tasks,
private text and a free role on the primary participant were rejected.

## Artifacts

- spec: Private scope record WBP-2026-12-13-free-role.
- packet: Build, signature, installation, rollback, isolated smoke and regression results in the local 0.9.1 QA directory.
- report: This record and the desktop usage and rollback instructions in README.md.

## Git

- branch: codex/current-codex-desktop-compat
- commit: c4293257ef3b18f9b3f89e6dc85f444c9436f3ed
- pushed: Implementation pushed to the existing draft PR branch.

## Scope Check

- unrelated work mixed in: none.
- private-data risk reviewed: No credential, profile, private conversation or deployment artifact was added to the repository. No vendor application or permission was modified.

## Notes

- blockers encountered: The earlier workspace rejected free-role history entries after a successful response. Its validator now accepts the role for API deliveries. The legacy structured edits option requires an explicit output format and is blocked for free requests before dispatch.
- resume from here: CLOSED
