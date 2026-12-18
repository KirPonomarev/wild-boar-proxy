<!-- SPDX-FileCopyrightText: 2026 Kirill Ponomarev -->
<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->

# Local macOS workflow release 0.3.1

## Result

The versioned Finder bundle and ZIP deliver the existing Workflow, API
Connections, runtime status, and redacted diagnostics controls. The launcher
admits the packaged panel and its smoke command. The owner's deployment file,
provider credentials, and Codex profiles stay outside the package.

## Contour Capsule

- goal: Ship the versioned local Finder build and ZIP with API workflow and management controls from the historical product brief.
- branch: codex/current-codex-desktop-compat
- head: 3b42e71a382df5cf0e7b061d9ddff8810c27b44f is the previous workflow-only checkpoint.
- touched files: Packaging and Finder entry, server admission, workflow UI readiness, diagnostic export, tests, README, and local release evidence.
- tests run: Package and relocation tests, web end-to-end gates, core and custom stability, plus installed Finder and browser proof.
- blocked risks: Production notarization, Codex launch and onboarding, and account-pool scaling are outside this local protected release.
- closure state: CLOSED
- resume from here: CLOSED

## Verification

- Installed Finder launch, relocated ZIP verification, and the bundled smoke
  command passed. The verifier rejects a checksum-consistent replacement launcher.
- The workflow screen uses live server admission to enable its run button.
  The installed panel completed a two-step DeepSeek test, and the second step
  received the first response as continuation context.
- The installed browser session read the configured route profile and exported
  redacted diagnostics. An absent legacy registry is disclosed in the export.
- Live dispatch authorization leaves original and Custom Codex launch,
  app copy, account actions, and native client control outside the route and
  action allowlists. Credentials and local runtime data are absent from the ZIP.

The release is scoped in [the local release spec](LOCAL_DESKTOP_RELEASE_SPEC_2026-12-11.md).
The historical control objectives came from commit `dc7d3b9b`.
