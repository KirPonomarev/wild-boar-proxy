<!-- SPDX-FileCopyrightText: 2026 Kirill Ponomarev -->
<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->

# Wild Boar Proxy

Wild Boar Proxy is an experimental companion control app for Codex.

The broader control surface in this repo spans account lifecycle, launch
configuration, runtime modes, diagnostics, and recovery. The current first
useful release claim is narrower; see `First useful release claim matrix`
below.

It does not modify Codex, replace the Codex client, or provide shared account
access for other users.
It is intended for a user's own accounts and local runtime environment, not for
account sharing, rule circumvention, or unauthorized access.

The current runtime implementation is built on top of `CLIProxyAPI`.

The project does not replace the proxy engine. It owns the control layer:

- runtime modes (`stable` and `managed`)
- account lifecycle policy
- onboarding orchestration
- truthful status and diagnostics
- rollout safety and recovery

## Current status

The Python package is version **0.2.1**. The separate local macOS workflow
candidate is **0.9.45**. Its [desktop instructions](#local-desktop-build-and-rollback)
cover launching, choosing recipients, using roles and rolling back.

This is an experimental project in active development. The codebase includes:

**Working (INTEGRATION_PROVEN):**
- Web lifecycle: local loopback start/status/stop/open
- Baseline CI: make check + test-core + test-custom-stability + test-web-e2e
- Canonical actor registry with actor, slot binding, dynamic role assignment,
  permission, and session revisions
- Primary ChatGPT lane and named external actors. The local Custom client
  supports up to three external participants.
- DeepSeek, Kimi, GLM, and Qwen API transport adapters with credential
  provenance, request identity, typed errors, and no silent fallback
- Qwen and Kimi one-shot CLI production adapters with isolated homes,
  scrubbed environments, bounded output, cancellation, and fail-closed
  admission; managed standalone releases bind both the launcher SHA-256 and
  the complete read-only bundle-tree digest
- Registry-bound sequential workflows with fresh/continue/fork context,
  independent receipts, one-dispatch-per-step, and repository lease fencing
- Local web workflow control with loopback/token/origin/CSRF/rate-limit
  ingress, controlled/live separation, bounded browser intent, history, and
  responsive workflow UI
- Security/reliability matrix covering drift, provider failures, redaction,
  writer contention, restart recovery, and protected-surface guards
- Strict final assurance schemas; generic `ok=true` evidence cannot close a
  physical acceptance gate

**Contract-validated without a live-provider claim:**
- Account pool failover (typed failure → exactly-one replacement)
- Capability registry with intelligence-level mapping
- Controlled multi-actor API workflow combinations and visible cross-step
  context delivery
- Release E2E contract (requires exact candidate and LiveReceipts for final
  physical acceptance)
- Desktop pilot contract (requires clean machine)
- Native voice parity (requires physical observation)

**Not yet live-verified:**
- DeepSeek, Kimi, GLM, and Qwen API receipts on the final exact candidate
- API/API and API/CLI workflow receipts on the final exact candidate
- CLI/CLI workflow receipt when two real isolated CLI logins are available
- Exact provider model discovery and real output digests
- Cross-provider fallback remains OFF; no live evidence may silently enable it

**Waiting for operator:**
- Explicit live-dispatch authorization plus DeepSeek, Kimi, GLM, and Qwen API
  credentials through project-native owner environment/Keychain surfaces
- Dedicated isolated Qwen and Kimi CLI logins for CLI/CLI proof; a host must
  install checksum-verified bundles, while server-owned bundle admission does
  not create or authorize credentials
- Physical E2E with dedicated accounts
- Native voice physical observation
- Clean-machine desktop install

The implemented product currently provides:

- local loopback WBP web server with start/status/stop/open operator flow
- canonical multi-actor registry, dynamic role metadata, permissions, aliases,
  and revision-bound sessions
- DeepSeek, Kimi, GLM, and Qwen API lanes with credential provenance
- isolated Qwen and Kimi one-shot CLI adapters behind explicit admission
- named primary/external thread context with fresh/continue/fork delivery
- sequential registry-bound workflows and local web workflow controls
- persistent Custom profile with Codex update compatibility
- baseline core CI (check + test-core + test-custom-stability + test-web-e2e)
- release CI (web E2E + package smoke + artifact privacy verification)

The repository does not claim final live readiness while the required live
provider and CLI receipts are pending. Controlled or synthetic evidence proves
contract behavior only and cannot substitute for real credentials, dispatches,
responses, or provider outputs.

The repository does not store master plans, roadmaps, or next-contour queues.
Active planning lives outside the repo in the current task thread, handoff, or
issue tracker.

Repository truth is limited to canon, contracts, implementation, tests, and
completed evidence.

## Local development quick start

### Local desktop build and rollback

**0.9.45 · Graphite Compact for macOS.** The Apple Silicon DMG targets
macOS 14.0 for both WBP interfaces. This is a compilation target.
The separately installed official Codex client has its own requirements.
Keep an existing approved
deployment on its original separate profile. On a clean test Mac the new
native setup flow can provision separate personal profiles. The official
client supplies its interface, model selector, reasoning controls, project
tools, conversations and account limits. WBP owns the launcher, connection
settings and team tools. The desktop and the primary app share one vendor
installation. The profile separation runs under the same macOS user and
provides no OS-level isolation from other files or applications.

The separate desktop profile can keep a native
[service tier preference](https://learn.chatgpt.com/docs/config-file/config-reference)
of `service_tier = "fast"`. WBP never requests this setting on its own. The
official client and account determine availability. API-only windows set
the native choice aside and restore the original lines on normal close.
Unsupported speed settings stop launch without rewriting the profile.
The profile checks use local fixtures. The native launcher declares why
Custom uses the microphone. When you select **Диктовать**, macOS may ask
for microphone access under Wild Boar Proxy. You control that decision.
Verify both transcription and Fast in an eligible profile before relying on them.

The launch readiness, selected profile and roster come from the local controller.
The 1180 × 620 launcher and settings window support 976 × 560. When the
controller can read the roster but cannot verify the profile, you can still
inspect settings, choose roles and check diagnostics. Launch remains blocked.
A fresh check can reset local choices after the profile or team changes.
If the signed client and pinned login still match, a rejected personal launch
configuration can be repaired from **Восстановить профиль** with Custom closed.
WBP backs up the old configuration inside that profile before restoring the
enrollment settings. Choices stored in that configuration can be set again
in Codex. The repair leaves the account, chats and provider keys in place.

On a new Mac, the first status check distinguishes missing Python, a
missing or unverified client, an offline deployment and a missing profile
binding. When the client is missing, **Скачать Codex** opens the
[official OpenAI download page](https://chatgpt.com/download/) in your default
browser. Install ChatGPT for macOS in Applications and click **Обновить** in
WBP. **Диагностика** explains other setup issues. A status check creates no
account and grants no API access. When you start the first profile sign-in,
WBP creates any missing local settings folders in your home directory.

On a clean Mac with a supported signed client, select **Войти в отдельный
профиль**. Enter a local name and press **Получить код**. Click the OpenAI
link beside the code. WBP asks macOS for a private browser session.
Check the account on the website, then enter the code shown in WBP.
You can also copy the link from its menu and open it in a private window
yourself. If private browsing is unavailable or you close it, you can copy the
address or explicitly open it in your default browser. Review the masked
account, workspace suffix, plan and available model count in WBP. Cancel
if anything looks wrong. WBP checks these using a dedicated Codex home.
It does not search for an existing login. **Сохранить профиль** only
selects the profile. Press **Открыть Codex Custom** separately.

The login flow relies on [device code authentication](https://learn.chatgpt.com/docs/app-server)
and the [workspace binding in Codex](https://github.com/openai/codex/blob/main/codex-rs/app-server-protocol/src/protocol/v2/account.rs).
The latter is an opt-in field. WBP stops if the client omits the workspace,
reports an unknown plan or returns no usable model.

External API permission starts off. To change it later, close Custom and
click the profile name in WBP. Allowing API connections does not send
a prompt. Setting up a provider and using its models can incur charges.
Local state lives under the current user's Application Support folder.
Existing deployments keep their original authorization requirements.
The web panel cannot create or activate a personal installation.

On personal installations, finish any request, save the draft and close
Custom before choosing the profile name → **Профили…**. Select **Добавить
профиль** for another reviewed sign-in or **Переключить** to return to a
saved profile. The local number distinguishes equal names. The launcher
reloads the selected profile in a new controller and starts in **Только
Codex**. Check the name, mode and roles before opening Custom. Approval
of external API use, provider settings and statistics stay with each
profile. The choice never launches a chat. Existing developer deployments
keep their original profile binding and have no personal profile picker.

On a personal installation, close Custom before choosing the profile name
→ **Выйти из аккаунта…**. Check the profile number and name in the confirmation.
WBP requests [account/logout](https://learn.chatgpt.com/docs/app-server)
in that profile and verifies the signed-out state again with a fresh process.
Sign-out preserves the local history, team, settings and provider keys.
WBP disables external calls for that profile. A missing or changed sign-in
requires **Завершить выход** first. An account mismatch or an unverified
installation stops the operation. Do not copy login files to resolve it.

Select **Войти снова** to confirm the same user and workspace with a new
device login. Review the current plan and model count. API permission
starts unchecked again. A different user needs **Добавить профиль**.
No chat is opened by any account-management action.

When the local controller disconnects before launch, WBP hides the roles
and disables launch. Click **Обновить**. The open panel can restore your
unsent role instructions after it verifies the same profile, team and
permissions. DeepSeek keeps separate choices for **Codex + API** and
**Только API**. Reconnecting never resends a launch request. The draft
exists only in that panel's memory. Switching profiles, changing the team
or closing WBP discards it. Replacing an active key invalidates the draft
even when the displayed participant name and readiness stay the same.
This applies only to the role fields in WBP.

To erase a signed-out profile, click its name and choose **Удалить локальный
профиль…**. Check the number and confirm only after saving any work you need
outside the profile folder. This permanently deletes the entire local WBP
profile folder, including its conversations, API keys and any files stored
inside. External projects and the provider account remain in place. After
removal, choose another profile explicitly or start a new sign-in. If the
erase was interrupted, **Завершить удаление** asks for confirmation again.

This flow was tested with simulated login responses and an isolated
AppKit window. Live first launch and restart still need independent
verification. WBP permits one initial launch into an empty window folder.
If the client fails to record that launch or the sign-in changes, further
launches stop. Keep the profile intact for diagnosis.

While the verified desktop is running, choose a role and press **Применить**.
This changes the defaults used by subsequent WBP team calls in that window.
Codex receives its updated instruction when it asks for the team. The current
turn and explicit per-request roles keep their own instructions. During an
active WBP call, wait for the answer and retry. This action opens no window
and sends no model request.

Selecting a different mode prepares the next launch in this panel. **Вернуть**
shows the running mode again. **Перейти в Codex Custom** still brings the
existing window forward when macOS allows activation. Before activating the
desktop, WBP checks its controller parent, process ID, start time, application
identity and executable. A window that stays in the background gets a retry
hint. The launcher never chooses another window by bundle ID.
To use the prepared mode, save your work and quit
only the dedicated client identified by the WBP menu-bar label. Keep WBP open,
check the selected roles and launch again.

**Настройки** and the profile button can open a viewer alongside the desktop.
Use it to check participants, names, profiles and the catalog or adjust the
response graph. To change the team, credentials or active profile, close the
viewer and the dedicated client, then reopen settings.

If the disk was disconnected during a session, reconnect it, close the
dedicated client and restart WBP. **Восстановить** appears only for a
recognized interrupted session. After confirmation WBP verifies the inactive
dedicated profile, signed application and pinned workspace again. In API-only
mode it also checks the picker catalog. For a team session it checks that the
previous controller and socket are gone, then preserves the original config
and any matching temporary WBP skill under the profile's private
`runtime/wbp-recovered-…` directory. It removes only its exact temporary
configuration blocks and preserves the desktop preferences.
It refuses ambiguous settings, including a saved model without its in-memory
record. Recovery keeps the login and history in place. A signed forward update
still requires **Проверить обновление** before opening the dedicated client.
Neither button opens a chat.

The graph measures full API calls through WBP in **Codex + API**, **Только API**
and the separate team workspace. Each completed request contributes one
success or error, even if several finish in the same interval. The average
uses successful responses only. Cancellations and calls in progress stay
separate. Profile models in **Только Codex** bypass WBP. The chart cannot
measure them. Launch readiness and recent API results are independent.

Visible charts refresh from local memory about once a second. If WBP opens
behind another window, bring it forward to load the first sample. Click
**К пульту** to leave the expanded graph. Choose 6, 12,
24 or 48 hours for 2, 5, 10 or 15 minute columns. Hover to inspect a local
time range. Green shows mean latency, red marks failures and amber indicates
a pending request. Empty intervals stay blank. A disconnected chart dates
its last snapshot. No chart action sends a provider request or retries a call.

WBP keeps minute counts and summed successful durations, plus the time and
outcome of the last call, under `custom-desktop/metrics` in its local data
directory. Each verified profile has a separate file. The chart shows at
most 48 hours. Older rows are pruned on load or completion. Inactive files
are left alone until then. There is no message, reply, credential or chat
identifier in these records. **Только в памяти** warns that recording to
disk is unavailable.

Use **Диагностика** for the actual readiness check,
**Свернуть график** for the compact launcher and **Настройки → График** for
display options during this run.

In **Настройки → Участники**, use the pencil to set **Имя в чате** and
up to three other names, separated by commas. For example, name the agent
**Шерлок** and add **Sherlock, Шерлоку, Шерлока**. Preview the address
before saving. **Отмена** restores the saved team. Clearing the main field
uses the suggested name. Existing names stay in place when you change
the role or the model. The lookup checks saved names locally at no cost.
Reopen Custom after editing the roster. In a new thread, try
**Шерлок, проверь расчёт** or **Кодекс, передай Шерлоку задачу**.

Each name can contain up to 30 characters. Start with a letter and use
letters, digits, spaces, hyphens or underscores. You can paste **@Синий Кит**
and add **Кит, Киту, Blue Whale**. WBP keeps the entered case and ignores
extra spaces and case when comparing names. **Ёж** and **Еж** remain distinct.
Use **@Синий Кит, проверь расчёт** to separate the name from the task,
especially when another participant has a shorter name such as **Синий**.
In **Только API**, the model picker must agree with the addressee. WBP
recognizes common opening greetings such as **Доброй ночи, @Кит, проверь расчёт**.
For unusual greetings, put the name first. Mentioning another participant
inside an instruction leaves the selected recipient unchanged.
The optional WBP workspace also matches the longest complete
name in the @ menu and draft. For example, **@Синий Кит: проверь план**
reaches **Синий Кит** even when **Синий** is another participant.
In **Только API** an unknown opening such as **Белый Ёж: уточни** stops
locally. For a question with alternatives, keep the question mark, as in
**@Синий Кит, какое число больше, 3 или 8?** A declared name still takes
precedence. Close Custom before renaming a participant. If the roster
changes while Custom is open, close that window, refresh WBP and reopen
Custom. Select the new name and restate the task or paste a short quote.
Before reverting to a version older than 0.9.30, switch any multiword
names to single words or restore the earlier settings in the new version.

With an approved profile and no external participants, the native launcher
selects **Только Codex**. Choosing **Codex + API** or **Только API** opens
setup. If external access is off, confirm **Разрешить API**. WBP checks
the current profile again and opens **Провайдеры**.
You can also choose **Участники → Подключить API**. Save or enable the
service key, select its model and add your agent in **Участники**. Click
**К пульту** when finished, then select **Codex + API** or **Только API**.
If you disable a key shared by several agents, you can still remove
those agents one at a time. Reconnect any remaining unavailable agents
before using their API modes. If the team changes while Custom is open,
save your draft, close the dedicated window, refresh WBP and check the
roster before reopening it. WBP checks common key shapes in names,
instructions and workspace IDs. Put keys only in the dedicated field.
To disconnect the
last participant, clear **Подключить** and choose **Отключить участника**.
Saved provider keys remain available. Before reverting to a build that
requires an external participant, restore or add one in the newer build.

1. Open **Wild Boar Proxy** in Applications. Check the dedicated profile
   next to the boar mark and press **Обновить**. If the deployment is
   on a removable drive, macOS may ask for access to that drive. A pending
   permission, missing approval, unknown identity or occupied profile blocks
   launch. Leave the primary app and its login alone. If the first read
   of the binding stalls, WBP releases that startup check. Retry with
   **Обновить**. **Подтвердить папку WBP…** lets you confirm the
   configured WBP directory through the macOS picker. Check the directory
   before confirming. Cancelling leaves launch blocked. Confirmation only
   repeats status and never changes the deployment or accepts an update.
2. Select **Codex + API**, **Только Codex** or [**Только API**](#direct-api-in-codex)
   and the roles for this run.
   The joint mode requires an API connection for every external participant.
   For a CLI participant, switch to API in **Настройки → Участники** and
   save, or use **Только агенты** for the separate WBP window. Verifying a
   Codex update does not change connections or grant access to a CLI.
   The launcher keeps a custom instruction in memory across status and
   version checks for the same team. A changed launch revision clears it.
   **Открыть Codex Custom** starts the installed signed executable with a separate
   window directory, home, Codex home, file-based login and pinned workspace.
   WBP checks the signed engine's account and plan first. In the two
   ChatGPT modes the profile controls the native model.
   **Перейти в Codex Custom** addresses only the verified child. With that process
   in front, look for **WBP ·** and the profile name in the macOS menu bar.
   In ChatGPT modes check the account before sending anything. Identical Dock
   icons alone cannot identify the account. If in doubt, stop and check WBP.
3. In **Codex + API**, use **Команда WBP** in the thread panel if the host offers the extension.
   Pick an actor, role or handoff. **Вставить в чат** requests an unsent
   draft in this thread. When draft insertion is unavailable, copy the text.
   The host controls tab and mention availability. The profile-local
   `$wbp` skill and the MCP `team` tool also describe the current team.
   Try `$wbp /roles`, `Дип, сколько будет 17 × 19?` or
   `Кодекс, попроси Дипа посчитать 17 × 19 и проверь ответ.`
4. For a paid step, review the recipient and bounded task before approving
   `ask`. An external response comes back as tool output in the Codex thread.
   The active model interprets natural-language requests and produces the
   visible answer. WBP checks the exact recipient, configured route and
   provider receipt. Each call reaches at most one participant. Ambiguous
   names fail closed. No automatic provider fallback is enabled. The WBP
   controller exposes no key or history field to this tool. Review the
   outgoing text yourself. If approvals are disabled, the client can block
   the request. The launcher reports confirmed delivery counts.
5. **Настройки** opens the bundled WBP settings helper. Save participants
   and click **К пульту** to return. WBP checks the roster after the helper
   exits, including when WBP is in the background. Review the roles if the
   team changed. **Файл → Открыть цепочки и историю API в WBP** opens
   the earlier **API · WBP** workspace explicitly.
   A failed official launch never switches to either helper. Quit the
   dedicated client before changing the team, updating or quitting WBP.

#### Two independent opinions or a selected quote

In **Codex + API**, write “Кодекс, попроси @Сова и @Ким проверить
расчёт 47 × 31. Сначала покажи поручение.” Alternatively, open
**Команда WBP → Через Codex**, select the first and second recipients,
enter a shared task and optionally paste a quote. Inserting a draft sends
nothing. If the tab is unavailable, paste only the intended fragment
into the thread. Review the identities, models, roles, text and number of
paid calls before confirming. The exact price can be unknown.

The local `preview` action resolves both names first. Each `ask_step`
requires its own client approval and uses the same text without the other
participant's reply. Decline a step to stop. A replacement preview, role
change, error or ten-minute timeout invalidates pending steps. The
optional answer check reports a mismatch without changing the text or
issuing another call. For a quote, the three comparison rules check
inclusion, inclusion on one line or exact text. In a single native message
the Codex model labels each reply and its own review. The host controls
how approvals and messages are displayed. **Только API** still addresses
one selected model at a time.

#### Free role for API participants

In **Codex + API**, select **Оркестратор** for Codex and **Свободная**
for DIP. You can ask DIP directly or ask Codex to prepare a brief. With
**Свободная**, WBP sends the question or brief without adding a role,
persona, goals, name, response format or workflow heading. **Без роли**
retains the participant name and the standard formatting reminder.
In the signed client, joint mode starts with Codex as **Оркестратор** and
DeepSeek as **Свободная**. In **Только API**, DeepSeek also starts with
**Свободная**. Other API participants default to **Разработчик**.
Each API participant has separate role choices for **Codex + API** and
**Только API**. For example, choose **Свободная** for Kimi via Vercel
in both modes to send your own briefs in either one.

On this Mac the launcher remembers preset choices for the verified profile,
team and connections. Select a role before launch or use **Применить** in
a running session. An unapplied edit in a running session stays local to
that window. WBP restores the choice after a fresh status check. Changing
the account, roster, model or active key starts a separate set of choices.
The last 16 configurations are kept in WBP preferences as opaque identifiers
and preset IDs. **Своя инструкция** clears that saved preset. Its text stays
in memory unless you explicitly include it in a settings file or backup.

The WBP team panel also offers **Свободная** for an API participant.
Use `$wbp /free Дип, сравни эти варианты` for one step. The next step
uses the launch choice again. A free role keeps the existing routing,
context limits, payment checks and permissions. In **Только API** the
same participant can still see the verified prior turns described below.

#### One instruction for a single task

In **Codex + API**, an explicit `$wbp /custom @Шерлок "Ответь одной строкой" Проверь расчёт 17 × 19`
asks the named API participant to follow the quoted instruction for this
task. Substitute a name from your team. The WBP tool accepts `role=custom`
with a separate `instruction` of up to 4,096 characters. Both the instruction
and task go to the chosen provider in one paid request. The next request
uses the role selected in WBP again. The tool rejects an incomplete pair
and keeps its duplicate check across role changes.
For the configured role, send just `recipient` and `task`. If a client sets
`role=free` and repeats the exact task in `instruction`, the MCP adapter
discards the duplicate field. A different instruction still requires `role=custom`.

If **Команда WBP** is available in the thread, choose the API participant,
select **Своя инструкция** under **Роль на этот шаг**, and enter the text.
Use **Вставить в чат** or copy the preview. Add your task in Codex and
check the draft before sending it. Switching participants clears that text.

The bundled guide explains this shorthand to the current Codex model.
The model interprets the text. An isolated tool test can verify the route
and the outgoing fields, but cannot prove what a particular model will
interpret in the official client. In **Только API** use the launcher's
role picker for the default and an addressed command for one task.
Returning to 0.9.14 removes the one-step instruction field.

#### Direct API in Codex

Select **Только API**, check the roles and press **Открыть Codex Custom**.
Start a **Новый чат** in the dedicated window. Check
the WBP profile indicator and the model picker, for example **DIP ·
deepseek-flash**. Ask a question directly. Each accepted turn sends a
paid request to the selected API participant. You can switch between
up to three configured participants in the picker. Choose the corresponding
model before addressing a different participant by name. When two agents
use the same provider, use their individual names. WBP checks a leading
address against the current roster before sending. A shared name, missing
task, conflicting selection or list of recipients stops the request.

Starting in 0.9.27, if the client passes the command through to WBP,
`$wbp /team`, `$wbp /status`, `$wbp /model`, `$wbp /roles` and
`$wbp /help` show local information without a model request. Earlier
versions can send these strings as paid tasks. Check the version first.

With DIP selected, try `$wbp /review @Дип проверь 17 × 19 = 323` for one
review, `$wbp /free @Дип назови столицу Италии` for one free-form turn or
`$wbp /custom @Дип «Ответь числом» Сколько будет 17 × 19?` for a one-time
instruction. Each complete task can cost one API request. Include everything
needed for that task. WBP sends it without previous turns and starts fresh
with the saved role on the next ordinary message. **Свободная** removes
the role instructions. Provider charges and profile protections still apply.

In 0.9.20, a retired name followed by a comma could send the message to
the current picker selection. Use 0.9.21 or later for this check. WBP
now treats a first word followed by a comma, dash or newline as a possible
address, with exceptions for common conversational openings. A sentence
without an address still goes to the selected model. For clarity, start
with **@Имя** and a task. If the check stops ordinary prose, confirm the
picker and add the explicit address. WBP does not infer a recipient from
arbitrary mentions in a sentence.

WBP verifies the approved separate login and workspace before enabling the
temporary provider. The signed engine must then report the approved API
catalogue and no active ChatGPT account for this route. The model handles
the text directly, without a GPT turn. The local listener accepts requests
only for this launch. Provider credentials stay in WBP. The adapter sends
the current text and up to six verified question and answer pairs from this
thread and participant during this launch, subject to the 8,000-character
task limit. With **Свободная**, the provider receives alternating user and
assistant messages ending with the current question. WBP adds no role,
style directions or history headings. Other selections retain their role
instructions. WBP displays the answer after checking delivery.
There is no automatic paid retry or switch to another provider.

Starting in 0.9.28, WBP also checks for repeated API-only turns across
restarts. It remembers a hash of the thread and turn IDs with the time
of the attempt for seven days. The local check covers retries with those
same IDs, including an attempt that timed out. A fresh message can have
a new ID and cost another request. If WBP cannot confirm the recent
exchange, short requests such as **Дип, продолжи** stop locally.
Paste the relevant quote and your complete question in the new message.
WBP never recovers the conversation from the payment protection record.

Direct mode supports text only. A request that requires an output schema
(including a structured thread title) or a background run stops before
dispatch. You can still ask for JSON in an ordinary message. After an
unknown result, check the provider before resending. A new turn can incur
a second charge even when the previous answer was never displayed.
Start a new chat after switching modes.
For project tools, attachments or shell commands, use **Codex + API**.
Quit the dedicated client to restore the previous native model settings.
If the roster includes a CLI participant, **Только агенты** uses the
separate WBP workspace.

#### Selecting an external chat model

In the native app open **Настройки → Провайдеры → Подключить сервис по API-ключу**.
Use a key issued by the model service or gateway. You can paste it into the
secure field or select the service first. Local suggestions use
public examples from [Vercel Labs](https://github.com/vercel-labs/deepsec/blob/main/docs/vercel-setup.md),
[OpenRouter](https://openrouter.ai/docs/api/api-reference/api-keys/get-current-key)
and [Groq](https://console.groq.com/docs/production-readiness/security-onboarding).
WBP cannot verify a key from its format. **Сохранить ключ** asks you to
confirm the displayed service, domain, region and any Qwen workspace.
Participants using that connection share a key. Other
regions and Qwen workspaces need their own confirmation and key. Changing
panes clears the draft. **Сохранить ключ** uses the personal macOS Keychain.
**Действия** checks local access, disables, enables or removes a binding.
If the Keychain item is missing, **Заменить ключ** can restore it for the
same connection. The app asks for confirmation before writing the new key.

If the launcher says **Нужен API-ключ**, open **Настройки → Провайдеры**
and add or enable a key for that destination. **Отключено** on a participant
means its route is disabled. A profile with external APIs switched off
starts in **Только Codex**. Refreshing status does not send a model request.

After a local build update macOS may ask for access again. Cancelling leaves
the previous item untouched. Earlier provider files stay in place for
rollback and are never imported or used as fallback by this native build.
Obtain a fresh key from the service before enabling API use. Replace any
previously disclosed key there and save the new one only in the secure field.
Use the previous build only with separately verified credentials.
The settings view makes no automatic discovery calls. **Загрузить модели**
requests the selected catalogue. Choose an ID, assign it to a slot
and save the participants. A catalogue lookup makes no chat request.
Only a completed reply confirms access. WBP keeps saved choices and
supports manual ID entry when a catalogue is unavailable.

For a refused chat request, check the key, permissions and region, the
model ID or the service's billing limits as indicated. Both desktop API
modes use the same local hints. If the result is uncertain, check usage
in the provider's dashboard before sending again. WBP does not retry
automatically.

**Another service or a second key.** In **Провайдеры → Добавить** choose
**Другой совместимый API…**. The form opens on the settings window.
Reopening settings from the launcher preserves an outstanding confirmation.
For additional connections, the service label and chat name are separate.
Cancelling leaves the connection unchanged. If you change the selected
service, region or configuration, open a fresh confirmation.
Enter a connection name and the service's public
HTTPS base URL from its documentation, including its API prefix. Leave out
the final `/chat/completions`, query parameters and keys. The first adapter
supports bearer authentication and text responses via OpenAI Chat
Completions. Check the exact destination before saving a key. Model lookup
is optional. For a second key on a built-in endpoint use **Ещё один ключ**
with that service and region selected. Assign the model and a chat name
to a participant and save the team. The limit of three applies to active
external participants. Removing a participant keeps its connection.

On Vercel and OpenRouter you can explicitly name a matching
`moonshotai/kimi-…` participant **Кими** or give it the nickname **Kimi**.
The same rule applies to matching Gemini, Qwen and GLM model families.
An address never switches services. With a direct connection and a
gateway model in the same team, choose distinct names such as **Ким V**
and **Ким М**. Remove gateway family aliases before reverting to 0.9.36.

In this local candidate **Только API** opens for an explicit acceptance
test. Check a fresh conversation and a named one against the provider's
usage before normal use. Close Custom and remove named bindings from the
active roster before reverting to an older version. Earlier builds cannot
interpret those routes. Keep a separate copy of the previous settings.

**Vercel AI Gateway.** **Загрузить модели** retrieves the
[public catalogue](https://vercel.com/docs/ai-gateway/models-and-providers)
without a key. Only language models with compatible text input and output
are offered. On failure, a previously cached list is labelled with its UTC
date. A catalogue is never evidence of model access. Enter a separate
Gateway key in the native window before saving participants.

Use the full ID, for example `moonshotai/kimi-k2.6` or
`google/gemini-2.5-flash`. Automatic names include `KIM-V` and `GEM-V`.
You can override each name independently. To restrict one participant to a
specific executor, enter its provider ID in **Только исполнитель**.
For Kimi, `moonshotai` means the request carries
[`providerOptions.gateway.only`](https://vercel.com/docs/ai-gateway/models-and-providers/provider-filtering-and-ordering)
with one value. A blank field leaves routing to Vercel. The restriction
describes the request. WBP does not verify the actual executor or billing
source. Vercel manages routing and charges according to your Gateway settings.
Replacing the shared Gateway key affects every Vercel participant. Direct
connections keep their own credentials.

The [Qwen catalogue](https://help.aliyun.com/zh/model-studio/list-models)
can span multiple pages. WBP requests text generation models and checks
page numbers, sizes and totals before showing the list. An incomplete
paged response fails the lookup. The limits are 18 seconds per lookup,
20 pages, 1 MB per Qwen page and 1,500 IDs. WBP also excludes explicitly
incompatible [Mistral models](https://docs.mistral.ai/api/endpoint/models)
and [OpenRouter modalities](https://openrouter.ai/docs/api/api-reference/models/get-models).
The [DeepSeek suggestions](https://api-docs.deepseek.com/api/create-chat-completion/)
are `deepseek-flash` and `deepseek-v4-pro`. Changing a suggestion leaves
existing participants and their model IDs untouched.

#### Updating Codex and returning to the dedicated window

The vendor updater changes the shared application. A window it opens on
restart is outside WBP ownership and **can be the primary client**. Do
not send tasks or accept project trust there on behalf of the dedicated
profile. Return to WBP and press **Обновить** (⌘R).

WBP also checks status when its verified process exits. For up to 30
seconds it watches for a delayed replacement of the installed app's
Info.plist. A stable change requests fresh status only. The launcher
never accepts an update, sends a task or starts a new window on exit.
For a slower update, use **Обновить** again. The controller checks
the application again before every launch, even if the screen is stale.

**Проверить обновление** checks a signed forward build against the last
approved application and the same dedicated profile, account, plan,
workspace and available models. The check starts no GUI or chat turn.
It preserves the last WBP approval in `desktop-profile-previous.json` and
updates only WBP's `desktop-profile-approval.json` after successful reproof.
Press **Открыть Codex Custom** separately. A failed check requires fresh status
before another attempt. If the runtime framework changed,
the signature is unknown, the account changed, or a conflicting process
holds the profile, launch stays blocked. Never reset a lock, copy a login,
or create an approval by hand. WBP leaves the installed app and its
updater unchanged.

Version 0.8.8 checks the workspace before adding the WBP team bridge.
During that check it disables only the servers already defined for the
profile. The launch check also disables the bridge when it is present.
If verification fails, the panel identifies the stage without exposing
private engine output. Press **Обновить** to retry only when the
panel offers that option. If WBP could not restore its settings, leave
the profile intact and stop.

On an external APFS volume, macOS can assign a different device number
after a restart. WBP checks the volume UUID, encryption, current mount,
original directory identities and dedicated login. An older approval must
match in full. If the device number changed, recovery also requires a private
observation of the old number for this volume and that exact approval.
The observation cannot approve a profile or open a window. Leave a failed
match blocked and keep the original files intact.

Press **Проверить профиль** for a one-time migration, or **Проверить
обновление** if Codex also changed. Both actions verify the signed engine
and dedicated workspace before WBP saves the new binding. Later remounts
of the same volume retain the binding. A remount during verification
invalidates the pending check. Press **Обновить** again.

In ChatGPT modes WBP adds a scoped configuration block and its own temporary skill to the
dedicated profile during a launch. It removes its exact additions on normal
exit, preserving native model and project choices. A pre-existing skill or
an unexpected change to WBP-owned content blocks reuse. If a crash leaves
these files behind, preserve the profile for review. Closing a window may
leave the process running.

#### Earlier local workspace and API helper

The following instructions describe the 0.7.0 AppKit workspace and controls
still used by the WBP API and settings helper. The first-party window above
has its own controls and history. AppKit shortcuts, tabs and file handling
apply only to the earlier workspace. A newly enrolled helper profile does
not receive permission to launch the first-party client.

Open **Wild Boar Proxy** in Applications. The 0.7.0 macOS app shows a
native start window with the boar mark, separate profile and team. All
conversation and project work happens in **Codex Custom**. Finder starts
no web server, opens no browser and leaves the regular ChatGPT desktop
alone. The local build requires its existing private WBP deployment.
Account files and provider credentials are excluded from the package.

1. **Обновить** (⌘R) refreshes the local profile, team and
   connections. Check the name under the boar title and the time of the
   last successful check. This sends no model request. **Настройки**
   (⌘,) opens the separate settings in Custom. **Провайдеры → Загрузить
   модели** checks provider access. Only a completed answer proves delivery.
   Close the settings window to return to WBP.
2. Select **Codex + API**, **Только Codex** or **Только API**. When CLI
   participants are configured, the menu refers to agents. Select a role
   for each participant, then press **Открыть Codex Custom** (⌘O).
   **Перейти в Codex Custom** returns to the existing window without
   reopening the session or applying old roles. Close Custom before
   changing modes. Closing the start window keeps a running Custom alive.
   Click the WBP Dock icon to bring the launcher back.
3. In Custom, select a primary model and reasoning effort from the active
   account's catalogue. Custom uses the default reported by Codex. The role
   stays assigned to Codex when you switch models. Choose a participant tab
   or address one by name, e.g.
   `DIP: Ответь ровно pong`. Check the recipient and fee indication.
   Enter sends and Shift + Enter inserts a line break.
   **Переподключить** keeps the draft, tab, roles, model and reasoning
   level for the same team in the same window. If a model or effort is
   no longer offered, select a model again. After replacing a connection,
   select a recipient for any pending draft. Switching accounts clears drafts.
4. To delegate with the default team, choose **Оркестратор** for Codex
   and **Разработчик** or **Ревьюер** for DIP. Select their joint tab or
   start with “Codex, забрифуй DIP”. The button shows **Поручить DIP**.
   The same thread shows the primary brief, provider reply and final review.
   A direct turn has one recipient. An approved handoff uses one external
   request per recipient. An error stops later steps without a retry or
   provider substitution. Native API completions have a 120-second response
   budget per call. Configuration checks retain their shorter timeouts.
   Each API reply in Custom can contain up to 65,536 characters and 98,304
   UTF-8 bytes. An oversized reply or a provider-reported interruption stops
   delivery without forwarding a partial answer. Panel workflows keep their
   32,768-character step limit and stop before sending an oversized context.
   **Остановить** interrupts a pending API response and stops later steps.
   A provider can still charge for a request it has already received.
5. To contact two or three external actors, choose **Команда** or name them
   in order, e.g. “Codex, попроси DIP и Kimi проверить решение”. Confirm the
   recipients. The primary model receives each result before preparing
   the next brief. The final review runs in the same Custom thread.
   In a team tab, select the participant below the tabs, then choose their
   role in the menu. The member row shows the order and all current roles.
   **Детали ответов** shows the step, model, role, context, elapsed time
   and a short local receipt reference. **Исходный текст** reveals literal
   markup. The app does not fetch links or embed remote content.

### Profiles and providers

The nested **Codex Custom.app** is an AppKit client without a network
entitlement. WBP runs the signed Codex app-server over private pipes.
The regular ChatGPT desktop app is never launched, copied or patched by
this path. The earlier helper's API workspace starts no Codex engine. The explicit
`--workflow-only` mode blocks account setup, Custom and Original launches.

A provisioned deployment uses an owner-only `workflow-companion.json`
in the data root. It binds a dedicated initial profile directory, label,
account digest and saved sign-in file metadata. The local profile has its
own `codex-home` and `runtime`, separate from the user's default login.
WBP verifies the binding and plan before use. If the file or account
changes, opening a chat with that identity is blocked. After 15 idle
minutes the engine closes. A new submission rechecks the profile.

The launch button is bound to the displayed profile and participants.
After a change the panel refreshes the selection and discards private role
instructions. Confirm the new selection before launching again. A reconnect
cannot change accounts. If the selected profile changed outside the window,
close Custom, check the selection in WBP and open Custom again.

- In deployments with the separate account helper, **Аккаунты** lets you
  name a new, dedicated profile, press
  **Получить код**, click the OpenAI link and enter the displayed code, then
  choose **Сделать активным**. Use only a separate account. Verify the
  browser identity before approving. WBP neither imports an existing
  login nor switches on its own. Each added account is pinned to its own
  sign-in and plan. Activation requires an available model confirmed by the
  dedicated account. Switching clears pending chat input and file selection.
- **Провайдеры** accepts a key locally through a separate native pipe.
  Select the appropriate region, load available models or enter an ID.
  The initial list contains examples. Choose a provider and region first.
  Custom requests its model catalogue when a saved key is available and
  the endpoint selection changes. The key stays bound to that provider.
  DeepSeek, Kimi, GLM and Qwen have provider-specific options. Qwen accepts
  a workspace ID. The shared OpenAI-compatible adapter has pinned endpoints
  for OpenRouter, Mistral, Groq, Cerebras, Gemini and Vercel AI Gateway. Model discovery does
  not run a completion or verify that a particular model can answer.
- **Участники** assigns one to three independently named external slots.
  `Agent 1` is the primary participant. External slots have aliases
  `Agent 2`, `Agent 3` and `Agent 4`. `DIP` is reserved for DeepSeek. Choose API or an admitted
  Kimi or Qwen one-shot CLI with its own installation and login. An
  unverified CLI stays unavailable. No CLI is installed or signed in
  automatically. **Сохранить участников** updates the local selection.
  **Вернуть команду WBP** restores the original configured team while
  retaining credentials and conversations. **Только Codex** excludes all
  external participants for that session.

### Who receives the message

Start a message with **@** in Custom to see the available names, models
and roles. Click a name or use ↑ and ↓ and press Enter or Tab to insert
it. Esc cancels. Selecting a name sends nothing. Type the task and check
the recipient under the composer before pressing Enter.

| What you type | Where it goes |
| --- | --- |
| `GPT: …`, `Кодекс, …`, `@Codex …` | The current profile's selected primary model |
| `Luna: …`, `Sol: …` | The matching family only while it is selected |
| `Deep: …`, `Дипсик, …` | A unique DeepSeek connection |
| `DIP: …`, `@Scout …` | The participant to whom that name was assigned |
| `Agent 1: …`, `Агент 2: …`, `3: …`, `4: …` | Numbered names recorded in the roster. By default 1 is Codex and 2–4 are the external participants |
| `agent_1: …`, `agent_2: …`, `agent_3: …` | The corresponding external slot, including in API-only mode |
| `GPT, попроси Deep и Кими проверить расчёт` | A handoff through the primary orchestrator in the specified order |
| `GPT дай совет`, `Дип ответь кратко` | A recognized request immediately after a known name |
| `ГПТ глянь мой код`, `Кими почему тест упал?`, `Дип — проверь текст` | The named participant, even from a different tab |

Use **@** or a colon for free-form text. A name on the first line with
the request on the next line also works. A name alone sends nothing.
Custom recognizes common spoken requests at the beginning of a message.
Other prose such as “Codex CLI fails” stays on the selected tab. If the
opening name could refer to someone else, Custom shows the intended
recipient and asks for confirmation. Cancel keeps the draft. For an
explicit recipient and a literal reference, write `DIP: Codex CLI fails`.
Check the recipient below the input.
When asking Codex to delegate, join participants with “и” or “and” and
put a colon before the task if needed. A slash between names blocks
the send. For a numbered recipient in a handoff, write `@2` or `Agent 2`.
“Луна скажи 2 плюс 2” stays with the selected Luna model.

Use **Настройки → Участники** to enter a display name and up to three
additional names separated by commas, for example `DIP, Scout, Скаут`.
Names are matched without regard to case. If two people use the same
provider, select a unique name. Custom rejects ambiguous names and never
autocorrects a name to another participant. An address inside a quote or
task does not change the recipient. Each participant receives its own
public name. The user's profile label and the list of nicknames stay local.
The local name check accepts one address, including forms like
**@Дип:**, **Дип,** and **Дип —**. Enter the name alone, without a task.

**Команды** (⌘K), `/` or `/help` opens the command list. Enter a shortcut
alone. Commands do not send a chat message. Use `/status`, `/team`,
`/model` or `/roles` to see the current options. The shortcuts `/plan`,
`/code`, `/review`, `/test`, `/scan`, `/think`, `/research`, `/lead`,
`/custom` and `/plain` select the role of the visible recipient. In the
API workspace, `/free` selects **Свободная** for a text request. For
structured edits choose another role, such as **Без роли**.
`/build`, `/audit` and `/handoff` open editable sequences. Enter the first
task, check the selected participants and sources, then confirm the run.

For a shared conversation, start with `Deep: Сколько будет 17 × 23?`.
Next type `GPT: Проверь предыдущий ответ.` and select **Общий тред**
for that submission. To ask DeepSeek about the review, type
`Deep: Учти замечания и дай итог.` and allow **Общий тред** again.
Changing recipients clears a one-use history grant.

### Context, roles and workflows

The role menu offers **Оркестратор**, **Сканер**, **Глубокий анализ**,
**Исследователь**, **Планировщик**, **Разработчик**, **Ревьюер**,
**Тестировщик**, **Без роли** and **Своя инструкция**. Roles are instructions
only. In the native launcher, **Свободная** is also available for API
participants. [Preset choices](#free-role-for-api-participants) are local
to the verified team. The optional
web panel remembers preset names. A saved sequence includes its own
instructions and tasks. Switching a step to another participant selects
that participant's own role. A changed connection must be reselected
explicitly and does not inherit the previous custom instruction.

The conversation is shared on screen. **Только запрос** starts with no
earlier messages. **Мой диалог** includes visible exchanges for the same
participant and binding. **Общий тред** authorizes up to 24 earlier visible
messages for one submission. History uses complete messages within 24,000
characters and the remaining input space. An interrupted handoff remains
visible locally. Its question, briefs and intermediate replies are omitted
from automatic history until a matching final review exists. This also
applies to a branch ending before that review. If the latest matching answer
cannot fit, Custom stops before sending. Select **Только запрос**, highlight
the desired passage and use **Вставить ответ** to quote deliberately
or **Ветка** to branch at a selected message. The local history is scoped
to each profile, with a separate API-only area. The ledger retains up to
240 entries per thread and prunes expired entries on access after seven days.
Archiving removes a thread from Recents without deleting it.

**Цепочки** supports up to eight sequential steps. Choose a participant
and role per step, then choose an earlier result to include if needed.
Review the recipients and number of external requests before starting.
Saved templates can be reopened or removed. Each step can optionally check
the delivered answer before another request leaves this Mac. Choose
**Одна строка**, **JSON** (an object or array), **Включает ответ** (the
selected earlier answer with letter case ignored), **Строка с ответом**
(the same check on one line) or **Точная копия**
(the earlier answer with only surrounding whitespace ignored). A failed
check leaves the reply visible, marks the step, stops the chain and excludes
the failed exchange from automatic history. A constrained step uses its
chosen role without a competing report format. User-defined instructions
are kept verbatim. A format check cannot establish
factual correctness. The default **Без проверки** keeps the original behavior.
The separate WBP **Воркфлоу**
screen handles API workflows and controlled tests. Provider conversations
stay in the native window.

### Projects and rollback

Use **Выбрать проект** to open a project folder. Preview files, then
attach up to 16 supported text files totalling 32,000 characters.
WBP checks for changed files, links and sensitive content. Review the
selection yourself before sharing it. External delivery requires a separate
confirmation of the recipients and selected files. In a team request those
files accompany each approved brief. For an edit, enable **Правки**.
Only the final proposal can be applied. Review **Изменения**, use
**Проверить копию**, then **Применить** or **Отклонить**. The checks run
in a disposable, filtered copy with outbound network access denied.
They cover Python syntax, unittest, pytest and Node tests when the required
local tools are available. Dependencies and hidden files can be absent.

Changes require a writable supported Git checkout and an exclusive lease.
The client can replace exact fragments in attached files and propose new
text files. **Откатить правку** restores the last applied change if the
files still match. If writing was interrupted, recovery takes precedence
over a new edit. The model has no direct shell or project write access.

**Диагностика → Основной Codex → Проверить откат без запуска** exercises temporary routing
on synthetic files, including conflicting providers, malformed TOML,
concurrent edits and link substitution. This is an offline rehearsal only.
It grants no access to the regular account or permission to launch it.

### Save and import team preferences

With a verified separate profile, close Custom and the settings window.
Use **Файл → Сохранить настройки команды…** in the WBP launcher. Review
the preview before saving. Choose a new filename. Existing backups stay
intact. Save message drafts separately before an update.

The JSON file lists role choices, chart period and display options,
and up to three API participants with provider, region, model, name
and nicknames. Schema 3 keeps separate choices for **Codex + API**
and **Только API**, including the inactive mode. It preserves reasoning
and automatic names for new entries. Matching local connections retain
their local options. For a custom role, **Без текста**
records **Без роли**. To keep the text, select **Включить и проверить**
and read the preview carefully. The file is plain text. Keep it private.
Free-form instructions can contain personal details the checks cannot detect.

1. On the destination Mac, sign in to a separate profile. Set up local
   API connections and permission for the providers you intend to use.
2. Use **Файл → Импортировать настройки команды…**. Check the names, short
   forms, targets and any instructions. A plus marks additions. Use **Отмена**
   to leave the roster unchanged. A change of profile invalidates the preview.
3. **Применить** adds new API participants to the local roster. Existing
   connections stay in place. If names collide, check the suggested suffix
   before accepting. If the combined team would exceed three places,
   select which participants to keep and which to add. For a missing named
   service, connect it first or explicitly select the available subset.
   Review every removal and changed number. A final confirmation is required.
   WBP checks the resulting team before accepting its roles and
   graph settings. If that check fails it reverts its own write, preserving
   any subsequent edit. Refresh the status if recovery cannot be confirmed.
   Check each local connection before opening Custom.
4. The verified launcher remembers chart options and built-in roles for
   this team. Custom instructions stay in memory. To recover those texts,
   reapply the explicitly reviewed file or local backup. Import starts
   no chat, API call or account switch.

The format excludes profile data, permissions, history, diagnostics and
credentials. For named services, configure the same name, region and address
on the second Mac first, with a locally authorized key. Check that destination
in the import preview. Schemas 2 and 3 store a digest of the address,
omitting the URL. This build still reads versions 1 and 2. Save your old
backup before upgrading, as 0.9.36 cannot import schema 3. CLI slots, Qwen
workspace overrides and gateway pins require manual configuration. A previous 0.9.16 build
can read the saved team. It has no import menu. Import never restores a login.

For a local rollback in 0.9.27 or later, use **Файл → Создать копию для отката…**.
Verify the instructions before saving. The private copy also remembers
reasoning levels and automatic naming. **Файл → Восстановить из копии…**
lists up to 50 recent copies for this profile on this Mac. Review the
replacement roster, roles and graph options before confirming. Reconnect
missing services separately. This operation keeps your current key store.
To return to 0.9.26, first restore your preferred team in the newer version, save
drafts, close Custom and WBP, and reinstall the previous local app. The
previous launcher lacks the local rollback menu and the restart check for
repeated API-only turns. Check the provider before resending a task.

### Manual WBP updates on Apple Silicon

Use **Wild Boar Proxy → Обновления WBP…**. The stable channel points
to the [latest release](https://github.com/KirPonomarev/wild-boar-proxy/releases/latest).
For a test build, open [all releases](https://github.com/KirPonomarev/wild-boar-proxy/releases)
and choose a pre-release marked `beta`. The app contacts no update service
in the background. An empty release list means there is no public build there.

1. Download the `arm64` DMG for your channel. Keep its original name.
   Choose **Сверить DMG…** and select that file. Check the version and
   copy the SHA-256 from the trusted release description or its checksum file.
2. WBP compares the bytes locally. This checks file integrity. Confirm the
   repository and release yourself. The version and channel in the dialog
   come from the filename. WBP never mounts the download or installs it.
   Cancel at any point to keep the current installation unchanged.
3. For an approved build, let requests finish, save drafts and close Custom
   and WBP. Keep the previous compatible image. Drag the app to the
   Applications shortcut, eject the image and open the installed copy.
   Check its version in **О программе** or **Диагностика**.
   The bundle has a local ad hoc signature and no Apple notarization. See
   [Apple’s guidance](https://support.apple.com/ru-ru/102445) for a trusted
   first launch. Stop on a damage or malware warning or a failed checksum.
4. To roll back, close both windows and restore the previous compatible app.
   Check its settings and profile compatibility first. The update dialog adds
   no persistent settings. Returning to 0.9.15 removes the dialog.
   The official Codex client has its own update process.

The internal candidate still needs a separate Mac test. Keep your only
working installation intact. To prepare three review files from a clean
commit on Apple Silicon, use Python 3.14 with zstd, the archive pinned
below and a new directory outside the checkout.

```bash
python3 -I -B tools/build_macos_dmg.py \
  --expected-commit "$(git rev-parse HEAD)" --channel beta \
  --archive "$WBP_TEST_CPYTHON_ARCHIVE" --output "$HOME/WBP-candidate"
(cd "$HOME/WBP-candidate" && shasum -a 256 -c ./*.dmg.sha256)
```

The [manual workflow](.github/workflows/macos-dmg.yml) prepares a DMG,
its checksum and a JSON record of the source commit and component hashes.
It has read-only access to the code and no release step. The image includes
the AGPL license, third-party notices and installation instructions.
Keep technical manifests and local deployment files private.

The DMG builder checks access modes on the mounted image, copies the app,
detaches the image and verifies the relocated copy. At startup from a
read-only volume, WBP asks you to copy it before the profile check.
Gatekeeper can still block the ad hoc build on a different Mac.

### Building and restoring a local version

Local macOS builds require the Swift compiler and codesign. The nested
client is ad hoc signed with App Sandbox enabled.

```bash
python3 -m wild_boar_proxy package launchable build --workflow-release --output-dir /tmp/wbp-local-release --json
python3 -m wild_boar_proxy package launchable verify --workflow-release --manifest /tmp/wbp-local-release/launchable-package.manifest.json --json
```

By default the bundle requires the selected Python on the destination Mac.
An internal Apple Silicon build can include its own interpreter. On an arm64
Mac with Python 3.14 and zstd support, download the
[pinned full archive](https://github.com/astral-sh/python-build-standalone/releases/download/20261211/cpython-3.14.11%2B20261211-aarch64-apple-darwin-pgo%2Blto-full.tar.zst)
outside the checkout. Add `--bundled-python-archive "/absolute/path/to/archive.tar.zst"`
to the build command above and use a fresh output directory. Verify as above.
Expect `status=ok`, `standalone_runtime_embedded=true`,
`runtime_path_executable=true` and a passing boundary check. The package pins the
input archive and installed files independently. Launch uses the embedded
interpreter only, including for the WBP team bridge. It requires a separate
desktop profile and the supported vendor client. It cannot authorize itself.
Run `WBP_TEST_CPYTHON_ARCHIVE="/absolute/path/to/archive.tar.zst" python3 -m pytest -q tests/test_mac_python.py`
to check a real local build, relocation, isolated startup and rejection of an
unexpected file after a manifest change.
To revert to the external interpreter, close WBP and restore the previous
app bundle. No provider or profile data is stored in either build.

For an existing deployment, keep `~/Library/Application Support/Wild Boar Proxy/desktop.json`
private to the local user (mode `0600`). Set its `data_root` to the absolute
path of the private WBP directory containing `home`, `profile`, and `managed`.
Set `port` to the local panel's port and `owner_authorization_phrase` to the
operator's authorization for live dispatch. The provider key stays in the
existing credential store under `managed`. The build excludes it.
Copy `WildBoarProxy.app` to Applications and open it. The outer application
and its sandboxed helper are signed locally. The package is for local use
and has no notarization or cross-machine portability claim. WBP exchanges
the public team selection and window actions with its controller over
private pipes. An exclusive deployment lock prevents simultaneous native
and web controllers. The explicit `--no-open-browser` command keeps the
loopback web panel available separately. Close the other controller first.
The `--smoke-web-shell-json` check uses an isolated temporary deployment.

Before returning to 0.9.13, save your role text outside the panel if you
need it. That version clears the role fields on a controller disconnect.
The profile format is unchanged.

Before rolling back 0.9.13, quit Custom and WBP. A suspended login, an
interrupted local erase or a list without a current selection requires
the new version of the selector. Versions 0.9.11 and 0.9.12 reject that
state. Keep the directory intact and restore 0.9.13. An active selection
with all logins confirmed uses the earlier format. Replacing the app
cannot recover data from a confirmed deletion.

Before rolling back 0.9.12, quit Custom and WBP. Version 0.9.11 can read
a single personal profile until a second login is saved. After that,
keep the profile directory intact and use 0.9.12 or a compatible later
build. An earlier build will reject the multi-profile file. To roll back
the application on an existing developer deployment restore its previous
bundle without changing its local configuration.

To roll back 0.9.11, quit the separate window and WBP. Restore the saved
0.9.10 application. A deployment with an existing desktop configuration
uses the original configuration. A new personal installation remains on
disk and needs 0.9.11 to open. Never copy sign-in files into another profile.

Before rolling back 0.9.10, return to the default speed in the separate
client if Fast was selected. Quit that Custom window and WBP before restoring
0.9.9. Earlier builds reject a saved service tier.

Before rolling back 0.9.9, disconnect all Vercel participants in **Участники**
and save the team. Quit WBP and restore the saved 0.9.8 application.
Previous versions do not recognize Vercel connections.

To roll back 0.9.8, restore at least one external participant first if you
saved an empty roster. Save work, close the dedicated client and settings,
quit WBP and restore the saved 0.9.7 application. The original slot records
stay readable. The earlier build treats suggested names as manual names.

To roll back 0.9.7, save work, close the dedicated client and settings,
then quit WBP and restore the saved 0.9.6 application bundle. Both versions
use the same chart history.

To roll back 0.9.6, save your work, close the dedicated client and settings,
then quit WBP. Restore the previous WBP app bundle only. Earlier versions
ignore the local metrics and display their original example charts. Leave
the profile and settings in place.

To roll back 0.9.5, save work and close the dedicated client and settings,
then quit WBP. Restore only the saved 0.9.4 WBP bundle. This update changes
no profile files. Unsaved role selections live only in the running panel.

To roll back 0.9.4, close the dedicated client and settings, then quit WBP.
Restore only the saved 0.9.3 application bundle. Leave the login, history,
approval and configuration in place. The older build can block startup when
it encounters the newer desktop preferences.

To roll back 0.9.3, close the settings window or dedicated client and quit
WBP. Restore only the saved 0.9.2 application bundle in Applications. Keep
the WBP data directory and profile bindings in place.

To roll back 0.9.2, save drafts and quit the dedicated client or helper.
Wait for WBP to confirm closure, quit it, then restore only the saved 0.9.1
application. Leave profile, login and history in place. In 0.9.1 you must
select **Свободная** manually in API mode and follow-ups use text headings.

To roll back 0.9.1, save drafts, quit the dedicated client or helper and
wait for WBP to show that it has closed. Quit WBP and restore only the
saved 0.9.0 application. Leave all accounts, profile data and history
in place. Version 0.9.0 lacks the free preset and cannot display its
delivery details in the earlier workspace.

To roll back 0.9.0, save drafts and quit the dedicated client. Wait for
WBP to confirm the window has closed. Quit the helper and WBP and restore
only the saved 0.8.8 WBP application. Keep profile data, login and approval
in place. In 0.8.8 **Только API** opens the earlier WBP workspace.

To roll back 0.8.8, close the dedicated client and any WBP helper, then
quit WBP and restore only the saved 0.8.7 application. It reads the same
profile binding but can fail to verify a new version of Codex. Keep the
dedicated login, approval and configuration in place.

To roll back 0.8.7, save your work, close the dedicated client and WBP
helpers, then quit WBP and restore only the verified 0.8.6 application.
Keep the profile and all WBP records in place. Version 0.8.6 blocks a
migrated v3 profile. Reinstall 0.8.7 to use that profile again.

To roll back 0.8.6, save your work, close the dedicated client and WBP
helpers, then quit WBP and restore the verified 0.8.5 application only.
That release can show only the first page of a Qwen catalogue. Use the
exact model ID if necessary. Keep all profiles and provider data in place.

To roll back 0.8.5, save your work, close the dedicated client and any
WBP helper, verify exit in WBP and quit WBP. Restore only the saved 0.8.4
WBP bundle. With that version, check that all teammates use API before
choosing the joint mode. Leave logins and the shared vendor app in place.

To roll back 0.8.4, save your work and quit WBP's open workspace or
settings window. Verify exit in WBP, quit WBP and restore only the saved
0.8.3 application. Leave all accounts, profile data and the shared vendor
application in place. In 0.8.3, press **Проверить статус** after closing
settings if the launcher still offers to return to them.

To roll back 0.8.3, save your work, quit the dedicated window, verify its
exit in WBP and quit WBP. The 0.8.2 bundle is preserved separately.
Versions 0.8.0 through 0.8.2 share a window observer issue that can crash
WBP on exit. Avoid those builds for a live Codex update. The 0.7.0 backup
opens the earlier limited workspace. Restore only the WBP application
and keep all profile data and the shared vendor application in place.

To roll back 0.8.2, finish work in the dedicated window, quit it, verify
its exit in WBP and quit WBP. Restore the saved 0.8.1 WBP bundle alone.
With that earlier build, press Tab after typing a role before refreshing.

To roll back 0.8.1, finish work in the dedicated window, quit it, verify
its exit in WBP and quit WBP. Restore the saved 0.8.0 WBP bundle in
Applications. Keep the profile, external storage and approvals in place.
The earlier release lacks the bounded initial read and folder confirmation.

To roll back 0.8.0, finish any work in the dedicated window, quit that
instance, and check that WBP sees it close. Quit WBP. Restore the saved
0.7.0 WBP application in Applications. Keep the dedicated profile, saved
logins, approval records, managed provider store and user projects in place.
The earlier build uses the AppKit workspace. Rolling WBP back does not
downgrade the shared vendor application or migrate its conversations.

To roll back 0.7.0, finish active work, close Custom and quit WBP. Restore
the saved 0.6.2 application in Applications. Keep the same deployment,
credentials and history. The previous version opens a local web panel.

To roll back 0.6.2, finish active work, close Custom and stop the WBP
panel. Restore the saved 0.6.1 application in Applications and reload
the panel. Both versions use the same local data. In 0.6.1, always
address a participant using `@name` or `name:`. A colloquial request
can otherwise go to the last selected tab.

To roll back 0.6.1, finish active work, close Custom and stop the WBP
panel. Restore the saved 0.6.0 application and reload the panel. Both
versions use the same local profiles, history and participant names.
Use explicit addresses such as `@Codex` and `DIP:` in 0.6.0.

To roll back 0.6.0, finish active work, close Custom and stop the WBP
panel. Restore the saved 0.5.1 application in Applications. Reopen WBP
and reload any older panel tabs. Keep the existing deployment and
profiles. Extra names are stored alongside the original slot records.
0.5.1 ignores the extra names and will drop them if you resave the team
there. The original slot configuration remains readable.

To roll back 0.5.1, finish active work, close Custom and stop the WBP
panel. Restore the saved 0.5.0 application in Applications and reopen WBP.
Keep the existing data directory. This update changes no storage format.
The older app lacks the reconnect and unfinished handoff protections.

To roll back further from 0.5.0, finish any active work and use
**Вернуть команду WBP** or save up to two compatible participants if
the current roster includes a third actor or a new provider. Close Custom,
stop only the WBP panel and restore the saved 0.4.7 WBP bundle in
Applications. Reopen WBP. Leave the deployment, account bindings,
API credentials, conversations and undo records in place. Older versions
may not display newer profiles, rosters or history. Keep a copy of the
current app to return to this version.

The compatibility checkpoint before the Flash setup is
`bf9f674be74fe9e5e799930b5da1516d643d00b0`. That revision predates
`--workflow-only`. Run it with the default read-only panel if you need that
checkpoint for diagnosis.

### Development and verification

Wild Boar Proxy requires Python 3.11 or newer.

```bash
python3 -m venv .venv
. .venv/bin/activate
python3 -m pip install -e .
make check
make test-core
```

For a static fixture preview that does not read runtime/state/log surfaces and
does not call `/api/*`:

```bash
python3 -m http.server 8765 --bind 127.0.0.1 \
  --directory wild_boar_proxy/web_design_ui
```

Then open `http://127.0.0.1:8765/?source=fixture&state=healthy`. Fixture states
are UI examples only and never prove runtime health.

For the bounded live-readonly web surface:

```bash
python3 -m wild_boar_proxy.web_design_live_server \
  --host 127.0.0.1 \
  --port 8788 \
  --action-phase live_readonly \
  --active-project-root "$PWD"
```

Then open `http://127.0.0.1:8788/?source=live`. Live readiness remains defined
by fresh command packets; the UI must not infer it from fixture or cached data.
Mutating owner actions are intentionally outside this quick start and require
their explicit action phase, authorization, and rollback boundary.

Useful local gates:

```bash
make test-custom-stability
make test-full
python3 -m wild_boar_proxy --help
```

## First useful release claim matrix

- `Review packet preview`: supported; local JSON review packet only
- `Exact-text safe apply`: supported; one exact text change only, with receipt and recovery
- `Import-existing lane`: supported; explicit confirm required, narrow lane only
- `DOCX export baseline`: not claimed in this first useful release
- `Markdown export`: not claimed in this first useful release
- `Text export`: not claimed in this first useful release
- `DOCX review import`: not supported yet
- `Word / Google Docs roundtrip`: not claimed
- `Structural auto-apply`: not claimed
- `Mass apply`: not claimed
- `Full sync`: not claimed

## Managed pool capacity

The canonical account-capacity target is 20 managed accounts.

The default operating contour uses a 10-account active window.
The wider managed pool is staged through 15 and then 20 accounts for ranking,
replacement, and controlled expansion.

This means the system does not need to route through all managed accounts at the same time.
Instead, it selects a healthy working subset and can pull in additional managed accounts when active accounts degrade, hit quota limits, fail authentication, or are placed on hold.

Account-level failures such as `401`, `429`, or quota exhaustion do not, by themselves, mean that the runtime architecture has failed.
They mean the system has identified a problem with a specific account and should continue operating through the remaining healthy pool.

This currently keeps managed-pool readiness bound to the canonical 20-account ceiling.
Canonical release-facing claims remain bound to committed evidence and closeout.

In short:

- `20 accounts` is the canonical managed-pool capacity target
- `10 accounts` is the default active window
- the remaining managed accounts provide replacement depth, resilience, and controlled scale headroom

## Core rule

`CLIProxyAPI` stays the engine.

`Wild Boar Proxy App` stays the managing layer.

## Repo discipline

Repo work must be synchronized to GitHub in the same closeout cycle as
verification and commit.
A local-only commit is not treated as a closed contour.

## License

Repo-authored Wild Boar Proxy code and documentation are licensed under
`AGPL-3.0-or-later`.

Third-party components and bundled helper artifacts remain under their own
upstream license terms. See `THIRD_PARTY_NOTICES.md` and `LICENSES/` for the
current boundary.

If you deploy a modified network-facing version of this software, plan to make
the corresponding source available under the AGPL terms.

See `NETWORK_SOURCE_OFFER.md` for the current minimum operator policy.
