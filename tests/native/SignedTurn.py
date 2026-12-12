# SPDX-FileCopyrightText: 2026 Kirill Ponomarev
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Opt-in macOS turn protocol check: python3 -m tests.native.SignedTurn.

The vendor app-server, MCP, role routing and approval requests are real.
Both the model's choices and the provider reply are scripted, with no login.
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
from wild_boar_proxy import desktop_bridge, desktop_profile
from wild_boar_proxy.desktop_skill import SkillLease

PROMPT = "$wbp Кодекс, поручи Дипу как ревьюеру проверить 17 × 19."
TASK = {"recipient": "DIP", "role": "reviewer", "task": "Сколько будет 17 × 19?"}


class ScriptedModel(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        state = self.server.state
        if (self.path != "/v1/responses" or "Authorization" in self.headers or "Cookie" in self.headers
                or not 1 <= length <= 1_000_000 or state.requests >= 3):
            state.invalid = True
            self.send_error(400)
            return
        body = json.loads(self.rfile.read(length))
        state.requests += 1
        context = json.dumps(body["input"], ensure_ascii=False)
        if state.requests == 1:
            state.prepared = (PROMPT in context and "Кому адресовано задание" in context
                              and any(tool["type"] == "namespace" and tool.get("name") == "mcp__wbp"
                                      for tool in body["tools"]))
        else:
            outputs = [i for i in body["input"] if i["type"] == "function_call_output"]
            # Keep only the structured WBP result. Runtime timing text can
            # contain the same digits as the arithmetic reply.
            result = {}
            for block in outputs[-1]["output"]:
                if isinstance(block, dict) and block.get("text", "").startswith("{"):
                    result = json.loads(block["text"])
            state.outputs.append((outputs[-1]["call_id"], result))
        if state.requests <= 2:
            name, args = ("team", {}) if state.requests == 1 else ("ask", TASK)
            item = {"type": "function_call", "namespace": "mcp__wbp", "name": name,
                    "call_id": "call_" + name, "arguments": json.dumps(args, ensure_ascii=False)}
        else:
            reply = "fixture received" if state.outputs[-1][1].get("reply") == "323" else "fixture withheld"
            item = {"type": "message", "id": "msg", "role": "assistant",
                    "content": [{"type": "output_text", "text": reply}]}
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
    def exercise(self, decision):
        desktop_profile.signature()
        setup = fixture.TeamTests()
        self.addCleanup(setup.doCleanups)
        setup.setUp()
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
        server.state = state = SimpleNamespace(requests=0, prepared=False, outputs=[], invalid=False)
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
        policy = "on-request" if decision else "never"
        thread = rpc.request("thread/start", ephemeral=True, cwd=str(root),
                             sandbox="read-only", approvalPolicy=policy)
        self.assertEqual((thread["sandbox"]["type"], thread["modelProvider"], thread["approvalPolicy"]),
                         ("readOnly", "fixture", policy))
        tid = thread["thread"]["id"]
        run = rpc.request("turn/start", threadId=tid, input=[
            {"type": "text", "text": PROMPT, "textElements": []},
            {"type": "skill", "name": "wbp", "path": str(skill.path)}])
        approved = decision == "accept"
        choices, tools, answers = [], [], []
        for packet in notifications(rpc):
            method, params = packet.get("method"), packet.get("params", {})
            if "id" in packet:
                self.assertEqual(method, "mcpServer/elicitation/request")
                self.assertEqual((params["threadId"], params["serverName"]), (tid, "wbp"))
                self.assertEqual(params["_meta"]["tool_params"], TASK)
                self.assertIn(decision, ("accept", "decline", "cancel"))
                self.assertFalse(choices)
                setup.network.assert_not_called()
                choices.append(decision)
                rpc.send({"id": packet["id"], "result": {"action": decision, "content": {} if approved else None}})
            if method == "item/completed":
                item = params["item"]
                if item["type"] == "mcpToolCall":
                    tools.append((item["server"], item["tool"], item["status"]))
                if item["type"] == "agentMessage":
                    answers.append(item["text"])
            if method == "turn/completed":
                self.assertEqual((params["turn"]["id"], params["turn"]["status"]), (run["turn"]["id"], "completed"))
                break
        self.assertEqual((state.requests, state.prepared, state.invalid), (3, True, False))
        self.assertEqual(choices, [decision] if decision else [])
        self.assertEqual(tools, [("wbp", "team", "completed"), ("wbp", "ask", "completed" if approved else "failed")])
        self.assertEqual((setup.network.call_count, setup.team.answer_count), (int(approved), int(approved)))
        self.assertEqual([x[0] for x in state.outputs], ["call_team", "call_ask"])
        actors = state.outputs[0][1]["participants"]
        self.assertEqual([(actor["name"], actor["role"]) for actor in actors],
                         [("Codex", "Оркестратор"), ("DIP", "Разработчик")])
        self.assertEqual(answers, ["fixture received" if approved else "fixture withheld"])
        if approved:
            result = state.outputs[1][1]
            self.assertEqual((result["recipient"], result["provider"], result["role"], result["reply"]),
                             ("DIP", "deepseek", "Ревьюер", "323"))
        else:
            self.assertEqual(state.outputs[1][1], {})

    def test_confirmed(self):
        self.exercise("accept")

    def test_declined(self):
        self.exercise("decline")

    def test_cancelled(self):
        self.exercise("cancel")

    def test_prompts_unavailable(self):
        self.exercise(None)


if __name__ == "__main__":
    unittest.main()
