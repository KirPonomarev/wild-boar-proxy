# SPDX-FileCopyrightText: 2026 Kirill Ponomarev
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Exercise the shipped Swift decision logic with synthetic packets, without opening a window."""

from pathlib import Path
import subprocess
import sys
import tempfile
from unittest import TestCase, skipUnless


@skipUnless(sys.platform == "darwin", "AppKit requires macOS")
class CustomSwiftTests(TestCase):
    def test_selected_model_routing_and_catalog_binding(self):
        test = r'''
import Foundation

@main struct Check {
    static func main() {
        let native: Packet = ["alias": "Codex", "aliases": ["Codex", "Agent 1", "1", "Luna"], "primary": true]
        let external: [Packet] = [
            ["alias": "DIP", "aliases": ["DIP", "Agent 2", "2"], "provider": "deepseek"],
            ["alias": "Kim", "aliases": ["Kim", "Agent 3", "3"], "provider": "kimi"],
            ["alias": "Check", "aliases": ["Check", "Agent 4", "4"], "provider": "qwen"],
        ]
        let actors = [native] + external
        let actual = NativeModel(["id": "gpt-x", "title": "Account Default", "effort": "future",
                                  "efforts": ["high", "future"]])
        precondition(actual.id == "gpt-x" && actual.title == "Account Default")
        precondition(actual.efforts == ["", "high", "future"] && actual.labels.last == "future")
        precondition(actual.preferred == "future")
        precondition(NativeModel(["efforts": ["xhigh", "max"]]).labels == ["По умолчанию", "Очень высокое", "Максимум"])
        precondition(NativeModel(["id": "gpt-x", "effort": "retired"]).preferred.isEmpty)
        let prior: Packet = ["teamRevision": "current", "delegate": true]
        let refreshed: Packet = ["teamRevision": "current", "delegate": true, "chat": ["thread": "t"],
            "model": "default", "models": [["id": "default"], ["id": "chosen", "efforts": ["high", "max"]]]]
        func recover(_ action: String = "reconnect", label: String = "chosen", effort: String = "max",
                     previous: Packet = prior, thread: String = "t") -> ChatRecovery? {
            ChatRecovery(action: action, previous: previous, thread: thread, updated: refreshed,
                         model: label, effort: effort)
        }
        for action in ["reconnect", "saveSlots", "resetSlots"] {
            let state = recover(action)!
            precondition(state.sameTeam && state.modelIndex == 1 && state.effortIndex == 2)
        }
        precondition(recover("activate") == nil && recover("settings") == nil)
        precondition(recover(thread: "other") == nil && recover(thread: "") == nil)
        precondition(!recover(previous: ["teamRevision": "replaced", "delegate": true])!.sameTeam)
        precondition(!recover(previous: ["teamRevision": "current", "delegate": false])!.sameTeam)
        precondition(!recover(previous: [:])!.sameTeam)
        precondition(recover(label: "retired")!.modelIndex == nil)
        precondition(recover(effort: "retired")!.modelIndex == nil)
        precondition(recover(effort: "")!.effortIndex == 0)
        let draft = ComposerDraft(text: "unsent", revision: "current", tab: 4)
        precondition(draft.selection(revision: "current", count: 5) == 4)
        precondition(draft.selection(revision: "other", count: 5) == nil)
        precondition(draft.selection(revision: "current", count: 4) == nil)
        precondition(ComposerDraft(text: "unsent", revision: "other", tab: nil).selection(revision: "other", count: 5) == nil)
        let luna = NativeModel(["id": "gpt-x-luna"])
        let sol = NativeModel(["id": "gpt-x-sol"])
        func route(_ text: String, tab: Int = 0, roster: [Packet]? = nil, model: NativeModel? = nil,
                   delegate: Bool = true, role: Bool = true) -> ChatRoute {
            ChatRoute(text, selected: tab, actors: roster ?? actors, model: model ?? actual,
                      delegate: delegate, orchestrator: role)
        }
        let direct = route("Agent 4: hello")
        precondition(direct.active == 3 && direct.body == "hello" && direct.warning.isEmpty)
        precondition(route("4: hi", roster: external, delegate: false).active == 2)
        precondition(route("Codex: hello", tab: 3).active == 0)
        precondition(route("Кодекс, привет", tab: 4).active == 0)
        // A product name used as a subject is not a request to change tabs.
        for text in ["Codex CLI fails on startup", "Codex.config", "Luna model limits", "Sol не отвечает"] {
            let subject = route(text, tab: 2, model: luna)
            precondition(subject.active == 2 && subject.warning.isEmpty && subject.body == text)
            let externalOnly = route(text, tab: 1, roster: external, delegate: false)
            precondition(externalOnly.active == 1 && externalOnly.warning.isEmpty && externalOnly.body == text)
        }
        let directed = route("Codex ask DIP to review", tab: 2)
        precondition(directed.warning.isEmpty && directed.active == 4 && directed.namedOrder == ["DIP"])
        precondition(!route("Codex ask DIP to review", roster: external, delegate: false).warning.isEmpty)
        precondition(route("Sol, привет", tab: 1, model: sol).active == 0)
        precondition(route("Луна, попроси DIP проверить", tab: 1, model: luna).active == 4)
        let task = route("Луна, попроси DIP, проверь расчёт", model: luna)
        precondition(task.warning.isEmpty && task.namedOrder == ["DIP"])
        precondition(route("Луна, попроси DIP, ...", model: luna).namedOrder == ["DIP"])
        precondition(!route("Луна, попроси DIP, Ghost проверить", model: luna).warning.isEmpty)
        precondition(!route("Луна, попроси DIP, DIP проверить", model: luna).warning.isEmpty)
        precondition(!route("Codex: hello", roster: external, delegate: false).warning.isEmpty)
        precondition(!route("Луна, привет", tab: 3, model: sol).warning.isEmpty)
        precondition(!route("Luna: hello", tab: 3).warning.isEmpty)
        precondition(!route("Sol, ask DIP to review", model: luna).warning.isEmpty)
        precondition(!route("Ghost: hello", tab: 2).warning.isEmpty)
        precondition(!route("gpt-6.2-sol: hello", tab: 2).warning.isEmpty)
        let trio = route("Кодекс, попроси Квена, DIP и Кими проверить решение")
        precondition(trio.warning.isEmpty && trio.active == 7 && trio.namedOrder == ["Check", "DIP", "Kim"])
        let pair = route("Codex: brief Agent 4 and Agent 3 to investigate")
        precondition(pair.warning.isEmpty && pair.active == 7 && pair.namedOrder == ["Check", "Kim"])
        precondition(route("поручи команде проверить").active == 7)
        precondition(route("ask both to review", roster: Array(actors.prefix(3))).active == 5)
        precondition(route("ask team to review", roster: Array(actors.prefix(2))).active == 2)
        precondition(!route("поручи обоим проверить").warning.isEmpty)
        precondition(!route("попроси DIP и DIP проверить").warning.isEmpty)
        precondition(!route("ask Check and Kim and Ghost").warning.isEmpty)
        precondition(!route("ask Ghost to review", tab: 4).warning.isEmpty)
        precondition(!route("ask Ghost to review", tab: 1).warning.isEmpty)
        let collision = [native, external[0], ["alias": "Team", "provider": "kimi"]]
        precondition(!route("ask team to review", roster: collision).warning.isEmpty)
        precondition(!route("ask Kim, DIP, Check and Kim").warning.isEmpty)
        precondition(!route("Codex, brief DIP", delegate: false).warning.isEmpty)
        precondition(!route("Codex, brief DIP", role: false).warning.isEmpty)
        let ambiguous = [native, external[1], ["alias": "Other", "provider": "kimi"]]
        precondition(!route("Kimi: Hello", roster: ambiguous).warning.isEmpty)
        precondition(!route("ask Kimi to review", roster: ambiguous).warning.isEmpty)
        precondition(route("Other: Hello", roster: ambiguous).active == 2)

        let endpoint = CatalogEndpoint(provider: "qwen", region: "Singapore", workspace: "work")
        precondition(Set(endpoint.request.keys) == ["action", "provider", "region", "workspace"])
        precondition(endpoint.request.s("action") == "discover")
        var reply = endpoint.request
        reply["status"] = "ok"
        reply["available"] = ["model"]
        precondition(endpoint.models(reply, current: endpoint) == ["model"])
        for field in ["provider", "region", "workspace", "action", "status"] {
            var stale = reply
            stale[field] = "changed"
            precondition(endpoint.models(stale, current: endpoint) == nil)
        }
        let changed = CatalogEndpoint(provider: "qwen", region: "Singapore", workspace: "")
        precondition(endpoint.models(reply, current: changed) == nil)
        reply["workspace"] = nil
        precondition(changed.models(reply, current: changed) == nil)
    }
}
'''
        source = Path(__file__).resolve().parents[1] / "wild_boar_proxy"
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            script, binary = path / "check.swift", path / "check"
            script.write_text(test, encoding="utf-8")
            subprocess.run(["/usr/bin/xcrun", "swiftc", "-swift-version", "5",
                            "-parse-as-library", "-D", "CUSTOM_UNIT_TESTS",
                            *map(str, sorted(source.glob("*.swift"))), str(script), "-o", str(binary)],
                           check=True, timeout=120)
            subprocess.run([str(binary)], cwd=path, check=True, timeout=15)
