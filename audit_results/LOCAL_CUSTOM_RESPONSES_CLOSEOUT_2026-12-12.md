<!-- SPDX-FileCopyrightText: 2026 Kirill Ponomarev -->
<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->

# WBP 0.4.5 local Custom response handling

## Goal and result

The local macOS release lets a native participant wait for a long API
response, stop waiting and submit a new task. The transport makes no
automatic retry. The workflow now rejects an unfinished or oversized
reply before sending it to the next participant. The installed client
completed one real delegation with the dedicated account.

## Contour Capsule

- goal: Support long native API replies and stop interrupted handoffs without a partial delivery or a repeated charge initiated by WBP.
- branch: codex/current-codex-desktop-compat
- head: 6ceff4057b4512a88f5f4b8b7a3efe497c6c927e supplied the installed package.
- touched files: HTTPS client, transport adapter, native turn and provider bindings, history, workflow runner and control, context help, package version, tests and README.
- tests run: Native, loopback, transport, core, stability, packaging and web selections, private HTTPS fixture, installed panel and native controls, live provider handoff.
- blocked risks: No regular desktop launch, unbound sign-in, silent paid retry, automatic provider substitution or sharing partial replies. Cancelling an already sent request cannot revoke provider charges.
- closure state: CLOSED
- resume from here: CLOSED

## Verification

- A controlled delay reproduced the old five-second response failure.
  A second reproduction showed a valid Unicode response being cut after
  32,768 characters. The native worker now has a 120-second response
  budget. Checks outside a native turn retain their existing policy.
- Nine loopback TLS requests covered a delayed header, delayed body, long
  chunked JSON, two cancellations, a deadline, an HTTP error, a rejected
  redirect and recovery. No duplicate call or remaining watcher was observed.
- Through the native controls with a local test endpoint, both delayed
  replies arrived. Stop interrupted both pending operations. The next
  independent request succeeded. All 1,700 repeated fragments of a
  39,135-character reply survived reopening the conversation, viewing
  source and showing delivery details. An oversized history blocked the
  request before dispatch. Oversized and provider-interrupted replies
  were withheld. The fresh submission after both errors succeeded.
- On the installed build, 52 panel checks and 63 launch and role checks
  passed. The nine tested viewports had no horizontal overflow. Fifteen
  new browser contexts verified readiness and both refresh actions with
  zero dispatches or page errors. The local mean was 0.515 seconds and
  maximum was 0.645 seconds. Ten offline Original rehearsal checks passed.
- A natural-language prompt in the installed native client produced an
  orchestrator brief, a live DeepSeek Flash reply and a matching final
  Codex response. The invented word appeared first in the external reply.
  Both answers contained the correct product. One live delivery was
  confirmed without substitution or fallback. Only the test conversation
  was archived. The installed launcher reused the same native process.
- Desktop tests passed 262, loopback 25, core 640, Custom stability 27,
  packaging 14 and web E2E 619 with one image-library deprecation warning.
  Both environment skips passed separately under Python 3.12. The check
  target collected 5,226 tests. These selections overlap.

## Scope and artifacts

The installed package, private archive and release manifest matched.
All 270 packaged source and asset files matched the Git tree. The prior
bundle and original recovery copy retained their verified digests.
The saved sign-in file metadata matched its recorded baseline. No live
change to another account, additional provider or alternate CLI was
part of this result. The ordinary desktop was left untouched.

The local guide, examples, presentation, synthetic fixtures, private
outputs and rollback copies stay outside Git. This verification covers
the local installation only.
