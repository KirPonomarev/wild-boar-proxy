# SPDX-FileCopyrightText: 2026 Kirill Ponomarev
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Opt-in compatibility probe. Run with Homebrew python3 -m tests.native.SignedCodex.

Start the signed app-server against a new, empty, network-isolated fixture.
No GUI, login, owner deployment, real provider or model turn is involved.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from tests import test_desktop_team as fixture
from wild_boar_proxy import desktop_bridge, desktop_mcp, desktop_panel, desktop_profile
from wild_boar_proxy import native_launcher, official_desktop
from wild_boar_proxy.custom_local import write_record
from wild_boar_proxy import workflow_companion as engine
from wild_boar_proxy.desktop_skill import SkillLease

# No access to a user's sign-in files, keychain, regular home or TCP endpoint.
# Only the CLI, the Python runtime and the packaged stdio peer are needed.
_POLICY = """
(version 1)
(deny default)
(import "dyld-support.sb")
(allow process-fork sysctl-read)
(allow process-exec file-map-executable file-read*
  (literal (param "CLI")) (subpath (param "PYROOT")) (subpath (param "PYLINK")))
(allow file-read* file-map-executable
  (subpath "/usr") (subpath "/System/Library") (subpath "/Library/Apple")
  (subpath "/private/etc") (literal "/dev/null") (literal "/dev/urandom"))
(allow file-read* file-write* (subpath (param "PRIVATE")) (literal "/dev/null"))
(allow file-read-metadata (path-ancestors (param "PRIVATE")) (path-ancestors (param "CLI"))
  (path-ancestors (param "MCP")) (path-ancestors (param "PYROOT")) (path-ancestors (param "PYLINK"))
  (path-ancestors (param "ENDPOINT")) (literal (param "ENDPOINT"))
  (literal "/etc") (literal "/private") (literal "/var") (literal "/private/var") (literal "/tmp"))
(allow file-read* (literal (param "MCP")))
(allow system-socket (socket-domain AF_UNIX))
(allow network-outbound (remote unix-socket (path-literal (param "ENDPOINT"))))
(allow mach-lookup (global-name "com.apple.system.DirectoryService.libinfo_v1"
       "com.apple.system.opendirectoryd.libinfo" "com.apple.system.notification_center"))
"""


class OfflineServer(engine._Channel):
    """Use the production JSON framing with no ambient environment or login."""

    def __init__(self, root, endpoint, *, window_nonce=None):
        prefix = Path(sys.base_prefix).resolve(strict=True)
        executable = Path(sys.executable)
        # A venv can point into an unrelated home. Do not expand file grants
        # to a venv, a user's home, or a generic package manager root.
        if (sys.prefix != sys.base_prefix or "Python.framework" not in prefix.parts
                or not executable.resolve(strict=True).is_relative_to(prefix)):
            raise ValueError("Run with a standalone Homebrew Python framework.")
        package = prefix.parents[3]
        link = executable.parent.parent
        if (package.parent.parent.name != "Cellar" or not package.parent.name.startswith("python@")
                or not link.resolve(strict=True).is_relative_to(package)):
            raise ValueError("Unrecognised Python prefix.")
        params = dict(PRIVATE=root, CLI=engine.EXECUTABLE, PYROOT=package, PYLINK=link,
                      ENDPOINT=endpoint, MCP=Path(desktop_mcp.__file__).resolve(strict=True))
        args = ["/usr/bin/sandbox-exec", "-p", _POLICY]
        for name, value in params.items():
            args.extend(["-D", f"{name}={value}"])
        args.extend([str(engine.EXECUTABLE), "app-server", "--listen", "stdio://",
                     "-c", 'sandbox_mode="read-only"', "-c", 'approval_policy="never"',
                     "-c", "features.shell_tool=false", "-c", "analytics.enabled=false"])
        self.sequence, self.buffer, self.plan = 0, bytearray(), ""
        self.cancel = None
        self.deadline = time.monotonic() + 40
        self.child = subprocess.Popen(
            args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            env={"HOME": str(root), "CFFIXED_USER_HOME": str(root), "CODEX_HOME": str(root / "codex-home"),
                 "TMPDIR": str(root), "PATH": "/usr/bin:/bin",
                 **({"WBP_DIRECT_WINDOW": window_nonce} if window_nonce else {})}, cwd=root,
        )


@unittest.skipUnless(sys.platform == "darwin", "Requires macOS")
class SignedCodex(unittest.TestCase):
    def test_signed_engine_accepts_verify_and_launch_settings_with_no_network(self):
        """Use the production overrides for both phases. All state belongs to this test."""
        desktop_profile.signature()
        engine.verify_executable()
        root = Path(self.enterContext(tempfile.TemporaryDirectory(dir="/private/tmp"))).resolve()
        store, scratch = root / "codex-home", root / "runtime"
        store.mkdir(0o700)
        scratch.mkdir(0o700)
        cfg = store / "config.toml"
        cfg.touch(mode=0o600)
        initial = '[mcp_servers.node_repl]\ncommand = "/usr/bin/false"\nenabled = false\n'
        cfg.write_text(initial)
        workspace = "12345678-2222-4111-bbbb-222222222222"
        base = SimpleNamespace(root=root, _desktop_config=None)
        self.enterContext(patch.object(engine, "_SANDBOX", engine._SANDBOX + "\n(deny network-outbound)\n"))

        def settings(directory, checking):
            rpc = engine._Channel(store, directory, desktop_check=checking)
            try:
                rpc.request("initialize", clientInfo={"name": "wbp", "version": "0.1.0"})
                rpc.send({"method": "initialized", "params": {}})
                config = rpc.request("config/read", includeLayers=False)["config"]
                if checking:
                    self.assertEqual(config["forced_login_method"], "chatgpt")
                    self.assertEqual(config["forced_chatgpt_workspace_id"], workspace)
                    self.assertEqual(config["cli_auth_credentials_store"], "file")
                    self.assertIsInstance(rpc.request("model/list", limit=50, includeHidden=False)["data"], list)
            finally:
                rpc.close()

        # Initialize the empty home once, then restrict writes to the separate
        # scratch directory exactly as for an already provisioned profile.
        settings(root, False)
        for endpoint in (None, root / "unused.sock"):
            with self.subTest(launch=endpoint is not None):
                overlay = desktop_profile.Overlay(base, workspace, endpoint)
                cfg.write_text(overlay.header + initial + overlay.tail)
                settings(scratch, True)
                self.assertFalse((store / "auth.json").exists())

    def test_signed_update_cannot_admit_a_profile_without_login(self):
        """Drive the production controller up to refusal by the offline, signed CLI."""
        _, version, framework = desktop_profile.signature()
        team = fixture.TeamTests()
        self.addCleanup(team.doCleanups)
        team.setUp()
        deployment = Path(self.enterContext(tempfile.TemporaryDirectory(dir="/private/tmp"))).resolve()
        root = deployment / "separate"
        root.mkdir(mode=0o700)
        for folder in ("home", "runtime", "electron-user-data", "codex-home"):
            (root / folder).mkdir(mode=0o700)
        (root / "electron-user-data/Last Version").write_text(framework)
        store = root / "codex-home"
        for name in ("auth.json", "auth.json.lock", "auth.lock", "installation_id"):
            (store / name).touch(mode=0o600)
        info = (store / "auth.json").stat()
        candidate = engine.WorkflowCompanion(
            root, "Empty test", "1" * 64, {k: getattr(info, k) for k in ("st_mtime_ns", "st_size", "st_ino")})
        candidate.custom = True
        runtime = desktop_profile.APP / "Contents/Resources/cua_node"
        modules = runtime / "lib/node_modules"
        cfg = store / "config.toml"
        cfg.touch(mode=0o600)
        cfg.write_text(f'[mcp_servers.node_repl]\nenabled=false\ncommand="{runtime}/bin/node_repl"\n'
                       f'[mcp_servers.node_repl.env]\nNODE_REPL_NODE_MODULE_DIRS="{modules}"\n'
                       f'NODE_REPL_NODE_PATH="{runtime}/bin/node"\nNODE_REPL_TRUSTED_CODE_PATHS="{store}:{modules}"\n'
                       f'CODEX_HOME="{store}"\nCODEX_CLI_PATH="{engine.EXECUTABLE}"\n')
        approval = deployment / desktop_profile.APPROVAL
        write_record(approval, dict(profile=desktop_profile.identity(candidate)[0], version=1,
                                    framework=framework, digest="0" * 40, build="0.0.1"))
        original = (approval.read_bytes(), cfg.read_bytes())
        client = native_launcher.NativeClient(candidate, team.client.state)
        launcher = native_launcher.Launcher(client, official_desktop.OfficialDesktop(client))
        observed = []

        class NoLogin(OfflineServer):
            def __init__(self, path, work, desktop_check):
                if path != store or work.parent != root / "runtime" or desktop_check:
                    raise AssertionError("Unexpected launch context")
                super().__init__(root, root / "unused.sock")

            def request(self, method, **kwargs):
                result = super().request(method, **kwargs)
                if method == "account/read":
                    observed.append((kwargs, result.get("account") is None))
                return result

        with (patch.object(desktop_profile, "_Channel", NoLogin),
              patch.object(desktop_profile, "session_environment", side_effect=AssertionError("Unexpected GUI")),
              patch.object(client, "launch", side_effect=AssertionError("Unexpected fallback"))):
            status = launcher.handle({"action": "status"})
            self.assertEqual((status["desktopState"], status["desktopVersion"]), ("update", version))
            result = launcher.handle(dict(action="verify_update", revision=status["revision"], version=version))
            self.assertEqual(result["machine_error_code"], "WBP_DESKTOP_UPDATE_BLOCKED")
            self.assertEqual(observed, [({"refreshToken": False}, True)])
            self.assertEqual(launcher.handle({"action": "status"})["desktopState"], "update")
            result = launcher.handle(dict(action="open", revision=status["revision"], mode="chatgpt_only",
                                          roles={"Codex": "orchestrator"}))
            self.assertEqual(result["machine_error_code"], "WBP_DESKTOP_CHECK_REQUIRED")
        self.assertEqual((approval.read_bytes(), cfg.read_bytes()), original)
        self.assertFalse((deployment / desktop_profile.PREVIOUS).exists())
        # The signed CLI can install its own .system skills on first use.
        self.assertFalse((store / "skills/wbp").exists())
        self.assertFalse(launcher.official.opened)
        team.network.assert_not_called()

    def test_isolated_app_server_tools_and_skill(self):
        desktop_profile.signature()
        team = fixture.TeamTests()
        self.addCleanup(team.doCleanups)
        team.setUp()
        root = Path(self.enterContext(tempfile.TemporaryDirectory(dir="/private/tmp"))).resolve()
        profile = root / "codex-home"
        profile.mkdir(mode=0o700)
        base = SimpleNamespace(root=root, _desktop_config=None)
        child = None
        owner = SimpleNamespace(pid=os.getpid(), poll=lambda: 1 if child is None else child.poll())
        bridge = desktop_bridge.Bridge(team.team, lambda pid: desktop_bridge.owns_peer(pid, owner))
        self.addCleanup(bridge.close)
        skill = SkillLease(base)
        skill.install()
        self.addCleanup(skill.restore)
        overlay = desktop_profile.Overlay(base, "12345678-2222-4111-bbbb-222222222222", bridge.endpoint)
        defaults = '[mcp_servers.node_repl]\nenabled=false\ncommand="/usr/bin/false"\n'
        contents = overlay.header + defaults + overlay.tail
        self.assertEqual(overlay.plain(contents), defaults)
        (profile / "config.toml").write_text(contents)
        rpc = OfflineServer(root, bridge.endpoint)
        child = rpc.child
        self.addCleanup(rpc.close)
        rpc.request("initialize", clientInfo={"name": "wbp_check", "version": "0.8"},
                    capabilities={"experimentalApi": True})
        rpc.send({"method": "initialized", "params": {}})
        skills = rpc.request("skills/list", cwds=[str(root)], forceReload=True)
        active = [s for item in skills["data"] for s in item["skills"] if s["name"] == "wbp"]
        self.assertEqual([(s["path"], s["enabled"]) for s in active], [(str(skill.path), True)])
        thread = rpc.request("thread/start", ephemeral=True, cwd=str(root),
                             sandbox="read-only", approvalPolicy="never")
        self.assertEqual(thread["sandbox"]["type"], "readOnly")
        self.assertEqual(thread["approvalPolicy"], "never")
        tid = thread["thread"]["id"]
        servers = rpc.request("mcpServerStatus/list", threadId=tid, detail="full")
        found = [s for s in servers["data"] if s["name"] == "wbp"]
        self.assertEqual(len(found), 1)
        server = found[0]
        self.assertEqual(server["runtimeStatus"], "connected")
        self.assertFalse(server["toolsError"])
        self.assertEqual(set(server["tools"]), {"team", "mentions", "participants", "ask",
                                                "preview", "ask_step", "discard_preview"})
        mentions = server["serverCapabilities"]["extensions"]["openai/mentions"]
        self.assertEqual(mentions["searchTool"], "mentions")
        for definition in desktop_panel.tools():
            self.assertEqual(server["tools"][definition["name"]]["_meta"], definition["_meta"])
        resources = {r["uri"]: r for r in server["resources"]}
        self.assertEqual(resources.keys(), {desktop_panel.TAB, "wbp://participants/1", "wbp://participants/2"})
        for number, name in enumerate(("Codex", "DIP"), 1):
            uri = f"wbp://participants/{number}"
            link = rpc.request("mcpServer/resource/read", threadId=tid, server="wbp", uri=uri)["contents"][0]
            self.assertEqual((link["uri"], link["mimeType"]), (uri, "text/plain"))
            self.assertIn(name, link["text"])
        resource = rpc.request("mcpServer/resource/read", threadId=tid, server="wbp", uri=desktop_panel.TAB)
        label = desktop_panel.read([], desktop_panel.TAB)
        for field in ("text", "uri", "mimeType", "_meta"):
            self.assertEqual(resource["contents"][0][field], label[field], field)

        def call(name, **args):
            result = rpc.request("mcpServer/tool/call", threadId=tid, server="wbp", tool=name, arguments=args)
            self.assertFalse(result.get("isError"))
            return result.get("structuredContent") or json.loads(result["content"][0]["text"])

        self.assertEqual(len(call("team")["participants"]), 2)
        roles = call("participants")["roles"]
        self.assertEqual(len(roles), 10)
        self.assertIn({"value": "free", "title": "Свободная", "command": "/free"}, roles)
        self.assertEqual([x["name"] for x in call("mentions", query="Дип")["items"]], ["DIP"])
        plan = call("preview", first="DIP", task="Проверь", quote="25 × 8", rule="line")
        self.assertEqual((plan["planned_calls"], plan["text"]), (1, "Проверь\n\n25 × 8"))
        self.assertTrue(call("discard_preview", preview_id=plan["preview_id"])["cancelled"])
        self.assertIsNone(team.team.preview)
        team.network.assert_not_called()
        answer = call("ask", recipient="DIP", task="17 × 19", role="free")
        self.assertEqual((answer["recipient"], answer["reply"], answer["role"]), ("DIP", "323", "Свободная"))
        self.assertEqual(team.network.call_args.kwargs["payload"]["messages"], [{"role": "user", "content": "17 × 19"}])
        self.assertEqual(team.team.answer_count, 1)
        team.network.assert_called_once()
        self.assertTrue(bridge.connected.is_set())


if __name__ == "__main__":
    unittest.main()
