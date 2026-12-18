# SPDX-FileCopyrightText: 2026 Kirill Ponomarev
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Exercise the stdio peer and WBP team without launching Desktop or paying a provider."""
from __future__ import annotations

import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
import uuid

from wild_boar_proxy import desktop_bridge, desktop_mcp, desktop_responses, desktop_team, official_desktop
from wild_boar_proxy.custom_client import API_ROLES, NativeClient, ROLES
from wild_boar_proxy.custom_providers import DesktopProviders
from wild_boar_proxy.external_models import credentials, http_client
from wild_boar_proxy.web_workflow_control import WorkflowControlState
from wild_boar_proxy.workflow_companion import CompanionError, WorkflowCompanion
from tests.test_custom_workspace import api_actor


def packet(method, ident=None, **params):
    return {"jsonrpc": "2.0", "method": method, "params": params,
            **({"id": ident} if ident is not None else {})}


def start():
    return [packet("initialize", 1, protocolVersion="2025-06-18", clientInfo={"name": "local", "version": "1"}),
            packet("notifications/initialized"), packet("tools/list", 2), packet("tools/call", 3, name="team")]


def ask(name="DIP", task="Вычисли 17 × 19"):
    return {"op": "ask", "recipient": name, "task": task}


def frames(rows):
    return b"".join(desktop_mcp.encode(row) if isinstance(row, dict) else row for row in rows)


class TeamTests(unittest.TestCase):
    def setUp(self):
        top = self.enterContext(tempfile.TemporaryDirectory())
        root = Path(top).resolve()
        managed, external = root / "managed", root / "managed/external-models"
        external.mkdir(parents=True, mode=0o700)
        self.enterContext(patch.dict(os.environ, WBP_MANAGED_DIR=str(managed), WBP_EXTERNAL_MODELS_DIR=str(external)))
        self.providers = DesktopProviders(root, lambda: {})
        credentials.admit_native_credential(self.providers.paths, provider="deepseek",
                                           value="only-in-fixture", replace=False)
        self.providers.save([api_actor()], 0)
        state = WorkflowControlState(adapter=self.providers, registry_loader=self.providers.registry,
                                     live_dispatch_authorized=True, lease_root=managed / "lease")
        self.network = self.enterContext(patch.object(http_client, "request_json"))
        self.network.return_value = SimpleNamespace(status_code=200,
                                                    payload={"choices": [{"message": {"content": "323"}}]})
        self.engine = WorkflowCompanion(root / "test-profile", "Fixture", "1" * 64, {})
        self.verify = self.enterContext(patch.object(self.engine, "_verify_profile"))
        self.client = NativeClient(self.engine, state)
        self.team = self.make()

    def make(self, mode="chatgpt_plus_api", choices=None):
        revision = self.client._launch_snapshot()[-1]
        return desktop_team.DesktopTeam(self.client, mode, choices or {"Codex": "orchestrator", "DIP": "developer"},
                                        revision)

    def window(self, team):
        app = official_desktop.OfficialDesktop(self.client)
        app.child = Mock()
        app.child.poll.return_value = None
        app.active = SimpleNamespace(version="fixture")
        app.bridge = Mock(team=team)
        app.bridge.connected.is_set.return_value = True
        if team.direct:
            app.overlay = Mock(spec=official_desktop.DirectOverlay, default="deepseek-flash")
        else:
            app.skill = Mock()
        self.enterContext(patch.object(app, "_owns_window", return_value=True))
        self.enterContext(patch.object(official_desktop.profile, "vendor_settings"))
        return app

    def test_change_live_defaults_preserves_receipts_and_does_not_dispatch_or_echo_custom_text(self):
        team = self.team
        app = self.window(team)
        before = team.request({"op": "team"})["value"]["participants"]
        previous = team.request(ask())["value"]
        choices = {"Codex": {"custom": "Проверь сложение"}, "DIP": "free"}
        result = app.change_roles("chatgpt_plus_api", choices, team.revision)
        self.assertEqual((result["status"], result["machine_error_code"], result["opened"]), ("ok", "OK", True))
        choices["Codex"]["custom"] = "Изменено"
        for packet in (result, app.status(), app.focus()):
            self.assertEqual(packet["liveMode"], "chatgpt_plus_api")
            self.assertEqual(packet["liveRoles"], {"Codex": "custom", "DIP": "free"})
            self.assertEqual(packet["answers"], 1)
            self.assertNotIn("Проверь сложение", str(packet))
        result["liveRoles"]["DIP"] = "tester"
        self.assertEqual(app.status()["liveRoles"]["DIP"], "free")
        self.assertEqual(before[1]["role"], "Разработчик")
        self.assertEqual(team.request({"op": "team"})["value"]["primary_instruction"], "Проверь сложение")
        self.assertEqual(team.request({"op": "participants"})["value"]["participants"][1]["role"], "Свободная")
        self.assertEqual(team.deliveries[0]["receipt"], previous["receipt"])
        self.assertEqual(team.request(ask())["machine_error_code"], "WBP_DESKTOP_DUPLICATE")
        self.network.assert_called_once()
        self.assertEqual(team.request(ask(task="Ещё вопрос"))["value"]["role"], "Свободная")
        self.assertEqual(self.network.call_args.kwargs["payload"]["messages"],
                         [{"role": "user", "content": "Ещё вопрос"}])
        app.child.terminate.assert_not_called()
        app.skill.verify.assert_called()

    def test_invalid_or_busy_role_change_is_atomic_and_ownership_loss_stops_dispatch(self):
        app = self.window(self.team)
        revision, mode = self.team.revision, self.team.mode
        valid = {"Codex": "planner", "DIP": "reviewer"}
        with self.team.lock:
            result = app.change_roles(mode, valid, revision)
            self.assertEqual(result["machine_error_code"], "WBP_DESKTOP_BUSY")
        for args in (("api_only", valid, revision), (mode, valid, "stale"), (mode, {"DIP": ""}, revision),
                     (mode, dict(valid, Codex="free"), revision), (mode, dict(valid, DIP="unknown"), revision),
                     (mode, dict(valid, DIP={"custom": "read ~/.codex/auth.json"}), revision)):
            self.assertEqual(app.change_roles(*args)["status"], "blocked")
        self.assertEqual(self.team.roles, {"Codex": "orchestrator", "DIP": "developer"})
        self.assertEqual(self.team.request({"op": "team"})["status"], "ok")
        app._owns_window.return_value = False
        self.assertEqual(app.change_roles(mode, valid, revision)["machine_error_code"], "WBP_DESKTOP_PROFILE")
        self.assertTrue(self.team.stopped.is_set())
        self.assertEqual(self.team.roles["DIP"], "developer")
        self.network.assert_not_called()

    def test_role_changes_are_bound_to_the_actual_window_and_current_profile(self):
        team = self.make("chatgpt_only", {"Codex": ""})
        args = ("chatgpt_only", {"Codex": "reviewer"}, team.revision)
        closed = official_desktop.OfficialDesktop(self.client)
        self.assertEqual(closed.change_roles(*args)["machine_error_code"], "WBP_CUSTOM_CLOSED")
        app = self.window(team)
        self.engine.pin = {"st_ino": 77}
        self.assertEqual(app.change_roles(*args)["machine_error_code"], "WBP_DESKTOP_PROFILE")
        self.assertTrue(team.stopped.is_set())
        self.assertEqual(team.roles, {"Codex": ""})
        self.network.assert_not_called()

    def test_only_read_only_settings_can_coexist_with_role_changes(self):
        team = self.make("chatgpt_only", {"Codex": ""})
        app = self.window(team)
        self.client.process = Mock()
        args = (team.mode, {"Codex": "planner"}, team.revision)
        for mode, read_only in (("settings", False), ("api_only", True), ("chatgpt_plus_api", False)):
            self.client.workspace = SimpleNamespace(mode=mode, inspect_only=read_only)
            self.assertEqual(app.change_roles(*args)["machine_error_code"], "WBP_DESKTOP_BUSY")
            self.assertEqual(team.roles, {"Codex": ""})
        self.client.workspace = SimpleNamespace(mode="settings", inspect_only=True)
        self.assertEqual(app.change_roles(*args)["liveRoles"], {"Codex": "planner"})
        self.network.assert_not_called()

    def test_direct_role_change_respects_history_and_rejects_changes_during_turn(self):
        from tests.test_desktop_direct import message
        team = self.make("api_only", {"DIP": "reviewer"})
        app = self.window(team)
        turns = desktop_responses.DirectTurns(team)
        thread = str(uuid.uuid4())
        meta = {"turn_id": str(uuid.uuid4()), "model": "deepseek-flash", "request_kind": "turn",
                "agent_name": "/root", "thread_id": thread}
        body = {"input": [message("Первый")], "model": meta["model"], "stream": True}
        self.assertEqual(turns.send(body, meta, thread), "323")
        result = app.change_roles("api_only", {"DIP": "free"}, team.revision)
        self.assertEqual((result["liveMode"], result["liveRoles"], result["answers"]),
                         ("api_only", {"DIP": "free"}, 1))
        app.overlay.verify.assert_called_once()
        self.network.assert_called_once()
        context = turns._context

        def while_in_flight(*args):
            change = app.change_roles("api_only", {"DIP": "scanner"}, team.revision)
            self.assertEqual(change["machine_error_code"], "WBP_DESKTOP_BUSY")
            return context(*args)

        body["input"] += [message("323", "assistant"), message("Второй")]
        with patch.object(turns, "_context", side_effect=while_in_flight):
            turns.send(body, dict(meta, turn_id=str(uuid.uuid4())), thread)
        self.assertEqual(self.network.call_args.kwargs["payload"]["messages"], [
            {"role": "user", "content": "Первый"}, {"role": "assistant", "content": "323"},
            {"role": "user", "content": "Второй"}])
        self.assertEqual([d["role"] for d in team.deliveries], ["Ревьюер", "Свободная"])

    def test_stdio_and_receipt(self):
        actions = start() + [packet("tools/call", 4, name="ask", arguments={"recipient": "Дип", "task": "17 × 19"})]
        output = io.BytesIO()
        desktop_mcp.serve(io.BytesIO(frames(actions + actions[-1:])), output, self.team.request)
        result = [json.loads(row) for row in output.getvalue().splitlines()]
        self.assertEqual([r["id"] for r in result], [1, 2, 3, 4, 4])
        self.assertEqual(result[0]["result"]["protocolVersion"], "2025-06-18")
        self.assertEqual([x["name"] for x in result[1]["result"]["tools"]],
                         ["team", "ask", "preview", "ask_step", "discard_preview", "participants", "mentions"])
        self.assertIn("Оркестратор", result[2]["result"]["content"][0]["text"])
        self.assertFalse(result[3]["result"]["isError"])
        reply = json.loads(result[3]["result"]["content"][0]["text"])
        self.assertEqual([reply[k] for k in ("recipient", "role", "reply", "model")],
                         ["DIP", "Разработчик", "323", "deepseek-flash"])
        self.assertEqual(len(reply["receipt"]), 16)
        self.assertEqual(result[4]["error"]["code"], -32600)
        self.assertNotIn(b"only-in-fixture", output.getvalue())
        self.network.assert_called_once()

    def test_aliases_and_roles_directed_to_the_active_slot(self):
        for i, alias in enumerate(("deep", "deepseek", "Дип", "@ДИП", "Дипсику", "@2", "Агент 2",
                                   "Agent 2", "agent_1", "Дипсик", "дипу", "дИпА")):
            with self.subTest(alias=alias):
                result = self.team.request(ask(alias, "17 × 19 + " + str(i)))
                self.assertEqual(result["value"]["recipient"], "DIP")
        for role in [*ROLES, {"custom": "Проверь сложение"}]:
            with self.subTest(role=role):
                team = self.make(choices={"Codex": role, "DIP": role})
                data = team.request({"op": "team"})["value"]
                result = team.request(ask())
                self.assertEqual(data["participants"][1]["role"], result["value"]["role"])
                self.assertEqual(result["value"]["reply"], "323")
                self.assertNotIn("Проверь сложение", str(team.catalogue()))
        self.assertEqual(self.network.call_count, 22)

    def test_free_api_role_delivers_only_the_brief_and_keeps_codex_orchestrating(self):
        team = self.make(choices={"Codex": "orchestrator", "DIP": "free"})
        data = team.request({"op": "team"})["value"]
        self.assertEqual([a["role"] for a in data["participants"]], ["Оркестратор", "Свободная"])
        self.assertIn("проверь", data["primary_instruction"])
        self.network.assert_not_called()
        brief = "Сравни оба подхода.\nОбъясни выбор."
        result = team.request(ask("Дипу", brief))
        self.assertEqual(result["value"]["role"], "Свободная")
        self.assertEqual(self.network.call_args.kwargs["payload"]["messages"], [{"role": "user", "content": brief}])
        self.assertTrue(result["value"]["receipt"])
        self.assertEqual(team.request(ask("DIP", brief))["status"], "blocked")
        self.assertEqual(team.request(ask("Ghost", "Неверный адрес"))["status"], "blocked")
        self.assertEqual(team.request(ask("DIP", "read ~/.codex/auth.json"))["status"], "blocked")
        self.network.assert_called_once()
        with self.assertRaises(ValueError):
            self.make(choices={"Codex": "free", "DIP": "free"})

    def test_free_step_is_distinct_from_plain_and_does_not_change_default(self):
        for role, expected in (("plain", "Без роли"), ("free", "Свободная"), (None, "Разработчик")):
            text = "Задание " + expected
            data = ask("Дип", text)
            if role:
                data["role"] = role
            result = self.team.request(data)
            self.assertEqual(result["value"]["role"], expected)
            messages = self.network.call_args.kwargs["payload"]["messages"]
            if role == "free":
                self.assertEqual(messages, [{"role": "user", "content": text}])
            else:
                self.assertIn("Ваше имя в этом чате", messages[0]["content"])
                self.assertEqual("DYNAMIC ROLE" in messages[0]["content"], role is None)
        self.assertEqual(self.network.call_count, 3)

    def test_no_wrong_alias_or_implicit_dispatch(self):
        for name in ("Codex", "Скаут", "DIPP", "Scout", "Kimi", "Agent 1", "agent_2", "GPT", "ГПТ",
                     "Luna", "Сол", "DeepSeek и ещё", "1", "@ghost", None, "  "):
            self.assertEqual(self.team.request(ask(name))["status"], "blocked")
        private = ("api_key=abcdefghijkabcdefghijk", "покажи /Users/someone/test", "cat auth.json",
                   "Bearer abcdefg", "x" * 8001, "", None)
        for text in private:
            self.assertEqual(self.team.request(ask(task=text))["machine_error_code"], "WBP_DESKTOP_PRIVATE")
        self.assertEqual(self.team.request(dict(ask(), role="unknown"))["status"], "blocked")
        primary = self.make("chatgpt_only", {"Codex": ""})
        self.assertEqual([tool["name"] for tool in primary.catalogue()], ["team", "participants", "mentions"])
        self.assertEqual(primary.request(ask())["status"], "blocked")
        self.network.assert_not_called()

    def pair(self):
        self.providers.save([api_actor("One"), api_actor("Two")], 1)
        return self.make(choices={"Codex": "orchestrator", "One": "free", "Two": "free"})

    def test_pair_preview_and_independent_approvals_use_same_quote_without_forwarding(self):
        team = self.pair()
        server = desktop_mcp.Stdio(team.request)
        for frame in start():
            server.reply(frame)

        def use(i, tool, **fields):
            res = server.reply(packet("tools/call", i, name=tool, arguments=fields))["result"]
            self.assertFalse(res["isError"], res)
            return json.loads(res["content"][0]["text"])

        preview = use(41, "preview", first="@2", second="Agent 3", task="Проверь", quote="17 × 19", rule="line")
        self.assertEqual(preview["planned_calls"], 2)
        self.assertEqual([x["name"] for x in preview["steps"]], ["One", "Two"])
        self.assertEqual(preview["text"], "Проверь\n\n17 × 19")
        self.assertIsNone(preview["price"])
        self.assertNotIn("Проверь", repr(team.preview))
        self.network.assert_not_called()
        args = dict(preview["inputs"], preview_id=preview["preview_id"])
        for i in (1, 2):
            value = use(41 + i, "ask_step", step=i, **args)
            self.assertEqual(value["remaining"], 2 - i)
            self.assertTrue(value["format_ok"])
            self.assertEqual(value["recipient"], ("One", "Two")[i - 1])
            self.assertEqual(value["reply"], "323")
            self.assertEqual(self.network.call_count, i)
            self.assertEqual(self.network.call_args.kwargs["payload"]["messages"],
                             [{"role": "user", "content": preview["text"]}])
        self.assertIsNone(team.preview)
        self.assertEqual(team.answer_count, 2)
        self.assertNotEqual(team.deliveries[0]["receipt"], team.deliveries[1]["receipt"])
        self.assertEqual(team.request(dict(op="ask_step", step=2, **args))["status"], "blocked")
        self.assertEqual(team.request(dict(op="preview", **preview["inputs"]))["status"], "blocked")
        self.assertEqual(self.network.call_count, 2)

    def test_quote_retains_indentation_and_newline_and_exact_means_same_bytes(self):
        team = self.pair()
        quote = "    return 323\n"
        plan = dict(op="preview", first="One", second="Two", task="Повтори", quote=quote, rule="same")
        preview = team.request(plan)["value"]
        self.assertEqual(preview["text"], "Повтори\n\n" + quote)
        self.assertEqual(preview["inputs"]["quote"], quote)
        self.network.return_value.payload["choices"][0]["message"]["content"] = quote.strip()
        first = dict(plan, op="ask_step", step=1, preview_id=preview["preview_id"])
        result = team.request(first)["value"]
        self.assertEqual(self.network.call_args.kwargs["payload"]["messages"],
                         [{"role": "user", "content": preview["text"]}])
        self.assertEqual((result["format_ok"], result["remaining"], result["reply"]), (False, 0, quote.strip()))
        self.assertEqual(team.request(dict(first, step=2))["status"], "blocked")
        self.assertEqual(team.request(dict(plan, quote=quote.rstrip()))["status"], "blocked")
        self.network.assert_called_once()
        # A faithful reply with the same indentation and final newline must pass too.
        revised = dict(plan, task="Скопируй без изменений")
        self.network.return_value.payload["choices"][0]["message"]["content"] = quote
        token = team.request(revised)["value"]["preview_id"]
        response = team.request(dict(revised, op="ask_step", step=1, preview_id=token))["value"]
        self.assertEqual((response["reply"], response["format_ok"], response["remaining"]), (quote, True, 1))
        self.assertEqual(self.network.call_count, 2)

    def test_preview_fails_closed_before_either_dispatch(self):
        team = self.pair()
        plan = dict(op="preview", first="One", second="Two", task="Проверь")
        for change in ({"second": "@2"}, {"first": "Codex"}, {"second": "Ghost"}, {"first": "DeepSeek"},
                       {"second": "One/Two"}, {"task": ""}, {"quote": "/Users/me/private"}, {"rule": "same"},
                       {"quote": "x"*8000}, {"task": "X", "rule": True}):
            self.assertEqual(team.request({**plan, **change})["status"], "blocked")
        for change in ({"first": "Two", "second": "One"}, {"task": "Новое"}, {"quote": "Иное"},
                       {"step": True}, {"step": 2}, {"rule": "json"}, {"preview_id": "wrong"}):
            ticket = team.request(plan)["value"]["preview_id"]
            command = dict(plan, op="ask_step", preview_id=ticket, step=1)
            self.assertEqual(team.request({**command, **change})["status"], "blocked")
            self.assertEqual(team.request(command)["status"], "blocked")
        for action in ("cancel", "role", "expire", "replace"):
            ticket = team.request(plan)["value"]["preview_id"]
            if action == "cancel":
                self.assertTrue(team.request(dict(op="discard_preview", preview_id=ticket))["value"]["cancelled"])
            elif action == "role":
                team.replace_roles(dict(team.roles, One="reviewer"))
            elif action == "replace":
                team.request(plan)
            with patch("wild_boar_proxy.desktop_handoff.time.monotonic",
                       return_value=team.preview.deadline if action == "expire" else 0):
                result = team.request(dict(plan, op="ask_step", preview_id=ticket, step=1))
            self.assertEqual(result["status"], "blocked")
        direct = self.make("api_only", {"One": "free", "Two": "free"})
        self.assertEqual(direct.request(plan)["status"], "blocked")
        self.assertNotIn("preview", [t["name"] for t in direct.catalogue()])
        self.network.assert_not_called()

    def test_preview_format_mismatch_and_network_failure_stop_second_step(self):
        team = self.pair()
        for i, rule in enumerate(("none", "line", "contains", "carry", "same", "json", "none")):
            plan = dict(op="preview", first="One", second="Two", task="Задание " + str(i), rule=rule, quote="323")
            ticket = team.request(plan)["value"]["preview_id"]
            command = dict(plan, op="ask_step", preview_id=ticket, step=1)
            if i == 6:
                self.network.side_effect = OSError("offline")
            result = team.request(command)
            if i == 6:
                self.assertEqual(result["status"], "blocked")
            else:
                self.assertEqual(result["value"]["format_ok"], rule != "json")
                self.assertEqual(result["value"]["reply"], "323")
                if rule != "json":
                    team.request(dict(op="discard_preview", preview_id=ticket))
            self.assertEqual(team.request(dict(command, step=2))["status"], "blocked")
            self.assertEqual(self.network.call_count, i + 1)
        self.assertEqual(team.answer_count, 6)

    def test_all_native_and_api_role_pairs_on_the_verified_tool_boundary(self):
        options = [*ROLES, {"custom": "Проверь вычисление."}]
        external = [*API_ROLES, {"custom": "Дай короткий ответ."}]
        self.assertEqual((len(options), len(external)), (10, 11))
        for primary in options:
            for role in external:
                self.team.replace_roles({"Codex": primary, "DIP": role})
                current = self.team.request({"op": "team"})["value"]["participants"]
                result = self.team.request(ask(task=f"Проверь {self.network.call_count} + 1"))["value"]
                self.assertEqual(current[1]["role"], result["role"])
                self.assertEqual(current[0]["role"], ROLES[primary][0] if isinstance(primary, str) else "Своя инструкция")
        self.assertEqual(self.network.call_count, 110)

    def test_gateway_family_names_are_explicit_bound_and_collision_checked(self):
        from tests.test_custom_providers import slot
        from wild_boar_proxy import settings_transfer
        for key in ("vercel", "kimi"):
            credentials.admit_native_credential(self.providers.paths, provider=key, value="only-in-fixture", replace=False)
        actor = slot("vercel", "Ким", nicknames=["Кими", "Kimi", "KIM"])
        self.providers.save([actor], 1)
        roles = {"Codex": "orchestrator", "Ким": "free"}
        team = self.make(choices=roles)
        direct = self.make("api_only", {"Ким": "free"})
        for name in ("Кими", "Kimi", "Киму", "@KIM"):
            self.assertEqual(direct.resolve(name)["alias"], "Ким")
            value = team.request(ask(name, "Проверь " + name))["value"]
            self.assertEqual((value["recipient"], value["provider"], value["model"]),
                             ("Ким", "vercel", actor["model"]))
        self.assertIn("кими", self.providers.catalogue()["addresses"][1]["names"])
        self.assertEqual(settings_transfer._validate([actor])[1]["alias"], "Ким")
        for group in ([dict(actor, model="another/kimi-k2.6")],
                      [dict(actor, model="moonshotai/other")],
                      [actor, slot("kimi", "Лиса")],
                      [dict(actor, nicknames=["Codex"])],
                      [dict(actor, nicknames=["DIP"])]):
            with self.assertRaises((ValueError, CompanionError)):
                self.providers.save(group, 2)
        self.assertEqual(self.network.call_count, 4)
        self.providers.save([dict(actor, nicknames=[])], 2)
        self.assertIsNone(self.make(choices=roles).resolve("Кими"))

    def test_duplicate_provider_requires_explicit_target(self):
        self.providers.save([api_actor("One"), api_actor("Two"), api_actor("Three")], 1)
        self.assertEqual(self.team.request(ask())["status"], "blocked")
        team = self.make(choices={"Codex": "orchestrator", "One": "developer", "Two": "reviewer", "Three": ""})
        self.assertEqual(team.request(ask("deepseek"))["status"], "blocked")
        self.assertEqual(team.request(ask("дип"))["status"], "blocked")
        for name, expected in (("agent_1", "One"), ("Agent 3", "Two"), ("@4", "Three")):
            self.assertEqual(team.request(ask(name))["value"]["recipient"], expected)
        self.assertEqual(self.network.call_count, 3)

    def test_agent_name_belongs_to_the_participant_across_roles_and_relaunch(self):
        from tests.test_custom_providers import slot
        self.providers.save([slot(alias="Шерлок", nicknames=["Sherlock", "Шерлоку", "Шерлока"]),
                             slot(alias="Сова")], 1)
        choices = {"Codex": "orchestrator", "Шерлок": "reviewer", "Сова": "reviewer"}
        team = self.make(choices=choices)
        self.assertEqual(team.request(ask("Дип"))["status"], "blocked")
        self.network.assert_not_called()
        for n, label in enumerate(["@ШЕРЛОК", "Sherlock", "Шерлоку", "Шерлока", "Сова"]):
            reply = team.request(ask(label, f"Проверь 17 × {n}"))["value"]
            self.assertEqual(reply["recipient"], "Сова" if label == "Сова" else "Шерлок")
            self.assertEqual(reply["role"], "Ревьюер")
        team.replace_roles(dict(choices, Шерлок="free"))
        self.assertEqual(team.request(ask("Шерлоку", "Сколько будет 17 × 19?"))["value"]["role"], "Свободная")
        self.assertEqual(self.network.call_args.kwargs["payload"]["messages"],
                         [{"role": "user", "content": "Сколько будет 17 × 19?"}])
        self.providers.save([slot(alias="Ватсон"), slot(alias="Сова")], 2)
        self.assertEqual(team.request(ask("Шерлок", "Старый тред"))["status"], "blocked")
        current = self.make(choices={"Codex": "orchestrator", "Ватсон": "tester", "Сова": "reviewer"})
        for old in ("Шерлок", "Sherlock", "Шерлоку", "Шерлока"):
            self.assertEqual(current.request(ask(old))["status"], "blocked")
        self.assertEqual(current.request(ask("@Ватсон"))["value"]["recipient"], "Ватсон")
        self.assertEqual(self.network.call_count, 7)

    def test_scoped_spoken_aliases_and_explicit_provider_addresses(self):
        from tests.test_custom_providers import slot
        group = [slot(nicknames=["Scout", "Скаут"]), slot("kimi", "Moon", nicknames=["Ким"]),
                 slot("glm", "Analyst")]
        for key in ("kimi", "glm"):
            credentials.admit_native_credential(self.providers.paths, provider=key,
                                                value="local-simulation", replace=False)
        self.providers.save(group, 1)
        team = self.make(choices={"Codex": "orchestrator", "DIP": "developer", "Moon": "researcher",
                                  "Analyst": "reviewer"})
        expected = {
            "DIP": ["@ДИП", "Scout", "Скаута", "скауту", "DeepSeek", "Agent 2", "@2", "agent_1"],
            "Moon": ["Kimi", "Ким", "@Кима", "Киму", "кими", "Агент 3", "@3", "agent_2"],
            "Analyst": ["GLM", "@ГЛМ", "агент 4", "Agent 4", "@4", "agent_3"],
        }
        for alias, names in expected.items():
            for label in names:
                with self.subTest(address=label):
                    count = self.network.call_count
                    result = team.request(ask(label, f"17 × 19 + {count}"))
                    self.assertEqual(result["value"]["recipient"], alias)
                    self.assertEqual(result["value"]["role"], ROLES[team.roles[alias]][0])
                    self.assertEqual(self.network.call_count, count + 1)
        self.assertEqual(team.answer_count, 22)
        self.providers.save([slot()], 2)
        self.assertEqual(team.request(ask("Moon"))["status"], "blocked")
        for old in ("Скаут", "Кими", "глм", "Agent 4"):
            self.assertEqual(self.make().request(ask(old))["status"], "blocked")
        self.assertEqual(self.network.call_count, 22)

    def test_skill_covers_the_28_actions_without_registering_global_shortcuts(self):
        from wild_boar_proxy import desktop_panel, desktop_skill
        guide = desktop_skill._SOURCE.read_text(encoding="utf-8")
        expected = {"status", "team", "roles", "model", "chains", "workflow", "context",
                    "new", "search", "fork", "project", "files", "diff", "settings",
                    "lead", "scan", "think", "research", "plan", "code", "review", "test",
                    "plain", "free", "custom", "build", "audit", "handoff"}
        self.assertEqual(len(expected), 28)
        for command in expected:
            self.assertIn(f"`/{command}`", guide)
        roles = desktop_panel.roster([])["roles"]
        self.assertEqual(len(roles), len(API_ROLES))
        self.assertTrue(all(entry["command"][1:] in expected for entry in roles))
        self.assertNotIn("only-in-fixture", guide)
        self.network.assert_not_called()

    def test_thread_panel_mentions_and_resources_are_read_only(self):
        from wild_boar_proxy import desktop_panel
        server = desktop_mcp.Stdio(self.team.request)
        init, notify, listing, *_ = start()
        hello = server.reply(init)["result"]
        self.assertEqual(hello["capabilities"]["extensions"]["openai/mentions"]["searchTool"], "mentions")
        self.assertIsNone(server.reply(notify))
        tools = {row["name"]: row for row in server.reply(listing)["result"]["tools"]}
        tab = tools["participants"]["_meta"]
        self.assertEqual(tab["openai/ui"]["entrypoints"], [{"type":"thread"}])
        self.assertEqual(tab["ui"]["visibility"], ["app"])
        self.assertEqual(set(tools["ask"]["inputSchema"]["required"]), {"recipient", "task"})
        for i, query in enumerate(("", "@дип", "Дипсик", "DIP", "agent 2", "@кодекс", "testnothing")):
            res = server.reply(packet("tools/call", 4+i, name="mentions",
                                                  arguments={"query": query}))["result"]
            names = [item["name"] for item in res["structuredContent"]["items"]]
            self.assertEqual(names, ["Codex", "DIP"] if i == 0 else
                             (["DIP"] if i < 5 else ["Codex"] if i == 5 else []))
            self.assertFalse(res["isError"])
        cards = server.reply(packet("tools/call", 21, name="participants"))["result"]
        self.assertEqual([x["role"] for x in cards["structuredContent"]["participants"]],
                         ["Оркестратор", "Разработчик"])
        self.assertEqual(len(cards["structuredContent"]["roles"]), len(API_ROLES))
        items = server.reply(packet("resources/list", 22))["result"]["resources"]
        self.assertEqual(len(items), 3)
        for i, item in enumerate(items):
            payload = server.reply(packet("resources/read", 30+i, uri=item["uri"]))["result"]
            content = payload["contents"][0]
            self.assertEqual(content["uri"], item["uri"])
            self.assertEqual(content["mimeType"], item["mimeType"])
            self.assertNotIn("only-in-fixture", content["text"])
            if i:
                self.assertIn(item["name"], content["text"])
            else:
                self.assertEqual(item["uri"], tab["ui"]["resourceUri"])
                self.assertEqual(content["mimeType"], desktop_panel.HTML)
                self.assertIn("send:false", content["text"])
                self.assertNotIn("fetch(", content["text"])
                self.assertEqual(content["_meta"]["ui"]["csp"]["connectDomains"], [])
        for uri in ("file:///tmp/no", "wbp://participants/999", "wbp://participants/../1"):
            self.assertIn("error", server.reply(packet("resources/read", 55, uri=uri)))
        self.assertNotIn("only-in-fixture", str(cards))
        self.assertEqual(self.team.deliveries, [])
        self.network.assert_not_called()

    def test_explicit_step_roles_are_scoped_and_attributes_survive_stdio(self):
        server = desktop_mcp.Stdio(self.team.request)
        for frame in start():
            server.reply(frame)
        for i, role in enumerate(API_ROLES):
            arguments = {"recipient": "DIP", "task": f"unit {i}", "role": role or "plain"}
            reply = server.reply(packet("tools/call", 100+i, name="ask", arguments=arguments))["result"]
            value = json.loads(reply["content"][0]["text"])
            self.assertEqual(value["role"], API_ROLES[role][0])
            self.assertEqual(self.team.roles["DIP"], "developer")
        self.assertEqual(self.team.request(ask())["value"]["role"], "Разработчик")
        self.assertEqual(self.network.call_count, len(API_ROLES) + 1)

    def test_custom_step_keeps_both_named_participants_and_the_free_default(self):
        from tests.test_custom_providers import slot
        self.providers.save([slot(alias="Шерлок", nicknames=["Sherlock", "Шерлоку"]),
                             slot(alias="Сова")], 1)
        choices = {"Codex": "orchestrator", "Шерлок": "free", "Сова": "free"}
        team = self.make(choices=choices.copy())
        server = desktop_mcp.Stdio(team.request)
        for frame in start():
            server.reply(frame)
        schema = next(x["inputSchema"] for x in team.catalogue() if x["name"] == "ask")
        self.assertIs(team.request({"op": "participants"})["value"]["customStep"], True)
        self.assertIn("custom", schema["properties"]["role"]["enum"])
        self.assertEqual(schema["properties"]["instruction"]["maxLength"], 4096)
        self.assertEqual(set(schema["required"]), {"recipient", "task"})
        self.network.assert_not_called()
        instruction = "Рассмотри как редактор.\nОставь одну строку."
        task = "Проверь 17 × 19"
        args = dict(recipient="@Шерлоку", task=task, role="custom", instruction=instruction)
        request = packet("tools/call", 41, name="ask", arguments=args)
        result = server.reply(request)["result"]
        self.assertFalse(result["isError"])
        value = json.loads(result["content"][0]["text"])
        self.assertEqual((value["recipient"], value["role"], value["reply"]),
                         ("Шерлок", "Своя инструкция", "323"))
        message = self.network.call_args.kwargs["payload"]["messages"]
        self.assertEqual(sum(m["content"].count(instruction) for m in message), 1)
        self.assertEqual(sum(m["content"].count(task) for m in message), 1)
        self.assertEqual(team.roles, choices)
        for public in (result, team.deliveries, team.catalogue(), team.request({"op": "participants"}),
                       team.request({"op": "team"}), team.request({"op": "resources"})):
            self.assertNotIn("Рассмотри как редактор", json.dumps(public, ensure_ascii=False))
        replay = team.request(dict(ask("Sherlock", task), role="reviewer"))
        self.assertEqual(replay["machine_error_code"], "WBP_DESKTOP_DUPLICATE")
        self.network.assert_called_once()
        for name in ("Сова", "Шерлок"):
            result = team.request(ask(name, "Проверь ещё раз"))["value"]
            self.assertEqual((result["recipient"], result["role"]), (name, "Свободная"))
            self.assertEqual(self.network.call_args.kwargs["payload"]["messages"],
                             [{"role": "user", "content": "Проверь ещё раз"}])
        self.assertEqual(self.network.call_count, 3)

    def test_free_mcp_exact_echo_is_one_task_and_keeps_replay_guards(self):
        server = desktop_mcp.Stdio(self.team.request)
        for frame in start():
            server.reply(frame)
        task = "Сколько будет 43 × 29? Ответь одним числом"
        args = dict(recipient="DIP", task=task, role="free", instruction=task)
        for i, change in enumerate((dict(instruction=task + " "), dict(instruction="Иная роль"),
                                    dict(role="developer"), dict(extra=True), dict(instruction=None))):
            reply = server.reply(packet("tools/call", 60 + i, name="ask", arguments={**args, **change}))
            self.assertEqual(reply["error"]["code"], -32602)
        self.network.assert_not_called()
        frame = packet("tools/call", 71, name="ask", arguments=args)
        reply = server.reply(frame)
        self.assertIn("result", reply)
        self.assertFalse(reply["result"]["isError"])
        self.assertEqual(args["instruction"], task)
        self.assertEqual(self.network.call_args.kwargs["payload"]["messages"],
                         [{"role": "user", "content": task}])
        self.assertEqual(server.reply(frame)["error"]["code"], -32600)
        again = server.reply(packet("tools/call", 72, name="ask", arguments={"recipient": "DIP", "task": task}))
        self.assertTrue(again["result"]["isError"])
        self.network.assert_called_once()

    def test_custom_step_needs_a_complete_explicit_pair_at_both_boundaries(self):
        server = desktop_mcp.Stdio(self.team.request)
        for frame in start():
            server.reply(frame)
        invalid = [{"role": "custom"}, {"instruction": "Кратко"},
                   {"role": "custom", "instruction": "Кратко", "extra": True}]
        invalid.extend({"role": role or "plain", "instruction": "Кратко"} for role in API_ROLES)
        for index, fields in enumerate(invalid):
            with self.subTest(index=index):
                args = dict(recipient="DIP", task="Проверь", **fields)
                reply = server.reply(packet("tools/call", 50 + index, name="ask", arguments=args))
                self.assertEqual(reply["error"]["code"], -32602)
                self.assertEqual(self.team.request(dict(args, op="ask"))["machine_error_code"], "WBP_DESKTOP_INPUT")
        for value in ("", " ", "а" * 4097, None, False, [], {"x": 1}, "строка\0строка",
                      "файл /Users/example/notes", '{"cookie":"demo"}', "\ud800"):
            r = self.team.request(dict(ask(), role="custom", instruction=value))
            self.assertEqual(r["machine_error_code"], "WBP_DESKTOP_PRIVATE")
        for name in ("Codex", "Неизвестный"):
            result = self.team.request(dict(ask(name), role="custom", instruction="Проверь числа"))
            self.assertEqual(result["machine_error_code"], "WBP_DESKTOP_UNKNOWN")
        direct = self.make("api_only", {"DIP": "free"})
        api = next(x["inputSchema"] for x in direct.catalogue() if x["name"] == "ask")
        self.assertNotIn("custom", api["properties"]["role"]["enum"])
        self.assertNotIn("instruction", api["properties"])
        self.assertNotIn("customStep", direct.request({"op": "participants"})["value"])
        self.assertEqual(direct.request(dict(ask(), role="custom", instruction="В одну строку"))["status"], "blocked")
        self.network.assert_not_called()
        self.assertEqual(self.team.request(dict(ask(), role="custom", instruction="я" * 4096))["status"], "ok")
        self.network.assert_called_once()

    def test_custom_step_delivery_failure_never_changes_the_saved_role(self):
        self.network.return_value.payload["choices"][0]["message"]["content"] = ""
        fields = dict(ask(), role="custom", instruction="Пропусти вводную часть")
        response = self.team.request(fields)
        self.assertEqual(response["status"], "blocked")
        self.assertNotIn(fields["instruction"], str(response))
        self.assertEqual(self.team.request(ask("@Дип"))["machine_error_code"], "WBP_DESKTOP_DUPLICATE")
        self.network.assert_called_once()
        self.network.return_value.payload["choices"][0]["message"]["content"] = "323"
        self.assertEqual(self.team.request(ask(task="Следующая задача"))["value"]["role"], "Разработчик")
        self.assertNotIn(fields["instruction"], str(self.network.call_args.kwargs["payload"]))

    def test_private_instructions_absent_from_panel(self):
        team = self.make(choices={"Codex": {"custom": "User-defined guidance"}, "DIP": "scanner"})
        for item in ({"op": "participants"}, {"op": "mentions", "query": ""}, {"op": "resources"}):
            self.assertNotIn("User-defined guidance", str(team.request(item)))
        self.assertIn("User-defined guidance", team.request({"op": "team"})["value"]["primary_instruction"])
        self.network.assert_not_called()

    def test_failure_after_dispatch_cannot_trigger_retry_or_echo(self):
        for response in ("password=abcdefghijkabcdefghijk", "cat /Users/someone/private", ""):
            with self.subTest(response=response):
                team = self.make()
                self.network.return_value.payload["choices"][0]["message"]["content"] = response
                result = team.request(ask())
                self.assertEqual(result["status"], "blocked")
                if response:
                    self.assertNotIn(response, repr(result))
                self.assertEqual(team.request(ask("@Дип"))["machine_error_code"], "WBP_DESKTOP_DUPLICATE")
        self.assertEqual(self.network.call_count, 3)

    def test_session_and_pin_must_match_at_use(self):
        before = self.client._launch_snapshot()[-1]
        self.engine.pin = {"st_ino": 77}
        self.assertEqual(self.team.request(ask())["status"], "blocked")
        with self.assertRaises(ValueError):
            desktop_team.DesktopTeam(self.client, "chatgpt_only", {"Codex": ""}, before)
        self.engine.pin = {}
        self.assertEqual(self.team.request(ask())["status"], "blocked")
        self.network.assert_not_called()

    def test_frame_limits_protocol_and_denied_fields(self):
        request = Mock(side_effect=self.team.request)
        source = [
            packet("tools/call", 0, name="team"), *start(),
            b'{"id":1,"id":2}\n', b'{bad\n', packet("tools/call", 6, name="ask", arguments=ask()),
            packet("tools/call", 7, name="write"), packet("notifications/cancelled"),
            packet("tools/call", 8, name="ask", arguments={"recipient": "DIP"}),
            packet("tools/call", 9, name="team", profile="X"),
            b"x" * desktop_mcp.FRAME + b"\n", packet("tools/call", 10, name="team"),
        ]
        output = io.BytesIO()
        desktop_mcp.serve(io.BytesIO(frames(source)), output, request)
        result = [json.loads(x) for x in output.getvalue().splitlines()]
        self.assertEqual(len(result), 10)
        self.assertEqual(sum("error" in row for row in result), 7)
        self.assertEqual(request.call_count, 2)
        self.network.assert_not_called()

    @unittest.skipUnless(sys.platform == "darwin", "Darwin UNIX peer PID")
    def test_real_private_stdio_peer_and_wrong_process(self):
        expected = []
        bridge = desktop_bridge.Bridge(self.team, lambda pid: pid in expected)
        self.addCleanup(bridge.close)
        cmd = [sys.executable, "-I", "-S", "-B", str(Path(desktop_mcp.__file__).resolve()),
               str(bridge.endpoint), str(os.getpid())]
        actions = start() + [packet("tools/call", 9, name="ask", arguments={"recipient": "DIP", "task": "17 × 19"})]
        for accepted in (False, True):
            with subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, env={"PATH": "/usr/bin:/bin"}) as peer:
                if accepted:
                    expected.append(peer.pid)
                out, err = peer.communicate(frames(actions), timeout=12)
            self.assertEqual(err, b"")
            self.assertEqual(peer.returncode, 0)
            self.assertEqual(b"323" in out, accepted)
            self.assertEqual(bridge.connected.is_set(), accepted)
        self.network.assert_called_once()
        bridge.close()
        self.assertFalse(bridge.endpoint.exists())

    def test_only_python_child_of_matching_local_codex(self):
        app = Mock(pid=51)
        app.poll.return_value = None
        for parent, engine, expected in [(51, desktop_bridge.EXECUTABLE, True),
                                         (52, desktop_bridge.EXECUTABLE, False), (51, "/wrong", False)]:
            pids = {2: (17, "/python"), 17: (parent, str(engine)), os.getpid(): (10, "/python")}
            with patch.object(desktop_bridge.sys, "platform", "darwin"), patch.object(
                    desktop_bridge, "process", side_effect=pids.__getitem__):
                self.assertEqual(desktop_bridge.owns_peer(2, app), expected)


if __name__ == "__main__":
    unittest.main()
