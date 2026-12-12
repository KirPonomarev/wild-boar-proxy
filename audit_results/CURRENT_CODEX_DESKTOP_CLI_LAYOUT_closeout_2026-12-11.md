<!-- SPDX-FileCopyrightText: 2026 Kirill Ponomarev -->
<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->

# Current Codex desktop CLI layout closeout

## Result

WBP finds the bundled CLI in the signed ChatGPT desktop app and recognizes
the current nested app-server executable. Operator actions and the profile
launcher use the shared list of known layouts. Legacy bundles remain covered.

## Contour Capsule

- goal: Restore bundled CLI discovery and app-server recognition for current and legacy desktop layouts.
- branch: `codex/current-codex-desktop-compat`
- head: Base `30b6ed2422fa19586e6bd200c9612f3544eba1c8` plus this compatibility commit.
- touched files: Official bundle resolver, operator surface, launcher resource binding, app-server observation and hook modules, their focused tests, the spec, and this closeout.
- tests run: 561 targeted tests and 12 subtests, 27 Custom Codex stability tests and 5 subtests, compile and collection check, signed app attestation, offline app-server initialize, local package build, verify, and web shell smoke.
- blocked risks: Escaping a signed bundle through a symlink, masking an installed bundle's failure with an absent fallback, stale launcher resource paths, and misclassifying the nested app-server process.
- closure state: CLOSED

## Verification

- Installed app `26.1204.51411` passed bundle identity, team identity, and
  deep signature verification. Its bundled CLI reported `0.176.0-alpha.10`.
- The app-server acknowledged initialization in a temporary profile with
  networking denied.
- The packaged loopback web shell passed build, manifest verification, and
  startup smoke.
- `make check` compiled the code and collected 5121 tests.
- Native GUI startup and live provider dispatch were outside this contour.

## Scope Check

The change updates local executable discovery, profile-local configuration,
and observation surfaces. Verification used temporary data and emitted no
credential values.

- resume from here: CLOSED
