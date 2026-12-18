<!-- SPDX-FileCopyrightText: 2026 Kirill Ponomarev -->
<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->

# Reopen the local desktop panel

## Scope

Make repeated Finder launches reuse the active workflow-only panel for the
same deployment. A failed bind leaves the running panel's web token intact.
Check API route controls in an isolated deployment and update the installed Mac app.

## Acceptance

- Reserve the listener before creating deployment web state.
- Reopen the browser only after the active listener proves it is the protected
  panel for the same deployment. An unrelated listener fails closed.
- Existing authenticated workflows survive a repeated launch.
- The installed package still rejects all Codex launch and onboarding routes.
