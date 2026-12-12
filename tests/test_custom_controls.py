# SPDX-FileCopyrightText: 2026 Kirill Ponomarev
# SPDX-License-Identifier: AGPL-3.0-or-later
"""AppKit control tests. Only synthetic data and a hidden in-process window."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
from unittest import TestCase, mock, skipUnless
import uuid

from wild_boar_proxy import custom_providers, custom_workspace, web_workflow_control
from wild_boar_proxy.custom_client import ROLES, _options
from wild_boar_proxy.external_models import credentials, http_client
from wild_boar_proxy.workflow_companion import WorkflowCompanion


def control_inputs():
    providers = []
    slots = []
    aliases = {"deepseek": "DIP", "kimi": "Kim", "qwen": "Check"}
    for key in [*aliases, *(p for p in custom_providers.PROVIDERS if p not in aliases)]:
        spec = custom_providers.PROVIDERS[key]
        providers.append({"id": key, "label": spec.label, "models": list(spec.models),
                          "regions": list(spec.regions), "key": True, "cli": key in ("kimi", "qwen"),
                          "cliReady": key in ("kimi", "qwen")})
        if key in aliases:
            slots.append({"alias": aliases[key], "provider": key, "model": spec.models[0],
                          "region": next(iter(spec.regions)), "workspace": "", "thinking": "off", "transport": "api"})
    slots[0]["nicknames"] = ["Scout", "Скаут"]
    registry, _ = custom_providers._configuration(slots, 1, "2026-01-01T00:00:00Z")
    return {
        "label": "Test Free", "plan": "free", "model": "test-luna", "delegate": True, "teamRevision": "roster",
        "models": [{"id": "test-luna", "title": "Synthetic", "effort": "medium",
                    "efforts": ["low", "medium", "high", "xhigh", "max"]},
                   {"id": "test-alt", "efforts": ["low"], "effort": "low"}],
        "actors": web_workflow_control.chat_actors(registry),
        "selected": {"Codex": "orchestrator", "DIP": "developer", "Kim": "scanner", "Check": "tester"},
        "roles": [{"id": k, "title": v[0], "description": v[1]} for k, v in ROLES.items()],
        "chat": {"thread": "t", "revision": 0, "messages": [], "threads": []},
        "settings": {"revision": 1, "slots": slots, "providers": providers,
                     "defaults": {"id": "defaults", "labels": ["DIP"]},
                     "profiles": [{"label": "Test Free", "plan": "free", "selected": True, "id": "synthetic-a"},
                                  {"label": "Second", "plan": "free", "selected": False, "id": "synthetic-b"}]},
    }


def compile_suite(source, target):
    suite = Path(__file__).parent / "native/CustomControls.swift"
    subprocess.run(["/usr/bin/xcrun", "swiftc", "-swift-version", "5", "-parse-as-library",
                    "-D", "CUSTOM_UNIT_TESTS", "-D", "CUSTOM_CONTROL_TESTS",
                    *map(str, sorted(source.glob("*.swift"))), str(suite), "-o", str(target)],
                   check=True, timeout=160)


def run_suite(binary, data):
    output = subprocess.run([str(binary)], input=json.dumps(data).encode(), cwd=binary.parent,
                            stdout=subprocess.PIPE, check=True, timeout=120)
    return json.loads(output.stdout)


@skipUnless(sys.platform == "darwin", "AppKit requires macOS")
class NativeControlTests(TestCase):
    def test_synthetic_native_controls_and_single_recipient_role_matrix(self):
        data = control_inputs()
        with tempfile.TemporaryDirectory() as tmp:
            executable = Path(tmp) / "native-tests"
            compile_suite(Path(custom_providers.__file__).parent, executable)
            report = run_suite(executable, data)
        self.assertFalse(report["visible"])
        self.assertEqual(report["displays"], ["976x628", "1190x800"])
        self.assertGreater(report["clicks"], 370)
        self.assertGreater(report["targets"], 580)
        self.assertEqual(set(report["offered"]), set(report["controls"]))
        self.assertGreaterEqual(report["confirmations"], 9)
        states = {f"{index}/{key}/{region}" for index in range(3)
                  for key, provider in custom_providers.PROVIDERS.items() for region in provider.regions}
        self.assertEqual(set(report["catalogues"]), states)
        self.assertEqual(len(report["catalogues"]), len(states))
        self.assertLessEqual({"settings", "new", "commands", "sequences", "apply", "undo", "discard",
                              "activate", "storeKey", "reconnect", "saveSlots", "resetSlots", "send",
                              "discover", "run", "runSequence", "fork", "archive",
                              "command-fork", "command-diff"}, set(report["controls"]))
        roles = {a["alias"]: set() for a in data["actors"]}
        self.assertEqual(len(report["turns"]), len(roles) * (len(ROLES) + 1) + 40)
        for turn in report["turns"]:
            self.assertEqual(custom_workspace._require(turn), "send")
            self.assertEqual(turn["targets"], [])
            selected = _options(data["actors"], turn["choices"])
            roles[turn["alias"]].add(selected[turn["alias"]])
        for assigned in roles.values():
            self.assertEqual(assigned, set(ROLES) | {"custom"})
        self.verify_deliveries(data, report["turns"])

    def verify_deliveries(self, data, turns):
        """Replay the actual emitted send packets through WBP, offline.

        Substitute the ephemeral thread ID and revision after each write.
        No test packet can reach the system app, a real profile or a network.
        """
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        root = Path(tmp).resolve()
        managed = root / "managed"
        external = managed / "external-models"
        external.mkdir(parents=True, mode=0o700)
        self.enterContext(mock.patch.dict(os.environ, WBP_MANAGED_DIR=str(managed), WBP_EXTERNAL_MODELS_DIR=str(external)))
        broker = custom_providers.DesktopProviders(root, lambda: {})
        slots = data["settings"]["slots"]
        for row in slots:
            credentials.admit_native_credential(broker.paths, provider=row["provider"], value="fixture-only", replace=False)
        broker.save(slots, 0)
        state = web_workflow_control.WorkflowControlState(adapter=broker, registry_loader=broker.registry,
            live_dispatch_authorized=True, lease_root=managed / "lease")
        bot = WorkflowCompanion(root / "test-profile", "Separate", "1" * 64, {})
        bot.custom = True

        def launch():
            bot._model, bot._thread, bot._session = data["model"], "thread", "synthetic"
            bot._models = data["models"]
            bot._rpc = mock.Mock()
            return {"session": bot._session, "profile_bound": True, "models": bot._models, "model": bot._model}

        def start(**kwargs):
            bot._thread = uuid.uuid4().hex
            return bot._model

        self.enterContext(mock.patch.object(bot, "_launch", side_effect=launch))
        self.enterContext(mock.patch.object(bot, "_verify_profile"))
        self.enterContext(mock.patch.object(bot, "_verify_account"))
        self.enterContext(mock.patch.object(bot, "_start_thread", side_effect=start))
        native = self.enterContext(mock.patch.object(bot, "_complete_turn"))
        network = self.enterContext(mock.patch.object(http_client, "request_json"))
        workspace = custom_workspace.Workspace(bot, state, "chatgpt_plus_api", data["selected"])
        self.addCleanup(workspace.close)
        opened = workspace.open()
        roster = {a["alias"]: a for a in opened["actors"]}
        self.assertEqual(list(roster), [a["alias"] for a in data["actors"]])
        seen = set()
        for index, turn in enumerate(turns):
            alias = turn["alias"]
            actor = roster[alias]
            role = turn["choices"][alias]
            instruction = custom_workspace._instruction(role)
            current = workspace.conversations.data()
            packet = dict(turn, thread=current["thread"], revision=current["revision"])
            native.reset_mock()
            network.reset_mock()
            answer = f"answer number {index}"
            native.return_value = {"dispatch_id": f"unit-{index}", "output_text": answer}
            network.return_value = SimpleNamespace(status_code=200, payload={"choices": [{"message": {"content": answer}}]})
            events = []
            result = workspace.handle(packet, events.append)
            self.assertEqual(result["status"], "ok", (index, alias, result.get("machine_error_code")))
            self.assertEqual(len(events), 2)
            last = result["chat"]["messages"][-1]
            self.assertEqual(last["text"], answer)
            delivery = last["delivery"]
            self.assertEqual(delivery["provider"], actor["provider"])
            self.assertEqual(delivery["role"], role if isinstance(role, str) else "custom")
            self.assertEqual(delivery["policy"], "fresh")
            self.assertNotIn(delivery["dispatch"], seen)
            seen.add(delivery["dispatch"])
            if actor["primary"]:
                native.assert_called_once()
                network.assert_not_called()
                sent = native.call_args.args[0]
                self.assertEqual(delivery["model"], turn["model"])
            else:
                network.assert_called_once()
                native.assert_not_called()
                params = network.call_args.kwargs
                slot = next(s for s in slots if s["alias"] == alias)
                base = custom_providers.PROVIDERS[slot["provider"]].regions[slot["region"]]
                self.assertTrue(params["url"].startswith(base.rstrip("/") + "/"))
                self.assertEqual(delivery["model"], slot["model"])
                sent = params["payload"]["messages"][0]["content"]
            self.assertIn(turn["text"], sent)
            self.assertIn(instruction, sent)
            self.assertIn(f"«{alias}»", sent)
            self.assertNotIn("Scout", sent)
            for other in roster.keys() - {alias}:
                self.assertNotIn(f"«{other}»", sent)
            for other in turn["choices"].values():
                if other and other != role:
                    self.assertNotIn(custom_workspace._instruction(other), sent)
            self.assertNotIn("answer number", sent)
            # A previously delivered request cannot result in another charge.
            self.assertEqual(workspace.handle(packet, events.append)["status"], "blocked")
            self.assertEqual(native.call_count + network.call_count, 1)
