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
    static func graphData(_ period: Int, last: [Int] = [3, 2, 1, 1200], shift: Int = 0) -> Packet {
        let hours = [6, 12, 24, 48][period], step = [2, 5, 10, 15][period]
        let count = hours * 60 / step, end = 1_800_000_000 + shift * step * 60
        let bins = (0..<count).map { i -> [Int] in
            let start = end - (count - 1 - i) * step * 60
            return [start] + (i == count - 1 ? last : [0, 0, 0, 0])
        }
        let outcome = last[1] > 0 ? "error" : last[0] > 0 ? "ok" : last[2] > 0 ? "cancel" : ""
        return ["hours": hours, "step": step, "asOf": end + 34, "revision": 1,
                "active": 0, "waitingMs": 0, "available": true, "bins": bins,
                "lastAt": outcome.isEmpty ? 0 : end + 10, "lastState": outcome]
    }

    static func checkGraph(_ view: BoarPanel) {
        let graph = view.monitor, plot = graph.plot, request = view.metricRequest!
        let state = graph.state.stringValue, row = view.rows[0]
        var data = graphData(3)
        require(plot.total == 5 && plot.errors == 2 && plot.cancelled == 1)
        require(plot.values == ["5", "60,0", "400"] && graph.activity.stringValue.contains("Ошибка API"))
        require(plot.samples[0].ms == nil && plot.samples.last?.ms == 400)
        plot.select(191)
        plot.pinned = true
        let selection = graph.detail.stringValue
        require(selection.contains("Успехов 3 · Ошибок 2 · Отмен 1 · 400 мс"))
        data["asOf"] = data.n("asOf") + 1
        require(!plot.applyMetrics(data), "idle poll requested a view update")
        require(plot.selected == 191, "idle poll disturbed the selection")
        data["active"] = 1
        data["waitingMs"] = 2300
        view.receiveMetrics(["status": "ok", "metrics": data], for: request)
        require(graph.activity.stringValue == "В работе · 1 · 2,3 с")
        require(plot.pinned && graph.detail.stringValue == selection && plot.total == 5)
        require(graph.state.stringValue == state && view.ready && view.start.isEnabled &&
                view.waiting.isEmpty && view.rows[0] === row)
        data["persistent"] = false
        graph.applyMetrics(data)
        require(graph.activity.stringValue.contains("Только в памяти"))
        view.receiveMetrics(["status": "blocked"], for: request)
        require(plot.stale && plot.active == 0 && plot.total == 5 && graph.activity.stringValue.contains("Данные на"))
        require(graph.activity.stringValue.contains("Только в памяти"))
        require(plot.pinned && graph.detail.stringValue == selection)
        var shifted = graphData(3, last: [1, 0, 0, 2000], shift: 1)
        var bins = shifted["bins"] as! [[Int]]
        bins[190] = (data["bins"] as! [[Int]])[191]
        shifted["bins"] = bins
        graph.applyMetrics(shifted)
        require(!plot.stale && plot.pinned && plot.selected == 190 && graph.detail.stringValue == selection)
        require(plot.values == ["6", "66,7", "800"] && plot.unit == "с")
        bins[0][1] = -1
        shifted["bins"] = bins
        graph.applyMetrics(shifted)
        require(plot.stale && plot.values == ["6", "66,7", "800"], "malformed history replaced the last snapshot")
        graph.applyMetrics(graphData(3, last: [0, 4, 0, 0]))
        require(plot.values == ["4", "0,0", "—"] && plot.avg == nil && plot.samples.last?.ms == nil)
        graph.applyMetrics(graphData(3, last: [0, 0, 3, 0]))
        require(plot.values == ["0", "—", "—"] && plot.cancelled == 3)
        graph.applyMetrics(graphData(3, last: [0, 0, 0, 0]))
        require(plot.values == ["0", "—", "—"] && plot.emptyText.contains("не было") && plot.statusText.isEmpty)
        graph.applyMetrics(["directCodex": true])
        require(plot.samples.isEmpty && plot.emptyText == "Запросы этой модели идут напрямую через Codex")
        graph.applyMetrics(["available": false])
        require(plot.values == ["—", "—", "—"] && plot.emptyText.contains("недоступна"))
        graph.applyMetrics(data)
        graph.clearMetrics()
        require(plot.samples.isEmpty && plot.selected == nil && !plot.pinned && graph.activity.stringValue.isEmpty)
    }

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
        let switching = ControllerPipe(URL(fileURLWithPath: executable + ".switch"))
        var changed = [Packet]()
        for action in ["status", "profile_switch", "status"] {
            switching.send(["action": action]) { packet in changed.append(packet) }
        }
        let switchedBy = Date().addingTimeInterval(6)
        while changed.count < 3 && Date() < switchedBy {
            RunLoop.main.run(until: Date().addingTimeInterval(0.01))
        }
        require(changed.count == 3 && changed[1].s("changeProfile") == "profile_switch")
        require(changed[0].n("worker") > 1 && changed[2].n("worker") > 1 &&
                changed[0].n("worker") != changed[2].n("worker"), "profile needs a new controller")
        require(UUID(uuidString: changed[0].s("window")) != nil && changed[0].s("window") == changed[2].s("window"))
        // The fixture pauses for 600 ms at storage. Only one peer advances
        // to profile. A timeout before that message must not offer a folder.
        for stage in ["storage", "profile"] {
            let url = URL(fileURLWithPath: late).appendingPathExtension(stage)
            let stalled = ControllerPipe(url, checkMilliseconds: 2000)
            var events = [String](), refused = [Packet]()
            let limit = Date().addingTimeInterval(5)
            for action in ["status", "open"] {
                stalled.send(["action": action], progress: { events.append($0) }) { refused.append($0) }
            }
            while refused.count < 2 && Date() < limit {
                RunLoop.main.run(until: Date().addingTimeInterval(0.01))
            }
            let profile = stage == "profile"
            let expected = ["settings", "storage"] + (profile ? ["profile"] : [])
            require(events == expected, "expected stall at \(stage), observed \(events)")
            require(refused.count == 2 && refused.allSatisfy {
                $0.s("status") == "blocked" && $0.s("machine_error_code") == "WBP_LAUNCHER_OFFLINE"
            }, "no replay on \(stage) timeout")
            require(refused[0].s("human_message").contains(profile ? "профил" : "Диск"), "wrong stage \(stage)")
            require(refused[0].b("offerFolder") == profile && !refused[1].b("offerFolder"),
                    "offer a folder only when checking the profile, observed \(events)")
            var recovered = ""
            stalled.send(["action": "status"]) { packet in recovered = packet.s("marker") }
            let retryLimit = Date().addingTimeInterval(2)
            while recovered.isEmpty && Date() < retryLimit {
                RunLoop.main.run(until: Date().addingTimeInterval(0.01))
            }
            require(recovered == "recovered", "next check failed after a stall at \(stage)")
        }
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
        for (sample, code) in [(".setup","WBP_SETUP_PROFILE_REQUIRED"), (".partial","WBP_LAUNCHER_OFFLINE"),
                               (".missing","WBP_SETUP_RUNTIME")] {
            let item = check(ControllerPipe(URL(fileURLWithPath: executable + sample)))
            require(item.s("status") == "blocked" && item.s("machine_error_code") == code)
        }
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
            let pid = child.processIdentifier
            let packet: Packet = ["status": "ok", "machine_error_code": "OK", "opened": true,
                                  "desktopState": "running", "desktopPid": pid]
            var binding = FocusBinding()
            require(binding.confirm("focus", packet, parent: getpid()) == nil)
            require(binding.confirm("status", packet, parent: getpid()) == nil)
            require(binding.confirm("open", packet, parent: getpid() + 1) == nil)
            guard let proof = binding.confirm("open", packet, parent: getpid()) else {
                fatalError("Missing verified test process")
            }
            require(proof.current && proof.pid == pid)
            let different = CustomProcess(pid: pid, parent: getpid(), startSeconds: proof.startSeconds,
                                          startMicros: proof.startMicros ^ 1)
            require(!different.current)
            require(binding.confirm("focus", packet, parent: getpid() + 1) == nil)
            for field in ["status", "opened", "machine_error_code", "desktopPid", "desktopState"] {
                var invalid = packet
                invalid.removeValue(forKey: field)
                require(binding.confirm("focus", invalid, parent: getpid()) == nil)
            }
            require(binding.confirm("focus", packet, parent: getpid()) == proof)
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
            require(!proof.current && binding.confirm("focus", packet, parent: getpid()) == nil)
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

    static func checkGraphPipe(_ path: String) throws {
        let endpoint = URL(fileURLWithPath: path)
        let host = StartApplication(endpoint), pipe = ControllerPipe(endpoint)
        let panel = host.area, chart = panel.monitor, window = host.window
        window.contentView = panel
        func read(_ request: Packet) -> Packet {
            var response: Packet?
            pipe.send(request) { response = $0 }
            let deadline = Date().addingTimeInterval(10)
            while response == nil && Date() < deadline {
                RunLoop.main.run(until: Date().addingTimeInterval(0.01))
            }
            require(response?.s("status") == "ok", "missing controller reply")
            return response!
        }
        panel.deliver = { request in panel.receive(read(request)) }
        chart.refresh.performClick(nil)
        panel.layoutSubtreeIfNeeded()
        func poll() {
            guard let packet = panel.metricRequest else { require(false, "missing metrics request"); return }
            panel.receiveMetrics(read(packet), for: packet)
            require(panel.waiting.isEmpty && panel.preferences.isEnabled && panel.start.isEnabled)
        }
        require(chart.plot.emptyText == "Загрузка статистики…")
        poll()
        require(chart.plot.total == 0 && chart.plot.active == 1 && chart.activity.stringValue.contains("В работе"))
        for index in 0..<4 {
            chart.periods.selectedSegment = index
            require(chart.periods.sendAction(chart.periods.action!, to: chart.periods.target))
            poll()
            require(chart.plot.active == 0 && chart.plot.errors == 2 && chart.plot.avg == 400)
            require(chart.plot.values == ["5", "60,0", "400"])
            require(chart.plot.samples.count == [180, 144, 144, 192][index])
        }
        for width in [976, 1180] {
            window.setContentSize(NSSize(width: width, height: width == 976 ? 560 : 620))
            panel.layoutSubtreeIfNeeded()
            guard let image = panel.bitmapImageRepForCachingDisplay(in: panel.bounds) else {
                require(false, "cannot render native graph"); return
            }
            panel.cacheDisplay(in: panel.bounds, to: image)
            let png = image.representation(using: .png, properties: [:])!
            require(!window.isVisible && png.count > 1000)
            chart.plot.select(chart.plot.samples.count - 1)
            require(chart.detail.stringValue.contains("Ошибок") && chart.detail.stringValue.contains("мс"))
            panel.cacheDisplay(in: panel.bounds, to: image)
            require(image.representation(using: .png, properties: [:]) != png)
            chart.plot.reset()
        }
        panel.deliver = { _ in }
    }

    static func checkSetup(_ path: String, lifecycle: Bool = false) {
        let host = StartApplication(URL(fileURLWithPath: path))
        let window = host.window, panel = host.area
        // AppKit may order a sheet's parent. Keep this synthetic host invisible.
        window.alphaValue = 0
        window.setFrameOrigin(NSPoint(x: -20000, y: -20000))
        defer { window.orderOut(nil) }
        window.contentView = panel
        var sent = [Packet]()
        panel.deliver = { sent.append($0) }
        func wait(_ name: String, _ matches: () -> Bool) {
            let end = Date().addingTimeInterval(6)
            while Date() < end && !matches() {
                RunLoop.main.run(until: Date().addingTimeInterval(0.01))
            }
            require(matches(), name)
        }
        func descendants(_ view: NSView) -> [NSView] {
            [view] + view.subviews.flatMap { descendants($0) }
        }
        func elements() -> [NSView] {
            guard let sheet = window.attachedSheet, let content = sheet.contentView else { return [] }
            return descendants(content)
        }
        func button(_ name: String) -> NSButton? {
            elements().compactMap { $0 as? NSButton }.first { $0.title == name && $0.isEnabled }
        }
        if !lifecycle {
            var pages = [URL]()
            panel.openDownloadPage = { pages.append($0); return true }
            panel.check()
            require(sent.removeFirst().s("action") == "status")
            panel.receive(["status":"blocked", "machine_error_code":"WBP_SETUP_CLIENT_MISSING",
                           "human_message":"Для этой установки нужен Codex."])
            panel.monitor.diagnostics.performClick(nil)
            wait("download action in Diagnostics") { button("Сайт загрузки OpenAI") != nil }
            require(pages.isEmpty && sent.isEmpty)
            button("Сайт загрузки OpenAI")!.performClick(nil)
            wait("public page requested") { pages.count == 1 && window.attachedSheet == nil }
            require(pages[0].absoluteString == "https://chatgpt.com/download/" && sent.isEmpty)
        }
        if lifecycle {
            panel.deliver = { request in
                let action = request.s("action")
                require(["status","api_consent","profile_logout","profile_renew","profile_remove"].contains(action),
                        "Unexpected desktop or provider request")
                sent.append(request)
                host.channel.send(request) { packet in
                    panel.receive(packet)
                    panel.layoutSubtreeIfNeeded()
                }
            }
            func click(_ title: String) {
                wait(title) { button(title) != nil }
                button(title)?.performClick(nil)
            }
            func settled(_ step: String, _ match: () -> Bool) {
                wait(step) { panel.waiting.isEmpty && window.attachedSheet == nil && panel.start.isEnabled && match() }
                require(!panel.opened && window.alphaValue == 0 && NSApp.activationPolicy() == .prohibited)
            }
            func ready(_ external: Bool) {
                settled("verified login") {
                    panel.snapshot.s("desktopState") == "ready" && panel.snapshot.b("externalConsent") == external
                }
                require(panel.snapshot.s("draftScope").count == 64, "verified profile needs a per-window draft scope")
            }
            func offline() {
                settled("signed out") { panel.snapshot.s("accountState") == "out" }
                require(panel.snapshot["draftScope"] == nil && panel.snapshot["roles"] == nil)
                require(!panel.mode.isEnabled && !panel.preferences.isEnabled && panel.profileButton.isEnabled)
                require(panel.rows.isEmpty && panel.metricRequest == nil)
            }
            func logout(_ cancel: Bool = false) {
                panel.profileButton.performClick(nil)
                click("Выйти из аккаунта…")
                wait("exit approval") { button("Выйти из аккаунта") != nil }
                require(button("Выйти из аккаунта")?.keyEquivalent == "")
                click(cancel ? "Отмена" : "Выйти из аккаунта")
            }
            panel.check()
            settled("new installation") { panel.start.title == "Войти в отдельный профиль" }
            panel.start.performClick(nil)
            click("Получить код")
            click("Сохранить профиль")
            ready(false)
            panel.profileButton.performClick(nil)
            click("Разрешить API")
            ready(true)
            logout(true)
            ready(true)
            logout()
            offline()
            panel.start.performClick(nil)
            click("Получить код")
            click("Сохранить профиль")
            ready(false)
            logout()
            offline()
            for cancel in [true, false] {
                panel.profileButton.performClick(nil)
                click("Удалить локальный профиль…")
                wait("removal approval") { button("Удалить локальный профиль") != nil }
                require(button("Удалить локальный профиль")?.keyEquivalent == "")
                click(cancel ? "Отмена" : "Удалить локальный профиль")
                if cancel { offline() }
            }
            settled("first screen after deletion") { panel.start.title == "Войти в отдельный профиль" }
            require(sent.map { $0.s("action") }.filter { $0 != "status" } ==
                    ["api_consent","profile_logout","profile_logout","profile_renew","profile_logout",
                     "profile_remove","profile_remove"])
            return
        }
        panel.check()
        require(sent.removeFirst().s("action") == "status")
        for cancel in [true, false] {
            panel.receive(["status":"blocked","machine_error_code":"WBP_SETUP_PROFILE_REQUIRED",
                           "human_message":"Для этой установки нужен отдельный профиль."])
            panel.layoutSubtreeIfNeeded()
            panel.start.performClick(nil)
            wait("name sheet") { button("Получить код") != nil }
            guard let label = elements().compactMap({ $0 as? NSTextField }).first(where: { $0.isEditable }) else {
                require(false, "missing profile name"); return
            }
            label.stringValue = "Native Fixture"
            button("Получить код")?.performClick(nil)
            wait("clickable verification URL") { button("https://auth.openai.com/codex/device") != nil }
            guard let device = elements().compactMap({ $0 as? DeviceLoginView }).first else {
                require(false, "missing device login"); return
            }
            require(device.link === button("https://auth.openai.com/codex/device") && device.code.isSelectable)
            require(device.code.stringValue.contains("MOCK-1234") && device.link.accessibilityRole() == .link)
            require(device.copyLink.isHiddenOrHasHiddenAncestor && device.ordinaryBrowser.isHiddenOrHasHiddenAncestor && sent.isEmpty)
            var clicks = 0
            device.startSession = { session in
                clicks += 1
                require(session.prefersEphemeralWebBrowserSession && session.presentationContextProvider === device)
                require(device.presentationAnchor(for: session) === window.attachedSheet)
                return clicks == 2
            }
            device.link.performClick(nil)
            require(clicks == 1 && !device.copyLink.isHiddenOrHasHiddenAncestor && device.link.isEnabled)
            var destinations = [URL]()
            device.openInBrowser = { url in destinations.append(url); return true }
            device.ordinaryBrowser.performClick(nil)
            require(destinations.map(\.absoluteString) == ["https://auth.openai.com/codex/device"] && sent.isEmpty)
            device.link.performClick(nil)
            require(clicks == 2 && device.copyLink.isHiddenOrHasHiddenAncestor && !device.link.isEnabled && sent.isEmpty)
            device.link.performClick(nil)
            require(clicks == 2)
            require(FileManager.default.createFile(atPath: path + ".clicked", contents: nil))
            wait("review after device event") { button("Сохранить профиль") != nil }
            require(device.isHidden && device.code.stringValue.isEmpty && !device.link.isEnabled)
            device.startSession = { _ in require(false, "stale login link"); return false }
            require(sent.isEmpty && !panel.start.isEnabled, "no implicit open")
            let fields = elements().compactMap { $0 as? NSTextField }.map { $0.stringValue }.joined()
            require(fields.contains("Native Fixture") && fields.contains("plus") && fields.contains("a41f67"))
            require(!fields.contains("MOCK-1234") && !fields.contains("sample@example.org"))
            require(button("Разрешить внешние API в этом профиле")?.state == .off)
            button(cancel ? "Отмена" : "Сохранить профиль")?.performClick(nil)
            wait("recheck without a launch") { sent.count == 1 }
            require(sent.removeFirst().s("action") == "status", "only refresh after sheet")
            require(window.alphaValue == 0 && NSApp.activationPolicy() == .prohibited)
        }
        var fixture: Packet = [
            "status":"ok", "machine_error_code":"OK", "revision":"closed", "profile":"Native Fixture",
            "plan":"plus", "primaryReady":true, "official":true, "desktopState":"ready",
            "actors":[["alias":"Codex", "primary":true, "provider":"chatgpt"]],
            "roles":[["id":"orchestrator", "title":"Оркестратор"]], "externalConsent":false
        ]
        panel.receive(fixture)
        panel.mode.selectedSegment = 2
        require(panel.mode.sendAction(panel.mode.action!, to: panel.mode.target))
        wait("first API consent can be cancelled") { button("Отмена") != nil }
        button("Отмена")!.performClick(nil)
        wait("consent closed") { window.attachedSheet == nil }
        require(sent.isEmpty && panel.selectedMode == "chatgpt_only")
        let consentSelection = String(repeating: "a", count: 64)
        // A delayed reply for a different selection must never open Settings.
        for (enable, sameSelection) in [(true, false), (false, true), (true, true), (false, true)] {
            panel.layoutSubtreeIfNeeded()
            require(panel.selectedMode == "chatgpt_only" && panel.start.isEnabled)
            require(panel.mode.isEnabled(forSegment: 0) && panel.mode.isEnabled(forSegment: 2))
            if enable {
                panel.mode.selectedSegment = 0
                require(panel.mode.sendAction(panel.mode.action!, to: panel.mode.target))
                require(panel.selectedMode == "chatgpt_only" && sent.isEmpty)
            } else {
                panel.profileButton.performClick(nil)
            }
            let title = enable ? "Разрешить API" : "Отключить API"
            wait(title) { button(title) != nil }
            button(title)?.performClick(nil)
            wait("consent update") { sent.count == 1 }
            let request = sent.removeFirst()
            require(request.s("action") == "api_consent" && request.b("enabled") == enable)
            require(request.s("revision") == fixture.s("revision"))
            panel.receive(["status":"ok", "machine_error_code":"OK", "consentSaved":true, "selection":consentSelection])
            require(sent.removeFirst().s("action") == "status")
            fixture["externalConsent"] = enable
            fixture["revision"] = enable ? "opened" : "revoked"
            fixture["selection"] = sameSelection ? consentSelection : String(repeating: "b", count: 64)
            panel.receive(fixture)
            if enable && sameSelection {
                require(sent.count == 1 && sent[0].s("action") == "settings" && sent[0].s("pane") == "providers",
                        "first API setup must continue to its verified Providers pane")
                sent.removeAll()
                panel.receive(["status":"ok", "machine_error_code":"OK", "opened":true, "helperMode":"settings"])
                panel.check()
                require(sent.removeFirst().s("action") == "status")
                panel.receive(fixture)
                require(!panel.opened && panel.start.isEnabled)
            } else {
                require(sent.isEmpty, "no settings and no chat after a different profile or revocation")
            }
        }
        // The menu exposes only ordinal, local label and plan. A profile change
        // closes the controller first, then refreshes without launching a chat.
        fixture["selection"] = "first-selection"
        fixture["personalIndex"] = 0
        fixture["canAddPersonal"] = true
        fixture["personalChoices"] = [["label":"Native Fixture", "plan":"plus"]]
        panel.check()
        require(sent.removeFirst().s("action") == "status")
        panel.receive(fixture)
        func profiles() {
            panel.layoutSubtreeIfNeeded()
            panel.profileButton.performClick(nil)
            wait("profile management") { button("Профили…") != nil }
            button("Профили…")?.performClick(nil)
            wait("profiles sheet") { button("Добавить профиль") != nil }
        }
        profiles()
        require(button("Переключить") == nil)
        button("Отмена")?.performClick(nil)
        wait("no selection") { window.attachedSheet == nil }
        require(sent.isEmpty)
        profiles()
        button("Добавить профиль")?.performClick(nil)
        wait("adding") { sent.count == 1 }
        let add = sent.removeFirst()
        require(add.s("action") == "profile_add" && add.s("selection") == "first-selection")
        var asked = false
        panel.addProfile = { selection, done in
            require(selection == "first-selection" && panel.metricRequest == nil)
            asked = true
            done(nil)
        }
        panel.receive(["status":"ok","machine_error_code":"OK","changeProfile":"profile_add"])
        require(asked && sent.removeFirst().s("action") == "status")
        fixture["personalChoices"] = [["label":"Native Fixture", "plan":"plus"],
                                       ["label":"Native Fixture", "plan":"free"]]
        fixture["personalIndex"] = 1
        fixture["selection"] = "next-selection"
        fixture["revision"] = "other"
        fixture["plan"] = "free"
        panel.receive(fixture)
        require(panel.profileButton.title.contains("№2"))
        profiles()
        let picker = elements().compactMap { $0 as? NSPopUpButton }.first
        require(picker?.selectedItem?.tag == 0 && picker?.title.contains("№1") == true)
        button("Переключить")?.performClick(nil)
        wait("switch") { sent.count == 1 }
        let change = sent.removeFirst()
        require(change.s("action") == "profile_switch" && change["position"] as? Int == 0)
        require(change.s("selection") == "next-selection" && change.s("revision") == "other")
        panel.receive(["status":"ok","machine_error_code":"OK","changeProfile":"profile_switch"])
        require(sent.removeFirst().s("action") == "status" && panel.metricRequest == nil)
        fixture["personalIndex"] = 0
        fixture["selection"] = "returned-selection"
        fixture["revision"] = "returned"
        fixture["plan"] = "plus"
        panel.receive(fixture)
        require(panel.profileButton.title.contains("№1") && panel.selectedMode == "chatgpt_only")
        require(sent.isEmpty && !window.isKeyWindow)
    }

    static func checkProfileGraph(_ status: Packet) {
        let panel = BoarPanel(frame: NSRect(x: 0, y: 0, width: 1180, height: 620))
        var sent = [Packet]()
        panel.deliver = { sent.append($0) }
        panel.check()
        require(sent.removeFirst().s("action") == "status")
        panel.receive(status)
        let graph = panel.monitor
        graph.apply(GraphOptions(0))
        graph.optionsChanged()
        let previous = panel.metricRequest!
        let data: Packet = ["status": "ok", "metrics": graphData(0)]
        panel.receiveMetrics(data, for: previous)
        require(previous.n("hours") == 6 && graph.plot.total == 5)
        panel.send(["action": "profile_switch", "selection": "first", "revision": status.s("revision"), "position": 1])
        require(sent.removeFirst().s("action") == "profile_switch")
        panel.receive(["status": "ok", "machine_error_code": "OK", "changeProfile": "profile_switch"])
        require(sent.removeFirst().s("action") == "status" && panel.metricRequest == nil)
        require(graph.plot.samples.isEmpty && graph.plot.options == GraphOptions(), "old profile chart retained")
        var next = status
        next["revision"] = "second-profile"
        panel.receive(next)
        panel.receiveMetrics(data, for: previous)
        require(graph.plot.samples.isEmpty && graph.periods.selectedSegment == 3 && panel.metricRequest?.n("hours") == 48)
        panel.settings()
        require(sent.count == 1 && sent[0].s("action") == "settings")
        require((sent[0]["graph"] as? Int ?? 31) == graph.plot.options.bits)
    }

    static func checkRolePresets(_ status: Packet) {
        let suite = "wbp.tests.roles." + UUID().uuidString
        let store = UserDefaults(suiteName: suite)!
        defer { store.removePersistentDomain(forName: suite) }
        var fixture = status
        var actors = status.rows("actors")
        actors[2]["provider"] = "vercel"
        actors[2]["model"] = "moonshotai/kimi-k2.6"
        fixture["actors"] = actors
        let scope = String(repeating: "b", count: 64)
        func reopen(_ tag: String = scope) -> BoarPanel {
            let panel = BoarPanel(frame: NSRect(x: 0, y: 0, width: 1180, height: 620))
            panel.presetDefaults = UserDefaults(suiteName: suite)!
            var data = fixture
            data["revision"] = UUID().uuidString
            data["draftScope"] = UUID().uuidString.replacingOccurrences(of: "-", with: "").lowercased()
                + String(repeating: "0", count: 32)
            data["presetScope"] = tag
            panel.deliver = { require($0.s("action") == "status", "automatic action on restore") }
            panel.check()
            panel.receive(data)
            return panel
        }
        func pick(_ row: RoleRow, _ id: String) {
            let menu = row.roleMenu
            menu.selectItem(at: id == "custom" ? row.ids.count : row.ids.firstIndex(of: id)!)
            require(menu.sendAction(menu.action!, to: menu.target))
        }
        func mode(_ panel: BoarPanel, _ n: Int) {
            panel.mode.selectedSegment = n
            require(panel.mode.sendAction(panel.mode.action!, to: panel.mode.target))
        }
        let first = reopen()
        pick(first.rows[0], "planner")
        pick(first.rows[1], "")
        pick(first.rows[2], "free")
        mode(first, 2)
        require(first.rows[2].choice as? String == "developer")
        pick(first.rows[2], "reviewer")
        first.monitor.apply(GraphOptions(9))
        first.monitor.optionsChanged()
        require(first.rows[2].transferChoice(directAPI: false, includeText: false) as? String == "free")
        require(first.rows[2].transferChoice(directAPI: true, includeText: false) as? String == "reviewer")
        let second = reopen()
        require(second.monitor.plot.options == GraphOptions(9), "lost chart settings on reopen")
        require(second.rows[0].choice as? String == "planner")
        require(second.rows[1].choice as? String == "")
        require(second.rows[2].choice as? String == "free")
        mode(second, 2)
        require(second.rows[2].choice as? String == "reviewer")
        mode(second, 0)
        // A pending update can delay the verified scope until after a mode change.
        let pending = BoarPanel(frame: second.frame)
        pending.presetDefaults = store
        pending.deliver = { _ in }
        var update = fixture
        update["desktopState"] = "update"
        update["draftScope"] = nil
        pending.check()
        pending.receive(update)
        mode(pending, 2)
        pick(pending.rows[1], "custom")
        pending.rows[1].instruction.stringValue = "private instruction"
        var verified = fixture
        verified["presetScope"] = scope
        pending.send(["action":"verify_update"])
        pending.receive(verified)
        require(pending.rows[2].choice as? String == "reviewer", "wrong API preset after verification")
        require(pending.rows[1].custom && pending.rows[1].instruction.stringValue == "private instruction")
        mode(pending, 0)
        require(pending.rows[2].choice as? String == "free")
        require(pending.rows[1].choice as? String == "")
        let unrelated = reopen(String(repeating: "e", count: 64))
        require(unrelated.rows[2].choice as? String == "developer")
        require(unrelated.monitor.plot.options != GraphOptions(9), "cross-profile chart preferences")
        let imported = unrelated.rows[2]
        imported.importChoices("free", directAPI: ["custom":"private instruction"])
        require(imported.choice as? String == "free" && imported.hasCustomChoice)
        require(imported.transferChoice(directAPI: true, includeText: false) as? String == "")
        require((imported.transferChoice(directAPI: true, includeText: true) as? Packet)?.s("custom") == "private instruction")
        mode(unrelated, 2)
        require(imported.custom && imported.instruction.stringValue == "private instruction")
        mode(unrelated, 0)
        require(imported.choice as? String == "free" && imported.instruction.stringValue.isEmpty)
        require(reopen("invalid").rows[0].choice as? String == "orchestrator")
        let running: Packet = ["status": "ok", "opened": true, "desktopState": "running",
                               "liveMode": "chatgpt_plus_api", "liveRoles":
                               ["Codex":"planner", "DIP":"", "Kim":"free", "Check":"developer"]]
        second.deliver = { _ in }
        second.send(["action":"open"])
        second.receive(running)
        pick(second.rows[2], "tester")
        require(reopen().rows[2].choice as? String == "free", "unapplied live edit was persisted")
        var accepted = running, roles = running.p("liveRoles")
        roles["Kim"] = "tester"
        accepted["liveRoles"] = roles
        second.send(["action":"apply_roles"])
        second.receive(accepted)
        let third = reopen()
        require(third.rows[2].choice as? String == "tester")
        pick(third.rows[2], "custom")
        third.rows[2].instruction.stringValue = "private instruction"
        pick(third.rows[0], "reviewer")
        let last = reopen()
        require(!last.rows[2].custom && last.rows[2].choice as? String == "developer")
        mode(last, 2)
        require(last.rows[2].choice as? String == "reviewer")
        let stored = String(describing: store.persistentDomain(forName: suite))
        for forbidden in ["private instruction", "Kim", "moonshotai", "Fixture", "DIP"] {
            require(!stored.contains(forbidden))
        }
    }

    static func checkTransferChoices(_ status: Packet) {
        let host = StartApplication(URL(fileURLWithPath: "/unused"))
        let panel = host.area, window = host.window
        window.contentView = panel
        window.alphaValue = 0
        var sent = [Packet]()
        panel.deliver = { sent.append($0) }
        let revision = status.s("revision")
        func expect(_ action: String) -> Packet {
            require(sent.count == 1 && sent.first?.s("action") == action, "expected " + action)
            let request = sent.removeFirst()
            require(action == "status" || request.s("revision") == revision, "transfer revision")
            return request
        }
        func receive(_ data: Packet = [:]) {
            panel.receive(data.merging(["status":"ok","machine_error_code":"OK"]) { _, rhs in rhs })
        }
        func wait(_ done: () -> Bool) {
            let end = Date().addingTimeInterval(4)
            while !done() && Date() < end { RunLoop.main.run(until: Date().addingTimeInterval(0.02)) }
            require(done(), "settings sheet")
        }
        func nodes(_ v: NSView) -> [NSView] { [v] + v.subviews.flatMap(nodes) }
        func fields() -> [NSView] {
            wait { window.attachedSheet != nil }
            return nodes(window.attachedSheet!.contentView!)
        }
        func button(_ title: String) -> NSButton {
            let item = fields().compactMap { $0 as? NSButton }.first { $0.title == title }
            require(item != nil, title)
            return item!
        }
        func click(_ title: String) {
            require(button(title).isEnabled, title)
            button(title).performClick(nil)
            wait { window.attachedSheet == nil }
        }
        panel.check()
        _ = expect("status")
        receive(status)
        let revisionBefore = panel.snapshot.s("revision")
        let row = panel.rows[1]
        row.roleMenu.selectItem(at: row.ids.count)
        row.select()
        row.instruction.stringValue = "Расчёт"
        for include in [false, true] {
            host.backupTeam()
            click(include ? "Включить и проверить" : "Без текста")
            let draft = expect("settings_backup")
            require(draft.n("graph") == panel.monitor.plot.options.bits)
            require(draft.p("roles").p(row.alias).s("custom") == (include ? "Расчёт" : ""))
            if !include { require(draft.p("roles")[row.alias] as? String == "") }
            receive(["summary": "Проверка копии", "confirm":"backup"])
            require(sent.isEmpty && !panel.refreshOnActivation)
            click(include ? "Создать копию" : "Отмена")
            require(expect(include ? "settings_apply" : "settings_cancel").s("confirm") == "backup")
            if include {
                receive(["backupSaved":true, "caption":"Тестовая версия"])
                require(panel.info.stringValue.contains("Тестовая версия"))
                require(panel.snapshot.s("revision") == revisionBefore && row.instruction.stringValue == "Расчёт")
            } else { receive() }
        }
        host.restoreTeam()
        require(expect("settings_backups").count == 2)
        receive(["backups":[Packet]()])
        require(panel.info.stringValue.contains("нет копий") && window.attachedSheet == nil)
        for restore in [false, true] {
            host.restoreTeam()
            _ = expect("settings_backups")
            receive(["backups":[["id":"one","caption":"Версия"],["id":"two","caption":"Версия"]]])
            let picker = fields().compactMap { $0 as? NSPopUpButton }.first!
            picker.selectItem(at: 1)
            click(restore ? "Посмотреть" : "Отмена")
            if !restore { require(sent.isEmpty); continue }
            require(expect("settings_restore").s("backup") == "two")
            receive(["summary":"Замена текущей команды", "confirm":"restore"])
            require(sent.isEmpty)
            click("Отмена")
            require(expect("settings_cancel").s("confirm") == "restore")
            receive()
        }
        panel.previewSettings("{}", revision: "stale")
        require(sent.isEmpty)
        panel.previewSettings("{}", revision: revision)
        _ = expect("settings_preview")
        receive(["localChoices":[String](), "importChoices":["Сова"], "unavailable":["Рабочий"], "confirm":"part"])
        require(fields().compactMap { $0 as? NSTextField }.contains { $0.stringValue.contains("Рабочий") })
        require(!button("Посмотреть").isEnabled)
        button("Сова").performClick(nil)
        require(button("Посмотреть").isEnabled)
        click("Отмена")
        require(expect("settings_cancel").s("confirm") == "part")
        receive()
        for select in [false, true] {
            panel.previewSettings("{}", revision: revision)
            let preview = expect("settings_preview")
            require(preview.b("interactive") && preview.s("contents") == "{}")
            receive(["localChoices":["Лев","Ким","Сова"], "importChoices":["Рой","Шерлок"], "confirm":"choice"])
            require(button("Лев").state == .on && button("Ким").state == .on && button("Сова").state == .on)
            require(button("Рой").state == .off && button("Шерлок").state == .off)
            require(!button("Посмотреть").isEnabled)
            button("Шерлок").performClick(nil)
            require(!button("Посмотреть").isEnabled)
            button("Ким").performClick(nil)
            require(button("Посмотреть").isEnabled)
            require(sent.isEmpty && !panel.refreshOnActivation)
            let request = panel.metricRequest!
            panel.receiveMetrics(["status":"ok", "metrics":graphData(3)], for:request)
            click(select ? "Посмотреть" : "Отмена")
            let choice = expect(select ? "settings_select" : "settings_cancel")
            require(choice.s("confirm") == "choice")
            if !select { receive(); continue }
            require(choice["keep"] as? [Int] == [0,2] && choice["take"] as? [Int] == [1])
            let summary = "Ким будет отключён\nСова @4 → @3\nШерлок · example.invalid"
            receive(["summary":summary, "confirm":"final"])
            require(fields().compactMap { $0 as? NSTextView }.contains { $0.string == summary })
            require(sent.isEmpty)
            click("Применить")
            require(expect("settings_apply").s("confirm") == "final")
            receive(status.merging(["importedRoles":Packet(), "importedGraph":19]) { _, rhs in rhs })
            require(panel.monitor.plot.options.bits == 19)
        }
        // A later profile or an open Custom must invalidate an old approval.
        host.restoreTeam()
        _ = expect("settings_backups")
        receive(["backups":[["id":"one","caption":"Test"]]])
        click("Посмотреть")
        _ = expect("settings_restore")
        receive(["summary":"Прежняя команда", "confirm":"stale"])
        _ = button("Восстановить")
        panel.check()
        _ = expect("status")
        receive(status.merging(["revision":"changed","opened":true]) { _, rhs in rhs })
        click("Восстановить")
        host.backupTeam()
        host.restoreTeam()
        require(sent.isEmpty && !window.isKeyWindow && window.attachedSheet == nil)
    }

    static func main() throws {
        NSApplication.shared.setActivationPolicy(.prohibited)
        let args = CommandLine.arguments
        if args.count == 4 && args[1] == "--install-location" {
            let mounted = URL(fileURLWithPath: args[2], isDirectory: true)
            let installed = URL(fileURLWithPath: args[3], isDirectory: true)
            guard let alert = installationAlert(for: mounted) else {
                require(false, "a read-only image must show installation instructions")
                return
            }
            require(alert.messageText.contains("«Программы»") && alert.buttons.count == 2)
            require(installationAlert(for: installed) == nil, "a relocated copy must proceed to profile checks")
            return
        }
        if args.count == 3 && args[1] == "--personal" { checkSetup(args[2]); return }
        if args.count == 3 && args[1] == "--lifecycle" { checkSetup(args[2], lifecycle: true); return }
        if args.count == 2 && args[1] == "--exit-observer-target" { observedChild(); return }
        if args.count == 3 && args[1] == "--metrics-pipe" { try checkGraphPipe(args[2]); return }
        if args.count == 7 {
            try observerTest()
            streamTest(args[1], args[2], args[3], args[4])
            try folderTest(args[5], args[6])
        }
        let config = try JSONSerialization.jsonObject(with: Data(readLine()!.utf8)) as! Packet
        reviewTest(config)
        let host = StartApplication(URL(fileURLWithPath: "/unused"))
        let view = host.area
        view.confirmDirectTest = { $0(true) }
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
        var pages = [URL]()
        var browserAvailable = false
        view.openDownloadPage = { pages.append($0); return browserAvailable }
        refresh(["status":"blocked", "machine_error_code":"WBP_SETUP_CLIENT_MISSING",
                 "human_message":"Codex входит в ChatGPT для Mac.", "url":"https://example.invalid/"])
        require(pages.isEmpty && !view.ready && view.start.title == "Скачать Codex")
        require(view.start.accessibilityLabel() == "Скачать Codex" && view.start.glyph == "arrow.up.right")
        click(view.start)
        require(pages.map(\.absoluteString) == ["https://chatgpt.com/download/"] && packets.isEmpty)
        require(view.info.isSelectable && view.info.stringValue.contains(pages[0].absoluteString))
        click(view.toggle)
        browserAvailable = true
        click(view.start)
        require(pages.count == 2 && pages[1] == pages[0] && packets.isEmpty && !view.ready)
        require(view.info.stringValue.contains("Обновить"))
        click(view.compactRefresh)
        require(expect("status").count == 1 && !view.start.isEnabled)
        view.launch()
        require(pages.count == 2 && packets.isEmpty)
        view.receive(["status":"blocked", "machine_error_code":"WBP_SETUP_CLIENT_UNVERIFIED",
                      "human_message":"Проверьте подпись приложения."])
        click(view.toggle)
        require(view.start.title == "Проверить ещё раз" && !view.info.isSelectable)
        click(view.start)
        require(expect("status").count == 1 && pages.count == 2)
        view.receive(unavailable)
        refresh(["status":"blocked","machine_error_code":"WBP_SETUP_PROFILE_REQUIRED",
                 "human_message":"Для этой установки нужен отдельный профиль."])
        require(view.start.isEnabled && view.start.title == "Войти в отдельный профиль")
        require(!view.ready && view.rows.isEmpty && !view.preferences.isEnabled && view.storage.isHidden)
        var setupResult: ((String?) -> Void)?
        view.beginSetup = { setupResult = $0 }
        click(view.start)
        require(setupResult != nil && packets.isEmpty && pages.count == 2 && !view.start.isEnabled && !view.refresh.isEnabled)
        setupResult?(nil)
        require(expect("status").count == 1 && packets.isEmpty)
        view.receive(unavailable)
        require(!view.start.isEnabled && view.start.title != "Проверить ещё раз")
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
        var solo = config
        solo["actors"] = Array(config.rows("actors").prefix(1))
        solo["revision"] = "primary-only"
        solo["apiReady"] = false
        solo["desktopTeamSupported"] = false
        solo["official"] = true
        solo["desktopState"] = "ready"
        refresh(solo)
        require(view.rows.count == 1 && view.start.isEnabled && view.selectedMode == "chatgpt_only")
        require(view.mode.isEnabled(forSegment: 0) && view.mode.isEnabled(forSegment: 2))
        for index in [0, 2] {
            select(index)
            let settings = expect("settings")
            require(settings.s("pane") == "providers" && settings.s("mode").isEmpty)
            require(view.selectedMode == "chatgpt_only")
            let helper: Packet = ["status":"ok","opened":true,"helperMode":"settings"]
            view.receive(helper)
            require(view.settingsOpen && view.info.stringValue.contains("К пульту"))
            require(view.mode.isEnabled(forSegment: 0) && view.mode.isEnabled(forSegment: 2))
            select(index)
            require(expect("focus").count == 1 && view.selectedMode == "chatgpt_only")
            view.receive(helper)
            refresh(solo)
        }
        view.openWorkspace()
        require(packets.isEmpty && view.selectedMode == "chatgpt_only")
        click(view.start)
        let single = expect("open")
        require(single.s("mode") == "chatgpt_only" && single.p("roles").count == 1)
        view.receive(["status":"ok","opened":true,"desktopState":"running","liveMode":"chatgpt_only",
                      "liveRoles":single.p("roles")])
        select(2)
        require(view.live && view.selectedMode == "chatgpt_only" && packets.isEmpty)
        require(view.info.stringValue.contains("Закройте окно Codex Custom"))
        click(view.refresh)
        _ = expect("status")
        view.receive(["status":"blocked","machine_error_code":"WBP_LAUNCHER_PROFILE",
                      "human_message":"Настройки не подтверждены."])
        require(view.start.isEnabled && view.start.attributedTitle.string == "Проверить статус")
        require(!view.mode.isEnabled && !view.preferences.isEnabled)
        click(view.start)
        require(expect("status").count == 1)
        view.receive(solo)
        var notConnected = config
        notConnected["official"] = true
        notConnected["desktopState"] = "ready"
        notConnected["apiReady"] = false
        refresh(notConnected)
        select(0)
        require(!view.ready && view.start.title == "Настроить API")
        click(view.start)
        require(expect("settings").s("pane") == "providers")
        view.receive(["status":"ok","opened":true,"helperMode":"settings"])
        var configured = notConnected
        configured["apiReady"] = true
        configured["revision"] = "saved-connection"
        refresh(configured)
        for index in [0, 2] {
            select(index)
            require(view.ready && view.start.title == "Открыть Codex Custom" && packets.isEmpty)
        }
        refresh(config)
        require(view.mode.isEnabled(forSegment: 0) && view.mode.isEnabled(forSegment: 2))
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
        for (hint, caption) in [("key_missing", "Нужен API-ключ"), ("disabled", "Отключено")] {
            var problem = new
            problem["revision"] = "case-" + hint
            var actors = problem.rows("actors")
            actors[1]["ready"] = false
            actors[1]["connectionHint"] = hint
            problem["actors"] = actors
            refresh(problem)
            for i in [0, 2, 1] {
                select(i)
                require(view.start.isEnabled == (i == 1) && packets.isEmpty)
                if i != 1 {
                    let subtitle = view.rows[1].source
                    require(subtitle.stringValue == caption && (subtitle.toolTip ?? "").contains("DeepSeek"))
                    require(view.info.stringValue.contains(hint == "key_missing" ? "Провайдеры" : "Отключено"))
                } else {
                    require(!view.info.stringValue.contains("Провайдеры"))
                }
            }
        }
        refresh(new)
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
        var saved = settings
        saved["machine_error_code"] = "OK"
        saved["opened"] = false
        saved["draftScope"] = String(repeating: "a", count: 64)
        saved["revision"] = "initial-worker"
        refresh(saved)
        select(0)
        var draftRow = view.rows[1]
        choose(draftRow.roleMenu, draftRow.ids.count)
        typeDraft(draftRow, "Задание от Codex")
        select(2)
        choose(draftRow.roleMenu, draftRow.ids.count)
        typeDraft(draftRow, "Мой прямой запрос")
        // A dead worker between polls can be replaced by the very next status.
        // No intermediate WBP_LAUNCHER_OFFLINE is guaranteed.
        saved["revision"] = "silent-restart"
        refresh(saved)
        require(view.directAPI && view.rows[1].custom && view.rows[1].instruction.stringValue == "Мой прямой запрос",
                "draft lost on a successful controller restart")
        require(view.snapshot.s("revision") == "silent-restart" && packets.isEmpty && draftRow.instruction.stringValue.isEmpty)
        draftRow = view.rows[1]
        select(0)
        require(draftRow.custom && draftRow.instruction.stringValue == "Задание от Codex")
        select(2)
        typeDraft(draftRow, "Мой прямой запрос")
        refresh(unavailable)
        require(view.rows.isEmpty && !view.start.isEnabled && draftRow.instruction.stringValue.isEmpty)
        refresh(unavailable)
        saved["revision"] = "new-worker"
        refresh(saved)
        require(view.directAPI && view.rows[1].custom && view.rows[1].instruction.stringValue == "Мой прямой запрос")
        select(0)
        require(view.rows[1].custom && view.rows[1].instruction.stringValue == "Задание от Codex")
        select(2)
        require(view.rows[1].instruction.stringValue == "Мой прямой запрос" && packets.isEmpty)
        for reason in ["different", "missing", "malformed", "different-name", "busy", "unverified",
                       "silent-key", "silent-profile", "silent-service", "silent-model", "silent-cli"] {
            refresh(saved)
            let row = view.rows[1]
            choose(row.roleMenu, row.ids.count)
            typeDraft(row, "Личный текст")
            if !reason.hasPrefix("silent-") { refresh(unavailable) }
            var other = saved
            other["revision"] = "replacement"
            switch reason {
            case "different", "silent-key": other["draftScope"] = String(repeating: "b", count: 64)
            case "silent-profile": other["profile"] = "Другой"
            case "missing": other["draftScope"] = nil
            case "malformed": other["draftScope"] = "invalid"
            case "different-name", "silent-service", "silent-model", "silent-cli":
                var contacts = other.rows("actors")
                let field = ["silent-service":"serviceName", "silent-model":"model", "silent-cli":"transport"][reason] ?? "alias"
                contacts[1][field] = reason == "silent-cli" ? "cli" : "Другой"
                other["actors"] = contacts
            case "busy": refresh(["status":"blocked","machine_error_code":"WBP_CONTROLLER_BUSY"])
            default: other["desktopState"] = "update"
            }
            refresh(other)
            require(!view.rows[1].custom && view.rows[1].instruction.stringValue.isEmpty, reason)
            select(0)
            require(view.rows[1].instruction.stringValue.isEmpty && packets.isEmpty, reason)
            select(2)
        }
        checkProfileGraph(settings)
        checkRolePresets(saved)
        checkTransferChoices(saved)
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
        view.confirmDirectTest = { $0(false) }
        click(view.start)
        require(packets.isEmpty && view.ready && view.waiting.isEmpty)
        view.confirmDirectTest = { $0(true) }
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
        let revision = view.focusRevision
        view.reportFocusFailure(revision, verified: true)
        require(view.info.stringValue.contains("в фоне") && view.start.isEnabled)
        view.confirmedFocus()
        view.reportFocusFailure(revision, verified: true)
        require(view.info.stringValue.contains("подключены"))
        let nextRevision = view.focusRevision
        click(view.start)
        _ = expect("focus")
        view.receive(upgrade)
        view.reportFocusFailure(nextRevision, verified: true)
        require(view.info.stringValue.contains("подключены"))
        view.reportFocusFailure(view.focusRevision, verified: false)
        require(view.info.stringValue.contains("подтвердить процесс") && packets.isEmpty)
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
        require(graph.plot.samples.isEmpty && graph.plot.values == ["—", "—", "—"])
        for i in 0..<4 {
            let old = view.metricRequest!
            hit(graph.periods)
            graph.periods.selectedSegment = i
            require(graph.periods.sendAction(graph.periods.action!, to: graph.periods.target))
            view.receiveMetrics(["status": "ok", "metrics": graphData(i)], for: old)
            require(graph.plot.samples.isEmpty, "old period painted a new graph")
            require(graph.plot.emptyText == "Загрузка статистики…")
            let request = view.metricRequest!
            require(request.s("action") == "metrics" && request.n("hours") == [6, 12, 24, 48][i])
            view.receiveMetrics(["status": "ok", "metrics": graphData(i)], for: request)
            require(graph.plot.samples.count == [180, 144, 144, 192][i])
            require(graph.detail.stringValue.contains("1 столбец = \([2, 5, 10, 15][i]) мин"))
        }
        checkGraph(view)
        click(graph.expand)
        require(view.full && view.start.isHidden && !graph.isHidden)
        require(view.toggle.title == "К пульту")
        require(view.toggle.intrinsicContentSize.width <= view.toggle.bounds.width)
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
        var damaged = interrupted
        preview["recoveryKind"] = "local_config"
        damaged["preview"] = preview
        refresh(damaged)
        require(view.start.title == "Восстановить профиль" && view.start.isEnabled && !view.ready)
        require(view.recheck.title == "Проверить")
        view.confirmRestore = { $0(false) }
        click(view.start)
        require(packets.isEmpty)
        view.confirmRestore = { $0(true) }
        click(view.start)
        require(expect("restore_profile").count == 1)
        view.receive(["status":"ok","machine_error_code":"OK","restored":true])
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
