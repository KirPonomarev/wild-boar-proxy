<!-- SPDX-FileCopyrightText: 2026 Kirill Ponomarev -->
<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->

# Versioned local desktop release

## Scope

Package the existing WBP control panel as a local macOS release. The released
Finder entry point enforces the workflow-only boundary. It reads a private
deployment configuration and uses the existing WBP provider store. Codex
clients and credentials remain outside that boundary.

The historical master plan v2.0 (`dc7d3b9b`) supplies the control-panel and
packaging requirements. The release admits status, API route lifecycle and
credential checks, redacted diagnostic export, and the live workflow in the
existing UI. The current workflow-only boundary governs native and account
operations.

## Acceptance

- The bundle runs from Finder and can be verified after moving it.
- Only the protected panel entry point and protected smoke command are admitted.
- The installed package uses the live DeepSeek deployment and rejects native
  client launch and account routes.
- The archive contains only approved app source and release metadata.
- The local release and rollback are documented using the existing panel.
