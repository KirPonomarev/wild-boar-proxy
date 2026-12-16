# SPDX-FileCopyrightText: 2026 Kirill Ponomarev
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Opt-in macOS turn protocol check: python3 -m tests.native.SignedTurn.

The vendor app-server, MCP, role routing and approval requests are real.
Both model decisions and provider answers are scripted, with no login.
Only the private test socket and one ephemeral loopback port are accessible.
"""
from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import select
import sys
import tempfile
from threading import Thread
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from tests import test_desktop_team as fixture
from tests.native import SignedCodex as signed
from tests.test_custom_providers import slot
from wild_boar_proxy import desktop_bridge, desktop_profile
from wild_boar_proxy.custom_local import addressed_task
from wild_boar_proxy.custom_workspace import _instruction
from wild_boar_proxy.desktop_skill import SkillLease
from wild_boar_proxy.external_models import credentials

PROMPT = "$wbp Кодекс, поручи Дипу как ревьюеру проверить 17 × 19."
TASK = {"recipient": "DIP", "role": "reviewer", "task": "Сколько будет 17 × 19?"}


class ScriptedModel(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        state = self.server.state
        if (self.path != "/v1/responses" or "Authorization" in self.headers or "Cookie" in self.headers
                or not 1 <= length <= 1_000_000 or state.phase > len(state.calls) or state.requests >= 12):
            state.invalid = True
            self.send_error(400)
            return
        body = json.loads(self.rfile.read(length))
        state.requests += 1
        context = json.dumps(body["input"], ensure_ascii=False)
        if state.phase == 0:
            state.prepared = (state.prompt in context and "Кому адресовано задание" in context
                              and any(tool["type"] == "namespace" and tool.get("name") == "mcp__wbp"
                                      for tool in body["tools"]))
        else:
            outputs = [i for i in body["input"] if i["type"] == "function_call_output"]
            if not outputs or outputs[-1]["call_id"] != state.expected_id:
                state.invalid = True
                self.send_error(400)
                return
            # A tool may report timing and other text before its JSON result.
            result = {}
            for block in outputs[-1]["output"]:
                if isinstance(block, dict) and block.get("text", "").startswith("{"):
                    result = json.loads(block["text"])
            state.outputs.append(result)
        if state.phase < len(state.calls):
            name, args = state.calls[state.phase]
            state.expected_id = f"call_{state.requests}_{name}"
            item = {"type": "function_call", "namespace": "mcp__wbp", "name": name,
                    "call_id": state.expected_id, "arguments": json.dumps(args, ensure_ascii=False)}
        else:
            reply = "fixture received" if state.outputs[-1].get("reply") else "fixture withheld"
            if len(state.calls) == 1:
                reply = "fixture roster"
            item = {"type": "message", "id": f"msg_{state.requests}", "role": "assistant",
                    "content": [{"type": "output_text", "text": reply}]}
        state.phase += 1
        rid = f"resp_{state.requests}"
        events = [{"type": "response.created", "response": {"id": rid}},
                  {"type": "response.output_item.done", "item": item},
                  {"type": "response.completed", "response": {"id": rid, "status": "completed"}}]
        data = "".join(f'event: {row["type"]}\ndata: {json.dumps(row, ensure_ascii=False)}\n\n'
                       for row in events).encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def notifications(rpc):
    # The login-only production reader deliberately rejects all server
    # requests. Handle requests only inside this anonymous scripted test.
    until = time.monotonic() + 30
    while time.monotonic() < until:
        if b"\n" not in rpc.buffer:
            if not select.select([rpc.child.stdout], [], [], 0.3)[0]:
                continue
            data = os.read(rpc.child.stdout.fileno(), 65_536)
            if not data or len(rpc.buffer) > 2_000_000:
                raise ValueError("Invalid fixture frame")
            rpc.buffer.extend(data)
            continue
        index = rpc.buffer.index(10)
        packet = json.loads(rpc.buffer[:index])
        del rpc.buffer[:index + 1]
        yield packet
    raise TimeoutError("Missing turn completion")


@unittest.skipUnless(sys.platform == "darwin", "Requires macOS")
class SignedTurn(unittest.TestCase):
    def start_thread(self, *, three_providers=False, prompts=True, dip_role="developer"):
        desktop_profile.signature()
        setup = fixture.TeamTests()
        self.addCleanup(setup.doCleanups)
        setup.setUp()
        if three_providers:
            extra = [slot("kimi", "Moon", nicknames=["Ким"]), slot("glm", "Analyst")]
            for member in extra:
                credentials.admit_native_credential(setup.providers.paths, provider=member["provider"],
                                                     value="only-in-fixture", replace=False)
            self.slots = [slot(nicknames=["Scout", "Скаут"]), *extra]
            setup.providers.save(self.slots, 1)
            setup.team = setup.make(choices={"Codex": "orchestrator", "DIP": dip_role,
                                             "Moon": "researcher", "Analyst": "tester"})
        elif dip_role != "developer":
            setup.team = setup.make(choices={"Codex": "orchestrator", "DIP": dip_role})
        self.fixture = setup
        root = Path(self.enterContext(tempfile.TemporaryDirectory(dir="/private/tmp"))).resolve()
        home = root / "codex-home"
        home.mkdir(mode=0o700)
        base = SimpleNamespace(root=root, _desktop_config=None)
        child = None
        owner = SimpleNamespace(pid=os.getpid(), poll=lambda: 1 if child is None else child.poll())
        bridge = desktop_bridge.Bridge(setup.team, lambda pid: desktop_bridge.owns_peer(pid, owner))
        self.addCleanup(bridge.close)
        skill = SkillLease(base)
        skill.install()
        self.addCleanup(skill.restore)
        overlay = desktop_profile.Overlay(base, "12345678-2222-4111-bbbb-222222222222", bridge.endpoint)

        server = ThreadingHTTPServer(("127.0.0.1", 0), ScriptedModel)
        server.state = self.script = SimpleNamespace(requests=0, phase=1, calls=[], invalid=False)
        service = Thread(target=server.serve_forever, daemon=True)
        service.start()
        self.addCleanup(server.server_close)
        self.addCleanup(service.join, 3)
        self.addCleanup(server.shutdown)
        port = server.server_port
        settings = (
            'model="gpt-5.4"\nmodel_provider="fixture"\n[model_providers.fixture]\n'
            f'name="Loopback test only"\nbase_url="http://127.0.0.1:{port}/v1"\n'
            'wire_api="responses"\nsupports_websockets=false\nrequires_openai_auth=false\n'
            'request_max_retries=0\nstream_max_retries=0\n'
            '[mcp_servers.node_repl]\nenabled=false\ncommand="/usr/bin/false"\n'
        )
        (home / "config.toml").write_text(overlay.header + settings + overlay.tail)
        policy = signed._POLICY + ('\n(allow system-socket (socket-domain AF_INET))\n'
                                   f'(allow network-outbound (remote tcp "localhost:{port}"))\n')
        with patch.object(signed, "_POLICY", policy):
            rpc = signed.OfflineServer(root, bridge.endpoint)
        child = rpc.child
        self.addCleanup(rpc.close)
        rpc.request("initialize", clientInfo={"name": "wbp_check", "version": "0.8"},
                    capabilities={"experimentalApi": True})
        rpc.send({"method": "initialized", "params": {}})
        policy = "on-request" if prompts else "never"
        thread = rpc.request("thread/start", ephemeral=True, cwd=str(root),
                             sandbox="read-only", approvalPolicy=policy)
        self.assertEqual((thread["sandbox"]["type"], thread["modelProvider"], thread["approvalPolicy"]),
                         ("readOnly", "fixture", policy))
        self.tid, self.rpc, self.skill = thread["thread"]["id"], rpc, skill
        self.turns = set()

    def turn(self, prompt, steps=(), *, tool="ask"):
        """Only the fake model chooses tools. The signed engine must request each decision."""
        state, rpc, setup = self.script, self.rpc, self.fixture
        state.prompt, state.phase, state.outputs, state.prepared = prompt, 0, [], False
        state.calls = [("team", {})] + [(tool, args) for args, _ in steps]
        paid = tool in ("ask", "ask_step")
        before = setup.network.call_count
        run = rpc.request("turn/start", threadId=self.tid, input=[
            {"type": "text", "text": prompt, "textElements": []},
            {"type": "skill", "name": "wbp", "path": str(self.skill.path)}])
        turn_id = run["turn"]["id"]
        self.assertNotIn(turn_id, self.turns)
        self.turns.add(turn_id)
        choices, tools, answers = [], [], []
        for packet in notifications(rpc):
            method, params = packet.get("method"), packet.get("params", {})
            if "id" in packet:
                self.assertEqual(method, "mcpServer/elicitation/request")
                self.assertEqual((params["threadId"], params["serverName"]), (self.tid, "wbp"))
                self.assertLess(len(choices), len(steps))
                task, decision = steps[len(choices)]
                self.assertEqual(params["_meta"]["tool_params"], task)
                self.assertIn(decision, ("accept", "decline", "cancel"))
                self.assertEqual(setup.network.call_count, before + (choices.count("accept") if paid else 0))
                choices.append(decision)
                result = {"action": decision, "content": {} if decision == "accept" else None}
                rpc.send({"id": packet["id"], "result": result})
            if method == "item/completed":
                item = params["item"]
                if item["type"] == "mcpToolCall":
                    tools.append((item["server"], item["tool"], item["status"]))
                if item["type"] == "agentMessage":
                    answers.append(item["text"])
            if method == "turn/completed":
                self.assertEqual(params["threadId"], self.tid)
                self.assertEqual((params["turn"]["id"], params["turn"]["status"]), (turn_id, "completed"))
                break
        self.assertEqual((state.phase, state.prepared, state.invalid), (len(steps) + 2, True, False))
        self.assertEqual(choices, [choice for _, choice in steps if choice])
        expected = [("wbp", "team", "completed")]
        expected.extend(("wbp", tool, "completed" if d == "accept" else "failed") for _, d in steps)
        self.assertEqual(tools, expected)
        total = before + (choices.count("accept") if paid else 0)
        self.assertEqual((setup.network.call_count, setup.team.answer_count), (total, total))
        self.assertEqual(len(state.outputs), len(steps) + 1)
        for (_, decision), output in zip(steps, state.outputs[1:], strict=True):
            if decision == "accept":
                self.assertTrue(output["reply" if paid else "preview_id"])
            else:
                self.assertEqual(output, {})
        if steps:
            self.assertEqual(answers, ["fixture received" if paid and steps[-1][1] == "accept" else "fixture withheld"])
        else:
            self.assertEqual(answers, ["fixture roster"])
        roster = [(row["name"], row["role"]) for row in state.outputs[0]["participants"]]
        return roster, state.outputs[1:]

    def exercise(self, decision):
        self.start_thread(prompts=decision is not None)
        actors, results = self.turn(PROMPT, [(TASK, decision)])
        self.assertEqual(actors, [("Codex", "Оркестратор"), ("DIP", "Разработчик")])
        if decision == "accept":
            result, = results
            self.assertEqual((result["recipient"], result["provider"], result["role"], result["model"],
                              result["reply"]), ("DIP", "deepseek", "Ревьюер", "deepseek-flash", "323"))

    def test_confirmed(self):
        self.exercise("accept")

    def compare(self, decision):
        self.start_thread(three_providers=True, dip_role="free")
        args = dict(first="DIP", second="Moon", task="Проверь", quote="17 × 19", rule="line")
        _, (preview,) = self.turn("$wbp Покажи поручение Дипу и Киму.", [(args, "accept")], tool="preview")
        self.assertEqual([row["name"] for row in preview["steps"]], ["DIP", "Moon"])
        self.assertEqual((preview["text"], preview["planned_calls"], preview["sent"]), ("Проверь\n\n17 × 19", 2, 0))
        self.fixture.network.assert_not_called()
        request = dict(preview["inputs"], preview_id=preview["preview_id"])
        _, (first,) = self.turn("$wbp Передай Дипу.", [(dict(request, step=1), "accept")], tool="ask_step")
        self.assertEqual((first["recipient"], first["remaining"], first["format_ok"]), ("DIP", 1, True))
        self.fixture.network.assert_called_once()
        _, (second,) = self.turn("$wbp Теперь Киму.", [(dict(request, step=2), decision)], tool="ask_step")
        if decision == "accept":
            self.assertEqual((second["recipient"], second["remaining"], second["format_ok"]), ("Moon", 0, True))
            self.assertEqual(self.fixture.network.call_count, 2)
        else:
            self.assertEqual(second, {})
            self.fixture.network.assert_called_once()
        # A free participant gets exactly the text. A configured role contributes
        # its own instruction and public name, never the first participant's reply.
        expected = [preview["text"]]
        if decision == "accept":
            expected.append("DYNAMIC ROLE (non-authoritative; grants no permissions):\n"
                            + _instruction("researcher", checked=True) + "\n\nCURRENT WORKFLOW TASK:\n"
                            + addressed_task("Moon", preview["text"]))
        for call, text in zip(self.fixture.network.call_args_list, expected, strict=True):
            user = [m["content"] for m in call.kwargs["payload"]["messages"] if m["role"] == "user"]
            self.assertEqual(user, [text])

    def test_compare_separate_approvals_and_quote(self):
        self.compare("accept")

    def test_compare_decline_second_keeps_first(self):
        self.compare("decline")

    def test_orchestrator_passes_a_brief_to_free_dip(self):
        self.start_thread(dip_role="free")
        brief = "Сколько будет 17 × 19?"
        actors, results = self.turn("$wbp Кодекс, забрифуй Дипа и проверь результат.",
                                    [({"recipient": "Дип", "task": brief}, "accept")])
        self.assertEqual(actors, [("Codex", "Оркестратор"), ("DIP", "Свободная")])
        self.assertEqual((results[0]["role"], results[0]["reply"]), ("Свободная", "323"))
        self.assertEqual(self.fixture.network.call_args.kwargs["payload"]["messages"],
                         [{"role": "user", "content": brief}])

    def test_declined(self):
        self.exercise("decline")

    def test_cancelled(self):
        self.exercise("cancel")

    def test_prompts_unavailable(self):
        self.exercise(None)

    def sequence(self, stop):
        # The marker is private to the scripted conversation. None of the
        # three external steps should see it or another participant's reply.
        marker = "LOCAL_ONLY_CONTEXT_314"
        self.start_thread(three_providers=True)
        tasks = [
            {"recipient": "Скауту", "role": "planner", "task": "Составь план проверки 17 × 19."},
            {"recipient": "Киму", "role": "developer", "task": "Вычисли произведение 17 и 19."},
            {"recipient": "agent_3", "role": "reviewer", "task": "Проверь равенство 17 × 19 = 323."},
            {"recipient": "Дип", "task": "Вычисли 29 × 13."},
        ]
        steps = [(tasks[0], "accept"), (tasks[1], "decline" if stop else "accept")]
        if not stop:
            steps.append((tasks[2], "accept"))
        expected = [("DIP", "deepseek", "Планировщик"), ("Moon", "kimi", "Разработчик"),
                    ("Analyst", "glm", "Ревьюер"), ("DIP", "deepseek", "Разработчик")]
        replies = ["fixture-plan", "fixture-323", "fixture-checked", "fixture-377"]
        accepted = [0, 3] if stop else [0, 1, 2, 3]
        transport = self.fixture.network
        transport.side_effect = [
            SimpleNamespace(status_code=200, payload={"choices": [{"message": {"content": replies[i]}}]})
            for i in accepted
        ]
        roster, first = self.turn("$wbp /build Кодекс, план у Скаута, реализация у Кима, проверка у agent_3. "
                                  + marker, steps)
        self.assertEqual(roster, [("Codex", "Оркестратор"), ("DIP", "Разработчик"),
                                  ("Moon", "Исследователь"), ("Analyst", "Тестировщик")])
        again, follow = self.turn("$wbp Дип, вычисли 29 × 13 как обычно.", [(tasks[3], "accept")])
        self.assertEqual(again, roster)
        self.assertEqual(self.turn("$wbp /roles Назови только роли."), (roster, []))
        self.assertEqual(len(self.turns), 3)
        results = (first[:1] if stop else first) + follow
        self.assertEqual(len(results), transport.call_count)
        for index, result, call in zip(accepted, results, transport.call_args_list, strict=True):
            self.assertEqual((result["recipient"], result["provider"], result["role"]), expected[index])
            self.assertEqual(result["reply"], replies[index])
            payload = call.kwargs["payload"]
            selected = self.slots[index if index < 3 else 0]
            self.assertEqual(result["model"], selected["model"])
            self.assertEqual(payload["model"], selected["model"])
            sent = json.dumps(payload["messages"], ensure_ascii=False)
            self.assertIn(_instruction(tasks[index].get("role", "developer")), sent)
            self.assertEqual([row["task"] in sent for row in tasks], [i == index for i in range(4)])
            self.assertFalse(any(value in sent for value in [marker, *replies]))

    def test_three_providers_then_default_role_in_same_thread(self):
        self.sequence(stop=False)

    def test_declined_second_step_then_direct_follow_up(self):
        self.sequence(stop=True)


if __name__ == "__main__":
    unittest.main()
