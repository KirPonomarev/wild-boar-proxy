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
        let native: Packet = ["alias": "Codex", "aliases": ["Codex", "Agent 1", "1", "Luna"], "primary": true, "slot": "primary"]
        let external: [Packet] = [
            ["alias": "DIP", "aliases": ["DIP", "Agent 2", "2"], "provider": "deepseek", "slot": "agent_1"],
            ["alias": "Kim", "aliases": ["Kim", "Agent 3", "3"], "provider": "kimi", "slot": "agent_2"],
            ["alias": "Check", "aliases": ["Check", "Agent 4", "4"], "provider": "qwen", "slot": "agent_3"],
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
        for (i, names) in [["GPT", "гпт", "Codex", "Кодекс", "Agent 1", "Агент 1", "1", "primary"],
                           ["DIP", "Deep", "дипсик", "Agent 2", "Агент 2", "2", "agent_1"],
                           ["KIM", "Kimi", "Кими", "Agent 3", "Агент 3", "3", "agent_2"],
                           ["Check", "Qwen", "квен", "Agent 4", "Агент 4", "4", "agent_3"]].enumerated() {
            for name in names {
                let r = route("\(name):  keep THIS", tab: 4)
                precondition(r.warning.isEmpty && r.active == i && r.body == "keep THIS" && r.namedOrder.isEmpty)
                let apiOnly = route("\(name): task", roster: external, delegate: false)
                precondition(i == 0 ? !apiOnly.warning.isEmpty : apiOnly.active == i - 1 && apiOnly.warning.isEmpty)
            }
        }
        for name in ["Дипп", "Дипсикк", "Скаут", "Агент 7", "agent_0", "agent_4", "Agent 8", "DIPP", "un.known"] {
            precondition(!route("\(name): task", tab: 1).warning.isEmpty)
        }
        precondition(route("GPT, спроси Deep как проверить").namedOrder == ["DIP"])
        precondition(route("Кодекс, попроси agent_3 и agent_1 проверить").namedOrder == ["Check", "DIP"])
        precondition(route("agent_2: ok", roster: [native, external[2], external[1]]).active == 2)
        precondition(!route("agent_1: ok", roster: [native, external[2], external[1]]).warning.isEmpty)
        precondition(!route("Deep: task", roster: [native, external[0], ["alias":"Second","provider":"deepseek"]]).warning.isEmpty)
        precondition(!route("GPT: task", roster: [["alias":"GPT", "provider":"kimi"]]).warning.isEmpty)
        var compound = actors
        compound[1]["alias"] = "Синий Кит"
        compound[1]["aliases"] = ["Синий Кит", "Straße", "Кит Севера", "José"]
        compound[2]["aliases"] = ["Синий"]
        for alias in ["@Синий Кит:", "＠СИНИЙ  Кит，", "@Синий\u{00a0}Кит", "@STRASSE:", "@Кит Севера,",
                      "@Jose\u{301}:", "Синий кит,", "Синий  Кит:", "Кит Севера —"] {
            let r = route(alias + " проверь  ЭТО", tab: 2, roster: compound)
            precondition(r.active == 1 && r.warning.isEmpty && r.body == "проверь  ЭТО", alias)
        }
        precondition(route("@Синий: собери", tab: 1, roster: compound).active == 2)
        let informal = route("@Синий Кит проверь план", tab: 0, roster: compound)
        precondition(informal.active == 1 && informal.body == "проверь план" && informal.warning.isEmpty)
        precondition(route("Синий Кит проверь данные", tab: 2, roster: compound).active == 1)
        precondition(!route("@Синий Кит: @Синий, сверьте", roster: compound).warning.isEmpty)
        precondition(route("Codex, передай @Синий Кит: проверь", roster: compound).namedOrder == ["Синий Кит"])
        var renamed = actors
        renamed[1]["aliases"] = ["DIP", "Agent 2", "2", "Scout", "Скаут"]
        for name in ["DIP", "Deep", "ДИП", "Агент 2", "Agent 2", "SCOUT", "Скаут", "agent_1"] {
            for input in ["\(name): body", "\(name), body", "@\(name) body", "@\(name): body"] {
                let r = route(input, tab: 3, roster: renamed)
                precondition(r.warning.isEmpty && r.active == 1 && r.body == "body" && r.namedOrder.isEmpty, input)
            }
        }
        for input in ["@Ghost text", "@Скат: вопрос", "Scout: task", "Скаут, task", "@DIP @Kimi question",
                      "DIP, Kimi: task", "Agent 9, task", "DIP: Kimi: test", "Ghost: ask DIP",
                      "DIP и Kim: task", "DIP + Кими, task", "GPT и DIP: task", "DIP/Kimi: task",
                      "@DIP and @Kimi review", "DIP: @Kim task", "DIP: Agent 8: task",
                      "DIPP, task", "Дипп, task", "DІP, task", "DIP: Kimi и Qwen: task"] {
            precondition(!route(input, tab: 2).warning.isEmpty, input)
        }
        for input in ["Сравни DIP и Scout", "Упомяни @Scout в выводе", "Привет, как дела?"] {
            let r = route(input, tab: 2, roster: renamed)
            precondition(r.warning.isEmpty && r.active == 2 && r.body == input, input)
        }
        for input in ["Думаю, это Kimi", "Спасибо, DIP", "Сравни DIP и Кими: что лучше", "C++: explain"] {
            let r = route(input, tab: 1, roster: renamed)
            precondition(r.warning.isEmpty && r.active == 1 && r.body == input, input)
        }
        precondition(route("ГПТ, спроси @Скаут и @Кими о плане", roster: renamed).namedOrder == ["DIP", "Kim"])
        precondition(!route("поручи Scout и DIP проверить", roster: renamed).warning.isEmpty)
        // Clear requests in informal speech should not leak to a previously selected tab.
        for (text, index, task) in [("GPT дай совет",0,"дай совет"), ("Кодекс сколько будет 2+2",0,"сколько будет 2+2"),
            ("Луна Сравни код",0,"Сравни код"), ("Скаут ответь ровно 7",1,"ответь ровно 7"),
            ("Кими рассчитай: 5+7",2,"рассчитай: 5+7"), ("Дип ответь: да или нет",1,"ответь: да или нет"),
            ("Deep please review this",1,"please review this"), ("Кими можешь помочь?",2,"можешь помочь?"),
            ("Агент 4 найди файлы",3,"найди файлы"), ("agent_3 can you help?",3,"can you help?")] {
            let r = route(text, tab: (index + 1) % 4, roster: renamed, model: luna)
            precondition(r.warning.isEmpty && r.active == index && r.body == task && r.namedOrder.isEmpty, text)
        }
        for text in ["Луна скажи Дипу проверить отчёт", "GPT спроси у Скаута что вышло",
                     "Кодекс, передай задачу Скауту по коду", "Codex: ask @2 to review"] {
            let r = route(text, tab: 1, roster: renamed, model: luna)
            precondition(r.warning.isEmpty && r.namedOrder == ["DIP"], text)
        }
        for text in ["Луна скажи 2 плюс 2", "GPT, скажи 2,5 + 2,5", "Кодекс скажи сколько будет два плюс два"] {
            let r = route(text, tab: 1, roster: renamed, model: luna)
            precondition(r.warning.isEmpty && r.active == 0 && r.namedOrder.isEmpty, text)
        }
        for text in ["ГПТ и Кими помогите", "Дипп ответь", "Sol напиши код", "Кодекс, спроси DIP / Кими про тест",
                     "Codex, brief DIP/Kim", "Луна спроси Дипа Кими о тесте", "Луна спроси Дипа @Кими о тесте",
                     "Codex ask 2 about it", "GPT скажи @Ghost проверить", "GPT попроси DIP или Кими ответить"] {
            precondition(!route(text, tab: 1, roster: renamed, model: luna).warning.isEmpty, text)
        }
        precondition(!route("GPT спроси у Скаута о коде", tab: 1).warning.isEmpty)
        precondition(!route("Кими рассчитай: 5+7", tab: 1, roster: Array(actors.prefix(2))).warning.isEmpty)
        precondition(!route("Кодекс: @ответь: проверь", tab: 3).warning.isEmpty)
        precondition(!route("Луна дай совет", tab: 1, model: sol).warning.isEmpty)
        precondition(!route("GPT ответь кратко", tab: 1, roster: external, delegate: false).warning.isEmpty)
        precondition(route("4: hi", roster: external, delegate: false).active == 2)
        // Old installations may only store the full numbered names.
        var old = Array(actors.prefix(2))
        old[0]["aliases"] = ["Codex", "Agent 1"]
        old[1]["aliases"] = ["DIP", "Agent 2"]
        for input in ["2: проверка", "@2 проверка", "Агент  2: проверка", "@Agent   2 проверка"] {
            let r = route(input, roster: old)
            precondition(r.active == 1 && r.warning.isEmpty && r.body == "проверка", input)
        }
        precondition(route("1: hi", tab: 1, roster: old).active == 0)
        precondition(!route("1: hi", roster: [old[1]]).warning.isEmpty)
        precondition(route("2: hi", roster: [old[1]]).body == "hi")
        for input in ["2,5 + 2,5", "2, 3, 5", "2:1 что это значит?", "2:30 PM"] {
            let r = route(input, roster: actors)
            precondition(r.active == 0 && r.body == input, input)
            precondition(r.warning.isEmpty == input.hasPrefix("2,"), input)
        }
        var duplicate = old
        duplicate[0]["aliases"] = ["Codex", "2"]
        precondition(!route("2: test", roster: duplicate).warning.isEmpty)
        precondition(!ChatAddress.labels(duplicate, actual).flatMap { $0 }.contains("2"))
        precondition(route("Codex: hello", tab: 3).active == 0)
        precondition(route("Кодекс, привет", tab: 4).active == 0)
        // A product name used as a subject is not a request to change tabs.
        for text in ["Codex CLI fails on startup", "Codex.config", "Luna model limits", "Sol не отвечает", "GPT новый интерфейс"] {
            let subject = route(text, tab: 2, model: luna)
            precondition(subject.active == 2 && subject.warning.isEmpty && subject.body == text)
            let externalOnly = route(text, tab: 1, roster: external, delegate: false)
            precondition(externalOnly.active == 1 && externalOnly.warning.isEmpty && externalOnly.body == text)
        }
        // A familiar spoken name must not send a private question to a stale tab.
        for (text, index, task) in [
            ("ГПТ глянь мой код", 0, "глянь мой код"), ("ГПТ а как это работает?", 0, "а как это работает?"),
            ("Кодекс как мне запустить проект?", 0, "как мне запустить проект?"),
            ("Луна что ты думаешь?", 0, "что ты думаешь?"), ("GPT — проверь решение", 0, "проверь решение"),
            ("Кодекс\nПроверь код", 0, "Проверь код"), ("GPT! Посмотри", 0, "Посмотри"),
            ("GPT help me", 0, "help me"), ("Скаут глянь баг", 1, "глянь баг"),
            ("Кодекс. Глянь, что вышло", 0, "Глянь, что вышло"), ("Дип. Проверь текст", 1, "Проверь текст"),
            ("Агент 2. Проверь текст", 1, "Проверь текст"), ("Кими。Проверь ответ", 2, "Проверь ответ"),
            ("Дип давай сравним", 1, "давай сравним"), ("Дип - глянь", 1, "глянь"),
            ("Дип — посчитай 7+5", 1, "посчитай 7+5"), ("Deep what do you think?", 1, "what do you think?"),
            ("Дип \r\nПроверь план", 1, "Проверь план"), ("DIP：你好", 1, "你好"),
            ("@Дип，привет", 1, "привет"), ("Agent 2 – сделай вот что", 1, "сделай вот что"),
            ("Агент 2 смотри, что вышло", 1, "смотри, что вышло"), ("Кими почему тест упал?", 2, "почему тест упал?"),
            ("Агент 3\nвыполни задачу", 2, "выполни задачу"), ("Qwen — проверь код", 3, "проверь код")] {
            for tab in 0...7 {
                let r = route(text, tab: tab, roster: renamed, model: luna)
                precondition(r.warning.isEmpty && r.active == index && r.body == task && r.namedOrder.isEmpty, text)
            }
        }
        for label in ["DIP", "Дип", "Deep", "Agent 2", "Агент 3", "ГПТ", "ЛУНА", "Скаут", "GPT!", "Кими?", "DIP."] {
            let r = route(label, tab: 3, roster: renamed, model: luna)
            precondition(r.body.isEmpty || !r.warning.isEmpty, label)
        }
        for input in ["Кодекс\n@Кими привет", "GPT! Дип: вопрос", "DIP или Кими проверьте",
                      "DIP or Kimi: hello", "Агент 9\nПроверь код", "Дипп — посмотри код", "Sol как дела?",
                      "Скауту проверь код", "DIP — @Кими проверь", "ГПТ — Кими: привет",
                      "DIP → GPT: задача", "DIP→GPT→Deep проверьте", "DIP -> GPT: задача", "@DIP → @GPT проверьте"] {
            precondition(!route(input, tab: 1, model: luna).warning.isEmpty, input)
        }
        precondition(route("Луна — попроси Дипа проверить", tab: 2, model: luna).namedOrder == ["DIP"])
        precondition(route("ГПТ\nпопроси Дипа и Кими проверить", tab: 1).namedOrder == ["DIP","Kim"])
        precondition(!route("ГПТ глянь код", tab: 1, roster: external, delegate: false).warning.isEmpty)
        for text in ["Луна — это спутник Земли", "Кодекс - это приложение", "Кодекс как продукт удобен",
                     "DIP — старое название", "Deep learning is useful", "2", "2\n3", "2 - 1", "GPT CLI how to run it?"] {
            let literal = route(text, tab: 2, model: luna)
            precondition(literal.warning.isEmpty && literal.active == 2 && literal.body == text, text)
            precondition(literal.possibleMention.isEmpty == text.hasPrefix("2"), text)
        }
        precondition(route("Codex.config", tab: 2).possibleMention.isEmpty)
        precondition(route("Кодекс. Книга о законах", tab: 1).possibleMention == "Кодекс")
        precondition(route("Фрагмент упоминает GPT", tab: 1).possibleMention.isEmpty)
        precondition(route("DIP: текст упоминает GPT", tab: 2).possibleMention.isEmpty)
        precondition(route("DIP в проекте", tab: 1).possibleMention.isEmpty)
        precondition(route("DIP в проекте", tab: 2).possibleMention == "DIP")
        precondition(route("DIP в проекте", tab: 7).possibleMention == "DIP")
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
