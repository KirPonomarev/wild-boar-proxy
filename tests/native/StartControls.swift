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
    static func streamTest(_ executable: String, _ late: String, _ closed: String, _ active: String) {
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
        let stalled = ControllerPipe(URL(fileURLWithPath: late), checkMilliseconds: 350)
        var refused = [String]()
        var reason = ""
        for action in ["status", "open"] {
            stalled.send(["action": action]) { packet in
                refused.append(packet.s("machine_error_code"))
                if action == "status" {
                    reason = packet.s("human_message")
                    require(packet.b("offerFolder"))
                } else { require(!packet.b("offerFolder")) }
            }
        }
        while refused.count < 2 && Date() < deadline {
            RunLoop.main.run(until: Date().addingTimeInterval(0.01))
        }
        require(refused == ["WBP_LAUNCHER_OFFLINE", "WBP_LAUNCHER_OFFLINE"], "no replay on timeout")
        require(reason.contains("профил"), "show the actual blocked stage")
        var recovered = ""
        stalled.send(["action": "status"]) { packet in recovered = packet.s("marker") }
        let retryLimit = Date().addingTimeInterval(2)
        while recovered.isEmpty && Date() < retryLimit {
            RunLoop.main.run(until: Date().addingTimeInterval(0.01))
        }
        require(recovered == "recovered", "a hung first check left a worker blocking the next status")
        func check(_ pipe: ControllerPipe) -> Packet {
            var packet: Packet?
            pipe.send(["action": "status"]) { packet = $0 }
            let limit = Date().addingTimeInterval(2)
            while packet == nil && Date() < limit {
                RunLoop.main.run(until: Date().addingTimeInterval(0.01))
            }
            require(packet != nil, "closed pipe cannot wait indefinitely on a running process")
            return packet!
        }
        let incomplete = check(ControllerPipe(URL(fileURLWithPath: closed), checkMilliseconds: 350))
        require(incomplete.s("status") == "blocked" && !incomplete.b("offerFolder"))
        let running = ControllerPipe(URL(fileURLWithPath: active), checkMilliseconds: 350)
        require(check(running).b("opened"))
        let timeout = check(running)
        require(timeout.s("status") == "blocked" && !timeout.b("offerFolder"))
        require(check(running).s("human_message").contains("активны"))
        let intact = active + ".intact", finish = Date().addingTimeInterval(2)
        while !FileManager.default.fileExists(atPath: intact) && Date() < finish {
            RunLoop.main.run(until: Date().addingTimeInterval(0.01))
        }
        require(FileManager.default.fileExists(atPath: intact), "the established controller was killed")
    }

    static func folderTest(_ settings: String, _ root: String) throws {
        let config = URL(fileURLWithPath: settings)
        let folder = URL(fileURLWithPath: root, isDirectory: true)
        let parent = folder.deletingLastPathComponent()
        let mount = parent.deletingLastPathComponent()
        let fm = FileManager.default
        let binding = folder.appendingPathComponent("workflow-companion.json")
        require(DeploymentFolder.read(config: config) == nil, "not a mounted volume")
        let pinned = DeploymentFolder.read(config: config, volume: mount)
        require(pinned?.matches(folder) == true)
        require(pinned?.matches(parent) == false && pinned?.matches(folder.appendingPathComponent("home")) == false)
        let alias = parent.appendingPathComponent("alias")
        try fm.createSymbolicLink(at: alias, withDestinationURL: folder)
        require(pinned?.matches(alias) == false)
        try fm.setAttributes([.posixPermissions: 0o644], ofItemAtPath: config.path)
        require(DeploymentFolder.read(config: config, volume: mount) == nil)
        try fm.setAttributes([.posixPermissions: 0o600], ofItemAtPath: config.path)
        let original = binding.appendingPathExtension("original")
        try fm.moveItem(at: binding, to: original)
        try fm.createSymbolicLink(at: binding, withDestinationURL: original)
        require(DeploymentFolder.read(config: config, volume: mount) == nil)
        try fm.removeItem(at: binding)
        try fm.copyItem(at: original, to: binding)
        require(DeploymentFolder.read(config: config, volume: mount) != nil)
        require(pinned?.matches(folder) == false, "changed binding allowed")
    }

    // The test executable can act as a second headless process so AppKit
    // exercises the real NSRunningApplication lifetime on exit.
    static func observedChild() {
        DispatchQueue.main.async {
            FileHandle.standardOutput.write(Data([1]))
            DispatchQueue.global().async {
                _ = readLine()
                DispatchQueue.main.async { NSApp.terminate(nil) }
            }
        }
        NSApp.run()
    }

    static func observerTest() throws {
        for _ in 0..<3 {
            let child = Process(), input = Pipe(), signal = Pipe()
            child.executableURL = Bundle.main.executableURL!
            child.arguments = ["--exit-observer-target"]
            child.standardInput = input
            child.standardOutput = signal
            child.standardError = FileHandle.nullDevice
            try child.run()
            require(trySignal(signal), "fixture did not start")
            var tracked: TrackedDesktop?
            var changed = false
            autoreleasepool {
                guard let target = NSRunningApplication(processIdentifier: child.processIdentifier) else {
                    require(false, "AppKit did not register the test process")
                    return
                }
                require(!target.isTerminated)
                tracked = TrackedDesktop(target) { changed = true }
            }
            try input.fileHandleForWriting.close()
            let deadline = Date().addingTimeInterval(6)
            while (!changed || tracked?.application.isTerminated != true) && Date() < deadline {
                RunLoop.main.run(until: Date().addingTimeInterval(0.01))
            }
            require(changed && tracked?.application.isTerminated == true, "missing exit observation")
            child.waitUntilExit()
            require(child.terminationStatus == 0)
            let released = { [weak tracked] in tracked == nil }
            tracked = nil
            require(released(), "released observer still retained")
        }
    }

    static func trySignal(_ signal: Pipe) -> Bool {
        let handle = signal.fileHandleForReading
        var item = pollfd(fd: handle.fileDescriptor, events: Int16(POLLIN), revents: 0)
        return poll(&item, 1, 6000) == 1 && (try? handle.read(upToCount: 1)) == Data([1])
    }

    static func reviewTest(_ config: Packet) {
        let view = BoarPanel(frame: NSRect(x: 0, y: 0, width: 528, height: 374))
        var sent = [String]()
        view.deliver = { sent.append($0.s("action")) }
        var packet = config
        packet["official"] = true
        func render(_ state: String) {
            view.check()
            packet["desktopState"] = state
            packet["opened"] = state == "running"
            view.receive(packet)
        }
        let now = DispatchTime.now()
        let review = ExitReview(now: now)
        render("running")
        require(review.step(view, read: { "old" }) == .status)
        view.check()
        require(review.step(view, read: { "other" }) == .wait, "in-flight checks cannot overlap")
        packet["desktopState"] = "ready"
        packet["opened"] = false
        view.receive(packet)
        require(review.step(view, read: { "old" }) == .wait)
        require(review.step(view, read: { "transient" }) == .wait)
        require(review.step(view, read: { nil }) == .wait)
        require(review.step(view, read: { "new" }) == .wait)
        require(review.step(view, read: { "new" }) == .status, "late update was missed")
        require(review.step(view, read: { "new" }) == .finish)
        let expired = ExitReview(now: now)
        require(expired.step(view, now: now + .seconds(30), read: { "new" }) == .finish)
        render("update")
        require(ExitReview().step(view, read: { "new" }) == .finish, "update needs explicit verification")
        render("running")
        let busy = ExitReview()
        for _ in 0..<4 { require(busy.step(view, read: { "old" }) == .status) }
        require(busy.step(view, read: { "old" }) == .finish, "cleanup checks must be bounded")
        render("ready")
        view.mode.selectedSegment = 2
        require(ExitReview().step(view, read: { "old" }) == .status)
        let settings = ExitReview(helper: true)
        packet.removeValue(forKey: "desktopState")
        packet["opened"] = true
        packet["helperMode"] = "settings"
        view.check()
        view.receive(packet)
        var reads = 0
        func sample() -> String? { reads += 1; return "unexpected" }
        require(settings.step(view, read: sample) == .status)
        view.check()
        require(settings.step(view, read: sample) == .wait)
        packet["opened"] = false
        packet.removeValue(forKey: "helperMode")
        packet["desktopState"] = "update"
        view.receive(packet)
        require(settings.step(view, read: sample) == .finish)
        let api = ExitReview(helper: true)
        packet.removeValue(forKey: "desktopState")
        packet["opened"] = true
        packet["helperMode"] = "api_only"
        view.check()
        view.receive(packet)
        for _ in 0..<4 { require(api.step(view, read: sample) == .status) }
        require(api.step(view, read: sample) == .finish && reads == 0)
        require(sent.allSatisfy { $0 == "status" })
    }

    static func main() throws {
        NSApplication.shared.setActivationPolicy(.prohibited)
        let args = CommandLine.arguments
        if args.count == 2 && args[1] == "--exit-observer-target" { observedChild(); return }
        if args.count == 7 {
            try observerTest()
            streamTest(args[1], args[2], args[3], args[4])
            try folderTest(args[5], args[6])
        }
        let config = try JSONSerialization.jsonObject(with: Data(readLine()!.utf8)) as! Packet
        reviewTest(config)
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
        func typeDraft(_ row: RoleRow, _ text: String) {
            hit(row.instruction)
            require(window.makeFirstResponder(row.instruction))
            guard let editor = row.instruction.currentEditor() as? NSTextView else {
                require(false, "the native role editor must be active")
                return
            }
            editor.insertText(text, replacementRange: NSRange(location: 0, length: editor.string.utf16.count))
            require(editor.string == text)
            // Do not access stringValue here. Reading the control would
            // commit the text and mask the loss seen by real operators.
        }
        let unavailable = ["status": "blocked", "machine_error_code": "WBP_LAUNCHER_OFFLINE",
                           "human_message": "Контроллер недоступен."]
        require(!view.start.isEnabled)
        refresh(unavailable)
        require(!view.start.isEnabled && view.info.stringValue == unavailable["human_message"])
        view.layoutSubtreeIfNeeded()
        require(!view.accessCaption.isHidden && view.actorCaption.isHidden && view.roleCaption.isHidden)
        require(view.list.isHidden && view.info.frame.minY > view.accessCaption.frame.maxY)
        require(view.info.frame.maxY < view.start.frame.minY && view.profileButton.title == "Не подтверждён")
        require(view.storage.isHidden)
        var storageError: Packet = unavailable
        storageError["offerFolder"] = true
        refresh(storageError)
        var chosen: ((Bool?) -> Void)?
        view.chooseStorage = { chosen = $0 }
        click(view.storage)
        view.check()
        require(chosen != nil && packets.isEmpty && !view.refresh.isEnabled && !view.start.isEnabled)
        chosen?(nil)
        require(packets.isEmpty && view.refresh.isEnabled && !view.storage.isHidden)
        click(view.storage)
        chosen?(false)
        require(packets.isEmpty && !view.start.isEnabled && view.info.stringValue.contains("папку"))
        click(view.storage)
        chosen?(true)
        require(expect("status").count == 1 && !view.start.isEnabled && view.storage.isHidden)
        view.receive(unavailable)
        require(view.storage.isHidden)
        refresh(config)
        view.layoutSubtreeIfNeeded()
        require(view.accessCaption.isHidden && !view.list.isHidden && !view.actorCaption.isHidden)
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
        typeDraft(first, "Не потеряй новый текст")
        refresh(config)
        require(first.instruction.stringValue == "Не потеряй новый текст", "active draft lost on status")
        typeDraft(first, "Новый вариант")
        select(2)
        select(0)
        require(first.instruction.stringValue == "Новый вариант", "active draft lost on mode change")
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
        var settings = config
        settings["official"] = true
        settings["desktopState"] = "update"
        refresh(settings)
        for i in [2, 1, 0] {
            select(i)
            click(view.preferences)
            _ = expect("settings")
            let helper: Packet = ["status": "ok", "opened": true, "helperMode": "settings"]
            view.receive(helper)
            require(view.start.attributedTitle.string == "Перейти в настройки", "wrong destination in API mode")
            require(view.indicatorName(active: true).isEmpty && !view.verifyingUpdate)
            require(view.preferences.isEnabled && view.profileButton.isEnabled && view.mode.isEnabled)
            click(view.start)
            _ = expect("focus")
            view.receive(helper)
            require(view.start.attributedTitle.string == "Перейти в настройки")
            refresh(settings)
            require(!view.opened && packets.isEmpty && view.verifyingUpdate)
        }
        select(2)
        require(view.verifyingUpdate && !view.ready)
        settings["desktopState"] = "ready"
        settings["revision"] = "free-role"
        settings["roles"] = config.rows("roles") + [["id": "free", "title": "Свободная"]]
        refresh(settings)
        let directDIP = view.rows[1]
        require(directDIP.choice as? String == "free", "direct DeepSeek must start free")
        require(view.rows[2].choice as? String == "developer")
        select(0)
        select(2)
        click(view.start)
        let defaults = expect("open")
        require(defaults.s("mode") == "api_only" && defaults.p("roles").s("DIP") == "free")
        require(defaults.p("roles")["Codex"] == nil && defaults.p("roles").s("Kim") == "developer")
        view.receive(["status": "ok", "opened": true, "desktopState": "running"])
        refresh(settings)
        select(0)
        require(directDIP.choice as? String == "free", "joint DeepSeek starts free alongside the orchestrator")
        choose(directDIP.roleMenu, directDIP.ids.count)
        typeDraft(directDIP, "Роль только для совместной работы")
        select(2)
        require(directDIP.choice as? String == "free" && directDIP.instruction.stringValue.isEmpty)
        choose(directDIP.roleMenu, directDIP.ids.firstIndex(of: "reviewer")!)
        refresh(settings)
        select(0)
        require(directDIP.custom && directDIP.instruction.stringValue == "Роль только для совместной работы")
        select(2)
        require(directDIP.choice as? String == "reviewer")
        choose(directDIP.roleMenu, directDIP.ids.firstIndex(of: "free")!)
        select(0)
        require(!view.rows[0].ids.contains("free"))
        let free = view.rows[1].ids.firstIndex(of: "free")!
        require(view.rows[1].roleMenu.item(at: free)?.title == "Свободная")
        choose(view.rows[1].roleMenu, free)
        refresh(settings)
        click(view.start)
        let joint = expect("open").p("roles")
        require(joint.s("Codex") == "orchestrator" && joint.s("DIP") == "free")
        view.receive(["status": "ok", "opened": true, "desktopState": "running"])
        refresh(settings)
        select(2)
        require(view.ready && view.directAPI && view.start.attributedTitle.string == "Открыть Codex Custom")
        require(view.info.stringValue.contains("Codex · Только API"))
        click(view.start)
        let direct = expect("open")
        require(direct.s("mode") == "api_only" && (direct["roles"] as! Packet)["Codex"] == nil)
        require(direct.p("roles").s("DIP") == "free")
        view.receive(["status": "ok", "opened": true, "desktopState": "running",
                      "directModel": "deepseek-flash", "answers": 1,
                      "liveMode": "api_only", "liveRoles": direct.p("roles")])
        require(view.live && view.mode.isEnabled && view.preferences.isEnabled)
        choose(directDIP.roleMenu, directDIP.ids.firstIndex(of: "reviewer")!)
        require(!view.recheck.isHidden)
        choose(directDIP.roleMenu, directDIP.ids.firstIndex(of: "free")!)
        require(view.recheck.isHidden && packets.isEmpty)
        require(view.start.attributedTitle.string == "Перейти в Codex Custom")
        require(view.info.stringValue.contains("deepseek-flash") && view.info.stringValue.contains("Ответов API"))
        require(!view.indicatorName(active: true).isEmpty)
        refresh(settings)
        view.openWorkspace()
        require(expect("workspace").s("mode") == "api_only")
        view.receive(["status": "ok", "opened": true, "helperMode": "api_only"])
        require(view.start.attributedTitle.string == "Перейти в окно API")
        require(view.indicatorName(active: true).isEmpty)
        refresh(config)
        select(0)
        click(view.start)
        _ = expect("open")
        view.receive(["status": "blocked", "machine_error_code": "WBP_CUSTOM_LAUNCH_CHANGED"])
        require(view.rows.isEmpty && !view.start.isEnabled)
        refresh(config)
        refresh(unavailable)
        require(view.rows.isEmpty && !view.start.isEnabled)
        refresh(config)
        for width in [976.0, 1400.0] {
            window.setContentSize(NSSize(width: width, height: 628))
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
        upgrade["desktopCode"] = "WBP_DESKTOP_VOLUME_REPROOF_REQUIRED"
        refresh(upgrade)
        require(view.verifyingUpdate && !view.ready && view.info.stringValue.contains("подключённом диске"))
        require(view.start.attributedTitle.string == "Проверить профиль")
        upgrade.removeValue(forKey: "desktopCode")
        refresh(upgrade)
        select(1)
        require(view.verifyingUpdate)
        select(0)
        let dip = view.rows[1]
        choose(dip.roleMenu, dip.ids.count)
        typeDraft(dip, "До проверки версии")
        require(view.editingInstruction)
        require(ExitReview().step(view, read: { "old" }) == .finish)
        host.applicationDidBecomeActive(Notification(name: NSApplication.didBecomeActiveNotification))
        require(packets.isEmpty && view.editingInstruction, "activation interrupted a draft")
        click(view.start)
        let proof = expect("verify_update")
        require(proof.s("version") == "26.1.40" && proof.s("revision") == config.s("revision"))
        require(proof.count == 3 && !view.start.isEnabled && !view.opened)
        view.receive(["status": "blocked", "machine_error_code": "WBP_DESKTOP_UPDATE_BLOCKED",
                      "human_message": "Запуск остановлен."])
        require(!view.ready && !view.opened && packets.isEmpty && view.info.stringValue == "Запуск остановлен.")
        require(!view.start.isEnabled && view.refresh.isEnabled, "a failed reproof needs a fresh status")
        view.launch()
        require(packets.isEmpty && dip.instruction.stringValue == "До проверки версии")
        click(view.refresh)
        _ = expect("status")
        view.explainWait()
        require(view.info.stringValue.contains("macOS"))
        view.receive(upgrade)
        require(view.rows[1] === dip && dip.custom)
        typeDraft(dip, "Новая роль при обновлении")
        click(view.start)
        _ = expect("verify_update")
        upgrade["desktopState"] = "ready"
        view.receive(upgrade)
        require(packets.isEmpty && !view.opened && view.ready && view.info.stringValue.contains("проверена"))
        require(view.start.attributedTitle.string == "Открыть Codex Custom")
        require(dip.instruction.stringValue == "Новая роль при обновлении", "active draft lost on update")
        typeDraft(dip, "Активная роль при запуске")
        require(ExitReview().step(view, read: { "old" }) == .wait, "exit check interrupted typing")
        click(view.start)
        require(expect("open").p("roles").p("DIP").s("custom") == "Активная роль при запуске")
        upgrade["desktopState"] = "running"
        upgrade["opened"] = true
        upgrade["liveMode"] = view.selectedMode
        var liveRoles = Packet()
        for row in view.activeRows { liveRoles[row.alias] = row.custom ? "custom" : row.choice }
        upgrade["liveRoles"] = liveRoles
        view.receive(upgrade)
        layout()
        require(view.live && view.preferences.isEnabled && view.mode.isEnabled && view.info.stringValue.contains("ожидают"))
        require(view.recheck.isHidden && view.profileButton.isEnabled && !view.refreshOnActivation)
        for row in view.activeRows { hit(row.roleMenu) }
        for index in [1,2] {
            select(index)
            require(view.live && !view.recheck.isHidden && view.recheck.title == "Вернуть")
            require(view.info.stringValue.contains("следующего запуска") && packets.isEmpty)
            click(view.recheck)
            require(view.mode.selectedSegment == 0 && view.recheck.isHidden && packets.isEmpty)
        }
        click(view.profileButton)
        require(expect("settings").s("pane") == "profiles")
        let viewer: Packet = ["status": "ok", "opened": true, "inspectSettings": true, "helperMode": "settings"]
        view.receive(viewer)
        require(view.live && view.start.attributedTitle.string == "Перейти в Codex Custom")
        click(view.preferences)
        _ = expect("settings")
        view.receive(viewer)
        var viewing = upgrade
        viewing["inspectSettings"] = true
        viewing["helperMode"] = "settings"
        refresh(viewing)
        require(view.live && !view.indicatorName(active: true).isEmpty)
        choose(dip.roleMenu, dip.ids.firstIndex(of: "tester")!)
        let primary = view.rows[0]
        choose(primary.roleMenu, primary.ids.firstIndex(of: "reviewer")!)
        require(!view.recheck.isHidden && view.recheck.title == "Применить")
        click(view.recheck)
        let apply = expect("apply_roles")
        require(apply.s("revision") == upgrade.s("revision") && apply.s("mode") == "chatgpt_plus_api")
        require(apply.p("roles").s("DIP") == "tester" && apply.p("roles").s(primary.alias) == "reviewer")
        view.receive(["status":"blocked", "machine_error_code":"WBP_DESKTOP_BUSY", "human_message":"Занято"])
        layout()
        require(view.live && view.info.stringValue == "Занято" && view.recheck.isEnabled)
        click(view.recheck)
        _ = expect("apply_roles")
        upgrade["liveRoles"] = apply.p("roles")
        view.receive(upgrade)
        layout()
        require(view.live && view.recheck.isHidden && view.info.stringValue.contains("применены"))
        refresh(upgrade)
        require(view.live && !view.snapshot.b("inspectSettings") && view.recheck.isHidden)
        require(view.indicatorName(active: false).isEmpty)
        require(view.indicatorName(active: true) == "WBP · " + view.profile.stringValue)
        require(view.start.attributedTitle.string == "Перейти в Codex Custom")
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
        require(!view.preferences.isEnabled && !view.profileButton.isEnabled && !view.mode.isEnabled)
        require(view.indicatorName(active: true).isEmpty)
        upgrade["desktopState"] = "unknown"
        upgrade["opened"] = false
        refresh(upgrade)
        require(!view.start.isEnabled && view.indicatorName(active: true).isEmpty)
        view.launch()
        require(!window.isVisible && packets.isEmpty)
        var cli = upgrade
        var team = cli.rows("actors")
        team[2]["transport"] = "cli"
        cli["actors"] = team
        cli["revision"] = "with-cli"
        cli["desktopTeamSupported"] = false
        cli["desktopState"] = "update"
        refresh(cli)
        require(view.verifyingUpdate && view.start.isEnabled)
        click(view.start)
        _ = expect("verify_update")
        cli["desktopState"] = "ready"
        view.receive(cli)
        require(!view.ready && !view.start.isEnabled, "Codex cannot start with a CLI teammate")
        require(view.info.stringValue.contains("CLI") && view.info.stringValue.contains("API"))
        require(!view.info.stringValue.contains("Можно открыть") && view.checked.isHidden)
        view.launch()
        require(packets.isEmpty && view.preferences.isEnabled)
        for i in [1, 2] {
            select(i)
            require(view.ready && view.start.isEnabled)
            click(view.start)
            let request = expect("open")
            require(request.s("mode") == view.modes[i])
            let roles = request["roles"] as! Packet
            require(roles.count == (i == 1 ? 1 : 3) && (roles["Kim"] != nil) == (i == 2))
            view.receive(["status": "blocked", "machine_error_code": "WBP_TEST_STOP"])
            refresh(cli)
        }
        select(0)
        require(view.info.stringValue.contains("CLI") && !view.start.isEnabled)
        cli["desktopState"] = "blocked"
        refresh(cli)
        require(view.info.stringValue == "Сменился процесс." && !view.start.isEnabled)
        cli["actors"] = [team[0], team[2]]
        cli["revision"] = "only-cli"
        cli["desktopState"] = "ready"
        refresh(cli)
        require(!view.start.isEnabled && view.info.stringValue.contains("CLI"))
        select(2)
        require(view.ready && view.info.stringValue.contains("CLI") && !view.info.stringValue.contains("API"))
        require(view.start.attributedTitle.string == "Открыть окно агентов")
        select(0)
        upgrade["desktopState"] = "ready"
        refresh(upgrade)
        require(view.ready && view.start.isEnabled)
        let graph = view.monitor
        require(graph.plot.samples.count == 192)
        require(graph.plot.values == ["2 019", "99,3", "307"])
        for i in 0..<4 {
            hit(graph.periods)
            graph.periods.selectedSegment = i
            require(graph.periods.sendAction(graph.periods.action!, to: graph.periods.target))
            require(graph.plot.samples.count == [24,48,96,192][i])
        }
        click(graph.expand)
        require(view.full && view.start.isHidden && !graph.isHidden)
        click(view.toggle)
        click(view.toggle)
        require(view.compact && graph.isHidden)
        window.setContentSize(NSSize(width:465,height:628))
        click(view.compactRefresh)
        _ = expect("status")
        view.receive(upgrade)
        for row in view.rows { hit(row.roleMenu) }
        click(view.toggle)
        window.setContentSize(NSSize(width:976,height:628))
        click(view.profileButton)
        let settingsRequest = expect("settings")
        require(settingsRequest.s("pane") == "profiles" && settingsRequest.n("graph") == 31)
        view.receive(["status":"ok","helperMode":"settings","opened":true])
        var returning = upgrade
        returning["graph"] = 0
        refresh(returning)
        require(graph.plot.options == GraphOptions(0))
        require(!graph.detail.stringValue.contains("μ"))
        layout()
        require(graph.state.frame.width >= graph.state.intrinsicContentSize.width + 6)
        require(graph.refresh.frame.maxX < graph.periods.frame.minX)
        require(!view.compact && !view.full && view.ready && packets.isEmpty)
        hit(graph.diagnostics)
        var preview = upgrade
        preview.removeValue(forKey: "revision")
        preview["canRestore"] = true
        let interrupted: Packet = ["status": "blocked", "machine_error_code": "WBP_LAUNCHER_PROFILE",
                                   "preview": preview, "human_message": "Предыдущий сеанс API"]
        refresh(interrupted)
        require(!view.start.isEnabled && !view.ready && view.mode.isEnabled && view.preferences.isEnabled)
        for size in [NSSize(width:976,height:560), NSSize(width:1180,height:620), NSSize(width:1400,height:790)] {
            window.setContentSize(size)
            for control in [view.recheck, view.preferences, view.profileButton, view.toggle, view.refresh] { hit(control) }
            require(view.info.frame.maxX < view.recheck.frame.minX)
            require(view.recheck.frame.maxY < view.start.frame.minY)
            require(view.brand.frame.maxX < view.profileButton.frame.minX)
            require(view.mode.frame.maxY < view.actorCaption.frame.minY)
            require(view.list.frame.maxY < view.recheck.frame.minY)
            require(view.start.frame.height == 38 && view.profileButton.frame.height == 32)
            for row in view.rows { hit(row.roleMenu) }
        }
        select(2)
        view.launch()
        view.openWorkspace()
        require(packets.isEmpty)
        click(view.preferences)
        _ = expect("settings")
        view.receive(["status":"ok","helperMode":"settings","opened":true])
        require(view.start.isEnabled && view.start.attributedTitle.string == "Перейти в настройки")
        refresh(interrupted)
        view.confirmRestore = { $0(false) }
        click(view.recheck)
        require(packets.isEmpty)
        view.confirmRestore = { $0(true) }
        click(view.recheck)
        require(expect("restore_profile").count == 1)
        view.receive(["status":"ok","restored":true])
        _ = expect("status")
        view.receive(upgrade)
        require(view.ready && view.start.isEnabled && packets.isEmpty)
        host.applicationDidBecomeActive(Notification(name: NSApplication.didBecomeActiveNotification))
        require(packets.isEmpty && view.start.isEnabled && view.mode.isEnabled,
                "a fresh status must not consume the first click after switching apps")
        click(view.refresh)
        _ = expect("status")
        view.receive(upgrade)
        require(view.ready && view.start.isEnabled)
        let evidence: Packet = ["targets": hits, "controls": ids.sorted(), "launches": launches,
                                "defaultStart": defaultStart, "visible": window.isVisible]
        FileHandle.standardOutput.write(try JSONSerialization.data(withJSONObject: evidence))
    }
}
