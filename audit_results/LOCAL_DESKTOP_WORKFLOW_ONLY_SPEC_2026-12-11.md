<!-- SPDX-FileCopyrightText: 2026 Kirill Ponomarev -->
<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->

# Workflow-only local desktop

## Scope

Allow the packaged local panel to serve its API workflow without authority to
open, copy, sign in to, or control a Codex client. Any separately signed-in
Codex profile remains under its own launcher and credential store.

## Acceptance

- The desktop process admits only workflow writes and the read-only status
  endpoints needed by the panel. The gate runs before route dispatch.
- Original, Custom, app-copy, and indirect action entry points are rejected
  even for an authenticated request with live workflow authorization.
- The authenticated DeepSeek workflow still works from the packaged panel.
- The package and repository contain neither account's authentication data.
