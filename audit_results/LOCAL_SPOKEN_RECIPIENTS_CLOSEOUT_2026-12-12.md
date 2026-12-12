<!-- SPDX-FileCopyrightText: 2026 Kirill Ponomarev -->
<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->

# Local 0.6.2 conversational recipient checks

## Goal and result

The Custom client must distinguish the person being addressed from the
subject of a question. It now resolves common requests, an address on its
own first line and a name separated by a period or dash. A name without
a task cannot start a call. A leading name that may instead be a subject
preserves the original question. If the selected recipient differs, the
client asks for confirmation with Cancel as the default. This record
covers the local recipient change, its tests and delivery.

## Contour Capsule

- goal: Keep conversational names, role selections and handoffs bound to the intended participant.
- branch: codex/current-codex-desktop-compat
- head: a44de598a56f7e3a824965ccf206f0bec84dddcd
- touched files: README.md, tests/native/CustomControls.swift, tests/test_custom_swift.py, wild_boar_proxy/CodexCustom.swift, wild_boar_proxy/CustomChat.swift and wild_boar_proxy/packaging.py.
- tests run: Native resolver, AppKit fixture, launcher selections, role dispatch replay, targeted and full tests, build, verification, isolated smoke and installed engine checks.
- blocked risks: Separate browser and desktop policies prevented physical window acceptance. Live provider evidence is limited to one dedicated free profile and one configured external API.
- closure state: CLOSED
- resume from here: CLOSED

## Verification

A 45-phrase comparison against the previous client exposed misdirected
requests and addresses without a task. The two fixtures used the same
two actors and no network. The installed resolver passed 6,785 cases.
There were 4,745 direct decisions, 284 handoffs, 20 literal messages and
1,736 expected stops. Of these, 4,262 used the active participant labels
and two available models. The other 2,523 used synthetic teams or
models. Tests covered alias collisions, inactive participants, inactive
model names, legacy slot labels, inflections and abbreviated names.
No prompts from the matrix were submitted to a provider.

An isolated AppKit fixture exercised all 183 button and selector IDs
that it observed enabled. The installed Swift sources compiled with
test-only dependencies produced 394 button and combo actions
and 673 centre hit tests including popup menus. The fixture
provided 23 confirmation decisions. Its 80 sends included
each role option and a second set of addressing variants across four
actors. The workspace checked role, recipient, reply and replay
rejection with substituted transports. Key replacement and switching
profiles used synthetic values and disposable test state only.

The offline launcher and AppKit integration verified 180 role and mode
selections through the rendered reply. Eighteen empty instructions
blocked launch. Ten simulated panel status checks covered delayed or
failed replies, restart and recovery. Each of the 27 chat commands was
exercised via both submission paths in three modes. There were 160
successful invocations and two expected restrictions for model choice
when only external participants were enabled.

The focused suite passed 573 tests and 214 subtests. The full
repeat passed 5,265 tests and 1,178 subtests with two environment skips.
The counts overlap. A preliminary full run had 47 failures, including
working directory lookup errors and two lifecycle checks. All 47 passed
on an isolated rerun before the complete repeat on the same sources.
The underlying environmental cause was not established.
The packaged continuity test then passed separately with Python 3.12
and Tk. The layout probe for the web design lacked Playwright locally.
One Pillow deprecation warning was unrelated to these changes.

## Delivery and rollback

Local build, verification and isolated smoke returned successful packets.
The native helper passed signature verification. All 276 installed files
matched the package and all 271 application resources matched the Git
objects for the code revision above. The full previous application was
preserved for rollback. The update restarted only the idle WBP server,
without opening a browser or closing a user window.

A temporary empty ledger and the bound dedicated profile were used for
a three-turn arithmetic check. No real project files were attached. A
cross-tab direct request reached DeepSeek Flash and returned DIP 299.
The next request named the primary participant from the API tab. The
selected Codex model used the two prior messages and returned Codex 897.
For the last turn it read four prior messages, prepared a brief, received
908 from DeepSeek and returned 908 after review. The five deliveries had
distinct dispatch references. The thread and role assignments matched
after reconnect. The profile binding still passed verification.

The live run exercised the installed backend. Browser approval for the
panel and native access to the visible client were separate requirements
and were outside this evidence.
This verification left the main desktop and its authentication alone.
It did not move account files, keys, logs or chat history between profiles.
Local installation and remote publication are separate operations.
