<!-- SPDX-FileCopyrightText: 2026 Kirill Ponomarev -->
<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->

# WBP 0.8.5 local launcher recovery and update checks

## Goal

Recover from a stalled first status, keep the selected roles during an
update check and return to the launcher when a verified window exits.
Keep CLI-only participants out of the signed client's joint mode.
Exercise these changes independently of a live desktop login.

## Result

WBP bounds its initial binding read and releases its own new status-only
worker on timeout. A macOS folder picker accepts the original WBP location
after checking the deployment again. Confirmation requests status only.
Cancellation keeps opening disabled.

The tracked application now outlives its notification registrations.
A short follow-up check handles a delayed replacement of the vendor
application after exit. Only a fresh controller status can reflect the
changed version. Accepting a version and opening its window are distinct
actions. An external relaunch is outside WBP ownership.

Settings and the API-only workspace now identify their actual target.
Closing a verified helper refreshes the launcher. An empty message field
accepts a click on its hint even when a role field was being edited.

Kimi or Qwen over CLI can still appear in a standalone team. A joint
session in the first-party client requires API connections. Incompatible
combinations now show how to change the setting. The controller checks
the transport on every launch, including after update verification.

This record closes the local controls, installation and offline
verification. Live post-update acceptance remains unverified.

## Contour Capsule

- goal: Verify bounded startup, the separate update decision, window exit, the return from settings and mode-specific team readiness on macOS.
- branch: codex/current-codex-desktop-compat
- head: 5e080d1474c373a075c03d6d59c948aa2ee4817d
- touched files: README.md, WBP launcher, helper, release and packaging code, native Swift controls and signed engine probes in 19e553a1..5e080d14.
- tests run: Python 3.12 full suite, core, stability, web, installed modules, signed app-server tests, synthetic routing, native AppKit interaction and local package checks.
- blocked risks: The installed app stopped at its first profile binding read. A real update approval, foreground badge, live thread panel and routed reply in the updated client remain unverified.
- closure state: CLOSED
- resume from here: CLOSED

## Verification

- The full suite passed 5,313 tests plus 1,282 subtests with one warning.
  Three additional regression tests were added afterward. A fresh
  collection contained exactly the original set and these three. All
  three passed on the same Python 3.12 runtime, with three subtests.
  The separate core, stability and web targets passed
  640, 27 and 620 tests. These suites overlap. The warning came from an
  existing image transparency test. Smoke packets for status, health,
  account listing and mode reported OK in a temporary environment.
- Package creation, verification and isolated smoke checks returned OK.
  The installed application matched all 294 files of the verified bundle
  by path, mode and bytes. All 260 packaged project source and resource
  files matched their checkout counterparts. The 294-file 0.8.4 rollback
  matched the earlier receipt. WBP and its helper have local signatures.
  The saved 0.8.4 bundle and 0.8.5 release were each restored under a
  temporary Applications directory. All files matched before and after
  the isolated workflow smoke of each copy. Neither the installed app nor
  its saved predecessor changed during this rehearsal.
- The installed payload passed 86 controls, desktop and workspace tests,
  plus 78 provider, profile, client, project, model and compatibility
  tests. Eight additional opt-in checks used the installed signed engine
  with disposable directories. These covered the empty-login rejection,
  skill and tool discovery, thread metadata and four approval decisions
  in an actual turn protocol. Model choices and provider replies were
  scripted. Only explicit acceptance dispatched to a fixture.
- Two of these checks each exercised three turns in the same ephemeral
  thread. The signed engine presented separate approval requests for
  steps addressed to three participants. The scripted refusal on step two
  caused no provider call for that step. A separate direct request used
  the original role, and the final roster query made no external call.
  The transport assertions excluded the private marker, other tasks and
  earlier replies from all outbound test messages.
- Three additional admission checks ran against the installed package and
  the checkout. The first accepted three consecutive synthetic builds,
  including a higher build number for the same version. Each required
  fresh approval and preserved the preceding decision. A failure during
  the final inspection restored the previous approval bytes. A second
  replacement during the model check blocked the attempt before a write.
  Both failures preserved the configuration and consumed the request.
- In an isolated 0.8.4 launcher fixture, clicking the update button twice against
  the installed signed engine with an empty test profile produced two
  `WBP_DESKTOP_UPDATE_BLOCKED` results. No window opened and the fixture
  retained its original settings and approval. The test did not use any
  signed-in profile.
- A separate 0.8.5 native test redirected the target identity to a signed
  empty test window and simulated version changes. Four exits covered
  replacement at exit, replacement after 5 or 35 seconds, and no change.
  The delayed 35-second case exceeded the observation period. Clicking the
  stale open action returned `WBP_DESKTOP_CHECK_REQUIRED`, requested status
  and surfaced the new version without opening a window. All three checks
  required a separate open. The edited DIP instruction survived. Four
  explicit opens succeeded, one focus returned to the tracked child and
  a quit request while it was active showed the expected warning.
- The test window remained in the background. WBP showed no active
  profile name in that state. A separate harness simulated foreground
  status and checked the native menu button's title, target and action.
  The profile name cleared on exit. Visibility and a click on the real
  foreground badge remain unverified.
- In a native fixture with a CLI participant, clicking the update button
  verified only the version. The joint open button remained disabled.
  The keyboard shortcut sent no open request. The two independent modes
  sent the correct participant sets. The installed controller returned
  `WBP_DESKTOP_API_ONLY` for CLI and mixed transports and permitted the
  simulated API team. No provider or CLI program ran in these checks.
- The earlier 0.8.2 fixture had reproduced a crash twice when releasing
  the observed application. Both traces ended in observation removal.
  The corrected 0.8.3 and 0.8.4 fixtures each completed three exits without
  a crash. The 0.8.5 fixture completed four. The WBP defect is independent
  of the vendor relaunch.
- The 0.8.4 local folder fixtures exercised both cancellation and confirmation.
  The confirmation and a later application activation yielded only status
  commands. A system alias of a temporary directory left confirmation
  unavailable. A canonical local demo directory enabled it. The real
  picker also enabled it for the declared external location.
- The 0.8.4 native helper tests covered settings in three modes, participant editing,
  picker validation and role retention while returning to the launcher.
  The controller observed the changed roster after the settings window
  closed. The API-only fixture tested message input, completion, history
  and role controls with a simulated transport.
- A 0.8.5 native test window connected the installed launcher code to the
  signed offline app-server in disposable homes. The test selected all
  ten entries in each of four menus, including the blank role and custom
  instruction. The engine's team record matched the 40 choices. The
  harness issued 30 named requests and checked recipient, role, model
  and instruction at the simulated provider boundary. Thirty requests
  with unknown or primary recipients did not reach that boundary.
  The empty instruction warning prevented submission. Mixed-language
  input was checked by pasting text after a typing tool omitted Latin
  letters. The test substituted the desktop launch and provider replies.
- The packaged skill listed 27 command names. Its nine predefined step
  roles matched the panel. The panel passed 456 isolated DOM cases without
  sending a message. The signed engine fixture checked 26 recipient forms
  and nine step roles. Offline routing exercised 819 combinations of one to
  three providers and 16,506 name checks. The simulated transport returned
  2,358 replies and suppressed 2,358 repeats and 477 ambiguous requests.

## Deployment observations

Correction to the 0.8.0 record. The removable-volume switch was already
enabled in System Settings. An earlier permission request was associated
with a preview. Neither observation establishes why reading the binding
stalled in the installed app.

Both installed WBP 0.8.4 and 0.8.5 reached the binding stage on their
first check and a manual retry. Each attempt timed out after 30 seconds.
In 0.8.5, samples of both WBP controllers during that stage showed a
pending file open. The open action stayed disabled. No initial worker
remained after timeout. The owner-facing folder picker
identified the configured WBP deployment. It was left unconfirmed.
The main application, logins, trust decisions and macOS privacy settings
were left unchanged. No live update acceptance or paid response is
inferred from the fixtures. The two profiles share one macOS user.

## Artifacts

The private installation receipts, previous application, scoped QA
results, operator note and test fixtures are outside the repository.
The repeatable controls and signed-engine probes are in `tests/native`
and the desktop admission and native launcher test modules.

## Git

- branch: codex/current-codex-desktop-compat
- commit: 789e685a, 68cc0260, 8ab5ff8f, 8f58d466, 6b555dfc, cdc34eee, 26003c03, e5ff4e2e and 5e080d14
- pushed: The remote evidence is the topic branch containing this record and its implementation in draft PR 162.

## Scope Check

The application replacement covered only WBP. No primary profile data,
private approval records, service keys, raw logs or personal locations
are in the changes. No change was made to the vendor client or its
updater. No distribution signing or clean-machine claim is included.
