<!-- SPDX-FileCopyrightText: 2026 Kirill Ponomarev -->
<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->

# Workflow step role selection

## Scope

Expose ready-to-use roles in the existing Workflow step composer. Keep the
custom per-step role instruction and the current server-owned actor, model,
route, and permissions contract.

## Acceptance

- An operator can select a preset or enter a custom role in each step.
- The selected role reaches the existing `role_instruction` field. A step
  without a role omits the field. Role selection grants no capabilities.
- The installed package passes a real browser run with different step roles.
