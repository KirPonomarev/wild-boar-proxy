<!-- SPDX-FileCopyrightText: 2026 Kirill Ponomarev -->
<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->

# Spec for profile-scoped Codex desktop launch

## Objective

Use the macOS workspace launcher to give a separate Codex process its own
environment and return its PID. The owner authorized a bounded temporary
window check conditional on protecting the primary Codex instance.

## Scope

- Replace GUI session environment staging with a per-process environment.
- Preserve the signed official app checks, profile data directory, launch flags,
  optional project path, approved proxy environment, and child auth behavior.
- Accept the exact preceding repo-managed launcher through existing migration.
- Place ephemeral native probes under the launcher-owned temporary directory
  prefix used by the existing guard.

## Verification

- Exercise the AppKit launch against a temporary fixture before running Codex.
- Verify that the temporary instance has its own data directory and that the
  original app PID, protected config and auth files, and GUI session environment
  are preserved.
- Bind a temporary CLIProxyAPI instance to loopback with an empty auth store.
  Leave the working runtime and provider accounts outside the proof.
- Stop the temporary proxy and any Codex process proven to use the temporary
  profile. Treat app launch, visible window, input readiness, and provider
  dispatch as separate proof levels.

## Constraints

- Pass auth and proxy environment only to the new process.
- Use only the temporary profile and the temporary proxy config as write
  surfaces during the proof.
- Preserve existing native launch authorization and runtime gates.
