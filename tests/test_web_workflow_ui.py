# SPDX-FileCopyrightText: 2026 Kirill Ponomarev
# SPDX-License-Identifier: AGPL-3.0-or-later

"""R64 static contracts for the registry-bound workflow product screen."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import unittest
from html.parser import HTMLParser
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
UI = ROOT / "wild_boar_proxy" / "web_design_ui"


class _IdCollector(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.ids: set[str] = set()

    def handle_starttag(self, tag: str, attrs) -> None:
        values = dict(attrs)
        if values.get("id"):
            self.ids.add(values["id"])


class WebWorkflowUiTests(unittest.TestCase):
    def test_release_start_groups_each_role_with_its_profile_and_keeps_rehearsal_in_diagnostics(self):
        start = self.html.split('class="workflow-release-only launch-desk">', 1)[1].split(
            '<div id="quickStartBanner"', 1
        )[0]
        self.assertNotIn('id="originalCheck"', start)
        self.assertNotIn('data-ui-action="refresh_health_detail"', start)
        self.assertEqual(self.html.count('data-workflow-health="quick-start"'), 1)
        diagnostics = self.html.split('id="diagnosticsScreen"', 1)[1].split('id="diagnosticsBanner"', 1)[0]
        self.assertIn('id="originalCheck"', diagnostics)
        render = self.js.split("function configureChat(profile)", 1)[1].split("async function desktopControl", 1)[0]
        self.assertIn("title.append(name, provider)", render)
        self.assertIn("label.append(title, select)", render)
        self.assertIn('select.setAttribute("aria-label", "Роль " + actor.alias)', render)

    def test_launch_mode_limits_visible_rows_and_fee_warning_to_selected_participants(self):
        node = os.environ.get("WBP_NODE_BIN") or shutil.which("node")
        if not node:
            self.skipTest("node runtime unavailable for launch mode probe")
        modes = self.js.split("function activeChatActors(mode)", 1)[1].split("function configureChat(", 1)[0]
        program = """
          const assert = require("node:assert/strict");
          const actors = [{alias: "Codex", primary: true}, {alias: "DIP", provider: "deepseek"}];
          const chatProfile = {actors, desktop_settings: true, launch_revision: "one", live_admitted: true,
            connections: [{alias: "DIP", provider: "deepseek", ready: true}]};
          const rows = actors.map(({alias}) => ({dataset: {alias}}));
          const fields = {chatMode: {}, startChat: {}, workflowOpenCompanion: {}};
          const document = {getElementById: id => fields[id], querySelectorAll: () => rows};
          const text = (id, value) => fields[id] = value;
          const chatRole = () => ({preset: ""});
          const WORKFLOW_ROLE_PRESETS = new Map(), openingCustom = false;
          let chatApiReady = true;
          function activeChatActors(mode)""" + modes + """
          function check(mode, hidden, paid, disabled) {
            fields.chatMode.value = mode;
            updateChatMode();
            assert.deepEqual(rows.map(row => row.hidden), hidden);
            assert.equal(fields.chatHint.includes("платные"), paid);
            assert.equal(fields.startChat.disabled, disabled);
            assert.equal(fields.workflowOpenCompanion.disabled, disabled);
          }
          check("chatgpt_plus_api", [false, false], true, false);
          check("api_only", [true, false], true, false);
          check("chatgpt_only", [false, true], false, false);
          chatApiReady = false;
          check("chatgpt_plus_api", [false, false], false, true);
          check("chatgpt_only", [false, true], false, false);
          chatProfile.launch_revision = "";
          check("chatgpt_only", [false, true], false, true);
          chatProfile.launch_revision = "four";
          chatApiReady = true;
          for (const [alias, provider] of [["Kimi", "kimi"], ["Check", "groq"]]) {
            actors.push({alias, provider});
            rows.push({dataset: {alias}});
            chatProfile.connections.push({alias, provider, ready: true});
          }
          check("chatgpt_plus_api", [false, false, false, false], true, false);
          check("api_only", [true, false, false, false], true, false);
          chatProfile.connections[2].ready = false;
          check("chatgpt_plus_api", [false, false, false, false], false, true);
          check("chatgpt_only", [false, true, true, true], false, false);
        """
        subprocess.run([node, "-e", program], check=True)

    def test_release_number_is_dynamic_and_launch_follows_the_role_picker(self):
        self.assertIn("attr(data-desktop-version)", self.css)
        self.assertNotRegex(self.css, r"LOCAL DESKTOP\s+\d+\.\d+")
        workspace = self.html.split('<section id="chatSettings"', 1)[1].split("</section>", 1)[0]
        self.assertLess(workspace.index('id="chatAssignments"'), workspace.index('id="startChat"'))
        self.assertIn('aria-describedby="chatHint"', workspace)
        self.assertIn('id="startChatStatus"', workspace)

    def test_restarted_panel_cannot_carry_roles_or_replay_a_launch(self):
        node = os.environ.get("WBP_NODE_BIN") or shutil.which("node")
        if not node:
            self.skipTest("node runtime unavailable for panel state test")

        def part(start, end):
            return self.js[self.js.index(start):self.js.index(end, self.js.index(start))]

        program = """
          const assert = require("node:assert/strict");
          let actionMetadata, actionPhase, sandboxActionPreflight, actionMetadataLoaded;
          let refreshButtonFeedbackTimer, reply, posts = [], reloads = 0, updates = 0;
          const fields = {chatMode: {value: "chatgpt_plus_api"}, refreshFixture: {dataset: {}}, health: {dataset: {}}};
          const document = {getElementById: id => fields[id], querySelector: () => fields.health};
          const text = (id, value) => fields[id] = value;
          const webBootstrapValue = key => { assert.equal(key, "wbp-panel-instance"); return "this"; };
          const webPostHeaders = extra => extra;
          const updateChatMode = () => {};
          const configureChat = profile => {if (!profile) chatRoles.clear(); chatProfile = profile};
          const savedRolePreset = () => null;
          const WORKFLOW_ROLE_PRESETS = new Map([["orchestrator", {}], ["developer", {}]]);
          const refresh = {addEventListener: (_, fn) => refresh.click = fn};
          const window = {location: {reload: () => reloads++}};
          const refreshCurrentSource = () => updates++;
          const profile = {desktop_settings: true, launch_revision: "revision", actors: [
              {alias: "Codex", provider: "chatgpt", primary: true}, {alias: "DIP", provider: "deepseek"}]};
          let generation = "this";
          const fetch = async (path, args) => {
            if (path === "api/actions") return {ok: true, json: async () => ({panel_instance: generation,
              action_phase: "workflow_companion", workflow_companion: profile})};
            assert.equal(path, "api/action");
            posts.push(JSON.parse(args.body));
            return {ok: reply.status === "ok", json: async () => reply};
          };
        """ + part("async function loadActionMetadata(", "async function ensureActionMetadataLoaded") + part(
            "let openingCustom =", "function updateChatMode()"
        ) + part("async function desktopControl(", "function workflowFixtureBundle(") + part(
            "function setRefreshButtonText(", "function resetRefreshButtonLabelIfIdle("
        ) + part('refresh.addEventListener("click"', "await bootstrapInitialSource(initialSource") + """
          (async () => {
            await loadActionMetadata();
            refresh.click();
            assert.equal(updates, 1);
            assert.equal(reloads, 0);
            Object.assign(chatRole(profile.actors[1]), {preset: "custom", custom: "review only"});
            reply = {status: "ok", window: 12};
            await Promise.all([openWorkflowCompanion(), openWorkflowCompanion()]);
            assert.deepEqual(posts, [{ui_action: "open_custom_codex", mode: "chatgpt_plus_api",
              roles: {Codex: "orchestrator", DIP: {custom: "review only"}}, launch_revision: "revision"}]);
            fields.chatMode.value = "chatgpt_only";
            await openWorkflowCompanion();
            assert.deepEqual(posts[1].roles, {Codex: "orchestrator"});
            fields.chatMode.value = "api_only";
            await openWorkflowCompanion();
            assert.deepEqual(posts[2].roles, {DIP: {custom: "review only"}});
            assert.equal(expiredDesktopAction({machine_error_code: "WBP_CUSTOM_BUSY"}), false);
            if (process.argv[1] === "metadata") {
              generation = "other";
              await loadActionMetadata();
            } else {
              reply = {machine_error_code: process.argv[1]};
              if (process.argv[1].includes("CSRF")) await desktopControl({}, "open_custom_settings", "result");
              else await openWorkflowCompanion();
            }
            assert.equal(panelExpired, true);
            assert.equal(chatProfile, null);
            assert.equal(chatRoles.size, 0);
            assert.equal(fields.health.dataset.ready, "false");
            setRefreshButtonFeedback("success", "Обновлено");
            assert.equal(fields.refreshFixture.textContent, "Перезагрузить панель");
            assert.equal(fields.refreshFixture.dataset.refreshState, "error");
            assert.equal(fields.refreshFixture.disabled, false);
            await openWorkflowCompanion();
            await desktopControl({}, "open_custom_settings", "result");
            assert.equal(posts.length, process.argv[1] === "metadata" ? 3 : 4);
            assert.equal(reloads, 0);
            refresh.click();
            assert.equal(reloads, 1);
            assert.equal(updates, 1);
          })().catch(error => {console.error(error); process.exitCode = 1;});
        """
        for case in ("metadata", "WEB_INGRESS_CSRF_REJECTED", "WEB_INGRESS_WEB_TOKEN_REJECTED"):
            with self.subTest(case=case):
                subprocess.run([node, "-e", program, case], check=True, timeout=10)

    def test_launch_roles_and_first_empty_instruction_across_all_team_sizes(self):
        """Exercise the actual launcher handlers with in-memory rows and no external I/O."""
        node = os.environ.get("WBP_NODE_BIN") or shutil.which("node")
        if not node:
            self.skipTest("node runtime unavailable for role selection probe")

        def part(start, end):
            return self.js[self.js.index(start):self.js.index(end, self.js.index(start))]

        program = """
          const assert = require("node:assert/strict");
          const fields = {}, posts = [];
          let focused;
          class Row {
            constructor() { this.children = []; this.dataset = {}; this.hidden = false; }
            append(...items) { this.children.push(...items); }
            replaceChildren(...items) { this.children = items; }
            focus() { focused = this; }
            setAttribute(key, value) { this[key] = value; }
          }
          const get = id => fields[id] ??= new Row();
          const text = (id, value) => get(id).textContent = value;
          const document = {getElementById: get, createElement: () => new Row(),
            querySelectorAll: selector => {
              const rows = get("chatAssignments").children;
              if (selector === "#chatAssignments [data-alias]") return rows;
              assert.equal(selector, "#chatAssignments [data-alias]:not([hidden]) textarea:not([hidden])");
              return rows.filter(r => !r.hidden && !r.children[1].hidden).map(r => r.children[1]);
            }};
          function Option(text, value) { this.text = text; this.value = value; }
          const savedRolePreset = () => null, saveRolePreset = () => {};
          const workflowDesktopRelease = () => true, webPostHeaders = x => x;
          const fetch = async (path, args) => {
            assert.equal(path, "api/action");
            posts.push(JSON.parse(args.body));
            return {ok: true, json: async () => ({status: "ok", window: 10})};
          };
        """ + part("const WORKFLOW_ROLE_PRESETS =", "let workflowActorSlots") + part(
            "let openingCustom =", "function workflowFixtureBundle("
        ) + """
          (async () => {
            const mode = get("chatMode");
            mode.options = [{}, {}, {}];
            mode.value = "chatgpt_plus_api";
            let blocked = 0;
            for (const n of [1,2,3]) {
              const actors = ["Codex","DIP","Kim","Check"].slice(0,n+1).map((alias,i) => ({
                alias, aliases:[alias], primary: !i, slot: i ? "agent_"+i : "primary",
                provider: ["chatgpt","deepseek","kimi","qwen"][i]}));
              configureChat({actors, label:"example", launch_revision:"selection-"+n, live_admitted:true,
                desktop_settings:true, connections:actors.slice(1).map(a => ({...a, ready:true}))});
              for (const key of ["chatgpt_plus_api","chatgpt_only","api_only"]) {
                mode.value = key;
                mode.onchange();
                const visible = get("chatAssignments").children.filter(r => !r.hidden);
                const expected = actors.filter(a => a.primary ? key !== "api_only" : key !== "chatgpt_only");
                assert.deepEqual(visible.map(r => r.dataset.alias), expected.map(a => a.alias));
                for (const row of visible) {
                  const alias = row.dataset.alias, select = row.children[0].children[1], field = row.children[1];
                  for (const {value} of select.children) {
                    select.value = value;
                    select.onchange();
                    const count = posts.length;
                    assert.equal(field.hidden, value !== "custom");
                    if (value === "custom") {
                      field.value = "   ";
                      field.oninput();
                      focused = null;
                      await openWorkflowCompanion();
                      assert.equal(posts.length, count);
                      assert.equal(focused, field);
                      blocked++;
                      field.value = "  instruction " + alias + "  ";
                      field.oninput();
                    }
                    await Promise.all([openWorkflowCompanion(), openWorkflowCompanion()]);
                    assert.equal(posts.length, count + 1);
                    const post = posts.at(-1);
                    assert.equal(post.mode, key);
                    assert.equal(post.launch_revision, "selection-"+n);
                    assert.deepEqual(Object.keys(post.roles), expected.map(a => a.alias));
                    const chosen = value === "custom" ? {custom:"instruction " + alias} : value;
                    assert.deepEqual(post.roles[alias], chosen);
                  }
                }
              }
            }
            assert.equal(blocked, 18);
            assert.equal(posts.length, blocked * (WORKFLOW_ROLE_PRESETS.size + 2));
          })().catch(error => {console.error(error); process.exitCode = 1;});
        """
        subprocess.run([node, "-e", program], check=True, timeout=15)

    def test_native_roster_shows_settings_without_credentials(self):
        js = (UI / "scripts" / "overview.js").read_text(encoding="utf-8")
        for field in ("customRoster", "customRosterRows", "customRosterStatus", "manageCustomRoster"):
            self.assertIn(f'id="{field}"', self.html)
            self.assertIn(f'"{field}"', js)
        self.assertIn("item.alias === actor.alias && item.provider === actor.provider && item.ready", js)
        self.assertIn("chatRoles.clear()", js)
        self.assertIn("connection.model", js)
        self.assertIn('desktopControl(event.currentTarget, "open_custom_settings", "customRosterStatus")', js)

    @classmethod
    def setUpClass(cls) -> None:
        cls.html = (UI / "index.html").read_text(encoding="utf-8")
        cls.js = (UI / "scripts" / "overview.js").read_text(encoding="utf-8")
        cls.css = (UI / "styles" / "overview.css").read_text(encoding="utf-8")

    def test_workflow_screen_has_navigation_composer_progress_and_history(self) -> None:
        parser = _IdCollector()
        parser.feed(self.html)
        required = {
            "workflowsNav",
            "workflowsScreen",
            "workflowActorList",
            "workflowStepList",
            "workflowModeControlled",
            "workflowModeLive",
            "workflowAddStep",
            "workflowRun",
            "workflowProgress",
            "workflowHistoryBody",
        }
        self.assertTrue(required.issubset(parser.ids), required - parser.ids)
        self.assertIn('data-screen-link="workflows"', self.html)
        self.assertIn('aria-live="polite"', self.html)

    def test_browser_payload_contains_intent_only(self) -> None:
        payload_source = self.js.split("function workflowRunPayload()", 1)[1].split(
            "function validateWorkflowDraft()", 1
        )[0]
        for allowed in (
            "step_request_id",
            "alias",
            "prompt",
            "role_instruction",
            "context_policy",
            "fork_from",
            "repo_touching",
        ):
            self.assertIn(allowed, payload_source)
        for forbidden in (
            "provider_id",
            "route_id",
            "slot_id",
            "binding_revision",
            "assignment_revision",
            "credential_ref",
        ):
            self.assertNotIn(forbidden, payload_source)

    def test_role_selection_serializes_only_the_effective_instruction(self) -> None:
        node = os.environ.get("WBP_NODE_BIN") or shutil.which("node")
        if not node:
            self.skipTest("node runtime unavailable for workflow payload probe")
        presets = self.js.split("const WORKFLOW_ROLE_PRESETS", 1)[1].split("let workflowActorSlots", 1)[0]
        payload = self.js.split("function workflowRunPayload()", 1)[1].split("function validateWorkflowDraft()", 1)[0]
        steps = [
            {"role_preset": "reviewer", "role_instruction": "Stale custom instruction"},
            {"role_preset": "custom", "role_instruction": "  Сравни два решения  "},
            {"role_preset": "", "role_instruction": "Stale custom instruction"},
        ]
        for index, step in enumerate(steps):
            step.update(step_request_id=f"step-{index + 1}", alias="DIP", prompt="Task", context_policy="fresh")
        program = (
            "const WORKFLOW_ROLE_PRESETS" + presets
            + f"const workflowDraftSteps = {json.dumps(steps)};\n"
            + "const document = {querySelector: () => ({value: 'live'})};\n"
            + "function workflowRunPayload()" + payload
            + "console.log(JSON.stringify(workflowRunPayload()));"
        )
        completed = subprocess.run([node, "-e", program], check=True, capture_output=True, text=True)
        outgoing = json.loads(completed.stdout)["steps"]
        self.assertIn("Проверь решение из контекста", outgoing[0]["role_instruction"])
        self.assertNotIn("Stale custom instruction", outgoing[0]["role_instruction"])
        self.assertEqual(outgoing[1]["role_instruction"], "Сравни два решения")
        self.assertNotIn("role_instruction", outgoing[2])
        self.assertTrue(all("role_preset" not in step for step in outgoing))

    def test_post_uses_shared_web_auth_headers_and_live_is_server_gated(self) -> None:
        run_source = self.js.split("async function runWorkflowControl()", 1)[1].split(
            "function operatorSetText", 1
        )[0]
        self.assertIn('fetch("api/workflow/run"', run_source)
        self.assertIn('webPostHeaders({ "Content-Type": "application/json" })', run_source)
        self.assertIn('liveInput.disabled = !liveAdmitted || source !== "live"', self.js)
        self.assertIn('workflowExecutionAdmitted = source === "live"', self.js)
        self.assertIn('run.disabled = !workflowExecutionAdmitted', self.js)
        render = self.js.split("function renderWorkflowControl(", 1)[1].split("function workflowRunPayload", 1)[0]
        self.assertIn("executionReady && (controlledAdmitted || liveAdmitted)", render)
        self.assertNotIn("design_gate_earned", render)
        self.assertIn("workflowRunning || !workflowExecutionAdmitted", run_source)

    def test_keyboard_and_mobile_contracts_are_present(self) -> None:
        self.assertIn('event.metaKey || event.ctrlKey', self.js)
        self.assertIn('@media (max-width: 560px)', self.css)
        self.assertIn('.workflow-control-layout', self.css)
        self.assertIn('font-size: 16px;', self.css)

    def test_companion_keeps_workflow_drafts_local_and_uses_plain_text(self) -> None:
        chat = self.js.split("function openWorkflowCompanion()", 1)[1].split("function workflowFixtureBundle", 1)[0]
        self.assertIn('id="workflowCompanionBar" hidden', self.html)
        self.assertIn('actionPhase === "workflow_companion"', self.js)
        self.assertIn('chatRole(actor)', chat)
        self.assertIn('ui_action: "open_custom_codex", mode, roles', chat)
        self.assertIn('launch_revision: chatProfile.launch_revision', chat)
        self.assertIn('packet.machine_error_code === "WBP_CUSTOM_LAUNCH_CHANGED"', chat)
        self.assertIn('chatProfile?.launch_revision !== profile?.launch_revision', self.js)
        for forbidden in ('window.open', 'showModal', 'workflowDraftSteps', 'step.prompt', 'innerHTML',
                          'message_workflow_chat', 'delegate_workflow_chat', 'session'):
            self.assertNotIn(forbidden, chat)
        self.assertNotIn('workflowCompanionTemplate', self.html)
        self.assertIn('text("sidebarStatus", workflowExecutionAdmitted', self.js)

    def test_native_roles_match_workflow_roles(self) -> None:
        from wild_boar_proxy.custom_client import ROLES
        import re

        presets = self.js.split("const WORKFLOW_ROLE_PRESETS = new Map([", 1)[1].split("]);", 1)[0]
        roles = re.findall(r'\["(\w+)", \{\s+label: "([^"]+)",\s+instruction: "([^"]+)"', presets)
        self.assertEqual({key: (title, role) for key, title, role in roles}, {k: v for k, v in ROLES.items() if k})

    def test_javascript_is_syntactically_valid(self) -> None:
        node = Path(
            os.environ.get("WBP_NODE_BIN")
            or Path.home()
            / ".cache/codex-runtimes/codex-primary-runtime/dependencies/node/bin/node"
        )
        if not node.is_file():
            fallback_node = shutil.which("node")
            if not fallback_node:
                self.skipTest("node runtime unavailable for JavaScript syntax probe")
            node = Path(fallback_node)
        completed = subprocess.run(
            [str(node), "--check", str(UI / "scripts" / "overview.js")],
            check=False,
            capture_output=True,
            text=True,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)


if __name__ == "__main__":
    unittest.main()
