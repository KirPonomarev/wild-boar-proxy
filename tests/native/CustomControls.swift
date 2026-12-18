// SPDX-FileCopyrightText: 2026 Kirill Ponomarev
// SPDX-License-Identifier: AGPL-3.0-or-later
// Unit target only. The actual controls are laid out in an unordered window.
// No app lookup, UI automation permissions, production pipes or network.
import AppKit

enum ControlFixture {
    static var packets = [Packet]()
    static var confirmations = [String]()
    static var accept = false
    static var holdSheet = false
    static var sheet: NSAlert?
    static var completeSheet: ((NSApplication.ModalResponse) -> Void)?
    static func present(_ dialog: NSAlert, cancelFirst: Bool,
                        finish: @escaping (NSApplication.ModalResponse) -> Void) {
        check(dialog.buttons.count == 2 && dialog.buttons[cancelFirst ? 0 : 1].title == "Отмена")
        if holdSheet {
            sheet = dialog
            completeSheet = finish
            return
        }
        if let fields = dialog.accessoryView?.subviews.compactMap({ $0 as? NSTextField }) {
            check(fields.count == 2)
            fields[0].stringValue = "Studio"
            if fields[1].isEditable { fields[1].stringValue = "https://models.example.org/v1" }
        } else {
            confirmations.append(dialog.messageText)
        }
        finish(accept != cancelFirst ? .alertFirstButtonReturn : .alertSecondButtonReturn)
    }
    static var rename = "Local name"
    static var folder = "/synthetic/project"
    static var controls = Set<String>()
    static var offered = Set<String>()
    static var targets = 0
    static var clicks = 0
    static var turns = [Packet]()
    static var displays = [String]()
    static var catalogues = [String]()
}

func check(_ condition: @autoclosure () -> Bool, _ why: String = "", line: Int = #line) {
    if !condition() {
        FileHandle.standardError.write(Data("Control test failed at \(line) \(why)\n".utf8))
        exit(1)
    }
}

@main struct NativeChecks {
    let app: Application
    let initial: Packet
    var chat: Chat { app.chat }
    let project: Packet = ["project":"Sample", "files":["a.py", "other.swift"], "selected":[], "writable":true]

    static func main() throws {
        let local = NSApplication.shared
        _ = local.setActivationPolicy(.prohibited)
        let input = try JSONSerialization.jsonObject(with: Data(readLine()!.utf8)) as! Packet
        if input.n("windows") > 0 { return try verifyLaunches(input) }
        let host = Application(input)
        let tests = NativeChecks(app: host, initial: input)
        tests.reset(input)
        tests.chatControls()
        tests.spokenAddresses()
        tests.draftControls()
        tests.mentionControls()
        tests.commandControls()
        tests.sequenceControls()
        tests.fileControls()
        tests.configurationControls()
        tests.catalogueControls()
        tests.modes()
        tests.panelControls()
        let first = tests.firstConnectionControls()
        let removals = tests.removalControls()
        tests.inspectPanelControls()
        check(!host.window.isVisible)
        check(ControlFixture.packets.isEmpty)
        let report: Packet = ["controls":ControlFixture.controls.sorted(), "clicks":ControlFixture.clicks,
                              "offered":ControlFixture.offered.sorted(), "targets":ControlFixture.targets,
                              "turns":ControlFixture.turns, "confirmations":ControlFixture.confirmations.count,
                              "catalogues":ControlFixture.catalogues, "removals":removals, "firstParticipant":first,
                              "visible":host.window.isVisible, "displays":ControlFixture.displays]
        FileHandle.standardOutput.write(try JSONSerialization.data(withJSONObject: report))
    }


    // Exercise both halves of a launch against the offline WBP test controller.
    // These controls only talk to the test process and never order a window front.
    static func verifyLaunches(_ first: Packet) throws {
        func read() throws -> Packet {
            guard let line = readLine() else { throw CocoaError(.fileReadUnknown) }
            return try JSONSerialization.jsonObject(with: Data(line.utf8)) as! Packet
        }
        func write(_ message: Packet) throws {
            var data = try JSONSerialization.data(withJSONObject: message)
            data.append(10)
            FileHandle.standardOutput.write(data)
        }
        ControlFixture.accept = true
        for n in 0..<first.n("windows") {
            let frame = n == 0 ? first : try read()
            check(frame.n("index") == n)
            let input = frame.p("start")
            let host = Application(input)
            let test = NativeChecks(app: host, initial: input)
            test.reset(input)
            let chat = test.chat
            let names = ["Codex":"ГПТ", "DIP":"Дип", "Kim":"Кими", "Check":"Квен"]
            func submit(_ who: String, _ text: String, _ targets: [String] = []) throws {
                test.type(text)
                test.click(chat.send)
                let packet = test.expect("send")
                check(packet.s("alias") == who && packet.strings("targets") == targets)
                try write(packet)
                let answer = try read()
                for event in answer.rows("events") { host.receive(event) }
                test.finish(answer.p("result"))
                test.layout()
                check(!host.busyNow && host.page === chat && chat.input.string.isEmpty)
                check(!answer.s("last").isEmpty && chat.history.string.contains(answer.s("last")))
                check(chat.data.s("thread") == input.p("chat").s("thread"))
                check(chat.data.n("revision") == answer.p("result").p("chat").n("revision"))
            }
            if n == 0 {
                test.choose(chat.model, 1)
                check(chat.selectedModel.id == "test-alt")
            }
            for (i, actor) in chat.actors.enumerated() {
                let name = actor.s("alias")
                test.click(chat.tabs[i])
                let expected = input.p("selected").s(name)
                check(chat.choices[name] == expected && chat.roles.indexOfSelectedItem >= 0)
                check(chat.options[chat.roles.indexOfSelectedItem].s("id") == expected)
                if expected == "custom" { check(chat.custom.stringValue == input.p("custom").s(name)) }
                check(chat.model.isHidden == input.rows("models").isEmpty)
                try submit(name, names[name]! + ". Проверь пример \(n) \(i)")
            }
            if n == 0 {
                try submit("Codex", "ГПТ, попроси Дипа проверить расчёт", ["DIP"])
            } else if input.b("delegate") && input.p("selected").s("Codex") == "orchestrator" {
                try submit("Codex", "Луна — попроси Скаута, Кими и Квена проверить расчёт", ["DIP", "Kim", "Check"])
            }
            check(!host.window.isVisible && ControlFixture.packets.isEmpty)
            try write(["closed":true])
        }
    }

    func reset(_ input: Packet) {
        check(!app.busyNow && ControlFixture.packets.isEmpty)
        app.setup = input
        app.chat = Chat(app, input)
        app.showChat()
        layout()
    }
    func layout() {
        app.window.contentView?.layoutSubtreeIfNeeded()
        check(!app.window.isVisible)
        if let page = app.window.contentView { census(page) }
    }
    // Take the union across states, including buttons inside scroll views.
    // Ignore AppKit's private children and fields that take text, not clicks.
    func census(_ view: NSView) {
        guard !view.isHidden else { return }
        if let control = view as? NSControl, control is NSButton || control is NSComboBox {
            let id = control.accessibilityIdentifier()
            if !id.isEmpty && control.isEnabled { ControlFixture.offered.insert(id) }
            return
        }
        for child in view.subviews { census(child) }
    }
    // performClick can activate an obscured control. First check whether
    // AppKit would route a hit at its centre to the control or its children.
    func reachable(_ control: NSControl, line: Int) {
        layout()
        let id = control.accessibilityIdentifier()
        _ = control.scrollToVisible(control.bounds)
        layout()
        guard let content = app.window.contentView, let parent = content.superview else {
            check(false, "unmounted \(id)", line: line)
            return
        }
        let center = NSPoint(x:control.bounds.midX, y:control.bounds.midY)
        let hit = content.hitTest(control.convert(center, to: parent))
        check(control.visibleRect.contains(center), "clipped \(id)", line: line)
        check(hit === control || hit?.isDescendant(of:control) == true, "covered \(id)", line: line)
        ControlFixture.targets += 1
    }
    func click(_ v: NSButton, line: Int = #line) {
        reachable(v, line: line)
        let id = v.accessibilityIdentifier()
        check(!v.isHiddenOrHasHiddenAncestor && v.isEnabled && v.window === app.window, "unavailable \(id)", line: line)
        check(v.frame.width > 0 && v.frame.height > 0, "empty \(id)", line: line)
        check(!id.isEmpty && v.target != nil && v.action != nil, "unbound \(id)", line: line)
        ControlFixture.controls.insert(id)
        ControlFixture.clicks += 1
        v.performClick(nil)
        layout()
    }
    func choose(_ menu: NSPopUpButton, _ i: Int, line: Int = #line) {
        reachable(menu, line: line)
        let id = menu.accessibilityIdentifier()
        check(!menu.isHiddenOrHasHiddenAncestor && menu.isEnabled && menu.window === app.window, id, line: line)
        check(menu.itemArray.indices.contains(i) && menu.itemArray[i].isEnabled, id, line: line)
        menu.selectItem(at: i)
        if let action = menu.action, let target = menu.target {
            check(menu.sendAction(action, to: target), id, line: line)
        }
        if ["keyActions", "addService"].contains(id) { check(menu.indexOfSelectedItem == 0, id, line: line) }
        else { check(menu.indexOfSelectedItem == i || id == "context", id, line: line) }
        ControlFixture.controls.insert(id)
        layout()
    }
    func type(_ text: String) {
        chat.input.string = text
        chat.textDidChange(Notification(name: NSText.didChangeNotification, object: chat.input))
        layout()
    }
    func selectModel(_ combo: NSComboBox, _ i: Int, line: Int = #line) {
        reachable(combo, line: line)
        let id = combo.accessibilityIdentifier()
        check(!combo.isHiddenOrHasHiddenAncestor && combo.isEnabled && combo.window === app.window, id, line: line)
        check(combo.objectValues.indices.contains(i) && !id.isEmpty, id, line: line)
        combo.selectItem(at: i)
        combo.stringValue = combo.objectValues[i] as! String
        check(combo.target != nil && combo.sendAction(combo.action!, to: combo.target), id, line: line)
        ControlFixture.controls.insert(id)
        ControlFixture.clicks += 1
        layout()
    }
    @discardableResult
    func expect(_ action: String, line: Int = #line) -> Packet {
        let actual = ControlFixture.packets
        check(actual.count == 1 && actual[0].s("action") == action, "expected \(action) got \(actual.map { $0.s("action") })", line: line)
        ControlFixture.packets.removeAll()
        return actual[0]
    }
    func finish(_ more: Packet = [:]) {
        check(app.busyNow)
        var reply: Packet = ["event":"result", "action":app.busy, "status":"ok"]
        reply.merge(more) { _, rhs in rhs }
        app.receive(reply)
        layout()
    }
    func chatControls() {
        check(chat.profile.stringValue == "Test Free" && !chat.send.isEnabled)
        check(!chat.plain.isEnabled && !chat.details.isEnabled && chat.fork.isHidden)
        choose(chat.model, 1)
        check(chat.selectedModel.id == "test-alt" && chat.effortName == "low")
        choose(chat.model, 0)
        check(chat.selectedModel.id == "test-luna" && chat.roles.indexOfSelectedItem == 0)
        for i in chat.efforts.indices { choose(chat.effort, i); check(chat.effortName == chat.efforts[i]) }
        for i in chat.tabs.indices {
            click(chat.tabs[i])
            check(chat.active == i)
            if !chat.targets.isEmpty {
                for j in 0...chat.targets.count {
                    let role = chat.subviews.first { $0.accessibilityIdentifier() == "teamRole-\(j)" } as! Click
                    click(role)
                    check(chat.roleTarget == (j == 0 ? "Codex" : chat.targets[j-1]))
                    choose(chat.roles, j == 0 ? 0 : j)
                }
            }
        }
        for (i, actor) in chat.actors.enumerated() {
            click(chat.tabs[i])
            for (j, option) in chat.options.enumerated() {
                let name = actor.s("alias")
                let role = option.s("id")
                choose(chat.roles, j)
                type("unit test \(i) \(j)")
                if role == "custom" {
                    check(!chat.custom.isHidden && !chat.send.isEnabled)
                    chat.custom.stringValue = "Role for \(name)"
                    chat.controlTextDidChange(Notification(name: NSControl.textDidChangeNotification, object: chat.custom))
                }
                check(chat.choices[name] == role && chat.send.isEnabled)
                click(chat.send)
                let packet = expect("send")
                check(packet.s("alias") == name && packet.strings("targets").isEmpty)
                check(packet.p("choices").s(name) == role || (role == "custom" && packet.p("choices").p(name).s("custom") == "Role for \(name)"))
                ControlFixture.turns.append(packet)
                finish()
                check(chat.input.string.isEmpty)
            }
            choose(chat.roles, i == 0 ? 0 : 5)
        }
        click(chat.tabs[2])
        let names = [
            ("Codex", ["GPT: hi", "гПт: hi", "Кодекс, hi", "@Codex hi", "ЛУНА: hi", "Luna: hi",
                       "@Agent 1 hi", "1: hi", "primary: hi"]),
            ("DIP", ["ДИП: hi", "Scout: hi", "@скаут hi", "Deep, hi", "Дипсик: hi", "@DeepSeek hi",
                     "Agent 2: hi", "Агент 2: hi", "2: hi", "@2 hi", "agent_1: hi"]),
            ("Kim", ["@kim hi", "Кими, hi", "Kimi: hi", "агент 3: hi", "@3 hi", "agent_2: hi"]),
            ("Check", ["@Check hi", "Qwen: hi", "Квен, hi", "Agent 4: hi", "4: hi", "agent_3: hi"])
        ]
        for (alias, addresses) in names {
            for phrase in addresses {
                type(phrase)
                click(chat.send)
                let packet = expect("send")
                check(packet.s("alias") == alias && packet.s("text") == "hi" && packet.strings("targets").isEmpty)
                ControlFixture.turns.append(packet)
                finish()
            }
        }
        for (name, alias) in [("GPT","Codex"),("Луна","Codex"),("Deep","DIP"),("Скаут","DIP"),
                              ("Агент 3","Kim"),("Кими","Kim"),("Qwen","Check"),("agent_3","Check")] {
            type(name + " ответь кратко")
            click(chat.send)
            let packet = expect("send")
            check(packet.s("alias") == alias && packet.s("text") == "ответь кратко" && packet.strings("targets").isEmpty)
            ControlFixture.turns.append(packet)
            finish()
        }
        for text in ["Ghost: hi","Дипп: hi","@unknown hi","/typo","/test extra","DIP: Kimi: text",
                     "Луна спроси Дипа / Кими о тесте","ГПТ и Кими помогите","Дипп ответь кратко"] {
            type(text)
            check(!chat.send.isEnabled && !chat.warning.isEmpty && ControlFixture.packets.isEmpty, text)
        }
        type("Кодекс, попроси Скаут и Кими проверить")
        check(chat.targets == ["DIP","Kim"])
        ControlFixture.accept = false
        click(chat.send)
        check(!app.busyNow && ControlFixture.packets.isEmpty)
        ControlFixture.accept = true
        click(chat.send)
        let delegated = expect("send")
        check(delegated.s("alias") == "Codex" && delegated.strings("targets") == ["DIP","Kim"])
        click(chat.send)
        expect("stop")
        check(!chat.send.isEnabled)
        finish(["status":"blocked","human_message":"Test interrupted"])
        check(!chat.reconnect.isHidden && !chat.input.string.isEmpty)
        click(chat.reconnect)
        expect("reconnect")
        finish(["setup":initial])
        check(!chat.input.string.isEmpty)
        type("")
        choose(chat.policy, 1)
        check(chat.policy.indexOfSelectedItem == 1)
        ControlFixture.accept = false
        choose(chat.policy, 2)
        check(chat.policy.indexOfSelectedItem == 0)
        ControlFixture.accept = true
        choose(chat.policy, 2)
        check(chat.policy.indexOfSelectedItem == 2)
        click(chat.tabs[1])
        check(chat.policy.indexOfSelectedItem == 0)
        choose(chat.policy, 2)
        type("one message")
        click(chat.send)
        check(expect("send").s("policy") == "shared")
        finish()
        check(chat.policy.indexOfSelectedItem == 0)
        click(chat.archived)
        check(chat.archiveMode)
        click(chat.archived)
        check(!chat.archiveMode)
        type("draft")
        click(chat.create)
        expect("openThread")
        var data: Packet = ["thread":"other", "revision":2,
            "threads":[["title":"Other","id":"other"],["title":"Test","id":"t"]],
            "messages":[["id":"m1","user":true,"text":"Question","author":"Test"],
                        ["id":"m2","text":"**Answer**","author":"DIP","delivery":["role":"tester","model":"test-provider"]]]]
        finish(["chat":data])
        check(chat.input.string.isEmpty && chat.history.string.contains("Answer"))
        click(chat.details)
        check(chat.history.string.contains("test-provider"))
        click(chat.plain)
        check(chat.history.string.contains("**Answer**"))
        click(chat.quote)
        check(chat.input.string.contains("> **Answer**"))
        click(chat.rename)
        check(expect("rename").s("title") == ControlFixture.rename)
        finish(["chat":data])
        click(chat.archive)
        check(expect("archive").b("archived"))
        finish(["chat":data])
        click(chat.fork)
        check(expect("fork").s("id") == "m2")
        finish(["chat":data])
        click(chat.commands)
        let menu = app.page as! CommandList
        click(menu.rows[menu.filtered.firstIndex { $0.id == "fork" }!])
        check(expect("fork").s("id") == "m2")
        finish(["chat":data])
        click(chat.threadItems.subviews[1] as! Click)
        check(expect("openThread").s("id") == "t")
        data["thread"] = "t"
        finish(["chat":data])
        check(chat.input.string == "draft")
        click(chat.threadItems.subviews[0] as! Click)
        check(expect("openThread").s("id") == "other")
        data["thread"] = "other"
        finish(["chat":data])
        chat.search.stringValue = "Test"
        chat.controlTextDidChange(Notification(name:NSControl.textDidChangeNotification, object:chat.search))
        check(chat.threadItems.subviews.count == 1)
        click(chat.threadItems.subviews[0] as! Click)
        check(expect("openThread").s("id") == "t")
        data["thread"] = "t"
        finish(["chat":data])
        check(chat.input.string == "draft")
    }
    func spokenAddresses() {
        reset(initial)
        click(chat.tabs[1])
        for line in ["ГПТ", "Кодекс!", "Агент 2", "Дип", "Луна?", "Дипп — проверь", "Луна — @Кими проверь"] {
            type(line)
            check(!chat.send.isEnabled && ControlFixture.packets.isEmpty, line)
        }
        let before = ControlFixture.confirmations.count
        let text = "Кодекс как продукт удобен"
        type(text)
        check(chat.active == 1 && chat.send.isEnabled && chat.destination.stringValue.contains("DIP"))
        ControlFixture.accept = false
        chat.input.submit?()
        check(ControlFixture.confirmations.count == before+1 && ControlFixture.packets.isEmpty)
        check(ControlFixture.confirmations.last?.contains("DIP") == true && !app.busyNow && chat.input.string == text)
        ControlFixture.accept = true
        click(chat.send)
        let confirmed = expect("send")
        check(confirmed.s("alias") == "DIP" && confirmed.s("text") == text)
        finish()
        let count = ControlFixture.confirmations.count
        for (spoken, receiver, question) in [
                ("ГПТ глянь мой код", "Codex", "глянь мой код"),
                ("Кодекс\nПроверь код", "Codex", "Проверь код"),
                ("Кими почему тест упал?", "Kim", "почему тест упал?"),
                ("Скаут — давай сравним", "DIP", "давай сравним"),
                ("Квен! Смотри, что у меня", "Check", "Смотри, что у меня"),
                ("DIP: Кодекс как продукт удобен", "DIP", text),
                ("Дип - это имя", "DIP", "Дип - это имя")] {
            type(spoken)
            check(chat.send.isEnabled && chat.current.s("alias") == receiver, spoken)
            chat.input.submit?()
            let sent = expect("send")
            check(sent.s("alias") == receiver && sent.s("text") == question && sent.strings("targets").isEmpty)
            finish()
        }
        check(ControlFixture.confirmations.count == count && ControlFixture.packets.isEmpty)
        ControlFixture.accept = false
        type("Кодекс посмотри вот это")
        choose(chat.model, 1)
        type("Луна глянь задачу")
        check(!chat.send.isEnabled && ControlFixture.packets.isEmpty)
        type("Луна завтра")
        chat.input.submit?()
        check(ControlFixture.packets.isEmpty && !app.busyNow)
        reset(initial)
    }

    func draftControls() {
        reset(initial)
        type("@Scout do one thing")
        check(chat.active == 1 && chat.send.isEnabled)
        click(chat.tabs[2])
        check(!chat.send.isEnabled && !chat.warning.isEmpty && chat.input.string == "@Scout do one thing")
        click(chat.tabs[1])
        check(chat.send.isEnabled)
        click(chat.commands)
        let commands = app.page as! CommandList
        click(commands.rows[commands.filtered.firstIndex { $0.id == "to-3" }!])
        check(!chat.send.isEnabled && !chat.warning.isEmpty)
        type("")
        type("private draft")
        check(chat.send.isEnabled && chat.active == 3)
        type("DIP: saved draft")
        var changed = initial
        changed["teamRevision"] = "changed"
        let previous = chat
        let plan = ChatRecovery(action:"reconnect", previous:initial, thread:"t",
                                updated:changed, model:"test-luna", effort:"medium")!
        reset(changed)
        chat.restore(previous, plan)
        check(chat.input.string == "DIP: saved draft" && !chat.send.isEnabled)
        click(chat.tabs[0])
        check(!chat.send.isEnabled && !chat.warning.isEmpty)
        click(chat.tabs[1])
        check(chat.send.isEnabled && chat.active == 1 && ControlFixture.packets.isEmpty)
        type("DIP и Kim: task")
        check(!chat.send.isEnabled)
    }
    func mentionControls() {
        reset(initial)
        func key(_ command: Selector) { check(chat.textView(chat.input, doCommandBy: command)) }
        for i in chat.actors.indices {
            type("@")
            check(!chat.mentions.isHidden && chat.mentions.rows.count == 4 && !chat.send.isEnabled)
            check(chat.empty.isHidden && chat.intro.isHidden && chat.hint.isHidden)
            check(chat.mentions.frame.minY > chat.line.frame.maxY && chat.mentions.frame.maxY < chat.composer.frame.minY)
            click(chat.mentions.rows[i])
            check(chat.active == i && chat.mentions.isHidden && !chat.send.isEnabled)
            check(!chat.empty.isHidden && !chat.intro.isHidden && !chat.hint.isHidden)
            check(chat.input.string == "@" + chat.actors[i].s("alias") + ": ")
            check(ControlFixture.packets.isEmpty)
        }
        type("@")
        key(#selector(NSResponder.moveDown(_:)))
        chat.input.submit?()
        check(chat.input.string == "@DIP: " && ControlFixture.packets.isEmpty)
        type("@")
        key(#selector(NSResponder.moveUp(_:)))
        key(#selector(NSResponder.insertTab(_:)))
        check(chat.active == 3 && ControlFixture.packets.isEmpty)
        type("@агент 3")
        key(#selector(NSResponder.insertNewline(_:)))
        check(chat.active == 2 && chat.input.string == "@агент 3: ")
        type("@Ска")
        check(chat.mentions.rows.count == 1)
        key(#selector(NSResponder.cancelOperation(_:)))
        check(chat.mentions.isHidden && chat.input.string == "@Ска" && !chat.send.isEnabled)
        type("@Скау")
        chat.input.submit?()
        check(chat.active == 1 && chat.input.string == "@Скаут: ")
        type("В задаче есть @Scout")
        check(chat.mentions.isHidden && chat.body == chat.input.string)
        type("@Nobody")
        check(chat.mentions.isHidden && !chat.send.isEnabled)
        type("@Кими test input")
        check(chat.mentions.isHidden && chat.active == 2 && chat.send.isEnabled)
        chat.input.submit?()
        check(expect("send").s("alias") == "Kim")
        chat.input.submit?()
        check(app.busyNow && ControlFixture.packets.isEmpty)
        finish()
        var data = initial
        var actors = data.rows("actors")
        actors[1]["aliases"] = ["DIP", "Agent 2", "2", "Синий Кит", "Straße"]
        actors[2]["aliases"] = ["Kim", "Agent 3", "3", "Синий"]
        data["actors"] = actors
        for (prefix, spelling) in [("@Синий К", "Синий Кит"), ("@STRASSE", "Straße"), ("＠синий  ки", "Синий Кит")] {
            reset(data)
            click(chat.tabs[2])
            type(prefix)
            check(chat.mentions.rows.count == 1 && ControlFixture.packets.isEmpty)
            click(chat.mentions.rows[0])
            check(chat.input.string == "@\(spelling): " && chat.active == 1 && !chat.send.isEnabled)
            type(chat.input.string + "Keep  THIS")
            check(chat.send.isEnabled && chat.active == 1 && ControlFixture.packets.isEmpty)
            click(chat.send)
            let sent = expect("send")
            check(sent.s("alias") == "DIP" && sent.s("text") == "Keep  THIS" && sent.strings("targets").isEmpty)
            finish()
        }
    }

    func commandControls() {
        reset(initial)
        type("unchanged")
        click(chat.commands)
        let menu = app.page as! CommandList
        check(!menu.rows.isEmpty)
        for (i, section) in menu.groups.enumerated() {
            click(menu.selectors[i])
            check(menu.filtered.allSatisfy { section.isEmpty || $0.group == section })
        }
        click(menu.selectors[0])
        menu.search.stringValue = "скаут"
        menu.controlTextDidChange(Notification(name: NSControl.textDidChangeNotification, object:menu.search))
        check(menu.filtered.count == 1)
        click(menu.rows[0])
        check(app.page === chat && chat.active == 1 && chat.input.string == "unchanged")
        click(chat.commands)
        let picker = app.page as! CommandList
        picker.search.stringValue = "агент 3"
        picker.controlTextDidChange(Notification(name: NSControl.textDidChangeNotification, object:picker.search))
        check(picker.filtered.count == 1)
        for key in [#selector(NSResponder.moveDown(_:)), #selector(NSResponder.moveUp(_:)),
                    #selector(NSResponder.insertNewline(_:))] {
            check(picker.control(picker.search, textView: chat.input, doCommandBy: key))
        }
        check(app.page === chat && chat.active == 2 && chat.input.string == "unchanged")
        click(chat.commands)
        let cancel = app.page as! CommandList
        check(cancel.control(cancel.search, textView:chat.input, doCommandBy:#selector(NSResponder.cancelOperation(_:))))
        check(app.page === chat && ControlFixture.packets.isEmpty)
        type("/")
        click(chat.send)
        check(app.page is CommandList && ControlFixture.packets.isEmpty)
        click((app.page as! CommandList).close)
        check(chat.input.string.isEmpty)
        for command in chat.catalogue {
            // Switching to a model with fewer efforts changes the available
            // menu. Exercise each command against the snapshot that offered it.
            if chat.model.indexOfSelectedItem != 0 { choose(chat.model, 0) }
            click(chat.commands)
            let current = app.page as! CommandList
            guard let index = current.filtered.firstIndex(where: { $0.id == command.id }) else { check(false, command.id); return }
            if !command.problem.isEmpty {
                check(!current.rows[index].isEnabled)
                click(current.close)
                continue
            }
            click(current.rows[index])
            switch command.action {
            case .show(let section):
                check((app.page as? CommandList)?.category == section)
                app.showCommands()
            case .participant(let i): check(chat.active == i)
            case .role(let i): check(chat.roles.indexOfSelectedItem == i)
            case .model(let i): check(chat.model.indexOfSelectedItem == i)
            case .effort(let i): check(chat.effort.indexOfSelectedItem == i)
            case .template(let steps):
                check(app.sequences?.steps.count == steps.count && !app.sequences!.validate())
                click(app.sequences!.back)
            case .workflow:
                check(app.sequences != nil)
                click(app.sequences!.back)
            case .new:
                expect("openThread")
                finish()
            case .project, .files:
                expect("project")
                finish(["status":"blocked"])
            case .settings:
                expect("settings")
                finish(initial.p("settings"))
                click(app.settings!.back)
            case .history, .search: check(app.page === chat)
            case .diff, .fork: check(false, "disabled command")
            }
            check(ControlFixture.packets.isEmpty && app.page === chat, command.id)
        }
        type("/review")
        click(chat.send)
        check(chat.choices[chat.roleTarget] == "reviewer" && ControlFixture.packets.isEmpty)
        type("/build")
        click(chat.send)
        check(app.sequences!.steps.map { $0.payload().s("alias") } == ["DIP","Kim","Codex"])
        check(app.sequences!.list.documentVisibleRect.contains(app.sequences!.steps[0].frame))
        click(app.sequences!.back)
        type("/status")
        click(chat.send)
        check((app.page as? CommandList)?.category == "Участники")
        app.back()
    }

    func sequenceControls() {
        reset(initial)
        click(chat.flow)
        let seq = app.sequences!
        check(seq.steps.count == 1 && !seq.steps.first!.remove.isEnabled)
        click(seq.addStep)
        click(seq.steps[0].remove)
        check(seq.steps.count == 1 && seq.steps[0].position == 0 && !seq.steps[0].remove.isEnabled)
        click(seq.run)
        check(!seq.note.stringValue.isEmpty && ControlFixture.packets.isEmpty)
        let a = seq.steps[0]
        a.task.string = "compute"
        choose(a.target, 1)
        choose(a.role, 1)
        for _ in 1...7 { click(seq.addStep) }
        check(seq.steps.count == 8 && !seq.addStep.isEnabled)
        for (i, step) in seq.steps.enumerated() {
            choose(step.target, (i + 1) % initial.rows("actors").count)
            choose(step.role, 1)
            for j in 0...i {
                choose(step.context, j)
                check(step.payload()["from"] as? Int == j)
                check(step.rule.itemArray.last!.isEnabled == (j > 0))
            }
            choose(step.rule, 1)
            check(step.ruleID == Step.checks[1])
            choose(step.rule, 0)
        }
        for _ in 0..<5 { click(seq.steps.last!.remove) }
        click(seq.steps.last!.remove)
        check(seq.steps.count == 2)
        click(seq.addStep)
        let b = seq.steps[1], c = seq.steps[2]
        b.task.string = "second"
        c.task.string = "third"
        choose(b.target, 2)
        choose(b.role, chat.options.count-1)
        b.instruction.stringValue = "private role"
        choose(b.target, 1)
        check(b.instruction.stringValue.isEmpty)
        choose(b.target, 2)
        check(b.instruction.stringValue == "private role")
        choose(c.context, 2)
        for i in Step.checks.indices { choose(c.rule, i); check(c.ruleID == Step.checks[i]) }
        click(b.remove)
        check(c.missingInput && !seq.validate())
        choose(c.context, 1)
        check(!c.missingInput && seq.validate())
        seq.name.stringValue = "Sample"
        click(seq.save)
        let steps = expect("saveSequence").rows("steps")
        check(steps.count == 2 && steps[1].s("rule") == "same")
        finish(["sequences":["Sample":steps]])
        choose(seq.choose, 1)
        check(seq.steps[1].payload().s("rule") == "same")
        ControlFixture.accept = false
        click(seq.delete)
        check(ControlFixture.packets.isEmpty)
        ControlFixture.accept = true
        click(seq.delete)
        expect("removeSequence")
        finish(["sequences":Packet()])
        check(seq.steps.count == 1)
        seq.loadTemplate(steps)
        ControlFixture.accept = false
        click(seq.run)
        check(ControlFixture.packets.isEmpty)
        ControlFixture.accept = true
        click(seq.run)
        check(expect("sequence").rows("steps").count == 2 && app.page === chat)
        finish()
    }

    func fileControls() {
        reset(initial)
        click(chat.folder)
        check(expect("project").s("path") == ControlFixture.folder)
        finish(["project":project])
        let files = app.files!
        click(files.folder)
        expect("project")
        finish(["project":project])
        click(files.reload)
        expect("files")
        finish(["project":project])
        click(files.entries.subviews[1] as! Click)
        check(expect("preview").s("file") == "other.swift")
        finish(["file":"other.swift","contents":"print(2)"])
        check(files.contents.string == "print(2)")
        files.search.stringValue = "py"
        files.controlTextDidChange(Notification(name: NSControl.textDidChangeNotification, object:files.search))
        check(files.entries.subviews.count == 1)
        click(files.entries.subviews.first as! Click)
        check(expect("preview").s("file") == "a.py")
        finish(["file":"a.py","contents":"print(1)"])
        check(files.contents.string == "print(1)")
        click(files.select)
        let paths = expect("attach").strings("files")
        check(paths == ["a.py"])
        var attached = project
        attached["selected"] = paths
        finish(["project":attached])
        click(files.clear)
        check(expect("attach").strings("files").isEmpty)
        finish(["project":project])
        click(files.select)
        expect("attach")
        finish(["project":attached])
        click(files.back)
        click(chat.tabs[1])
        type("test selected")
        ControlFixture.accept = false
        click(chat.send)
        check(ControlFixture.packets.isEmpty)
        ControlFixture.accept = true
        click(chat.code)
        click(chat.send)
        let coded = expect("send")
        check(coded.b("coding") && coded.strings("fileRecipients") == ["DIP"] && coded.strings("attachments") == paths)
        var change = attached
        change["diff"] = "+print(2)"
        change["change"] = "proposal"
        finish(["project":change])
        check(app.files!.mode == "diff")
        click(app.files!.back)
        click(chat.commands)
        let menu = app.page as! CommandList
        click(menu.rows[menu.filtered.firstIndex { $0.id == "diff" }!])
        let pending = app.files!
        check(pending.mode == "diff" && pending.contents.string.contains("+print(2)"))
        for (i, name) in pending.recipes.enumerated() {
            choose(pending.recipe, i)
            click(pending.run)
            check(expect("check").s("recipe") == name)
            if i == 0 { click(pending.run); expect("stop") }
            finish(["check":["exit":0,"files":1,"output":"pass","preview":true]])
            check(!pending.apply.isEnabled)
            click(pending.diff)
        }
        ControlFixture.accept = false
        click(pending.apply)
        check(ControlFixture.packets.isEmpty)
        ControlFixture.accept = true
        click(pending.apply)
        check(expect("apply").s("change") == "proposal")
        var undo = project
        undo["undo"] = true
        finish(["project":undo])
        click(pending.undo)
        expect("undo")
        finish(["project":project])
        click(pending.run)
        expect("check")
        finish(["check":["exit":1,"files":1,"output":"synthetic failure"]])
        click(pending.quote)
        check(chat.input.string.contains("synthetic failure"))
        chat.project = change
        chat.refresh()
        click(chat.files)
        click(app.files!.discard)
        expect("discard")
        finish(["project":project])
        click(app.files!.unlink)
        expect("closeProject")
        finish(["project":Packet()])
        check(app.page === chat && chat.project.isEmpty)
    }
    func participantNames(_ v: Settings) {
        let panel = v.panel!, slot = v.slots[0]
        let composed = "Ёж Севера"
        let typed = " @Е\u{0308}ж   Севера  "
        let extra = "@И\u{0306},  @Cafe\u{0301}, @Task-Manager1"
        slot.alias.stringValue = typed
        slot.shortNames.stringValue = extra
        slot.nameEdited?()
        check(v.apply.isEnabled && panel.subtitle.stringValue.contains("DIP → Ёж Севера"))
        check(slot.payload().s("alias").utf8.elementsEqual(composed.utf8))
        check(slot.payload().strings("nicknames").joined(separator: ",").utf8.elementsEqual("Й,Café,Task-Manager1".utf8))
        check(slot.alias.accessibilityHelp()?.contains("30") == true)
        check(slot.shortNames.accessibilityHelp()?.contains("запятую") == true)
        let custom = Slot(0)
        custom.useNameFields()
        custom.nameOwners = ["codex":"primary", "dip":"deepseek"]
        for service in ["Agent 2", "Агент 2", "Codex", "DIP", "Сodex", "Синий Кит"] {
            custom.configure([["id":"compatible", "name":service, "label":service,
                               "regions":["Global"], "models":["test"]]], [:], keep:false)
            custom.alias.stringValue = ""
            check(custom.draftName == (service == "Синий Кит" ? service : "Agent"))
        }
        let legacy = Slot(0)
        legacy.configure(slot.providers, [:], keep:false)
        legacy.alias.stringValue = typed + "," + extra
        check(legacy.payload().s("alias") == composed && legacy.payload().strings("nicknames") == slot.payload().strings("nicknames"))
        let limit = String(repeating: "Я", count: 30)
        for (alias, other) in [(limit, ""), ("@Я", "Й, И"), ("Ёж", "Еж"), ("Лис-AI", "Кот AI")] {
            slot.alias.stringValue = alias
            slot.shortNames.stringValue = other
            slot.nameEdited?()
            check(v.apply.isEnabled, alias)
        }
        for (alias, other) in [(limit + "Я", ""), ("@", ""), ("@@Я", ""), ("@ @Я", ""), ("Я", "@@Кот"),
                               ("Белый\tКит", ""), ("Я\n", ""), ("Я", "К\u{2028}ит"), ("Я", "К\u{200B}ит"),
                               ("Я", "@"), ("Я", "A,,B"), ("Я", "A, B, C, D"), ("Я", "A,"),
                               ("Straße", "STRASSE"), ("Ёж", "@Е\u{0308}ж"), ("Й", "И\u{0306}"),
                               ("Bob", "Ｂｏｂ"), ("Кот AI", "кот   ai"), ("Волк", "Воlk")] {
            slot.alias.stringValue = alias
            slot.shortNames.stringValue = other
            slot.nameEdited?()
            check(!v.apply.isEnabled, alias + " / " + other)
            v.saveSlots()
            check(ControlFixture.packets.isEmpty)
        }
    }

    func panelControls() {
        var config = initial.p("settings")
        config["settingsOnly"] = true
        config["pane"] = "profiles"
        config["slots"] = Array(config.rows("slots").prefix(1))
        config["addresses"] = [["alias":"DIP","names":["дип","deep","ёж севера","й","strasse","café","лис-ai"]]]
        config["nameOwners"] = ["дипу":"deepseek","кодекс":"primary","codex":"primary","dip":"deepseek"]
        config["nameForms"] = ["скаут":["скауту","скаута"]]
        config["graph"] = 15
        app.setup = config
        let v = Settings(app,config)
        app.settings = v
        app.display(v)
        let panel = v.panel!
        check(v.index == 2 && panel.plot.options == GraphOptions(15))
        // A connection's descriptive title can contain spaces and punctuation.
        // Automatic names for named and default connections use the same provider.
        for service in config.rows("providers") {
            let slot = Slot(0)
            slot.useNameFields()
            slot.configure([service], [:], keep:false)
            let standard = slot.draftName
            var named = service
            named["name"] = "Second"
            named["label"] = "Second · " + service.s("label")
            slot.configure([named, service], [:], keep:false)
            check(slot.selected.s("name") == "Second")
            check(!standard.isEmpty && slot.draftName == standard, "invalid named service alias " + service.s("id"))
        }
        for size in [NSSize(width:976,height:560), NSSize(width:1180,height:620), NSSize(width:1400,height:790)] {
            app.window.setContentSize(size)
            click(v.links[2])
            check(panel.brand.frame.height == 69 && v.chosen.frame.height == 32)
            check(v.login.frame.height == 38 && v.loginName.frame.height == 32)
            reachable(v.login,line:#line)
            reachable(v.chosen,line:#line)
            reachable(v.back,line:#line)
            click(v.links[0])
            check(panel.add.frame.height == 38 && panel.lookup.frame.height == 32)
            check(panel.match.stringValue.contains("DIP"))
            for name in ["@Е\u{0308}ж   Севера:", "И\u{0306}", "Straße", "Ｃａｆｅ\u{0301}", "@Лис-AI"] {
                panel.lookup.stringValue = name
                panel.checkName()
                check(panel.match.stringValue.contains("DIP"), name)
            }
            for name in ["@Нет", "Дип, Кими", "@Дип:", "Дип,", "Дип —", "Deep –", " @DEEP : ",
                         "Дип: ответь", "«Дип»", "Дип::", "@@Дип", "@ @Дип", "Еж Севера", "И", "Cafe"] {
                panel.lookup.stringValue = name
                panel.checkName()
                let expected = ["@Дип:", "Дип,", "Дип —", "Deep –", " @DEEP : "].contains(name)
                check(panel.match.stringValue.contains(expected ? "DIP" : "не найдено"))
            }
            panel.lookup.stringValue = "@Deep"
            panel.checkName()
            click(panel.actions[0])
            check(v.index == 2)
            click(v.links[0])
            click(panel.actions[1])
            check(panel.editing == 0)
            let slot = v.slots[0]
            reachable(slot.alias,line:#line)
            reachable(slot.shortNames,line:#line)
            check(slot.alias.stringValue == "DIP" && slot.shortNames.stringValue == "Scout, Скаут")
            check(!slot.payload().b("automaticName"))
            participantNames(v)
            slot.alias.stringValue = "Шерлок"
            slot.shortNames.stringValue = "Sherlock, Шерлоку, Шерлока"
            slot.nameEdited?()
            check(panel.subtitle.stringValue.contains("Шерлок, проверь расчёт") && v.apply.isEnabled)
            check(panel.subtitle.stringValue.contains("DIP → Шерлок"))
            check(slot.payload().strings("nicknames") == ["Sherlock", "Шерлоку", "Шерлока"])
            slot.shortNames.stringValue = "ШЕРЛОК"
            slot.nameEdited?()
            check(!v.apply.isEnabled && panel.subtitle.stringValue.contains("повторяется"))
            v.saveSlots()
            check(ControlFixture.packets.isEmpty)
            slot.shortNames.stringValue = "Sherlock, Шерлоку"
            slot.nameEdited?()
            check(v.apply.isEnabled)
            choose(slot.provider, 1)
            expect("discover")
            finish(["status":"blocked"])
            check(slot.payload().s("alias") == "Шерлок" && slot.payload().strings("nicknames") == ["Sherlock","Шерлоку"])
            reachable(v.slots[0].model,line:#line)
            reachable(v.slots[0].thinking,line:#line)
            reachable(v.apply,line:#line)
            click(panel.cancel)
            check(slot.alias.stringValue == "DIP" && slot.shortNames.stringValue == "Scout, Скаут")
            click(panel.add)
            check(panel.editing == 1 && v.slots[1].active)
            let added = v.slots[1]
            check(added.payload().b("automaticName") && added.payload().s("alias") == "KIM")
            for invalid in ["DIP","дипу","Кодекс","gpt-5","Agent_3","Скауту","Cкаут",
                            "＠ＤＩＰ","@Ｃｏｄｅｘ","Agent 2","Агент  4","Агент-3","Agent7","@Скауту","  ＳＣＯＵＴ"] {
                added.alias.stringValue = invalid
                added.controlTextDidChange(Notification(name: NSControl.textDidChangeNotification, object: added.alias))
                check(!v.apply.isEnabled && ControlFixture.packets.isEmpty, invalid)
            }
            added.alias.stringValue = ""
            added.nameEdited?()
            check(v.apply.isEnabled && added.payload().b("automaticName"))
            let gateway = added.providers.firstIndex { $0.s("id") == "openrouter" }!
            choose(added.provider, gateway)
            expect("discover")
            finish(["status":"blocked"])
            added.setModels(["deepseek/deepseek-chat", "moonshotai/kimi-k2"], discovered: true)
            selectModel(added.model, 0)
            check(added.payload().s("alias") == "DIP-OR")
            selectModel(added.model, 1)
            check(added.payload().s("alias") == "KIM-OR" && panel.subtitle.stringValue.contains("KIM-OR"))
            let automatic = added.payload()
            added.configure(added.providers, automatic, keep: false)
            check(added.alias.stringValue.isEmpty && added.alias.placeholderString == "KIM-OR")
            added.alias.stringValue = "Арчи"
            added.shortNames.stringValue = "Арчу"
            selectModel(added.model, 0)
            check(added.payload().s("alias") == "Арчи" && !added.payload().b("automaticName"))
            check(added.payload().strings("nicknames") == ["Арчу"])
            choose(added.provider, added.providers.firstIndex { $0.s("id") == "vercel" }!)
            expect("discover")
            finish(["status":"blocked"])
            added.alias.stringValue = ""
            added.setModels(["moonshotai/kimi-k2.6", "google/gemini-2.5-flash"], discovered: true)
            selectModel(added.model, 0)
            check(added.payload().s("alias") == "KIM-V" && !added.workspace.isHidden)
            added.workspace.stringValue = "a,b"
            added.controlTextDidChange(Notification(name: NSControl.textDidChangeNotification, object: added.workspace))
            check(!v.apply.isEnabled && panel.subtitle.stringValue.contains("исполнителя"))
            added.workspace.stringValue = "moonshotai"
            added.controlTextDidChange(Notification(name: NSControl.textDidChangeNotification, object: added.workspace))
            check(v.apply.isEnabled)
            let restricted = added.payload()
            check(restricted.s("gatewayOnly") == "moonshotai" && restricted.s("workspace") == "")
            check(added.endpoint.workspace == "")
            added.configure(added.providers, restricted, keep: false)
            check(added.workspace.stringValue == "moonshotai")
            added.workspace.stringValue = ""
            added.setModels(["moonshotai/kimi-k2.6", "google/gemini-2.5-flash"], discovered: true)
            selectModel(added.model, 1)
            check(added.payload().s("alias") == "GEM-V" && added.payload()["gatewayOnly"] == nil)
            click(panel.cancel)
            check(!v.slots[1].active)
            click(panel.profile)
            check(v.index == 2)
            click(v.links[1])
            if app.busyNow { expect("discover"); finish(["status":"blocked"]) }
            let selectedProvider = v.provider.indexOfSelectedItem
            // A personal installation never lists models on a pane, service or region change.
            let old = v.data
            let oldConsent = ControlFixture.accept
            let service = v.providers.firstIndex { $0.s("id") == "kimi" }!
            var registered = v.providers
            registered[service]["bases"] = ["Global":"https://api.moonshot.ai/v1", "China":"https://api.moonshot.cn/v1"]
            v.data["providers"] = registered
            v.data["keyRevision"] = "mock-revision"
            v.data["keyBindings"] = [["provider":"kimi", "region":"Global", "workspace":"",
                                      "base":"https://api.moonshot.ai/v1", "enabled":true, "affected":["Kim"]]]
            v.populate(true)
            choose(v.provider, service)
            choose(v.region, 0)
            check(v.providerIntro.stringValue.contains("Kim") && v.discover.isEnabled)
            check(!v.keyActions.isHidden && !v.saveKey.isEnabled && !app.busyNow)
            choose(v.region, 1)
            check(!v.discover.isEnabled && v.keyActions.isHidden && !app.busyNow)
            click(panel.profile)
            click(v.links[1])
            choose(v.region, 0)
            check(ControlFixture.packets.isEmpty)
            ControlFixture.accept = false
            choose(v.keyActions, 3)
            check(ControlFixture.packets.isEmpty && !app.busyNow)
            ControlFixture.accept = true
            for (index, operation) in [(1,"check"), (2,"disable"), (3,"delete")] {
                choose(v.keyActions, index)
                let action = expect("connectionKey")
                check(action.s("operation") == operation && action.n("size") == 0)
                check(action.s("revision") == "mock-revision" && action.s("region") == "Global")
                check(action.s("base") == "https://api.moonshot.ai/v1" && action.count == 8)
                finish()
            }
            v.data["keyBindings"] = [["provider":"kimi", "region":"Global", "workspace":"","enabled":false]]
            v.refresh()
            check(!v.discover.isEnabled)
            choose(v.keyActions, 2)
            check(expect("connectionKey").s("operation") == "enable")
            finish()
            ControlFixture.accept = false
            // Hold a real, constructed form instead of substituting a name and a URL
            // before the form exists. A changed destination invalidates confirmation.
            ControlFixture.holdSheet = true
            choose(v.addService, 1)
            check(ControlFixture.sheet?.messageText == "Другой совместимый API", "missing registration sheet")
            let fields = ControlFixture.sheet!.accessoryView!.subviews.compactMap { $0 as? NSTextField }
            check(fields.count == 2 && fields[1].isEditable && fields[1].stringValue.isEmpty)
            fields[0].stringValue = "Fixture"
            fields[1].stringValue = "https://models.example.org/v1"
            for pane in ["profiles", "participants"] {
                app.receive(["event":"settings","pane":pane])
                check(v.index == 1 && app.page === v && fields[0].stringValue == "Fixture",
                      "reopening the panel moved a pending provider form")
            }
            let dismiss = ControlFixture.completeSheet!
            choose(v.addService, 2)
            check(ControlFixture.sheet?.messageText == "Другой совместимый API")
            check(ControlFixture.packets.isEmpty)
            dismiss(.alertSecondButtonReturn)
            check(ControlFixture.packets.isEmpty)
            choose(v.addService, 2)
            let fixed = ControlFixture.sheet!.accessoryView!.subviews.compactMap { $0 as? NSTextField }
            check(!fixed[1].isEditable && fixed[1].stringValue == "https://api.moonshot.ai/v1")
            fixed[0].stringValue = "Temporary"
            dismiss(.alertFirstButtonReturn)
            check(ControlFixture.packets.isEmpty)
            v.data["keyRevision"] = "newer"
            ControlFixture.completeSheet!(.alertFirstButtonReturn)
            check(ControlFixture.packets.isEmpty)
            v.data["keyRevision"] = "mock-revision"
            choose(v.keyActions, 2)
            check(ControlFixture.sheet?.informativeText.contains("api.moonshot.ai") == true)
            v.region.selectItem(at: 1)
            ControlFixture.completeSheet!(.alertSecondButtonReturn)
            check(ControlFixture.packets.isEmpty)
            v.region.selectItem(at: 0)
            choose(v.addService, 1)
            let confirm = ControlFixture.completeSheet!
            let inputs = ControlFixture.sheet!.accessoryView!.subviews.compactMap { $0 as? NSTextField }
            inputs[0].stringValue = "External"
            inputs[1].stringValue = "https://models.example.org/v1/"
            confirm(.alertFirstButtonReturn)
            let approved = expect("serviceKey")
            check(approved.s("name") == "External" && approved.s("base") == "https://models.example.org/v1")
            finish(["status":"blocked"])
            confirm(.alertFirstButtonReturn)
            check(ControlFixture.packets.isEmpty)
            ControlFixture.holdSheet = false
            ControlFixture.sheet = nil
            ControlFixture.completeSheet = nil
            choose(v.addService, 1)
            check(ControlFixture.packets.isEmpty)
            ControlFixture.accept = true
            choose(v.addService, 2)
            let duplicate = expect("serviceKey")
            check(duplicate.s("operation") == "register" && duplicate.s("provider") == "kimi")
            check(duplicate.n("size") == 0 && duplicate.s("base") == "https://api.moonshot.ai/v1")
            finish(["status":"blocked"])
            choose(v.addService, 1)
            let custom = expect("serviceKey")
            check(custom.s("provider") == "compatible" && custom.s("name") == "Studio")
            check(custom.s("base") == "https://models.example.org/v1" && custom.n("size") == 0)
            registered.append(["id":"compatible","name":"Studio","label":"Studio · Chat Completions",
                               "regions":["Global"], "bases":["Global":custom.s("base")], "models":[]])
            var stored = v.data
            stored["providers"] = registered
            stored["keyBindings"] = [["provider":"compatible","region":"Global","workspace":"","name":"Studio",
                                      "base":custom.s("base"),"hasItem":false,"enabled":false]]
            stored["selectedService"] = "Studio"
            finish(stored)
            check(v.spec.s("name") == "Studio" && v.providerIntro.stringValue.contains(custom.s("base")))
            check(!v.discover.isEnabled && !v.saveKey.isEnabled && ControlFixture.packets.isEmpty)
            v.secret.stringValue = "synthetic-only"
            v.controlTextDidChange(Notification(name: NSControl.textDidChangeNotification, object: v.secret))
            check(v.saveKey.isEnabled && !v.discover.isEnabled)
            if CommandLine.arguments.count == 2 {
                // Only the isolated test runner passes a write end of a synthetic pipe.
                ControlFixture.holdSheet = true
                for pass in 0..<3 {
                    if pass > 0 {
                        v.secret.stringValue = "synthetic-only"
                        v.controlTextDidChange(Notification(name: NSControl.textDidChangeNotification, object: v.secret))
                    }
                    click(v.saveKey)
                    check(v.secret.stringValue.isEmpty && ControlFixture.packets.isEmpty)
                    check(ControlFixture.sheet?.informativeText.contains(custom.s("base")) == true)
                    let respond = ControlFixture.completeSheet!
                    app.receive(["event":"settings","pane":"profiles"])
                    check(v.index == 1 && !app.busyNow)
                    let oldRevision = v.data.s("keyRevision")
                    if pass == 1 { v.data["keyRevision"] = "changed" }
                    respond(pass == 0 ? .alertSecondButtonReturn : .alertFirstButtonReturn)
                    v.data["keyRevision"] = oldRevision
                    if pass == 2 {
                        let packet = expect("serviceKey")
                        check(packet.s("operation") == "add" && packet.s("name") == "Studio")
                        check(packet.n("size") == "synthetic-only".utf8.count && !String(describing:packet).contains("synthetic-only"))
                        finish(["status":"blocked"])
                    }
                    respond(.alertFirstButtonReturn)
                    check(ControlFixture.packets.isEmpty && !app.busyNow)
                }
                ControlFixture.holdSheet = false
                ControlFixture.sheet = nil
                ControlFixture.completeSheet = nil
            }
            click(panel.profile)
            click(v.links[1])
            check(v.secret.stringValue.isEmpty && ControlFixture.packets.isEmpty)
            v.data["keyBindings"] = [["provider":"compatible","region":"Global","workspace":"","name":"Studio",
                                      "base":custom.s("base"),"hasItem":true,"enabled":true]]
            v.populate(true)
            v.refresh()
            click(v.discover)
            var found = expect("discoverService")
            check(found.s("name") == "Studio" && found.s("base") == custom.s("base"))
            found["available"] = ["sample-chat"]
            finish(found)
            check(v.list.stringValue == "sample-chat")
            ControlFixture.accept = oldConsent
            v.data = old
            v.populate(true)
            choose(v.provider, selectedProvider)
            if app.busyNow { expect("discover"); finish(["status":"blocked"]) }
            click(panel.profile)
            click(v.links[1])
            if app.busyNow { expect("discover"); finish(["status":"blocked"]) }
            // Only synthetic input, with no credential pipe or provider.
            func pasteTestValue(_ value: String) {
                v.secret.stringValue = value
                v.controlTextDidChange(Notification(name: NSControl.textDidChangeNotification, object: v.secret))
                v.controlTextDidEndEditing(Notification(name: NSControl.textDidEndEditingNotification, object: v.secret))
                layout()
                check(ControlFixture.packets.isEmpty && !app.busyNow)
                if !value.isEmpty {
                    check(!v.discover.isEnabled && v.secret.stringValue == value)
                    check(!v.keyStatus.stringValue.contains(value) && !v.providerIntro.stringValue.contains(value))
                }
            }
            check(v.secret is NSSecureTextField && v.secret.delegate === v)
            for (prefix, id, host) in [("vck_", "vercel", "ai-gateway.vercel.sh"),
                                       ("sk-or-v1-", "openrouter", "openrouter.ai"),
                                       ("gsk_", "groq", "api.groq.com")] {
                pasteTestValue(prefix + "example-only")
                check(v.spec.s("id") == id && v.saveKey.isEnabled && v.providerIntro.stringValue.contains(host))
                check(v.keyStatus.stringValue.contains("формату"))
            }
            pasteTestValue("sk-example-only")
            check(v.saveKey.isEnabled && v.providerIntro.stringValue.contains("подтвердите"))
            pasteTestValue("unknown-example-only")
            check(v.saveKey.isEnabled && v.providerIntro.stringValue.contains("подтвердите"))
            choose(v.provider, v.providers.firstIndex { $0.s("id") == "kimi" }!)
            check(v.saveKey.isEnabled && v.secret.stringValue == "unknown-example-only")
            check(v.providerIntro.stringValue.contains("api.moonshot.ai"))
            choose(v.region, 1)
            check(v.providerIntro.stringValue.contains("api.moonshot.cn"))
            check(ControlFixture.packets.isEmpty && !app.busyNow)
            choose(v.provider, v.providers.firstIndex { $0.s("id") == "qwen" }!)
            v.workspace.stringValue = "example-team"
            v.controlTextDidChange(Notification(name: NSControl.textDidChangeNotification, object: v.workspace))
            check(v.providerIntro.stringValue.contains("example-team.ap-southeast-1.maas.aliyuncs.com"))
            let accidentalPaste = "sk-" + String(repeating: "0", count: 24)
            v.workspace.stringValue = accidentalPaste
            v.controlTextDidChange(Notification(name: NSControl.textDidChangeNotification, object: v.workspace))
            check(!v.providerIntro.stringValue.contains(accidentalPaste))
            check(v.providerIntro.toolTip?.contains(accidentalPaste) != true)
            check(!v.saveKey.isEnabled && ControlFixture.packets.isEmpty)
            v.workspace.stringValue = "invalid/workspace"
            v.controlTextDidChange(Notification(name: NSControl.textDidChangeNotification, object: v.workspace))
            check(!v.saveKey.isEnabled && ControlFixture.packets.isEmpty)
            click(panel.profile)
            check(v.secret.stringValue.isEmpty && ControlFixture.packets.isEmpty)
            click(v.links[1])
            if app.busyNow { expect("discover"); finish(["status":"blocked"]) }
            check(app.window.makeFirstResponder(v.secret))
            guard let editor = v.secret.currentEditor() as? NSTextView else { fatalError("missing secure editor") }
            editor.insertText("vck_example-only", replacementRange: NSRange(location: 0, length: 0))
            check(v.providerIntro.stringValue.contains("ai-gateway.vercel.sh"))
            check(!v.discover.isEnabled && v.saveKey.isEnabled && ControlFixture.packets.isEmpty)
            click(panel.profile)
            check(v.secret.stringValue.isEmpty && v.secret.currentEditor() == nil && ControlFixture.packets.isEmpty)
            click(v.links[1])
            if app.busyNow { expect("discover"); finish(["status":"blocked"]) }
            check(v.secret.stringValue.isEmpty)
            choose(v.provider, v.providers.firstIndex { $0.s("id") == "vercel" }!)
            var fresh = expect("discover")
            fresh["available"] = ["google/gemini-2.5-flash"]
            fresh["catalogueSource"] = "public"
            finish(fresh)
            check(v.catalogInfo.stringValue.contains("Публичный") && v.providerIntro.stringValue.contains("Vercel"))
            click(v.discover)
            var offline = expect("discover")
            offline["available"] = ["google/gemini-2.5-flash"]
            offline["catalogueSource"] = "cache"
            offline["catalogueDate"] = "2026-01-02"
            finish(offline)
            check(v.catalogInfo.stringValue.contains("2026-01-02"))
            choose(v.provider, selectedProvider)
            if app.busyNow { expect("discover"); finish(["status":"blocked"]) }
            reachable(v.region,line:#line)
            reachable(v.secret,line:#line)
            reachable(v.saveKey,line:#line)
            reachable(v.discover,line:#line)
            for button in v.use {
                reachable(button,line:#line)
                check(button.frame.height == 32 && button.frame.maxY <= v.right.bounds.height)
            }
            v.list.stringValue = " "
            click(v.use[0])
            check(v.index == 1 && v.status.stringValue.contains("модель") && ControlFixture.packets.isEmpty)
            v.list.stringValue = "example"
            click(v.use[0])
            check(panel.editing == 0 && v.slots[0].model.stringValue == "example")
            check(v.status.stringValue.contains("сохраните"))
            click(panel.cancel)
            click(panel.graphLink)
            check(v.index == 3 && !panel.graph.isHidden)
            reachable(panel.period,line:#line)
            check(panel.period.frame.size == NSSize(width:196,height:32))
            for position in 0..<4 {
                panel.period.selectedSegment = position
                check(panel.period.sendAction(panel.period.action!, to: panel.period.target))
                check(panel.plot.options.period == position && ControlFixture.packets.count == 1)
                check(ControlFixture.packets.removeFirst().n("graph") == panel.plot.options.bits)
            }
            for toggle in panel.switches {
                reachable(toggle,line:#line)
                toggle.performClick(nil)
                check(ControlFixture.packets.removeFirst().count == 1)
            }
            click(panel.defaults)
            check(ControlFixture.packets.removeFirst().n("graph") == 31)
        }
        app.window.setContentSize(NSSize(width:976,height:560))
        click(v.links[0])
        click(panel.actions[1])
        v.slots[0].alias.stringValue = "  @Шерлок\u{00A0}   Холмс  "
        v.slots[0].shortNames.stringValue = "＠Ｓｈｅｒｌｏｃｋ, @Шерлоку, Шерлок"
        v.slots[0].nameEdited?()
        check(panel.subtitle.stringValue.contains("Шерлок Холмс, проверь расчёт"))
        click(v.apply)
        let saved = expect("saveSlots").rows("slots")
        check(saved.count == 1 && saved[0].s("alias") == "Шерлок Холмс" && !saved[0].b("automaticName"))
        check(saved[0].strings("nicknames") == ["Sherlock", "Шерлоку", "Шерлок"])
        var edited = config
        edited["slots"] = saved
        edited["addresses"] = [["alias":"Шерлок Холмс","names":["шерлок холмс","шерлок","шерлоку","sherlock"]]]
        finish(edited)
        check(panel.names[1].stringValue == "Шерлок Холмс" && panel.editing == nil)
        check(panel.subtitle.toolTip == panel.subtitle.stringValue)
        for name in ["@ШЕРЛОКУ", " Шерлоку, ", "Sherlock:", "@Шерлок —", "@Шерлок   ХОЛМС:"] {
            panel.lookup.stringValue = name
            panel.checkName()
            check(panel.match.stringValue.contains("Шерлок Холмс") && ControlFixture.packets.isEmpty)
            check(panel.match.stringValue.contains(saved[0].s("model")))
        }
        click(panel.actions[1])
        check(v.slots[0].alias.stringValue == "Шерлок Холмс")
        check(v.slots[0].shortNames.stringValue == "Sherlock, Шерлоку, Шерлок")
        click(v.slots[0].enabled)
        check(v.apply.title.contains("Отключить") && !v.slots[0].alias.isEnabled)
        let confirmations = ControlFixture.confirmations.count
        click(v.apply)
        check(expect("saveSlots").rows("slots").isEmpty && ControlFixture.confirmations.count == confirmations)
        var solo = edited
        solo["slots"] = [Packet]()
        solo["addresses"] = [["alias":"Codex","names":["codex"]]]
        finish(solo)
        check(panel.names[1].isHidden && !panel.add.isHidden)
        check(panel.match.stringValue.contains("не найдено"))
        click(panel.add)
        check(panel.editing == 0 && v.slots[0].active && v.slots[0].alias.isEnabled)
        click(panel.cancel)
        check(!v.slots[0].active && panel.names[1].isHidden)
        ControlFixture.accept = true
        click(v.restore)
        expect("resetSlots")
        finish(initial.p("settings"))
        check(panel.add.isHidden)
        for i in 1...3 {
            check(panel.ids[i - 1].frame.maxY < panel.names[i].frame.minY)
            click(panel.actions[i])
            check(panel.editing == i - 1)
            click(panel.cancel)
        }
        check(panel.ids.last!.frame.maxY < panel.findLabel.frame.minY)
        reachable(panel.lookup,line:#line)
        reachable(v.restore,line:#line)
    }

    func firstConnectionControls() -> Packet {
        let empty = initial.p("firstSettings")
        func open(_ changes: Packet = [:]) -> Settings {
            let config = empty.merging(changes) { _, rhs in rhs }
            app.setup = config
            let view = Settings(app, config)
            app.settings = view
            app.display(view)
            layout()
            check(ControlFixture.packets.isEmpty && !app.busyNow)
            return view
        }
        let v = open(), panel = v.panel!
        check(v.index == 1 && panel.editing == nil, "empty profile should offer providers before editing")
        check(panel.links.allSatisfy(\.isEnabled) && !v.discover.isEnabled && !v.use[0].isEnabled)
        click(v.links[0])
        check(panel.add.title == "Подключить API" && !panel.add.isHidden)
        click(panel.add)
        check(v.index == 1 && panel.editing == nil && !v.slots[0].active)
        check(ControlFixture.packets.isEmpty && v.secret.isEnabled && !v.addService.isHidden)
        // The default DeepSeek selection must work without choosing it again.
        check(v.spec.s("id") == "deepseek")
        for accepted in [false, true] {
            check(app.window.makeFirstResponder(v.secret))
            guard let editor = v.secret.currentEditor() as? NSTextView else { fatalError("missing secure editor") }
            editor.insertText("sk-synthetic-only", replacementRange: NSRange(location: 0, length: 0))
            check(v.saveKey.isEnabled && v.providerIntro.stringValue.contains("api.deepseek.com"))
            check(!v.discover.isEnabled && ControlFixture.packets.isEmpty)
            ControlFixture.accept = accepted
            click(v.saveKey)
            if !accepted { check(ControlFixture.packets.isEmpty && !app.busyNow) }
        }
        let key = expect("connectionKey")
        check(key.s("operation") == "add" && key.s("provider") == "deepseek")
        var binding: Packet = ["provider":"deepseek", "workspace":"", "base":key.s("base"),
                               "region":"Global", "enabled":true, "hasItem":true]
        var connected = empty
        connected["keyRevision"] = "added"
        connected["keyBindings"] = [binding]
        finish(connected)
        check(v.use[0].isEnabled && v.discover.isEnabled && v.secret.stringValue.isEmpty)
        check(ControlFixture.packets.isEmpty)
        let kimi = v.providers.firstIndex { $0.s("id") == "kimi" }!
        choose(v.provider, kimi)
        check(!v.use[0].isEnabled && !v.discover.isEnabled, "DeepSeek's key must not activate a Kimi assignment")
        choose(v.provider, 0)
        check(app.window.makeFirstResponder(v.secret))
        guard let editor = v.secret.currentEditor() as? NSTextView else { fatalError("missing replacement draft") }
        editor.insertText("sk-unsaved-fixture", replacementRange: NSRange(location: 0, length: 0))
        check(!v.use[0].isEnabled && !v.discover.isEnabled, "assigning a model must not clear a key draft")
        click(v.links[0])
        click(v.links[1])
        click(v.use[0])
        check(panel.editing == 0 && v.slots[0].active)
        v.slots[0].alias.stringValue = "Шерлок"
        v.slots[0].shortNames.stringValue = "Sherlock"
        app.receive(["event":"settings", "pane":"providers"])
        layout()
        check(v.index == 0 && panel.editing == 0 && v.apply.isEnabled)
        check(v.slots[0].alias.stringValue == "Шерлок" && v.slots[0].shortNames.stringValue == "Sherlock")
        click(v.apply)
        let saved = expect("saveSlots")
        connected["slots"] = saved.rows("slots")
        finish(connected)
        check(panel.names[1].stringValue == "Шерлок" && panel.editing == nil)

        binding["enabled"] = false
        let disabled = open(["slots":saved.rows("slots"), "keyBindings":[binding]])
        check(disabled.index == 0)
        click(disabled.panel!.actions[1])
        check(disabled.slots[0].enabled.isEnabled && disabled.slots[0].alias.stringValue == "Шерлок")
        click(disabled.panel!.cancel)
        check(open(["keyBindings":connected.rows("keyBindings")]).index == 0)
        check(open(["pane":"providers", "keyBindings":connected.rows("keyBindings")]).index == 1)
        let regional = open(["pane":"providers", "keyBindings":[
            ["provider":"kimi", "workspace":"", "base":"https://api.moonshot.ai", "region":"Global",
             "enabled":true, "hasItem":true]
        ]])
        choose(regional.provider, kimi)
        check(regional.use[0].isEnabled && regional.discover.isEnabled)
        choose(regional.region, 1)
        check(!regional.use[0].isEnabled && !regional.discover.isEnabled)
        choose(regional.region, 0)
        check(regional.use[0].isEnabled && ControlFixture.packets.isEmpty)
        check(open(["pane":"profiles"]).index == 2)
        check(open(["inspectOnly":true]).index == 0)
        var cli = empty.rows("providers")
        cli[1]["cliReady"] = true
        let ready = open(["providers":cli])
        check(ready.index == 0 && ready.panel!.add.title == "Добавить участника")
        click(ready.panel!.add)
        choose(ready.slots[0].provider, 1)
        choose(ready.slots[0].transport, 1)
        check(ready.slots[0].isCLI && ready.apply.isEnabled && ControlFixture.packets.isEmpty)
        click(ready.panel!.cancel)
        return saved
    }

    func removalControls() -> [Packet] {
        var sent = [Packet]()
        for removed in [0, 1] {
            var config = initial.p("removal")
            var saved = config.rows("slots")
            let missing = saved[removed].s("provider")
            config["keyBindings"] = config.rows("keyBindings").filter { $0.s("provider") != missing }
            app.setup = config
            let v = Settings(app, config)
            app.settings = v
            app.display(v)
            let panel = v.panel!
            click(panel.actions[removed + 1])
            let slot = v.slots[removed]
            check(slot.enabled.isEnabled, "cannot disconnect an unavailable participant before another")
            click(slot.enabled)
            check(v.apply.isEnabled && panel.subtitle.stringValue.contains("номер"))
            let before = ControlFixture.confirmations.count
            // A second missing row must never be treated as part of this removal.
            v.slots[2].enabled.state = .off
            v.refresh()
            check(!v.apply.isEnabled)
            v.saveSlots()
            check(ControlFixture.confirmations.count == before && ControlFixture.packets.isEmpty)
            v.slots[2].enabled.state = .on
            let names = v.slots[2].shortNames
            let original = names.stringValue
            names.stringValue = saved[2].s("alias")
            v.refresh()
            check(!v.apply.isEnabled)
            v.saveSlots()
            check(ControlFixture.confirmations.count == before && ControlFixture.packets.isEmpty)
            names.stringValue = original
            v.refresh()
            ControlFixture.accept = false
            click(v.apply)
            check(ControlFixture.confirmations.count == before + 1 && ControlFixture.packets.isEmpty)
            check(ControlFixture.confirmations.last!.contains(saved[removed].s("alias")))
            click(panel.cancel)
            check(slot.active && panel.editing == nil)

            click(panel.actions[removed + 1])
            click(slot.enabled)
            ControlFixture.accept = true
            click(v.apply)
            check(ControlFixture.confirmations.count == before + 2)
            let packet = expect("saveSlots")
            saved.remove(at: removed)
            check(NSArray(array: saved).isEqual(to: packet.rows("slots")))
            sent.append(packet)
            config["slots"] = saved
            config["revision"] = config.n("revision") + 1
            finish(config)
            check(panel.editing == nil && !panel.add.isHidden)
            for (i, row) in saved.enumerated() {
                check(panel.names[i + 1].stringValue == row.s("alias"))
                check(v.slots[i].payload().strings("nicknames") == row.strings("nicknames"))
            }
        }
        return sent
    }

    func inspectPanelControls() {
        var config = initial.p("settings")
        config["settingsOnly"] = true
        config["inspectOnly"] = true
        config["slots"] = Array(config.rows("slots").prefix(1))
        config["addresses"] = [["alias":"DIP","names":["дип","deep"]]]
        app.setup = config
        let v = Settings(app, config)
        app.settings = v
        app.display(v)
        let panel = v.panel!
        app.window.setContentSize(NSSize(width:976, height:560))
        layout()
        check(panel.subtitle.stringValue.contains("Custom"))
        check(panel.subtitle.intrinsicContentSize.width <= panel.subtitle.bounds.width)
        reachable(panel.lookup, line:#line)
        check(panel.lookup.isEnabled && panel.match.stringValue.contains("DIP"))
        check(!panel.add.isEnabled && !panel.actions[1].isEnabled && !v.apply.isEnabled && !v.restore.isEnabled)
        panel.edit(0)
        v.saveSlots()
        v.restoreSlots()
        check(panel.editing == nil && ControlFixture.packets.isEmpty)
        click(panel.actions[0])
        check(v.index == 2 && v.current.stringValue.contains("Test Free"))
        choose(v.chosen, 1)
        check(!v.activate.isEnabled && !v.login.isEnabled && !v.loginName.isEnabled)
        v.switchAccount()
        v.beginLogin()
        check(ControlFixture.packets.isEmpty)
        click(v.links[1])
        var result = expect("discover")
        result["available"] = ["sample-chat"]
        finish(result)
        check(v.list.stringValue == "sample-chat" && v.discover.isEnabled && v.provider.isEnabled)
        check(!v.secret.isEnabled && !v.saveKey.isEnabled && v.use.allSatisfy { !$0.isEnabled })
        v.assign(0)
        check(v.index == 1 && panel.editing == nil)
        click(panel.graphLink)
        check(v.index == 3 && !panel.graph.isHidden)
        var bins = (0..<192).map { [$0 * 900, 0, 0, 0, 0] }
        bins[191] = [191 * 900, 3, 2, 1, 1200]
        let stats: Packet = ["hours":48, "step":15, "available":true, "bins":bins,
                             "asOf":191 * 900 + 3, "active":1, "waitingMs":1200]
        app.receive(["event":"metrics", "data":stats])
        check(panel.plot.total == 5 && panel.plot.avg == 400 && panel.plot.cancelled == 1)
        check(panel.subtitle.stringValue.contains("В работе"))
        panel.plot.select(191)
        check(panel.graphCaption.stringValue.contains("Ошибок 2"))
        check(panel.graphCaption.intrinsicContentSize.width <= panel.graphCaption.bounds.width)
        if let bitmap = v.bitmapImageRepForCachingDisplay(in: v.bounds) {
            v.cacheDisplay(in: v.bounds, to: bitmap)
            check(bitmap.pixelsHigh >= 560 && bitmap.pixelsWide >= 976)
        } else { check(false) }
        app.receive(["event":"metrics", "data":["hours":48, "stale":true]])
        check(panel.plot.stale && panel.plot.total == 5 && panel.subtitle.stringValue.contains("Нет связи"))
        panel.clearGraph()
        check(panel.plot.samples.isEmpty && !panel.plot.stale)
        check(ControlFixture.packets.isEmpty)
        panel.period.selectedSegment = 0
        check(panel.period.sendAction(panel.period.action!, to: panel.period.target))
        check(panel.plot.options.period == 0 && ControlFixture.packets.removeFirst().n("graph") == panel.plot.options.bits)
        click(panel.defaults)
        check(ControlFixture.packets.removeFirst().n("graph") == 31)
        click(v.links[0])
        check(!v.restore.isEnabled && v.back.isEnabled)
    }

    func configurationControls() {
        reset(initial)
        click(chat.prefs)
        expect("settings")
        finish(initial.p("settings"))
        let settings = app.settings!
        click(settings.links[0])
        let first = settings.slots[0], second = settings.slots[1], third = settings.slots[2]
        check(first.alias.stringValue == "DIP, Scout, Скаут")
        click(third.enabled)
        click(second.enabled)
        check(!third.enabled.isEnabled)
        click(second.enabled)
        expect("discover")
        finish(["status":"blocked"])
        click(third.enabled)
        expect("discover")
        finish(["status":"blocked"])
        choose(second.transport, 1)
        check(second.isCLI && !second.model.isEnabled)
        choose(second.transport, 0)
        expect("discover")
        finish(["status":"blocked"])
        choose(second.region, 1)
        expect("discover")
        finish(["status":"blocked"])
        choose(first.thinking, 2)
        click(settings.apply)
        let slots = expect("saveSlots").rows("slots")
        check(slots.count == 3 && slots[0].s("thinking") == "max" && slots[0].strings("nicknames") == ["Scout","Скаут"])
        finish(initial.p("settings"))
        ControlFixture.accept = true
        click(settings.restore)
        check(expect("resetSlots").s("defaults") == "defaults")
        finish(initial.p("settings"))
        for i in settings.use.indices {
            click(settings.links[1])
            if app.busyNow { expect("discover"); finish(["status":"blocked"]) }
            choose(settings.provider, i)
            let lookup = expect("discover")
            var result = lookup
            result["available"] = ["sample-\(i)"]
            finish(result)
            check(settings.list.stringValue == "sample-\(i)")
            click(settings.discover)
            expect("discover")
            finish(result)
            click(settings.use[i])
            check(settings.index == 0 && settings.slots[i].model.stringValue == "sample-\(i)")
        }
        click(settings.links[1])
        if app.busyNow { expect("discover"); finish(["status":"blocked"]) }
        // No real key is ever supplied; no credential pipe exists in this target.
        settings.secret.stringValue = ""
        click(settings.saveKey)
        check(ControlFixture.packets.isEmpty && !settings.status.stringValue.isEmpty)
        click(settings.links[2])
        click(settings.login)
        check(ControlFixture.packets.isEmpty)
        settings.loginName.stringValue = "Fixture"
        click(settings.login)
        check(expect("enroll").s("label") == "Fixture")
        let link = settings.deviceLogin
        let challenge: Packet = ["event":"device", "url":"https://auth.openai.com/codex/device", "code":"MOCK-1234"]
        for invalid in [["url":"https://example.test"], ["url":DeviceLoginView.address.absoluteString + "?code=MOCK-1234"],
                        ["code":"MOCK-1234\n"], ["event":"review"]] {
            check(!link.display(challenge.merging(invalid) { _, rhs in rhs }))
            check(link.isHidden && !link.link.isEnabled && link.code.stringValue.isEmpty)
        }
        var opens = 0
        link.startSession = { session in
            opens += 1
            check(session.prefersEphemeralWebBrowserSession && link.presentationAnchor(for: session) === self.app.window)
            return false
        }
        app.receive(challenge)
        check(opens == 0 && !link.isHidden && link.link.title == DeviceLoginView.address.absoluteString)
        click(link.link)
        check(opens == 1 && !link.copyLink.isHiddenOrHasHiddenAncestor && app.busy == "enroll" && ControlFixture.packets.isEmpty)
        var destinations = [URL]()
        link.openInBrowser = { url in destinations.append(url); return false }
        click(link.ordinaryBrowser)
        check(destinations.map(\.absoluteString) == ["https://auth.openai.com/codex/device"] &&
              link.ordinaryBrowser.isHiddenOrHasHiddenAncestor)
        let board = NSPasteboard.withUniqueName()
        defer { board.releaseGlobally() }
        link.pasteboard = board
        click(link.copyLink)
        check(board.string(forType: .string) == DeviceLoginView.address.absoluteString && opens == 1)
        click(settings.login)
        expect("stop")
        app.receive(challenge)
        check(link.isHidden && link.code.stringValue.isEmpty && !link.link.isEnabled)
        finish(["status":"blocked"])
        choose(settings.chosen, 1)
        ControlFixture.accept = false
        click(settings.activate)
        check(ControlFixture.packets.isEmpty)
        ControlFixture.accept = true
        click(settings.activate)
        check(expect("activate").s("profile") == "synthetic-b")
        finish(["status":"blocked"])
        click(settings.back)
        check(app.page === chat)
    }

    func catalogueControls() {
        reset(initial)
        click(chat.prefs)
        expect("settings")
        finish(initial.p("settings"))
        let settings = app.settings!
        click(settings.links[0])
        let providers = initial.p("settings").rows("providers")
        for (index, slot) in settings.slots.enumerated() {
            for (providerIndex, provider) in providers.enumerated() {
                choose(slot.provider, providerIndex)
                let key = provider.s("id")
                let regions = provider.strings("regions")
                let models = provider.strings("models")
                check(slot.selected.s("id") == key && !slot.isCLI)
                let first = slot.region.indexOfSelectedItem
                for regionIndex in [first] + regions.indices.filter({ $0 != first }) {
                    if regionIndex != first { choose(slot.region, regionIndex) }
                    var reply = expect("discover")
                    check(reply.s("provider") == key && reply.s("region") == regions[regionIndex])
                    check(Set(reply.keys) == Set(["action","provider","region","workspace"]))
                    reply["available"] = models
                    finish(reply)
                    check(!slot.model.stringValue.isEmpty && slot.workspace.isHidden == (key != "qwen" && key != "vercel"))
                    check(settings.apply.isEnabled && settings.apply.alphaValue == 1)
                    ControlFixture.catalogues.append("\(index)/\(key)/\(regions[regionIndex])")
                }
                for i in models.indices {
                    selectModel(slot.model, i)
                    check(slot.payload().s("model") == models[i] && slot.payload().s("provider") == key)
                    if slot.thinking.isEnabled {
                        for level in slot.thinking.itemArray.indices {
                            choose(slot.thinking, level)
                            check(slot.payload().s("thinking") == ["off","high","max"][level])
                        }
                    }
                }
                if provider.b("cli") {
                    choose(slot.transport, 1)
                    let offline = slot.payload()
                    check(offline.s("transport") == "cli" && offline.s("model").isEmpty &&
                          offline.s("thinking").isEmpty && offline.s("region").isEmpty &&
                          offline.s("workspace").isEmpty && ControlFixture.packets.isEmpty)
                    choose(slot.transport, 0)
                    check(expect("discover").s("provider") == key)
                    finish(["status":"blocked"])
                } else {
                    check(!slot.transport.isEnabled)
                }
            }
        }
        click(settings.links[1])
        if app.busyNow { expect("discover"); finish(["status":"blocked"]) }
        for (i, provider) in providers.enumerated() {
            choose(settings.provider, i)
            let key = provider.s("id")
            var reply = expect("discover")
            check(reply.s("provider") == key)
            reply["available"] = provider.strings("models")
            finish(reply)
            selectModel(settings.list, 0)
            if settings.region.numberOfItems > 1 {
                choose(settings.region, (settings.region.indexOfSelectedItem + 1) % settings.region.numberOfItems)
                var other = expect("discover")
                check(other.s("provider") == key && other.s("region") != reply.s("region"))
                other["available"] = provider.strings("models")
                finish(other)
            }
        }
        click(settings.back)
        check(app.page === chat)
    }

    func modes() {
        for native in [true, false] {
            var input = initial
            input["actors"] = initial.rows("actors").filter { $0.b("primary") == native }
            input["delegate"] = false
            if !native { input["models"] = [Packet](); input["plan"] = ""; input["label"] = "Только API" }
            reset(input)
            check(chat.tabs.count == (native ? 1 : 3))
            let content = app.window.contentView!
            check(!chat.placeholder.isHidden)
            for inset in [10.0, chat.placeholder.bounds.midX] {
                let point = NSPoint(x: inset, y: chat.placeholder.bounds.midY)
                let hit = content.hitTest(chat.placeholder.convert(point, to: content.superview))
                check(hit === chat.input || hit?.isDescendant(of: chat.input) == true, "prompt hint intercepted click")
            }
            check(chat.logo.stringValue == (native ? "Codex Custom" : "API · WBP"), "wrong window label")
            check(chat.catalogue.first { $0.id == "team" }?.detail.contains("через Codex") == false)
            type(native ? "DIP: task" : "GPT: task")
            check(!chat.send.isEnabled)
            type(native ? "GPT: task" : "agent_1: task")
            click(chat.send)
            check(expect("send").s("alias") == (native ? "Codex" : "DIP"))
            finish()
            check(chat.model.isHidden == !native)
        }
        reset(initial)
        for size in [NSSize(width:976,height:628), NSSize(width:1190,height:800)] {
            app.window.setContentSize(size)
            click(chat.tabs.last!)
            choose(chat.roles, chat.options.count-1)
            layout()
            check(chat.composer.frame.maxY <= size.height)
            check(chat.send.frame.minX > chat.quote.frame.maxX)
            check(chat.line.frame.minY > chat.custom.frame.maxY)
            check(chat.tabs.allSatisfy { $0.frame.maxX < chat.roles.frame.minX })
            ControlFixture.displays.append("\(Int(size.width))x\(Int(size.height))")
        }
    }
}
