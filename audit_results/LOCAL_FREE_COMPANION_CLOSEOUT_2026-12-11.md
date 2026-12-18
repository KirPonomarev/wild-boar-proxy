<!-- SPDX-FileCopyrightText: 2026 Kirill Ponomarev -->
<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->

# Installed Free profile chat in WBP 0.3.6

The Workflow screen opens a separate WBP chat with a real ephemeral Codex
thread. A private deployment binding selects the approved Free profile. The
running desktop client receives no launch, activation or control request.
The chat supports text only. DIP remains a separate API workflow.

## Contour Capsule

- goal: Open WBP from Applications, select roles, open Custom Codex from the panel and verify live role responses through the approved separate Free account.
- branch: codex/current-codex-desktop-compat
- head: 90a16d14aea4dd081e74930e7d70fae85bc88f61 supplied the installed package.
- touched files: Desktop release entry point, desktop web shell, private companion adapter, restricted HTTP handlers, Workflow markup, script, styles, package version, tests and README.
- tests run: Web E2E, workflow and desktop controls, companion isolation, package tests, Finder smoke, browser checks, Codex chat and two live DeepSeek workflow steps.
- blocked risks: No project editing, GUI launch, credential import, account switching or shell access is admitted. Missing identity evidence blocks chat. The saved sign-in is read-only to Codex and may require separate renewal. The CLI and macOS sandbox are version-sensitive.
- closure state: CLOSED
- resume from here: CLOSED

## Verification

- 620 web tests, 60 focused desktop and workflow tests, and 14 launchable package tests passed. Web tests reported an existing Pillow deprecation warning.
- The package verifier confirmed both checksums. All 255 installed resource files matched the implementation commit. The installed bundle digest was `2d13ed106e6a641de18057d2cca48a294ae0a49c2bd46f1de9a573797841842c`.
- Finder opened the installed application and reused its loopback listener. The Workflow sidebar reported availability. The browser completed 51 panel checks on the installed build and 60 checks with a local fixture. The installed Live workflow produced two successful DeepSeek receipts.
- A clean Chromium window selected developer and reviewer, opened the companion with the real button, verified the profile and received both expected role names from Codex. The popup reused its window, retained the panel draft and reopened with a fresh thread. A separate Firefox run confirmed both choices, one live reply and clean reopening. The blocked-popup dialog and addressed-message guard were exercised on the local test panel.
- The sign-in file retained its inode, modification time and size. No login values, identity digest, user-specific profile binding, per-session handle or chat logs were packaged or committed.
- The earlier native GUI trial ended before a visible window. This acceptance covers the WBP chat backed by the signed app-server only.

## Rollback

A private rollback directory retains the previous 0.3.4 WBP bundle. The
operator can remove the opt-in binding from the active deployment and restore
that bundle after stopping the WBP panel. The dedicated login and the API
credential store stay in place.
