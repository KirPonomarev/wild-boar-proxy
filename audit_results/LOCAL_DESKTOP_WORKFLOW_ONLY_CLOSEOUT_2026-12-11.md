<!-- SPDX-FileCopyrightText: 2026 Kirill Ponomarev -->
<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->

# Workflow-only local desktop closeout

## Result

The installed launch entry serves the panel with `--workflow-only`. The HTTP
server admits API workflow execution and the associated status reads. The
operator's separately signed-in Codex window remains outside WBP's launch
and credential paths.

## Contour Capsule

- goal: Preserve live DeepSeek workflows while denying all desktop launch, app-copy, account onboarding, and client-control routes in the local panel.
- branch: codex/current-codex-desktop-compat
- head: b28bef93108fa6a0a073744bdb11947676274dcb is the preceding desktop checkpoint.
- touched files: Desktop web shell, web route admission, desktop shell regression test, agent instructions, README, spec, and closeout.
- tests run: Package build and verification, authenticated HTTP guard regression, core and custom stability gates, focused web regression, and a live two-step API workflow.
- blocked risks: This release uses the local API panel with the narrowed route set; native execution is outside the release profile.
- closure state: CLOSED
- resume from here: CLOSED

## Verification

- The packaged panel returned eight authenticated HTTP 403 responses for
  client launch, control, and generic action routes. The Codex process
  inventory was identical before and after the requests.
- Both steps of a live DeepSeek workflow completed. The second step received
  the first step's result as context.
- The operator confirmed the Free plan in the separately scoped account
  window. A read-only ephemeral test used that profile's own sign-in.
- Account files and the local provider credential were excluded from the
  staged change and the verified package.

See [the workflow-only scope](LOCAL_DESKTOP_WORKFLOW_ONLY_SPEC_2026-12-11.md).
