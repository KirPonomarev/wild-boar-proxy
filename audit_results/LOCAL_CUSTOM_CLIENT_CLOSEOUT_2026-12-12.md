<!-- SPDX-FileCopyrightText: 2026 Kirill Ponomarev -->
<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->

# WBP 0.3.8 local native client

## Goal and result

The installed WBP panel launches a single native Codex Custom window.
The operator can select Luna, DeepSeek or a reviewed delegation in one
transcript. The signed Codex app-server runs against the provisioned
Free profile. The AppKit window runs in App Sandbox with private pipes.
WBP checks delivery through the existing workflow writer and restricts
the deployed browser to launch settings and receipt metadata.

## Contour Capsule

- goal: Move conversation into Codex Custom and demonstrate Luna assigning work to DeepSeek and reviewing its actual reply.
- branch: codex/current-codex-desktop-compat
- head: 01e9d3b6cc6d3f45df1027fe8d750e91c73b6ef4 supplied the installed package.
- touched files: AppKit window, private client bridge, companion, release builder and verifier, restricted server, workflow history, Start UI, README and five test modules.
- tests run: Native process and identity guards, browser ingress, workflow dispatch, web E2E, macOS build and relocation, installed launch and Accessibility actions, live direct turns and two reviewed orders.
- blocked risks: No vendor GUI launch, app cloning, profile import, project access or automatic paid retry. Workflow-only mode stays separate. The native window has no network entitlement. Only a pinned Free identity and the admitted Luna model can open a primary conversation.
- closure state: CLOSED
- resume from here: CLOSED

## Verification

- 620 web tests, 80 focused tests and 15 package tests passed. The logo test kept its existing Pillow deprecation warning.
- The package passed manifest checks before and after relocation. The installed bundle digest was `129a2bbc8734fda858bc9f7028dec6ed803b96b41a6cb122194c9972cba9583d`. All 257 resource files matched the implementation commit.
- An isolated route passed 64 panel checks including disable, re-enable, readiness failures and route probes. An additional 85 checks covered the native path with a test API provider.
- The deployed panel passed 53 checks across six sections including refresh, key presence, configured API profile, two controlled steps, two live steps, diagnostics, settings links and denied deep links. The active disable dialog was cancelled. Both step editors passed renumbering and minimum and maximum size checks.
- Two installed runs passed 87 and 15 checks. Launch Services opened the installed application. A headed browser operated the WBP controls. Accessibility actions required the specific native executable, bundle identity, PID and window title. Each participant's role menu was exercised after waiting for the native selection to settle.
- Both launch buttons, all three modes, both direct providers, focus reuse, manual insertion and an unknown address were exercised. An unknown address caused no dispatch. API-only mode created no Codex engine session.
- A natural-language delegation produced an independent word and a calculation. The word first appeared in the provider response and was repeated by Luna in the review. The combined tab also produced a verified calculation and review. Each order had exactly one confirmed DeepSeek dispatch without substitution or fallback. No reply text appeared in panel history.
- Closing the native window ended its session and removed scratch data. The dedicated sign-in retained its inode, modification time and size. Normal Finder reopen reused the WBP listener and showed a ready configuration.

## Scope and rollback

This local build is an independent text client. Direct conversations and
reviewed orders use separate contexts. API requests receive the selected
role and current task. No terminal, project editing, vendor window control,
private QA captures, account bindings or secrets are part of this delivery.
The previous 0.3.7 bundle matched its original digest. The README documents
restoration while keeping deployment data and the dedicated sign-in in place.
