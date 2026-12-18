<!-- SPDX-FileCopyrightText: 2026 Kirill Ponomarev -->
<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->

# WBP 0.8.6 local provider catalogue candidate

## Goal

List text models across the pages of a Qwen catalogue. Retain the selected
model, region, workspace and role through a native save and a delegated
task. Verify this in disposable WBP fixtures without a live account.

## Result

The previous package accepted only the first page of the sample catalogue,
offered an audio-only model and suggested an obsolete Pro ID. The staged
package read both pages of the same sample, filtered the incompatible
entry and offered the corrected DeepSeek ID. An incomplete page produces
a visible error and no partial list. Manual model entry remains available.
A catalogue result describes models. It cannot confirm inference access.

- status: Local candidate built, staged and verified offline.
- final verdict: The catalogue and simulated dispatch checks passed.
- closure state: CLOSED

## Contour Capsule

- goal: Verify bounded text catalogue discovery and participant selection in WBP 0.8.6.
- branch: codex/current-codex-desktop-compat
- head: c6cf0067fa310ccbadeb7e7cfedd2f2c785daec1
- touched files: README.md, wild_boar_proxy/custom_providers.py, wild_boar_proxy/custom_workspace.py, wild_boar_proxy/packaging.py, tests/test_custom_providers.py and this record.
- tests run: make check, make test-full, focused and partitioned suites, packaged imports, catalogue page boundaries, signed engine probes, native fixture and restore rehearsal.
- blocked risks: A pending folder choice on the installed launcher prevented replacement. No real desktop conversation, live provider response or post-update account acceptance is claimed.
- closure state: CLOSED
- resume from here: CLOSED

## Verification

- Python 3.12 collected and passed 5,323 tests and passed 1,303 subtests.
  The logo test reported one existing Pillow deprecation warning. The
  focused run passed 126 tests. Core, stability and web runs passed 640,
  27 and 620 tests respectively. Four isolated smoke commands returned
  successful JSON packets.
- The package passed 89 launcher, 85 provider and 8 signed-engine checks.
  The build, installed predecessor and staged copy were checked separately.
  All 260 module files in the staged payload matched their sources.
  A temporary restoration of both versions verified 294 files per bundle,
  launcher and helper integrity and an isolated smoke command on each.
- The staged parser accepted 145 valid boundary cases and rejected 43
  oversized cases. A timeout, bad HTTP status and wrong page number were
  simulated on each of 20 pages. All 60 stopped at the affected page.
  All 1,888 simulated reads used the configured endpoint and fixed filters.
  Tests also covered a 373-model catalogue, changing totals and time limits.
- Native controls in a disposable WBP fixture reproduced a failed lookup
  and a repeated page before a valid two-page selection. Saving and reopening
  retained the selected DeepSeek, Qwen and Mistral models. Configuration
  triggered zero chat requests. Two simulated launches verified all six
  deliveries and rejected six unresolved or primary addresses.
- Three separate signed-engine threads with simulated model responses
  exercised approval, decline and cancellation of a middle step. A separate
  follow-up retained the saved reviewer role after a one-step change.
  Only the eight accepted tasks reached the simulated providers.
- The panel resource served to the isolated client matched the package.
  A disposable WebKit host exercised four recipients, nine roles, three
  modes and three chains. Its editor accepted 16 drafts, rejected one
  and sent zero. A disabled editor showed the manual copy instruction.
  The isolated DOM ran 456 cases. The signed engine exercised 26 address
  forms, nine role overrides and 12 rejected addresses. An offline matrix
  checked 819 combinations and 16,506 name lookups.

## Artifacts

The local specification, packages, test fixtures and receipts remain
outside Git. Repeatable parser checks are in tests/test_custom_providers.py.

## Git

- branch: codex/current-codex-desktop-compat
- commit: c6cf0067
- pushed: The publication target for this implementation and record is the topic branch of draft PR 162.

## Scope Check

The installed 0.8.5 launcher and its folder choice remained in place.
No provider credentials, personal paths, production history or private
receipts are in the change. The vendor application and updater were
unchanged. The fixtures used simulated external replies and a substitute
desktop opener. They do not establish host panel support or live access.

## Notes

- blockers encountered: The installed launcher was waiting for an owner decision about its deployment folder.
- resume from here: CLOSED
