<!-- SPDX-FileCopyrightText: 2026 Kirill Ponomarev -->
<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->

# WBP 0.8.0 local installation and desktop compatibility checks

## Goal

Keep the dedicated desktop launch separate when a shared vendor installation
changes. Verify the WBP controls, update admission, roles and packaging
independently of live account acceptance.

## Result

WBP uses a dedicated launcher and the installed vendor client for the two
Codex modes. A different signed build invalidates the previous decision.
Successful revalidation and opening the window are separate actions.
A process restarted by the vendor is outside WBP ownership. WBP does not
claim that it controls the vendor updater. The API-only workspace and
settings still use the local helper.

This record closes the implementation, installation and offline checks.
It gives no live sign-off for the updated desktop.

## Contour Capsule

- goal: Verify the launcher, signed application update decision and profile-local team tools on the installed candidate.
- branch: codex/current-codex-desktop-compat
- head: 3ccf23f96b21b20dbff5048c4d29de170e4694d1
- touched files: README.md, pyproject.toml, native launch and helper sources, desktop and workflow modules, hook startup, packaging, native fixtures and tests in the 4945976d..3ccf23f9 range.
- tests run: Local checks, full suite, temporary runtime, package verification, installed module tests, AppKit controls, offline vendor engine, role and alias tests, DOM and WebKit fixtures.
- blocked risks: A removable-volume permission blocked real update acceptance in Applications. The vendor window, team tab, active profile indicator and a live external reply in that window remain unverified after the update.
- closure state: CLOSED
- resume from here: CLOSED

## Verification

- Local collection found 5,309 tests. The full Python 3.12 run passed
  all 5,309 with 1,274 subtests and no skips. One deprecation warning
  came from Pillow in the existing logo test. Test groups overlap.
- The additional core, stability and web targets passed 640, 27 and 620 tests
  respectively. The temporary runtime reported OK for status, health,
  account listing and mode. No live configuration was used.
- The local build, manifest verification and isolated smoke each returned
  OK. Signatures of the WBP launcher and helper verified. All 293 installed
  files matched the candidate by name, mode and bytes. The saved 0.7.0
  application contained 284 files. The bundle contained no deployment files.
- The installed Python payload supplied all 108 loaded project modules
  for 58 passing tests. A wheel and source distribution included the
  desktop Python modules, team HTML and skill. Those archives are separate
  from the local macOS application.
- Manual clicks in a native test window covered the three modes, participant
  roles, a blank and a filled custom instruction, refresh, revalidation,
  launch and settings. The fixture recorded 11 requests. Four launches
  and the settings action deliberately stopped at the test boundary.
- The installed thread panel passed 456 isolated DOM cases. In a separate
  WebKit test window, clicks exercised four participants, the nine built-in
  choices, restoring the configured role, three modes and three sequences.
  The fixture counted 23 unsent drafts. No chat or API received them.
- Synthetic routing covered 819 configurations of one to three external
  participants, 16,506 name checks and 2,358 simulated replies. The
  duplicate and ambiguous cases prevented a further 2,358 and 477 calls.
- Two opt-in tests ran against the signed app-server with disposable
  directories and no external network. The actual engine reported no
  account in the empty fixture. The controller refused to admit the update,
  kept the previous approval and configuration, and did not open a window.
  The signed engine loaded the WBP skill and exposed the four MCP tools.
  An additional ephemeral thread checked 26 names and nine step roles,
  blocked 12 non-API or unknown recipients and three repeats. Its 35
  replies came from a substituted provider transport.

## Live observations

Before the upgrade, an authorized preview launch opened a signed vendor
child from the WBP button. Its private window lock, socket and signed engine
processes were observed. The vendor installation changed from 26.1209.22210
to 26.1209.32027. The owned process exited and the previous launch no
longer authorized a window. The separate profile binding remained intact.
Read-only inspection returned
`OFFICIAL_CODEX_VERSION_DRIFT_REPROOF_REQUIRED`.
In Applications, WBP subsequently stopped on the macOS disk access
request. The open action was disabled and refreshing did not start a
second waiting controller. No live update acceptance or message delivery
is inferred from the simulated or engine checks.

## Artifacts

The local installation, rollback copy, verification receipts, illustrated
operator note and fixture renders live outside the repository. The opt-in
probe is `tests/native/SignedCodex.py`. The control and protocol fixtures
are under `tests/native` and the Python tests.

## Git

- branch: codex/current-codex-desktop-compat
- commit: f8c33a14 packaged source and 3ccf23f9 opt-in signed engine tests
- pushed: Remote evidence is the branch tip containing this record and the implementation commits in draft PR 162.

## Scope Check

The application replacement covered only WBP. No application clone, upstream patch,
owner sign-in migration, access setting change or project trust decision
was performed. The same macOS user still runs both profiles. No OS-level
separation or cross-machine portability is claimed.

## Notes

Automatic desktop control could not uniquely target two instances with
the same bundle identifier. Tests used dedicated fixtures instead of
selecting the ordinary client.
