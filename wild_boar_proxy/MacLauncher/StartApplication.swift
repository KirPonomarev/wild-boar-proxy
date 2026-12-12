// SPDX-FileCopyrightText: 2026 Kirill Ponomarev
// SPDX-License-Identifier: AGPL-3.0-or-later
import AppKit

// One child, no listening socket. Only the controller can start the signed
// workspace. Reopening WBP must not produce another workspace or login.
final class ControllerPipe {
    private let queue = DispatchQueue(label: "WBP.launcher.pipe")
    private var worker: Process?
    private var retiring: Process?
    private var input: FileHandle?
    private var output: FileHandle?
    private let executable: URL
    private let checkMilliseconds: Int
    init(_ url: URL, checkMilliseconds: Int = 90000) {
        executable = url
        self.checkMilliseconds = checkMilliseconds
    }

    private func disown(firstStatus: Bool = false) {
        // A new controller has received exactly one read-only status and
        // cannot own a workspace. Closing the pipe alone won't wake a file
        // open. Never terminate a controller after its initial handshake.
        if firstStatus, let child = worker, child.isRunning {
            child.terminate()
            let limit = DispatchTime.now() + .milliseconds(500)
            while child.isRunning && DispatchTime.now() < limit { Thread.sleep(forTimeInterval: 0.01) }
        }
        try? input?.close()
        try? output?.close()
        input = nil
        output = nil
        if worker?.isRunning == true { retiring = worker }
        worker = nil
    }

    private func start() throws {
        let process = Process(), requests = Pipe(), replies = Pipe()
        process.executableURL = executable
        process.currentDirectoryURL = URL(fileURLWithPath: "/")
        process.arguments = ["--native-launcher"]
        process.environment = ["PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "LANG": "en_US.UTF-8", "WBP_BOOT_EVENTS": "1",
                               "TMPDIR": NSTemporaryDirectory()]
        process.standardInput = requests
        process.standardOutput = replies
        process.standardError = FileHandle.nullDevice
        try process.run()
        worker = process
        input = requests.fileHandleForWriting
        output = replies.fileHandleForReading
    }
    private func startupTimeout(_ stage: String) -> String {
        let stalled: String
        switch stage {
        case "settings": stalled = "WBP не смог прочитать локальные настройки."
        case "storage": stalled = "Диск с данными WBP не ответил."
        case "profile": return "Не удалось прочитать привязку профиля.\nПодтвердите папку WBP или проверьте статус ещё раз."
        case "controller": stalled = "Контроллер WBP не запустился."
        case "checking": stalled = "Проверка профиля и версии Codex задержалась."
        default: stalled = "Локальный запуск WBP задержался."
        }
        return stalled + "\nНажмите «Проверить статус» ещё раз."
    }

    private func exchange(_ request: Packet, _ progress: @escaping (String) -> Void) -> Packet {
        let failure = ["status": "blocked", "machine_error_code": "WBP_LAUNCHER_OFFLINE",
                     "human_message": "Запуск недоступен. Проверьте локальную установку WBP."]
        let first = worker?.isRunning != true
        let stages = ["settings", "storage", "profile", "controller", "checking"]
        var stage = 0
        func interrupted() -> Packet {
            disown(firstStatus: first)
            return failure
        }
        do {
            if first {
                guard request.s("action") == "status" else { return failure }
                if retiring?.isRunning == true {
                    return ["status": "blocked", "machine_error_code": "WBP_LAUNCHER_OFFLINE",
                            "human_message": "Предыдущее окно или операция ещё активны. Повторите проверку позже."]
                }
                retiring = nil
                try start()
            }
            guard let input, let output else { return interrupted() }
            var data = try JSONSerialization.data(withJSONObject: request)
            data.append(10)
            guard data.count <= 131072 else { return interrupted() }
            try input.write(contentsOf: data)
            var reply = Data()
            // A controller keeps stdout open across requests. A buffered
            // read can wait for the rest of the block after a short reply.
            var part = [UInt8](repeating: 0, count: 16384)
            let budget = request.s("action") == "status" ? checkMilliseconds : 120000
            let begin = DispatchTime.now()
            let end = begin + .milliseconds(budget)
            let bootEnd = begin + .milliseconds(min(budget, 30000))
            var fd = pollfd(fd: output.fileDescriptor, events: Int16(POLLIN), revents: 0)
            var bytes = 0
            while true {
                let now = DispatchTime.now()
                let until = first && stage < stages.count ? bootEnd : end
                let left = now >= until ? 0 : Int32((until.uptimeNanoseconds - now.uptimeNanoseconds) / 1_000_000)
                let ready = poll(&fd, 1, left)
                if ready < 0 && errno == EINTR { continue }
                if ready == 0 {
                    var result = interrupted()
                    if first && stage > 0 && stages[stage - 1] == "profile" { result["offerFolder"] = true }
                    result["human_message"] = first ? startupTimeout(stage == 0 ? "" : stages[stage - 1]) :
                        "Ответ задержался. Проверьте статус перед повторным запуском."
                    return result
                }
                guard ready > 0 else { return interrupted() }
                let count = part.withUnsafeMutableBytes { buffer in
                    Darwin.read(output.fileDescriptor, buffer.baseAddress!, buffer.count)
                }
                if count < 0 && errno == EINTR { continue }
                bytes += count
                guard count > 0, bytes <= 131072 else {
                    defer { disown(firstStatus: first) }
                    if count == 0, let child = worker {
                        // EOF is not proof of process exit. Do not block the
                        // launcher if a controller closed stdout early.
                        let limit = DispatchTime.now() + .milliseconds(500)
                        while child.isRunning && DispatchTime.now() < limit { Thread.sleep(forTimeInterval: 0.01) }
                        guard !child.isRunning, child.terminationReason == .exit else { return failure }
                        if child.terminationStatus == 3 {
                            return ["status": "blocked", "machine_error_code": "WBP_CONTROLLER_BUSY",
                                    "human_message": "Этот профиль уже открыт в другом WBP. Закройте его и проверьте статус."]
                        }
                        if child.terminationStatus == 4 {
                            return ["status": "blocked", "machine_error_code": "WBP_LAUNCHER_OFFLINE",
                                    "offerFolder": first && stage > 0 && stages[stage - 1] == "profile",
                                    "human_message": "У WBP нет доступа к папке профиля. Проверьте доступ к диску в macOS."]
                        }
                    }
                    return failure
                }
                reply.append(contentsOf: part.prefix(count))
                while let newline = reply.firstIndex(of: 10) {
                    guard let packet = try JSONSerialization.jsonObject(with: reply[..<newline]) as? Packet else {
                        return interrupted()
                    }
                    reply.removeSubrange(...newline)
                    if packet["boot"] != nil {
                        guard first, packet.count == 1, stage < stages.count,
                              packet.s("boot") == stages[stage] else { return interrupted() }
                        let label = stages[stage]
                        stage += 1
                        DispatchQueue.main.async { progress(label) }
                        continue
                    }
                    guard reply.isEmpty, stage == 0 || stage == stages.count else { return interrupted() }
                    return packet
                }
            }
        } catch { return interrupted() }
    }
    func send(_ request: Packet, progress: @escaping (String) -> Void = { _ in },
              _ reply: @escaping (Packet) -> Void) {
        queue.async {
            let result = self.exchange(request, progress)
            DispatchQueue.main.async { reply(result) }
        }
    }
}

final class StartApplication: NSObject, NSApplicationDelegate, NSWindowDelegate {
    let area = BoarPanel(frame: NSRect(x: 0, y: 0, width: 528, height: 374))
    let channel: ControllerPipe
    let window: NSWindow
    private var desktop: NSRunningApplication?
    private var observations = [NSKeyValueObservation]()
    private var indicator: NSStatusItem?
    private var checkingExit = false
    init(_ executable: URL) {
        channel = ControllerPipe(executable)
        window = NSWindow(contentRect: area.frame, styleMask: [.titled, .closable, .miniaturizable, .resizable],
                          backing: .buffered, defer: false)
        super.init()
    }
    func applicationDidFinishLaunching(_ notification: Notification) {
        let bar = NSMenu(), app = NSMenu(), actions = NSMenu(title: "Файл"), edit = NSMenu(title: "Правка")
        bar.addItem(withTitle: "Wild Boar Proxy", action: nil, keyEquivalent: "").submenu = app
        app.addItem(withTitle: "Настройки…", action: #selector(settings), keyEquivalent: ",").target = self
        app.addItem(.separator())
        app.addItem(withTitle: "Скрыть Wild Boar Proxy", action: #selector(NSApplication.hide(_:)), keyEquivalent: "h")
        app.addItem(withTitle: "Завершить Wild Boar Proxy", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        bar.addItem(withTitle: "Файл", action: nil, keyEquivalent: "").submenu = actions
        actions.addItem(withTitle: "Выполнить основное действие", action: #selector(open), keyEquivalent: "o").target = self
        actions.addItem(withTitle: "Проверить статус", action: #selector(refresh), keyEquivalent: "r").target = self
        actions.addItem(withTitle: "Закрыть окно", action: #selector(NSWindow.performClose(_:)), keyEquivalent: "w")
        bar.addItem(withTitle: "Правка", action: nil, keyEquivalent: "").submenu = edit
        for (text, selector, key) in [("Отменить", "undo:", "z"), ("Вырезать", "cut:", "x"),
                                      ("Копировать", "copy:", "c"), ("Вставить", "paste:", "v"),
                                      ("Выбрать всё", "selectAll:", "a")] {
            edit.addItem(withTitle: text, action: NSSelectorFromString(selector), keyEquivalent: key)
        }
        NSApp.mainMenu = bar
        window.delegate = self
        window.isRestorable = false
        window.isReleasedWhenClosed = false
        window.title = "Wild Boar Proxy"
        window.titleVisibility = .hidden
        window.contentMinSize = NSSize(width: 496, height: 364)
        window.contentMaxSize = NSSize(width: 780, height: 710)
        window.contentView = area
        window.center()
        area.adjustSize = { [weak self] in self?.fitTeam() }
        area.chooseStorage = { [weak self] reply in
            guard let self else { reply(false); return }
            DeploymentPicker.choose(in: self.window, completion: reply)
        }
        area.deliver = { [weak self] request in
            if request.s("action") == "status" {
                DispatchQueue.main.asyncAfter(deadline: .now() + 4) { [weak self] in
                    self?.area.explainWait()
                }
            }
            self?.channel.send(request, progress: { [weak self] stage in
                self?.area.explainWait(stage)
            }) { [weak self] packet in
                guard let self else { return }
                self.area.receive(packet)
                self.fitTeam()
                if self.checkingExit && request.s("action") == "status" && !self.area.opened {
                    self.checkingExit = false
                    if self.area.verifyingUpdate { self.front() }
                }
                if packet.s("status") == "ok", packet.s("desktopState") == "running",
                   ["open", "focus"].contains(request.s("action")),
                   let pid = packet["desktopPid"] as? Int32, pid > 1,
                   let app = NSRunningApplication(processIdentifier: pid), !app.isTerminated,
                   app.bundleIdentifier == "com.openai.codex",
                   app.executableURL?.path == "/Applications/ChatGPT.app/Contents/MacOS/ChatGPT" {
                    // Only the child that holds the verified private window lock.
                    self.track(app)
                    app.activate(options: [])
                }
                self.updateIndicator()
            }
        }
        front()
        area.check()
    }

    // Both clients have the same Dock icon. Follow only the process obtained
    // from a successful private launch. Never adopt a system relaunch.
    private func track(_ app: NSRunningApplication) {
        checkingExit = false
        desktop = app
        observations = [
            app.observe(\.isActive, options: [.new]) { [weak self] _, _ in
                DispatchQueue.main.async { self?.updateIndicator() }
            },
            app.observe(\.isTerminated, options: [.new]) { [weak self] _, _ in
                DispatchQueue.main.async { self?.updateIndicator() }
            },
        ]
    }

    private func updateIndicator() {
        let gone = desktop?.isTerminated == true
        if gone || !area.opened {
            desktop = nil
            observations.removeAll()
        }
        let name = area.indicatorName(active: desktop?.isActive == true)
        if name.isEmpty {
            if let item = indicator { NSStatusBar.system.removeStatusItem(item) }
            indicator = nil
        } else {
            if indicator == nil { indicator = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength) }
            indicator?.button?.title = name
            indicator?.button?.toolTip = "Окно запущено через Wild Boar Proxy. Вернуться к проверке профиля."
            indicator?.button?.target = self
            indicator?.button?.action = #selector(showPanel)
        }
        if gone {
            checkingExit = true
            // After a vendor update, refresh state only. Never activate an
            // app by name, apply an approval, or reopen a workspace here.
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.8) { [weak self] in
                guard let self, self.desktop == nil, self.area.opened else { return }
                self.area.check()
            }
        }
    }
    @objc func showPanel() { front(); area.check() }
    func fitTeam() {
        let height = min(656, 256 + area.activeRows.reduce(CGFloat.zero) { $0 + $1.rowHeight })
        guard let screen = window.screen, area.bounds.height < height else { return }
        let visible = screen.visibleFrame
        var rect = window.frame
        let delta = min(height - area.bounds.height, visible.height - rect.height)
        guard delta > 0 else { return }
        rect.origin.y = max(visible.minY, rect.origin.y - delta)
        rect.size.height += delta
        window.setFrame(rect, display: true)
    }
    @objc func open() { area.launch() }
    @objc func settings() { area.settings() }
    @objc func refresh() { area.check() }
    func front() {
        if window.isMiniaturized { window.deminiaturize(nil) }
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
    }
    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool {
        front()
        area.check()
        return false
    }
    func applicationDidBecomeActive(_ notification: Notification) {
        if area.opened || (area.snapshot.b("official") && !area.editingInstruction) { area.check() }
    }
    func windowShouldClose(_ sender: NSWindow) -> Bool {
        if area.opened || !area.waiting.isEmpty {
            sender.orderOut(nil)
            return false
        }
        return true
    }
    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { true }
    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        if area.opened || !area.waiting.isEmpty {
            front()
            let alert = NSAlert()
            alert.messageText = area.opened ? "Сначала закройте окно, открытое через WBP" : "Дождитесь окончания операции"
            alert.informativeText = area.opened ? "WBP обслуживает открытое окно. Сохраните работу перед выходом."
                                                 : "Повторите выход после завершения проверки."
            alert.runModal()
            area.check()
            return .terminateCancel
        }
        return .terminateNow
    }
    func applicationSupportsSecureRestorableState(_ app: NSApplication) -> Bool { true }
}

#if !LAUNCHER_TESTS
@main
struct WildBoarProxy {
    static func main() {
        guard let resources = Bundle.main.resourceURL else { exit(2) }
        let executable = resources.appendingPathComponent("Workflow.sh")
        let args = Array(CommandLine.arguments.dropFirst())
        if !args.isEmpty {
            guard args == ["--smoke-web-shell-json"] || args == ["--no-open-browser"] else { exit(2) }
            let path = executable.path
            let argv = [strdup(path), strdup(args[0]), nil]
            argv.withUnsafeBufferPointer { ptr in
                _ = execv(path, UnsafeMutablePointer(mutating: ptr.baseAddress!))
            }
            exit(2)
        }
        signal(SIGPIPE, SIG_IGN)
        let app = NSApplication.shared
        app.setActivationPolicy(.regular)
        let delegate = StartApplication(executable)
        app.delegate = delegate
        withExtendedLifetime(delegate) { app.run() }
    }
}
#endif
