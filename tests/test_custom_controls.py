# SPDX-FileCopyrightText: 2026 Kirill Ponomarev
# SPDX-License-Identifier: AGPL-3.0-or-later
"""AppKit control tests. Only synthetic data and a hidden in-process window."""

import json
import os
from pathlib import Path
import select
import socket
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
                          **custom_providers.catalogue_domains(key),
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
    read_fd, write_fd = os.pipe()
    with os.fdopen(read_fd, "rb") as reader:
        with os.fdopen(write_fd, "wb"):
            output = subprocess.run([str(binary), str(write_fd)], pass_fds=(write_fd,),
                                    input=json.dumps(data).encode(), cwd=binary.parent,
                                    stdout=subprocess.PIPE, check=True, timeout=120)
        # Three window sizes plus first setup. No writes on cancel or stale revision.
        if reader.read() != b"synthetic-only" * 3 + b"sk-synthetic-only" or b"synthetic-only" in output.stdout:
            raise AssertionError("Unexpected provider confirmation or provisioning channel")
    return json.loads(output.stdout)


@skipUnless(sys.platform == "darwin", "AppKit requires macOS")
class NativeControlTests(TestCase):
    def test_synthetic_native_controls_and_single_recipient_role_matrix(self):
        data = control_inputs()
        services = [dict(p, key=False, cliReady=False, bases=custom_providers.PROVIDERS[p["id"]].regions)
                    for p in data["settings"]["providers"]]
        data["firstSettings"] = dict(data["settings"], slots=[], providers=services, defaults={},
                                     settingsOnly=True, managedProfile=True, keyRevision="fresh", keyBindings=[])
        first, second, _ = data["settings"]["slots"]
        service = {"name": "Second", "base": custom_providers.PROVIDERS["kimi"].regions["China"]}
        slots = [first, dict(second, region="China", service=service, thinking="high", nicknames=["ЛунаКим"]),
                 dict(first, alias="KIM-V", provider="vercel", model="moonshotai/kimi-k2.6",
                      gatewayOnly="moonshotai", automaticName=True, nicknames=["Сова", "Owl"])]
        named = dict(data["settings"]["providers"][1], name=service["name"], label="Second · Kimi",
                     regions=["China"], bases={"China": service["base"]}, cli=False)
        bindings = [dict(provider=s["provider"], region=s["region"], workspace="", enabled=True,
                         **s.get("service", {})) for s in slots]
        data["removal"] = dict(data["settings"], slots=slots, revision=2, settingsOnly=True,
                               providers=[*data["settings"]["providers"], named],
                               keyBindings=bindings, keyRevision="synthetic")
        with tempfile.TemporaryDirectory() as tmp:
            executable = Path(tmp) / "native-tests"
            compile_suite(Path(custom_providers.__file__).parent, executable)
            report = run_suite(executable, data)
        self.assertFalse(report["visible"])
        self.assertEqual(report["firstParticipant"], {"action": "saveSlots", "revision": 1, "slots": [
            dict(data["settings"]["slots"][0], alias="Шерлок", nicknames=["Sherlock"])
        ]})
        self.assertEqual(report["displays"], ["976x628", "1190x800"])
        self.assertGreater(report["clicks"], 370)
        self.assertGreater(report["targets"], 580)
        self.assertEqual(set(report["offered"]), set(report["controls"]))
        self.assertGreaterEqual(report["confirmations"], 9)
        self.assertEqual(len(report["removals"]), 2)
        for removed, packet in enumerate(report["removals"]):
            with self.subTest(removed=removed), tempfile.TemporaryDirectory() as root:
                broker = custom_providers.DesktopProviders.for_native(Path(root).resolve())
                broker.keys = mock.Mock()
                broker.keys.configured.return_value = True
                broker.save(slots, 1)
                missing = slots[removed]["provider"]
                broker.keys.configured.side_effect = lambda provider, *_: provider != missing
                self.assertEqual(custom_workspace._require(packet), "saveSlots")
                broker.save(packet["slots"], packet["revision"])
                self.assertEqual(broker.snapshot()[2], slots[:removed] + slots[removed + 1:])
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

    def offline_team(self, data):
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
        return bot, state, native, network

    def verify_deliveries(self, data, turns):
        """Replay the actual emitted send packets through WBP, offline.

        Substitute the ephemeral thread ID and revision after each write.
        No test packet can reach the system app, a real profile or a network.
        """
        bot, state, native, network = self.offline_team(data)
        slots = data["settings"]["slots"]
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

    def test_native_launch_to_chat_reply_with_synthetic_transports(self):
        """Carry the real launcher selections into Custom, out to WBP and back into the transcript."""
        from tests.test_native_launcher import compile_start
        from wild_boar_proxy import custom_client, native_launcher

        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        start, chat = folder / "start-test", folder / "chat-test"
        compile_start(start)
        compile_suite(Path(custom_providers.__file__).parent, chat)
        data = control_inputs()
        bot, state, native, api = self.offline_team(data)
        client = custom_client.NativeClient(bot, state)
        launcher = native_launcher.Launcher(client)
        snapshot = launcher.handle({"action": "status"})
        self.assertEqual(snapshot["status"], "ok")
        self.assertTrue(snapshot["primaryReady"] and snapshot["apiReady"])
        native.assert_not_called()
        api.assert_not_called()
        self.assertNotIn("fixture-only", str(snapshot))
        self.assertNotIn(bot.account_sha256, str(snapshot))
        controls = json.loads(subprocess.check_output(
            [start], input=json.dumps(snapshot).encode(), cwd=folder, timeout=90))
        self.assertFalse(controls["visible"])
        launches = [controls["defaultStart"], *controls["launches"]]
        self.assertEqual(len(launches), 31)
        self.assertEqual(launches[0]["roles"], {"Codex": "orchestrator", "DIP": "developer",
                                                 "Kim": "developer", "Check": "developer"})
        process = self.enterContext(subprocess.Popen(
            [chat], cwd=folder, stdin=subprocess.PIPE, stdout=subprocess.PIPE))
        # Never leave a unit child waiting for the next input after an assertion.
        self.addCleanup(process.terminate)
        self.enterContext(mock.patch.object(subprocess, "Popen", side_effect=AssertionError("unexpected process")))
        self.enterContext(mock.patch.object(socket.socket, "connect", side_effect=AssertionError("network")))
        self.enterContext(mock.patch.object(custom_client, "_packaged_helper", return_value=folder))
        work = opened = None

        def bridge(_bundle, mode, choices, expected, *, inspect_only=False):
            # Replace only the process boundary. Neither app bundle is launched.
            nonlocal work, opened
            self.assertFalse(inspect_only)
            work = custom_workspace.Workspace(bot, state, mode, choices)
            self.addCleanup(work.close)
            opened = work.open(expected=expected)
            return {"status": "ok", "machine_error_code": "OK", "window": 1}

        self.enterContext(mock.patch.object(client, "_start_workspace", side_effect=bridge))

        def exchange(frame):
            wire = json.dumps(frame).encode()
            self.assertNotIn(b"fixture-only", wire)
            self.assertNotIn(bot.account_sha256.encode(), wire)
            process.stdin.write(wire + b"\n")
            process.stdin.flush()
            self.assertTrue(select.select([process.stdout], [], [], 25)[0], "no reply from test controls")
            line = process.stdout.readline()
            self.assertTrue(line, "test controls closed before the reply")
            return json.loads(line)

        def reply(prompt, **kwargs):
            if prompt.startswith("BRIEF "):
                who = prompt.splitlines()[0].split()[-1].strip(".")
                text = json.dumps({"action": "delegate", "task": "Check for " + who})
            else:
                text = "Primary " + uuid.uuid4().hex[:8]
            return {"dispatch_id": uuid.uuid4().hex, "output_text": text}

        native.side_effect = reply
        api.side_effect = lambda *args, **kwargs: SimpleNamespace(
            status_code=200, payload={"choices": [{"message": {"content": "External " + uuid.uuid4().hex[:8]}}]})
        models = {s["alias"]: s["model"] for s in data["settings"]["slots"]}
        seen = set()
        sends = delegations = 0
        for index, request in enumerate(launches):
            result = launcher.handle(request)
            self.assertTrue(result.get("opened"), result.get("machine_error_code"))
            actors = {a["alias"]: a for a in opened["actors"]}
            self.assertEqual(set(actors), set(request["roles"]))
            self.assertEqual(opened["selected"], _options(opened["actors"], request["roles"]))
            self.assertEqual(bool(opened["models"]), "Codex" in actors)
            frame = {"start": opened, "index": index, "windows": len(launches)}
            direct = []
            while True:
                turn = exchange(frame)
                if turn.get("closed"):
                    break
                self.assertEqual(turn["choices"], request["roles"])
                self.assertEqual(turn["action"], "send")
                self.assertFalse(turn["attachments"])
                self.assertEqual(turn["policy"], "fresh")
                alias, targets = turn["alias"], turn["targets"]
                native.reset_mock()
                api.reset_mock()
                events = []
                result = work.handle(turn, events.append)
                self.assertEqual(result["status"], "ok", (index, alias, result.get("machine_error_code")))
                if index == 0:
                    self.assertEqual((turn["model"], turn["effort"]), ("test-alt", "low"))
                    self.assertEqual((bot._model, bot._effort), ("test-alt", "low"))
                rows = [e["row"] for e in events[1:]]
                recipients = [who for target in targets for who in ("Codex", target)] + [alias]
                stages = [step for _ in targets for step in ("brief", "handoff")]
                self.assertEqual([r["delivery"]["operation"] for r in rows],
                                 stages + ["review" if targets else "direct"])
                if targets:
                    delegations += 1
                    self.assertEqual(alias, "Codex")
                    self.assertTrue(native.call_args.args[0].startswith("FINAL."))
                    for call, name in zip(api.call_args_list, targets, strict=True):
                        delivered = call.kwargs["payload"]["messages"][0]["content"]
                        self.assertIn("Check for " + name, delivered)
                        self.assertIn(custom_workspace._instruction(request["roles"][name]), delivered)
                else:
                    direct.append(alias)
                    prompt = (native.call_args.args[0] if alias == "Codex" else
                              api.call_args.kwargs["payload"]["messages"][0]["content"])
                    self.assertIn(custom_workspace._instruction(request["roles"][alias]), prompt)
                    self.assertIn(turn["text"], prompt)
                    self.assertIn(f"«{alias}»", prompt)
                    self.assertNotIn("Primary ", prompt)
                    self.assertNotIn("External ", prompt)
                for row, name in zip(rows, recipients, strict=True):
                    d = row["delivery"]
                    self.assertEqual(d["provider"], actors[name]["provider"])
                    self.assertEqual(d["role"], opened["selected"][name])
                    self.assertEqual(d["model"], turn["model"] if name == "Codex" else models[name])
                    self.assertNotIn(d["dispatch"], seen)
                    seen.add(d["dispatch"])
                sends += 1
                self.assertEqual(work.handle(turn, events.append)["status"], "blocked")
                self.assertEqual(native.call_count, recipients.count("Codex"))
                self.assertEqual(api.call_count, len(recipients) - recipients.count("Codex"))
                self.assertEqual(len(events), len(rows) + 1)
                frame = {"events": events, "result": result, "last": rows[-1]["text"]}
            self.assertEqual(direct, list(actors))
            work.close()
        self.assertEqual(process.wait(timeout=10), 0)
        self.assertEqual((sends, delegations, len(seen)), (86, 2, 94))
