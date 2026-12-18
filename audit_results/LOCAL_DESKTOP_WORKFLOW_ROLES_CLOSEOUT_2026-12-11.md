<!-- SPDX-FileCopyrightText: 2026 Kirill Ponomarev -->
<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->

# Workflow step roles in local release 0.3.3

## Result

Each workflow step can use a planner, developer, reviewer, tester, or custom
role instruction. The selector sends the effective instruction through the
existing `role_instruction` field. Actor identity and permissions remain
server-owned.

## Contour Capsule

- goal: Expose ready-to-use DIP roles in the installed local workflow composer.
- branch: codex/current-codex-desktop-compat
- head: d8eb05824a9cf08c085feb03da8368315a1f2904 is the previous installed release checkpoint.
- touched files: Workflow step composer and payload regression, package version, README, and local release evidence.
- tests run: JavaScript payload regression, workflow and desktop targeted tests, UI contract suite, package verification, and installed browser proof.
- blocked risks: Role instructions do not grant permissions or participate in actor binding. Native Codex launch remains blocked by the protected panel.
- closure state: CLOSED
- resume from here: CLOSED

## Verification

- A browser selected Developer and Reviewer for different steps and sent both
  effective role instructions in a successful two-step live DeepSeek run.
- Custom instructions survive switching roles but are sent only when selected.
- Package verification, relocated ZIP smoke, and credential exclusion passed.
- The updated panel rejected a native Codex launch request.

See [the workflow roles spec](LOCAL_DESKTOP_WORKFLOW_ROLES_SPEC_2026-12-11.md).
