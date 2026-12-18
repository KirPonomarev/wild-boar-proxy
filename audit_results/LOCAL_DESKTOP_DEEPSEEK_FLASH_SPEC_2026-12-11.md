<!-- SPDX-FileCopyrightText: 2026 Kirill Ponomarev -->
<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->

# Local desktop and DeepSeek Flash

## Scope

Use the existing desktop panel and actor registry to enable one explicitly
selected DeepSeek Flash route on this Mac. Verify the provider from WBP, the
packaged loopback panel, and the isolated Codex launch where the installed
client permits it. Document the previous verified revision and local rollback.

## Constraints

- Keep credentials and mutable profile data outside Git.
- Preserve the existing design and the primary Codex process and profile.
- Preserve the route identifier and existing dispatch and permission contracts.
- Keep claims limited to the individual checks that pass.
