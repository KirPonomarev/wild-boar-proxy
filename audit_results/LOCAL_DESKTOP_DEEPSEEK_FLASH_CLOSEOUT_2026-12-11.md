<!-- SPDX-FileCopyrightText: 2026 Kirill Ponomarev -->
<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->

# Local desktop and DeepSeek Flash closeout

## Result

The local package preserves the existing Quick Start and Workflow screens.
The API slot and isolated API-only Codex profile use the same Flash route.
A separate local profile was opened for the operator's manual ChatGPT sign-in.

## Contour Capsule

- goal: Package the existing panel and prove DeepSeek Flash dispatch in a local workflow and the isolated Codex window.
- branch: codex/current-codex-desktop-compat
- head: bf9f674be74fe9e5e799930b5da1516d643d00b0 is the rollback base for this commit.
- touched files: README, desktop packaging and native launch, API transport and capability registry, packaged panel and workflow loading, associated tests and evidence.
- tests run: make check, web end-to-end suite, targeted native, transport, workflow, and package smoke tests.
- blocked risks: Combined ChatGPT and API dispatch in one window was outside the live proof. The paid-route cheap verification limit remains in effect.
- closure state: CLOSED
- resume from here: CLOSED

## Verification

- A packaged panel opened on loopback with the Flash actor slot listed.
- A live two-step workflow returned `JUNIPER` and `OK-JUNIPER` from DeepSeek.
  The second step received the first response as continuation context.
- The isolated Codex window exposed its own input surface, accepted a test
  prompt, and rendered `WBP_NATIVE_FLASH_OK` from the forced API route.
- The standard Codex instance stayed running. The clean login profile used
  distinct home and Electron user-data directories and opened a separate window.
  After the operator signed in, the bundled CLI used that local profile and
  received the exact ChatGPT test response in an ephemeral read-only run.
- Package verification passed. Credential and runtime profile data are kept
  outside the checkout and the packaged application.

The scope is defined in [the local desktop spec](LOCAL_DESKTOP_DEEPSEEK_FLASH_SPEC_2026-12-11.md).
