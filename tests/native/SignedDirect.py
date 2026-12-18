# SPDX-FileCopyrightText: 2026 Kirill Ponomarev
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Real signed engine, no login, loopback only. External calls end at the test transport."""
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from tests import test_desktop_team as fixture
from tests.native import SignedCodex as signed
from tests.native.SignedTurn import notifications
from wild_boar_proxy import desktop_profile
from wild_boar_proxy.desktop_direct import DirectOverlay
from wild_boar_proxy.desktop_responses import DirectBridge


@unittest.skipUnless(sys.platform == "darwin", "Requires macOS")
class SignedDirect(unittest.TestCase):
    def test_api_model_without_gpt_or_mcp(self):
        self.exercise("developer")

    def test_free_api_dialogue_without_instructions(self):
        self.exercise("free")

    def exercise(self, role):
        desktop_profile.signature()
        signed.engine.verify_executable()
        setup = fixture.TeamTests()
        self.addCleanup(setup.doCleanups)
        setup.setUp()
        team = setup.make("api_only", {"DIP": role})
        root = Path(self.enterContext(tempfile.TemporaryDirectory(dir="/private/tmp"))).resolve()
        home = root / "codex-home"
        home.mkdir(mode=0o700)
        (root / "runtime").mkdir(mode=0o700)
        cfg = home / "config.toml"
        cfg.touch(mode=0o600)
        original = (b'model = "gpt-5.4" # keep me\nmodel_reasoning_effort = "high"\n'
                    b'[mcp_servers.node_repl]\nenabled=false\ncommand="/usr/bin/false"\n')
        cfg.write_bytes(original)
        base = SimpleNamespace(root=root, _desktop_config=None, _verify_profile=lambda: None)
        bridge = DirectBridge(team, lambda: True)
        self.addCleanup(bridge.close)
        overlay = DirectOverlay(base, "12345678-2222-4111-bbbb-222222222222", bridge)
        self.addCleanup(overlay.restore)
        overlay.install()
        self.assertNotIn(bridge.nonce, cfg.read_text())
        self.assertNotIn("mcp_servers.wbp", cfg.read_text())
        port = bridge.server.server_address[1]
        policy = signed._POLICY + ('\n(allow system-socket (socket-domain AF_INET))\n'
                                   f'(allow network-outbound (remote tcp "localhost:{port}"))\n')
        with patch.object(signed, "_POLICY", policy):
            rpc = signed.OfflineServer(root, root / "unused.sock", window_nonce=bridge.nonce)
        self.addCleanup(rpc.close)
        rpc.request("initialize", clientInfo={"name": "wbp_direct", "version": "0.9"},
                    capabilities={"experimentalApi": True})
        rpc.send({"method": "initialized", "params": {}})
        overlay.confirm(rpc, rpc.request("config/read", includeLayers=False)["config"])
        start = rpc.request("thread/start", ephemeral=True, cwd=str(root), sandbox="read-only",
                            approvalPolicy="never")
        self.assertEqual((start["modelProvider"], start["model"]), ("wbp_direct", "deepseek-flash"))
        setup.network.assert_not_called()
        expected = []
        for index, text in enumerate(("Сколько будет 17 × 19?", "Дип, повтори результат."), 1):
            turn = rpc.request("turn/start", threadId=start["thread"]["id"], input=[
                {"type": "text", "text": text, "textElements": []}])
            answers = []
            for frame in notifications(rpc):
                self.assertNotIn("id", frame)
                params = frame.get("params", {})
                if frame.get("method") == "item/completed":
                    item = params["item"]
                    self.assertNotEqual(item["type"], "mcpToolCall")
                    if item["type"] == "agentMessage":
                        answers.append(item["text"])
                if frame.get("method") == "turn/completed":
                    self.assertEqual(params["turn"]["id"], turn["turn"]["id"])
                    self.assertEqual(params["turn"]["status"], "completed")
                    break
            self.assertEqual(answers, ["323"])
            self.assertEqual((team.answer_count, setup.network.call_count), (index, index))
            if role == "free":
                expected.append({"role": "user", "content": text})
                self.assertEqual(setup.network.call_args.kwargs["payload"]["messages"], expected)
                self.assertEqual(team.deliveries[-1]["role"], "Свободная")
                expected.append({"role": "assistant", "content": "323"})
        request = str(setup.network.call_args)
        self.assertIn("17 × 19", request)
        if role == "developer":
            self.assertIn("Разработчик", request)
        self.assertNotIn(str(root), request)
        self.assertNotIn("environment_context", request)
        self.assertNotIn(bridge.nonce, request)
        overlay.restore()
        self.assertEqual(cfg.read_bytes(), original)


if __name__ == "__main__":
    unittest.main()
