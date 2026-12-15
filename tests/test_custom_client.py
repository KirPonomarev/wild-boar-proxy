# SPDX-FileCopyrightText: 2026 Kirill Ponomarev
# SPDX-License-Identifier: AGPL-3.0-or-later

import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from unittest import TestCase, mock, skipUnless

from wild_boar_proxy import custom_client as client


@skipUnless(sys.platform == "darwin", "AppKit requires macOS")
class MessageRenderingTests(TestCase):
    def test_literal_source_and_formatted_output_are_local_and_inert(self):
        test = r'''
import AppKit
@main struct Check {
    static func main() {
        let input = "## Результат 💡\n**1073** и `a_b`.\n- 🔎 **проверено**\n```swift\nlet x = \"**test**\"\n```\n![offline](https://example.test/image)\n"
        let styled = MessageText.render(input, formatted: true)
        let raw = MessageText.render(input, formatted: false)
        precondition(raw.string == input + "\n")
        precondition(styled.string.hasPrefix("Результат 💡\n1073 и a_b.\n•  🔎 проверено\nswift\nlet x = \"**test**\""))
        precondition(styled.string.contains("![offline](https://example.test/image)"))
        styled.enumerateAttributes(in: NSRange(location: 0, length: styled.length)) { attrs, _, _ in
            precondition(attrs[.link] == nil && attrs[.attachment] == nil)
        }
        let huge = String(repeating: "**\n", count: 40_000)
        precondition(MessageText.render(huge, formatted: true).string == huge + "\n")
    }
}
'''
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            script = path / "render.swift"
            script.write_text(test)
            binary = path / "render"
            source = Path(client.__file__).with_name("CustomText.swift")
            subprocess.run(["/usr/bin/xcrun", "swiftc", "-module-cache-path", str(path / "cache"),
                            "-swift-version", "5", "-parse-as-library", str(source), str(script), "-o", str(binary)],
                           check=True, timeout=100)
            subprocess.run([str(binary)], check=True, timeout=15)


class NativeClientTests(TestCase):
    def setUp(self):
        self.engine = mock.Mock()
        self.owner = client.NativeClient(self.engine, object())
        self.choices = {"Codex": "orchestrator", "DIP": "developer"}
        self.opened = {
            "status": "ok", "session": "server-only", "profile_bound": True, "model": "gpt-6-luna",
            "actors": [{"alias": a} for a in self.choices], "delegate_sequence": 1,
        }
        self.engine.open_chat.return_value = self.opened

    def test_only_one_bound_process_and_no_inherited_environment_or_session(self):
        child = mock.Mock(pid=90, stdin=io.BytesIO(), stdout=io.BytesIO(b'{"event":"ready","window":99}\n'))
        child.poll.return_value = None
        with (mock.patch.object(client, "_packaged_helper", return_value=Path("Bundle.app")) as verify,
              mock.patch.object(client.subprocess, "Popen", return_value=child) as spawn,
              mock.patch.object(client.select, "select", return_value=([child.stdout], [], [])),
              mock.patch.object(client, "Thread")):
            result = self.owner.launch("chatgpt_plus_api", self.choices)
            self.assertEqual(result["window"], 99)
            self.assertTrue(self.owner.launch("chatgpt_plus_api", self.choices)["reused"])
            self.assertEqual(self.owner.launch("api_only", {})["status"], "blocked")
        spawn.assert_called_once()
        verify.assert_called_once()
        self.assertEqual(spawn.call_args.kwargs["env"], {"PATH": "/usr/bin:/bin"})
        self.assertEqual(spawn.call_args.args[0], [str(verify.return_value / client.CLIENT)])
        self.assertNotIn("server-only", json.dumps(result) + child.stdin.getvalue().decode())
        self.engine.open_chat.assert_called_once()

    def test_wrong_profile_roles_and_unconfirmed_model_do_not_spawn(self):
        with mock.patch.object(client, "_packaged_helper", return_value=Path("Bundle.app")), mock.patch.object(client.subprocess, "Popen") as spawn:
            for override, roles in (
                ({"profile_bound": False}, self.choices), ({"model": "unknown"}, self.choices),
                ({}, {"Codex": "developer"}), ({}, {**self.choices, "DIP": "unknown"}),
                ({}, {**self.choices, "DIP": {"custom": " "}}),
            ):
                self.engine.open_chat.return_value = {**self.opened, **override}
                self.assertEqual(self.owner.launch("chatgpt_plus_api", roles)["status"], "blocked")
                self.engine.close.assert_called_with("server-only")
            spawn.assert_not_called()

    def test_unverified_window_closes_bound_session(self):
        with (mock.patch.object(client, "_packaged_helper", return_value=Path("Bundle.app")), mock.patch.object(client, "_stop") as stop,
              mock.patch.object(client.select, "select", return_value=([], [], [])),
              mock.patch.object(client.subprocess, "Popen") as spawn):
            self.assertEqual(self.owner.launch("chatgpt_plus_api", self.choices)["status"], "blocked")
            stop.assert_called_once_with(spawn.return_value)
            self.engine.close.assert_called_once_with("server-only")

    def test_inspection_is_settings_only_without_a_key_channel(self):
        self.engine.custom = True
        child = mock.Mock(pid=90, stdin=io.BytesIO(), stdout=io.BytesIO(b'{"event":"ready","window":99}\n'))
        child.poll.return_value = None
        with (mock.patch.object(client, "_packaged_helper", return_value=Path("Bundle.app")),
              mock.patch("wild_boar_proxy.custom_workspace.Workspace") as factory,
              mock.patch.object(client.subprocess, "Popen", return_value=child) as spawn,
              mock.patch.object(client.select, "select", return_value=([child.stdout], [], [])),
              mock.patch.object(client, "Thread"), mock.patch.object(client.os, "pipe") as pipe):
            factory.return_value.mode = "settings"
            factory.return_value.open.return_value = {"event": "start"}
            self.assertEqual(self.owner.launch("api_only", {}, inspect_only=True)["status"], "blocked")
            self.assertEqual(self.owner.launch("settings", {}, inspect_only=True)["window"], 99)
            self.assertIs(factory.return_value.inspect_only, True)
            self.assertEqual(spawn.call_args.kwargs["pass_fds"], ())
            self.assertEqual(len(spawn.call_args.args[0]), 1)
            pipe.assert_not_called()
            self.owner.settings_pane = "profiles"
            self.assertTrue(self.owner.launch("settings", {}, inspect_only=True)["reused"])
            self.assertEqual(json.loads(child.stdin.getvalue().splitlines()[-1]),
                             {"event": "settings", "pane": "profiles"})
            factory.return_value.inspect_only = False
            self.assertEqual(self.owner.launch("settings", {}, inspect_only=True)["status"], "blocked")
            spawn.assert_called_once()

    def test_unbundled_launch_cannot_find_a_sibling_app(self):
        with mock.patch.object(client, "__file__", str(Path(__file__).resolve())):
            self.assertEqual(self.owner.launch("chatgpt_plus_api", self.choices)["status"], "blocked")
        self.engine.open_chat.assert_not_called()

    def test_sandbox_entitlements_are_required(self):
        bundle = Path(__file__).resolve().parent
        with (mock.patch.object(client, "CLIENT", Path(__file__).name),
              mock.patch.object(client.subprocess, "run"),
              mock.patch.object(client.subprocess, "check_output", return_value=client.plistlib.dumps({}))):
            with self.assertRaises(OSError):
                client.verify_helper(bundle)

    def test_only_selected_role_and_approved_fields_cross_the_pipes(self):
        request = {"action": "delegate", "alias": "Codex", "text": "task", "role": "reviewer"}
        for injected in ({"route": "foreign"}, {"session": "x"}, {"action": "shell"}, {"alias": "other"}):
            with self.assertRaises(ValueError):
                self.owner._dispatch(self.opened, self.choices, {**request, **injected})
        self.engine.delegate.assert_not_called()
        self.engine.delegate.return_value = {"status": "ok", "output_text": "final", "delegate_sequence": 2,
            "delegation": {"task": "order", "output_text": "answer", "dispatch_id": "private"}}
        result = self.owner._dispatch(self.opened, self.choices, request)
        self.engine.delegate.assert_called_once_with(
            self.owner.state, "server-only", "Codex", "task", ". ".join(client.ROLES["reviewer"]), 1,
        )
        self.assertEqual(result, {"event": "reply", "status": "ok", "output_text": "final",
                                  "task": "order", "dip": "answer"})
        self.assertEqual(self.opened["delegate_sequence"], 2)
        self.engine.message.return_value = {"status": "ok", "output_text": "test"}
        self.owner._dispatch(self.opened, {**self.choices, "DIP": {"custom": "custom instruction"}},
                             dict(request, action="message", alias="DIP", role="custom"))
        self.engine.message.assert_called_once_with(self.owner.state, "server-only", "DIP", "task", "custom instruction")
