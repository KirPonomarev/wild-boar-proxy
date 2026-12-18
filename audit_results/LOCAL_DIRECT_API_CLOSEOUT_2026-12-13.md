<!-- SPDX-FileCopyrightText: 2026 Kirill Ponomarev -->
<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->

# WBP 0.9.0 API-only launch in the signed macOS client

## Goal

Use the approved dedicated Codex window for a roster of API participants.
Let the selected model answer directly and keep the older workspace
available through an explicit menu action.

## Result

- status: Installed and checked locally on the approved Mac.
- final verdict: The API-only button launched the verified signed child. The signed engine separately completed two live DeepSeek turns. The desktop conversation view was outside the verified scope.
- closure state: CLOSED

## Contour Capsule

- goal: Replace the accidental helper launch for API-only use with the approved signed window and a role-bound direct provider.
- branch: codex/current-codex-desktop-compat
- head: 3024364b89c30e2a4397aa15e7b5eeda33c92031
- touched files: README.md, MacLauncher/BoarPanel.swift, MacLauncher/StartApplication.swift, desktop_direct.py, desktop_responses.py, desktop_profile.py, desktop_team.py, native_launcher.py, official_desktop.py, packaging.py, SignedCodex.py, SignedDirect.py, StartControls.swift, test_desktop_admission.py, test_desktop_direct.py, test_native_launcher.py and this record.
- tests run: Native AppKit, signed engine, direct transport, account and catalogue checks, roles and aliases, core, stability, web, package verification, isolated smoke, installed launcher and live engine arithmetic.
- blocked risks: The desktop control interface could not distinguish the two vendor instances. No typing or inspection in either vendor window. Separate WBP settings controls were unavailable. Other providers were simulated.
- closure state: CLOSED
- resume from here: CLOSED

## Verification

- tests: Collection found 5,344 tests. Core passed 640, stability 27, web 620 and the focused run 77. The web run reported a Pillow deprecation warning. The four temporary runtime smoke commands returned OK. These sets overlap.
- build: Local build, manifest verification, signature checks and isolated smoke passed. The installed 296 files matched the built application. The saved 294 files of version 0.8.8 matched the previous installation. The installed package passed 30 focused scenarios with isolated providers.
- manual: The installed launcher showed the approved Free profile. All three modes, both sets of ten role choices, rejection of empty instructions, direct text retention on refresh, the settings launch and File menu were checked. Computer Use declined the separate settings helper. Only the test settings child was stopped after checking its exact launch chain. No connection was changed.
- live verification: The API-only button started the signed desktop. Refresh and return kept WBP in direct mode. A separate read-only check verified the dedicated window lock, the signed executable, the parent chain to the installed WBP, the local model catalogue and the provider configuration with OpenAI authentication disabled.

In an independent live engine check, the approved account and workspace
were confirmed before selecting the temporary API provider. The signed
engine then reported no active ChatGPT account for that provider. DeepSeek
returned 377 for 29 × 13 and 381 for a follow-up adding four to the previous
answer. Both receipts were distinct. The test restored the original settings.
No live message was sent through GUI automation.

Using test transports for DeepSeek, Kimi and GLM, the installed adapter
accepted 56 matching model and address combinations across 29 address
forms and ten role choices. It rejected 56 mismatches before dispatch.
Replay, hidden context, attachments, an unverified reply, profile changes
and failed model admission were covered separately.

## Artifacts

- spec: Private scope and decision record WBP-2026-12-13-direct-api-codex.
- packet: Build, verification, installation, signed engine, alias and window checks in the local release QA directory.
- report: This record and the local version and rollback instructions in README.md.

## Git

- branch: codex/current-codex-desktop-compat
- commit: 3024364b89c30e2a4397aa15e7b5eeda33c92031
- pushed: Application implementation pushed to the existing draft PR branch.

## Scope Check

- unrelated work mixed in: none.
- private-data risk reviewed: No primary account action, credential transfer, vendor modification or private runtime artifacts in the change.

## Notes

- blockers encountered: Direct provider mode has no ChatGPT account in the engine response. WBP checks the signed account and pinned workspace before switching and separately checks the active direct provider. The direct route supports text with bounded recent context only. Native tool use remains in the ChatGPT modes.
- resume from here: CLOSED
