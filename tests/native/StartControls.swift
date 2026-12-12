// SPDX-FileCopyrightText: 2026 Kirill Ponomarev
// SPDX-License-Identifier: AGPL-3.0-or-later
import AppKit

func require(_ condition: @autoclosure () -> Bool, _ why: String = "", _ line: Int = #line) {
    if !condition() {
        FileHandle.standardError.write(Data("Start controls failure \(line) \(why)\n".utf8))
        exit(1)
    }
}

@main
struct StartChecks {
    static func streamTest(_ executable: String, _ late: String) {
        let channel = ControllerPipe(URL(fileURLWithPath: executable))
        var replies = [Packet]()
        for action in ["status", "settings"] {
            channel.send(["action": action]) { packet in replies.append(packet) }
        }
        let deadline = Date().addingTimeInterval(8)
        while replies.count < 2 && Date() < deadline {
            RunLoop.main.run(until: Date().addingTimeInterval(0.01))
        }
        require(replies.map { $0.s("status") } == ["ok", "blocked"],
                "two private pipe replies, got \(replies.map { $0.s("status") })")
        require(replies.first?.s("marker") == "local")
        let stalled = ControllerPipe(URL(fileURLWithPath: late), checkMilliseconds: 60)
        var refused = [String]()
        for action in ["status", "open"] {
            stalled.send(["action": action]) { packet in refused.append(packet.s("machine_error_code")) }
        }
        while refused.count < 2 && Date() < deadline {
            RunLoop.main.run(until: Date().addingTimeInterval(0.01))
        }
        require(refused == ["WBP_LAUNCHER_OFFLINE", "WBP_LAUNCHER_OFFLINE"], "no replay on timeout")
    }

    static func main() throws {
        NSApplication.shared.setActivationPolicy(.prohibited)
        if CommandLine.arguments.count == 3 { streamTest(CommandLine.arguments[1], CommandLine.arguments[2]) }
        let config = try JSONSerialization.jsonObject(with: Data(readLine()!.utf8)) as! Packet
        let host = StartApplication(URL(fileURLWithPath: "/unused"))
        let view = host.area
        let window = host.window
        window.contentView = view
        var packets = [Packet]()
        view.deliver = { packets.append($0) }
        var hits = 0, ids: Set<String> = []
        func layout() { view.needsLayout = true; view.layoutSubtreeIfNeeded() }
        func hit(_ control: NSControl) {
            layout()
            control.scrollToVisible(control.bounds)
            layout()
            let id = control.accessibilityIdentifier()
            require(!id.isEmpty && !control.isHiddenOrHasHiddenAncestor && control.isEnabled, id)
            let point = NSPoint(x: control.bounds.midX, y: control.bounds.midY)
            let target = view.hitTest(control.convert(point, to: view.superview))
            require(control.visibleRect.contains(point), "clipped " + id)
            require(target === control || target?.isDescendant(of: control) == true, "covered " + id)
            ids.insert(id)
            hits += 1
        }
        func click(_ button: Click) { hit(button); button.performClick(nil); layout() }
        func choose(_ menu: NSPopUpButton, _ index: Int) {
            hit(menu)
            menu.selectItem(at: index)
            require(menu.sendAction(menu.action!, to: menu.target))
            layout()
        }
        func select(_ index: Int) {
            hit(view.mode)
            view.mode.selectedSegment = index
            require(view.mode.sendAction(view.mode.action!, to: view.mode.target))
            layout()
        }
        func expect(_ action: String) -> Packet {
            require(packets.count == 1 && packets[0].s("action") == action, action)
            return packets.removeFirst()
        }
        func refresh(_ data: Packet) {
            click(view.refresh)
            view.check()
            require(!view.start.isEnabled && !view.refresh.isEnabled && !view.preferences.isEnabled)
            _ = expect("status")
            view.receive(data)
            layout()
        }
        let unavailable = ["status": "blocked", "machine_error_code": "WBP_LAUNCHER_OFFLINE",
                           "human_message": "Контроллер недоступен."]
        require(!view.start.isEnabled)
        refresh(unavailable)
        require(!view.start.isEnabled && view.info.stringValue == unavailable["human_message"])
        refresh(config)
        require(view.rows.count == 4 && view.start.isEnabled && view.mode.selectedSegment == 0)
        require(!view.profile.stringValue.hasSuffix("Free · Free"))
        click(view.start)
        let defaultStart = expect("open")
        view.receive(["status": "ok", "opened": true])
        refresh(config)
        var launches = [Packet]()
        for (index, count) in [(0, 4), (1, 1), (2, 3)] {
            select(index)
            require(view.activeRows.count == count && view.start.isEnabled)
            for i in 0...config.rows("roles").count {
                for row in view.activeRows {
                    choose(row.roleMenu, i)
                    if row.custom {
                        hit(row.instruction)
                        row.instruction.stringValue = "Задание для \(row.alias)"
                    }
                }
                click(view.start)
                view.launch()
                require(!view.start.isEnabled)
                let packet = expect("open")
                require(packet.s("revision") == config.s("revision") && packet.s("mode") == view.modes[index])
                require(packet.p("roles").count == count)
                launches.append(packet)
                view.receive(["status": "ok", "opened": true])
                require(view.opened && !view.mode.isEnabled && view.start.isEnabled)
                click(view.start)
                require(expect("focus").count == 1)
                view.receive(["status": "ok", "opened": true])
                refresh(config)
            }
        }
        select(0)
        let first = view.rows[0]
        require(first.custom)
        first.instruction.stringValue = "   "
        click(view.start)
        require(packets.isEmpty && window.fieldEditor(false, for: first.instruction) === window.firstResponder)
        first.instruction.stringValue = String(repeating: "а", count: 4097)
        click(view.start)
        require(packets.isEmpty)
        first.instruction.stringValue = "Текст"
        refresh(config)
        require(first.instruction.stringValue == "Текст")
        var new = config
        new["revision"] = "new"
        new["apiReady"] = false
        refresh(new)
        require(first.instruction.stringValue.isEmpty && !view.rows[0].custom && !view.start.isEnabled)
        select(1)
        require(view.start.isEnabled)
        select(2)
        require(!view.start.isEnabled)
        click(view.preferences)
        require(expect("settings").count == 1)
        view.receive(["status": "ok", "opened": true])
        click(view.start)
        _ = expect("focus")
        view.receive(["status": "blocked", "machine_error_code": "WBP_CUSTOM_CLOSED"])
        _ = expect("status")
        view.receive(config)
        select(0)
        click(view.start)
        _ = expect("open")
        view.receive(["status": "blocked", "machine_error_code": "WBP_CUSTOM_LAUNCH_CHANGED"])
        require(view.rows.isEmpty && !view.start.isEnabled)
        refresh(config)
        refresh(unavailable)
        require(view.rows.isEmpty && !view.start.isEnabled)
        refresh(config)
        for width in [496.0, 780.0] {
            window.setContentSize(NSSize(width: width, height: 364))
            for item in [view.refresh, view.preferences, view.start] { hit(item) }
            for row in view.rows { hit(row.roleMenu) }
        }
        var upgrade = config
        upgrade["official"] = true
        upgrade["desktopState"] = "update"
        upgrade["desktopVersion"] = "26.1.40"
        refresh(upgrade)
        require(view.indicatorName(active: true).isEmpty)
        require(view.verifyingUpdate && !view.ready && view.info.stringValue.contains("26.1.40"))
        require(view.start.attributedTitle.string == "Проверить обновление")
        select(1)
        require(view.verifyingUpdate)
        select(0)
        click(view.start)
        let proof = expect("verify_update")
        require(proof.s("version") == "26.1.40" && proof.s("revision") == config.s("revision"))
        require(proof.count == 3 && !view.start.isEnabled && !view.opened)
        view.receive(["status": "blocked", "machine_error_code": "WBP_DESKTOP_UPDATE_BLOCKED",
                      "human_message": "Запуск остановлен."])
        require(!view.ready && !view.opened && packets.isEmpty && view.info.stringValue == "Запуск остановлен.")
        click(view.refresh)
        _ = expect("status")
        view.explainWait()
        require(view.info.stringValue.contains("macOS"))
        view.receive(upgrade)
        click(view.start)
        _ = expect("verify_update")
        upgrade["desktopState"] = "ready"
        view.receive(upgrade)
        require(packets.isEmpty && !view.opened && view.ready && view.info.stringValue.contains("проверена"))
        require(view.start.attributedTitle.string == "Открыть Codex")
        click(view.start)
        _ = expect("open")
        upgrade["desktopState"] = "running"
        upgrade["opened"] = true
        view.receive(upgrade)
        require(!view.preferences.isEnabled && !view.mode.isEnabled && view.info.stringValue.contains("ожидают"))
        require(view.indicatorName(active: false).isEmpty)
        require(view.indicatorName(active: true) == "WBP · " + view.profile.stringValue)
        require(view.start.attributedTitle.string == "Перейти в Codex")
        click(view.start)
        _ = expect("focus")
        upgrade["toolsConnected"] = true
        view.receive(upgrade)
        require(view.info.stringValue.contains("подключены"))
        upgrade["answers"] = 2
        refresh(upgrade)
        require(view.info.stringValue.contains("Ответов API · 2"))
        upgrade["desktopState"] = "blocked"
        upgrade["desktopMessage"] = "Сменился процесс."
        refresh(upgrade)
        require(!view.start.isEnabled && view.info.stringValue == "Сменился процесс.")
        require(view.indicatorName(active: true).isEmpty)
        upgrade["desktopState"] = "unknown"
        upgrade["opened"] = false
        refresh(upgrade)
        require(!view.start.isEnabled && view.indicatorName(active: true).isEmpty)
        view.launch()
        require(!window.isVisible && packets.isEmpty)
        let evidence: Packet = ["targets": hits, "controls": ids.sorted(), "launches": launches,
                                "defaultStart": defaultStart, "visible": window.isVisible]
        FileHandle.standardOutput.write(try JSONSerialization.data(withJSONObject: evidence))
    }
}
