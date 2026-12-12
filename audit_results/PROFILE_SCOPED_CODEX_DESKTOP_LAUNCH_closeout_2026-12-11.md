<!-- SPDX-FileCopyrightText: 2026 Kirill Ponomarev -->
<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->

# Profile-scoped Codex desktop launch closeout

## Result

The WBP launcher opened a distinct, visible instance of the signed ChatGPT
desktop app for a temporary Codex profile. The macOS workspace launcher
received the profile environment directly and returned the child PID. The
primary process, protected configuration, authentication and hook files, and
the inspected GUI session environment were unchanged.

## Contour Capsule

- goal: Launch a second visible Codex window with a child-specific environment.
- branch: `codex/current-codex-desktop-compat`
- head: Compatibility base `f063652b839a6eb53de0b137dae3853e39794aeb` plus this isolated launch commit.
- touched files: Desktop launcher template, native filesystem and window probes, focused launcher tests, the spec, and this closeout.
- tests run: 421 native launch, filesystem, and auth tests, 15 targeted launcher tests, compile and collection check, AppKit fixture, live isolated window proof, and local packaged web shell smoke.
- blocked risks: Shared GUI environment writes, misattributed PID or window, invalid ephemeral runtime path, orphaned test proxy, and false evidence of input readiness.
- closure state: CLOSED

## Verification

- The AppKit fixture returned a child PID, received the intended profile
  environment, and omitted an ambient marker that was outside the allowlist.
- The temporary CLIProxyAPI fixture used an empty auth store, a random
  loopback port, and an outbound network restriction.
- The physical native probe observed a separate process and a visible window
  bound to the temporary profile. The cleanup receipt confirmed that the
  temporary Codex processes were gone and the temporary profile was removed.
  The proxy process also stopped.
- The initial probe stopped before launch because its temporary directory name
  fell outside the existing launcher guard. The corrected probe used the
  launcher-owned prefix.
- The input-ready gate remained closed with
  `cdp_port_owner_mismatch_or_absent`. The proof reached visible window and
  profile identity. It did not send a prompt or establish live provider use.
- Local application build, manifest verification, and web shell smoke passed.

- resume from here: CLOSED
