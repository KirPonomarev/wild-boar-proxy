<!-- SPDX-FileCopyrightText: 2026 Kirill Ponomarev -->
<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->

# Local macOS workflow release 0.3.2

## Result

The installed workflow-only app reuses its running panel when Finder opens it
again. The desktop server reserves its listener before creating web state and
verifies the existing panel before opening its page. Protected API Connect and
credential check use the configured DeepSeek route beside older route entries.

## Contour Capsule

- goal: Deploy the local desktop update with safe relaunch, stable web authorization, and configured API route selection.
- branch: codex/current-codex-desktop-compat
- head: c8304ab9cd4c333ea5cd41bd41b99e37dd53f0db is the previous installed release checkpoint.
- touched files: Desktop startup, web token verification, route control admission, packaging and rollback verification, tests, and release evidence.
- tests run: Desktop reopen and route control regression tests, core and custom stability, web end-to-end gates, package verification, and installed Finder proof.
- blocked risks: Native Codex and account operations remain outside the protected launch mode. The deployment is local to the configured Mac.
- closure state: CLOSED
- resume from here: CLOSED

## Verification

- An unrelated listener cannot trigger panel reuse, and no web token is sent
  to it. Losing a bind leaves the existing panel token intact.
- A repeated Finder launch kept the same installed WBP listener and its token.
  The existing authenticated client completed both live DeepSeek workflow steps.
- The protected credential check selected DeepSeek. Route connection tests
  covered an older registry and conflicting provider or model for the same ID.
- Native launch remained denied, with the same Codex process inventory before
  and after the proof. The previous package remains verifiable for rollback.
- The versioned ZIP passed relocation, package verification, isolated smoke,
  and the credential exclusion scan.

See [the reopen spec](LOCAL_DESKTOP_REOPEN_SPEC_2026-12-11.md).
