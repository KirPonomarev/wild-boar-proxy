<!-- SPDX-FileCopyrightText: 2026 Kirill Ponomarev -->
<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->

# Spec for the current Codex desktop CLI layout

## Objective

Restore discovery of the bundled CLI and recognition of the native app-server
on the installed, signed ChatGPT desktop app. The current app ships a CLI
launcher and a nested CLI executable where existing WBP paths expect a single
executable directly in Resources.

## Scope

- Use known relative paths for the current and legacy signed app layouts.
- Apply those paths to the CLI resolver, operator surface, profile-local
  launcher configuration, and app-server observations.
- Admit migration of the exact preceding repo-managed launcher through the
  existing digest allowlist.

## Constraints

- Keep the required OpenAI bundle ID, signing team, and strict signature check.
- Limit executable selection to the signed outer bundle and preserve explicit
  binary selection checks in the operator surface.
- Preserve the isolated profile and existing runtime authorization boundaries.
- Limit verification on the installed app to signature, version, and an
  unauthenticated app-server initialization in a temporary profile.

## Acceptance criteria

- A signed current app resolves its bundled CLI and reports its installed
  version. The legacy layout continues to resolve.
- Explicit requests for the nested executable resolve its signed outer bundle.
- App-server observations recognize the nested process path without accepting
  an executable path copied into unrelated process arguments.
- Node tooling receives the current bundled CLI path when present and retains
  valid legacy binding.

## Verification

Run the targeted resolver, launcher migration, operator, and app-server
observation tests. Inspect the signed installed app without starting a GUI or
sending a prompt.
