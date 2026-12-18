# SPDX-FileCopyrightText: 2026 Kirill Ponomarev
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Contract examples parse without executing any of the listed operations."""

from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import re
import shlex
import tempfile
from types import SimpleNamespace
from unittest import TestCase, mock

from wild_boar_proxy import cli
from wild_boar_proxy.custom_agent_bindings import default_agent_bindings


def command_variants(line):
    optional = re.search(r"\[([^\]]+)\]", line)
    if optional:
        for value in ("", optional[1]):
            yield from command_variants(line[:optional.start()] + value + line[optional.end():])
        return
    argument = re.search(r"<([^>]+)>", line)
    if argument:
        values = argument[1].split("|") if "|" in argument[1] else [{
            "provider": "deepseek", "path": "/synthetic/path with spaces", "id": "test-item",
            "state": "demo-state", "proof": "test-proof", "alias": "Agent 2",
        }[argument[1]]]
        for value in values:
            yield from command_variants(line[:argument.start()] + shlex.quote(value) + line[argument.end():])
        return
    yield shlex.split(line)


class RequiredCommandTests(TestCase):
    def test_examples_are_executable_syntax_and_have_known_effects(self):
        doc = (Path(__file__).resolve().parents[1] / "COMMAND_API.md").read_text(encoding="utf-8")
        section = doc.split("## Required commands\n", 1)[1].split("\n## ", 1)[0]
        parser = cli.build_parser()
        variants = set()
        for line in section.strip().splitlines():
            if not line.strip():
                continue
            self.assertTrue(line.startswith("- `") and line.endswith("`"))
            for argv in command_variants(line[3:-1]):
                with self.subTest(command=argv):
                    self.assertNotIn(tuple(argv), variants)
                    variants.add(tuple(argv))
                    args = parser.parse_args(argv)
                    self.assertTrue(args.json)
                    self.assertIn(cli.command_effect_from_args(args), {"read", "mutate", "probe", "repair"})
        self.assertGreaterEqual(len(variants), 53)
        for stage in ("10", "15", "20"):
            self.assertIn(("policy", "stage", "set", stage, "--json"), variants)
        for operation, effect in ((["status"], "read"), (["healthcheck"], "probe"),
                                  (["healthcheck", "--repair"], "repair")):
            args = parser.parse_args([*operation, "--json"])
            self.assertEqual(cli.command_effect_from_args(args), effect)

    def test_registry_commands_report_the_same_effect_on_empty_valid_and_invalid_state(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(mock.patch.object(cli.RuntimePaths, "from_env", return_value=SimpleNamespace(managed_dir=root)))
        registry = root / "custom-agent-bindings.json"

        def run(*argv, effect="read"):
            with redirect_stdout(io.StringIO()) as output:
                code = cli.main([*argv, "--json"])
            packet = json.loads(output.getvalue())
            self.assertEqual(packet["exit_code"], code)
            self.assertEqual(packet["effect"], effect)
            self.assertTrue(packet["human_message"])
            if effect == "read":
                self.assertEqual(packet["changed_files"], [])
            return packet

        self.assertEqual(run("actors", "list")["machine_error_code"], "ACTOR_REGISTRY_NOT_INITIALIZED")
        self.assertEqual(run("actors", "migrate", "--apply", effect="mutate")["machine_error_code"],
                         "ACTOR_REGISTRY_MIGRATION_NO_STATE")
        self.assertNotEqual(run("dispatch", "resolve", "DIP")["exit_code"], 0)
        self.assertEqual(list(root.iterdir()), [])
        bindings = default_agent_bindings(primary_model_id="test-model", api_route_id="wbp-deepseek-chat")
        bindings[1]["aliases"] += ["Scout", "Скаут"]
        legacy = {"schema_version": 1, "packet_kind": "codex_custom_agent_bindings_state",
                  "agent_bindings": bindings, "updated_at_utc": "2026-01-01T00:00:00Z",
                  "raw_backend_details_exposed": False, "secret_value_exposed": False}
        registry.write_text(json.dumps(legacy), encoding="utf-8")
        original = registry.read_bytes()
        self.assertEqual(run("actors", "list")["machine_error_code"], "ACTOR_REGISTRY_MIGRATION_PENDING")
        self.assertEqual(run("actors", "migrate", "--dry-run")["machine_error_code"], "ACTOR_REGISTRY_MIGRATION_DRY_RUN")
        self.assertEqual(registry.read_bytes(), original)
        self.assertEqual(list(root.iterdir()), [registry])
        migrated = run("actors", "migrate", "--apply", effect="mutate")
        self.assertEqual(migrated["machine_error_code"], "ACTOR_REGISTRY_MIGRATED")
        self.assertEqual(Path(migrated["backup_path"]).read_bytes(), original)
        current = registry.read_bytes()
        self.assertEqual(run("actors", "list")["exit_code"], 0)
        for name in ("Codex", "Agent 1", "1", "DIP", "SCOUT", "скаут", "Agent 2", "2"):
            with self.subTest(name=name):
                packet = run("dispatch", "resolve", name)
                self.assertEqual(packet["machine_error_code"], "DISPATCH_PLAN_READY")
                self.assertEqual(packet["slot_id"], "primary" if name in ("Codex", "Agent 1", "1") else "agent_1")
        self.assertNotEqual(run("dispatch", "resolve", "Ghost")["exit_code"], 0)
        self.assertEqual(registry.read_bytes(), current)
        for content in (b"invalid", b"\xff", b'{"schema_version":1,"agent_bindings":[42]}'):
            registry.write_bytes(content)
            for argv in (("actors", "list"), ("dispatch", "resolve", "DIP"), ("actors", "migrate", "--dry-run")):
                self.assertNotEqual(run(*argv)["exit_code"], 0)
            self.assertNotEqual(run("actors", "migrate", "--apply", effect="mutate")["exit_code"], 0)
            self.assertEqual(registry.read_bytes(), content)
        bindings[0]["aliases"].append("SCOUT")
        registry.write_text(json.dumps(legacy), encoding="utf-8")
        self.assertEqual(run("dispatch", "resolve", "Scout")["machine_error_code"], "ALIAS_AMBIGUOUS")
        legacy["schema_version"] = 3
        registry.write_text(json.dumps(legacy), encoding="utf-8")
        self.assertNotEqual(run("dispatch", "resolve", "DIP")["exit_code"], 0)
