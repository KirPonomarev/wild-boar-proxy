<!-- SPDX-FileCopyrightText: 2026 Kirill Ponomarev -->
<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->

# WBP 0.3.7 local role selection and chat

## Goal and result

The local Mac build opens Start from Applications. It uses the two-column
Open Paper Clean layout for connections and the working route. The installed
registry provides a primary Codex slot and one DeepSeek API slot. Each has
independent presets and free-form role instructions. The chat sends one
message to one recipient. Sharing a reply requires an explicit draft and send.

## Contour Capsule

- goal: Select independent Codex and API roles before launch and verify the resulting conversation through the installed local panel.
- branch: codex/current-codex-desktop-compat
- head: 1216a845ced2830a434da92a5914ce0fa5cf0b05 supplied the installed package.
- touched files: Desktop web shell, workflow companion, web control, restricted handler, packaging, Start and chat UI, four test modules and README.
- tests run: Web E2E, desktop shell, companion, API workflow, launchable package, installed browser checks and real provider replies.
- blocked risks: No native GUI activation, profile import, account selection, shell or file editing. The server requires the pinned Free identity before starting a Codex thread. Changes to registry identity invalidate the chat. Each API answer requires a delivered receipt for the selected binding without provider substitution.
- closure state: CLOSED
- resume from here: CLOSED

## Verification

- 620 web tests, 65 focused control tests and 14 package tests passed. The web suite retained a Pillow deprecation warning in the logo test.
- Both manifest checksums matched after building and after moving the package to private release storage. All 255 installed resource files matched the implementation commit. The installed bundle digest was `a658a691579b0f761a246fd5e04f9402c1eeb55de641ae7d54acb03686287a88`.
- The isolated panel passed 64 checks including disable and re-enable, local failure display and route probes. Disabling a route blocked mixed chat while keeping Codex-only available.
- The installed Chromium run passed 73 checks. Selection covered every preset for each participant, custom instructions, no role, persistence of presets, three modes, both entry buttons, unknown address rejection, draft protection, popup reuse and dialog fallback. Live answers named the selected orchestrator, developer and reviewer roles.
- An additional live test explicitly put a short DeepSeek answer into a draft for Codex. The outgoing review contained the visible edited draft and selected instruction. The original task was absent. The Codex review was visible in the same window.
- The installed Firefox run passed 56 checks including a real API turn, a verified mixed window and a blocked-popup dialog. Five consecutive loads, a failed participant lookup followed by refresh, failed chat opening followed by retry and window close all passed independently.
- 53 installed panel checks covered all six sections, status, credential presence, the configured API profile, the two-step controlled run, two delivered live DeepSeek receipts, answer rendering, history, diagnostics, settings links and protected routes. Both step editors retained the selected instructions through renumbering. The editor enforced one to twelve steps.
- The first automated pass through the installed API menu expected two probe controls which are intentionally omitted for paid direct routes. The corrected test checked their absence and used live workflow receipts for the paid route. The isolated panel exercised both probe controls and route lifecycle changes. On the active installation, the disable dialog was cancelled.
- Opening the application through Launch Services without arguments reused the same WBP listener. The final health packet confirmed local readiness. The sign-in file retained its inode, modification time and size.

## Scope and rollback

The installed profile uses the signed Codex app-server for isolated text
chat. The official desktop UI, project editing, additional provider setup and
automatic cross-provider routing are outside this release. Role selection
does not change account permissions. No user binding, chat logs, credentials,
private screenshots or session handles are included in the repository.

The saved 0.3.6 application matched the previous installed digest. Its
private rollback directory also retains the previous WBP run receipts.
Restoring the bundle after closing the chat and stopping WBP preserves the
existing deployment binding, dedicated sign-in and API credential store.
