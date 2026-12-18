<!-- SPDX-FileCopyrightText: 2026 Kirill Ponomarev -->
<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->

# Local 0.6.1 command and recipient checks

## Goal and result

The local macOS release resolves an address inside Custom, shows the
recipient and role, and sends the selected task through the existing
workspace. This record covers the command contract, component tests,
local packaging and the observed engine deliveries. It excludes physical
acceptance of the installed windows and publication.

## Contour Capsule

- goal: Keep roles, names, context and command actions bound to the operator's selected participants.
- branch: codex/current-codex-desktop-compat
- head: 70d34f84c6b19cb84fd1c191bf2a5dc7d8a29943
- touched files: Command contracts and registry, Custom AppKit sources, desktop panel script, profiles and workspace integration, packaging, README and tests.
- tests run: Required command parser and migration, isolated AppKit controls and Node launcher, native and API workspace tests, build, verification, smoke, installation and live arithmetic handoff.
- blocked risks: Desktop and browser access prevented physical verification. The live scope contained one dedicated free profile and one external provider. Other connections had isolated tests only.
- closure state: CLOSED
- resume from here: CLOSED

## Verification

The CLI parser accepted 53 concrete variants of the required commands.
Their declared effects covered 15 reads, 32 mutations, four probes and
two repairs. This was a syntax and classification check. Migration and
alias tests used disposable files. A dry run left the original bytes and
directory unchanged. Ambiguous legacy names failed without selecting a
participant.

Nine of eleven initial routing examples missed their intended result.
All eleven passed after repair. The final resolver compiled from the
installed sources passed 2,689 cases. Of these, 1,814 used the local
participant labels and two available model IDs. The other 875 used
synthetic teams or model IDs. The matrix included 340 expected stops.
No test in that matrix called a provider. The controls separately
checked recipient selection, address insertion, model changes, drafts
and explicit approval for multi-recipient requests.

An in-process test target exercised the AppKit views with synthetic
state at two window sizes. It observed 183 enabled button and selector
identifiers. The exercised set matched the observed set. It performed
389 button or combo actions and 666 centre hit tests including popup
selections. Confirmation decisions and system panels were fixtures.
The native target emitted 80 direct sends, including all ten role
choices for each of four participants. Workspace replay with substituted
transport boundaries verified the recipient, role, content and rejection
of a duplicate request. The test target was excluded from the helper.

An offline launcher fixture emitted 180 selections across three launch
modes and three team sizes. Every selection opened a matching synthetic
workspace. Eighteen blank custom instructions blocked submission and
focused the first missing visible instruction. Duplicate clicks produced
one launch request.

The 0.6.0 full baseline passed 5,264 tests with two environment skips.
The package continuity test passed separately using a Tk-capable runtime.
The remaining local layout probe lacked the Playwright dependency.
The 0.6.1 targeted run passed 573 tests and 214 subtests. Collection
found 5,267 tests. These suites overlap.

## Delivery and rollback

Local 0.6.1 build, package verification and isolated smoke returned
successful command packets. The smoke rejected an unauthorized POST
with HTTP 401. The sandboxed helper passed signature verification.
All 276 installed files matched the built package. The 237 packaged
source and documentation files matched the recorded code commit.
All 276 files of the previous 0.6.0 application were preserved. Only
the idle local panel server was restarted. No user window was closed.

The installed backend used the signed engine with the pinned separate
free profile and its own temporary test history. DeepSeek Flash answered
527. Codex used two earlier messages and returned 1,581. The primary
orchestrator read four earlier messages and prepared the brief. The
provider and final reviewer each returned 1,592. All five dispatch
references were distinct. Reconnecting retained the thread and roles.
The same profile binding was verified again after the test.

The preceding 0.6.0 candidate also passed a four-turn alternating check,
a handoff on a second profile model and a four-role checked sequence.
In a disposable project a failing test reproduced the original bug.
Syntax, unittest and pytest passed on the proposed copy. Applying
and undoing the edit restored the original file digest.

Rollback uses the saved 0.6.0 application and the existing deployment.
The app update left the account and provider configuration in place.
No main desktop instance, main login, copied credentials or cross-profile
history was used for this verification.
