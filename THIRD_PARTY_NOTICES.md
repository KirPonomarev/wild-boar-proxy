<!-- SPDX-FileCopyrightText: 2026 Kirill Ponomarev -->
<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->

# Third Party Notices

Repo-authored Wild Boar Proxy material is licensed separately under
`AGPL-3.0-or-later`.

Third-party components remain under their own upstream license terms.

At the time of this repo license switch, no vendored `CLIProxyAPI` source tree
is included in this repository.

## CLIProxyAPI

- Project: `router-for-me/CLIProxyAPI`
- Role in this project: proxy engine
- Expected usage: external dependency or bundled helper
- Upstream license at bootstrap time: MIT
- Boundary: upstream engine dependency; not relicensed by the Wild Boar Proxy
  repo license switch

If the engine is bundled into a release artifact, the corresponding upstream
license text must ship with that artifact.

## Optional CPython distribution for local arm64 builds

The local Apple Silicon build can include CPython 3.14.11 from
[Astral python-build-standalone, release 20261211](https://github.com/astral-sh/python-build-standalone/releases/tag/20261211).
The input is `cpython-3.14.11+20261211-aarch64-apple-darwin-pgo+lto-full.tar.zst`
with SHA-256 `c88fd7744ea4bed98844996d84e43656545c247fe708ee040fdc57e93acff07e`.
The interpreter and selected standard-library files are copied unmodified.
The distribution's notices are included under
`Contents/Resources/Python/licenses/` and
`Contents/Resources/Python/lib/python3.14/LICENSE.txt` inside the bundle.
Pip, development headers, Tcl/Tk, site packages and the upstream test suite
are excluded. No interpreter archive is checked into this repository.
