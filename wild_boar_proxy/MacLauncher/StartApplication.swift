// SPDX-FileCopyrightText: 2026 Kirill Ponomarev
// SPDX-License-Identifier: AGPL-3.0-or-later
import AppKit
import Darwin

// The signed desktop shares an executable and bundle ID with the ordinary
// client. A direct launch can have no NSRunningApplication.launchDate. Bind
// only the controller's returned child, never search by application name.
struct CustomProcess: Equatable {
    let pid: pid_t
    let parent: pid_t
    let startSeconds: UInt64
    let startMicros: UInt64

    static func child(_ pid: pid_t, of parent: pid_t) -> Self? {
        guard pid > 1, parent > 1, parent != pid else { return nil }
        var info = proc_bsdinfo()
        let size = Int32(MemoryLayout<proc_bsdinfo>.size)
        guard proc_pidinfo(pid, PROC_PIDTBSDINFO, 0, &info, size) == size,
              info.pbi_pid == UInt32(pid), info.pbi_ppid == UInt32(parent),
              info.pbi_start_tvsec > 0 else { return nil }
        return Self(pid: pid, parent: parent, startSeconds: info.pbi_start_tvsec, startMicros: info.pbi_start_tvusec)
    }

    var current: Bool { Self.child(pid, of: parent) == self }
}

struct FocusBinding {
    private var launched: CustomProcess?

    mutating func confirm(_ action: String, _ result: Packet, parent: pid_t) -> CustomProcess? {
        guard ["open", "focus"].contains(action), result.s("status") == "ok",
              result.s("machine_error_code") == "OK", result.b("opened"),
              result.s("desktopState") == "running", let pid = result["desktopPid"] as? Int32 else { return nil }
        if action == "open" { launched = CustomProcess.child(pid, of: parent) }
        guard let launched, launched.pid == pid, launched.parent == parent, launched.current else { return nil }
        return launched
    }
}

// One child, no listening socket. Only the controller can start the signed
// workspace. Reopening WBP must not produce another workspace or login.
final class ControllerPipe {
    private let queue = DispatchQueue(label: "WBP.launcher.pipe")
    // One window may need several controllers. This nonce only identifies
    // its local draft scope. It cannot authorize launching or applying roles.
    private let draftWindow = UUID().uuidString.lowercased()
    private var worker: Process?
    private var retiring: Process?
    private var focus = FocusBinding()
    private var input: FileHandle?
    private var output: FileHandle?
    private let executable: URL
    private let checkMilliseconds: Int
    init(_ url: URL, checkMilliseconds: Int = 90000) {
        executable = url
        self.checkMilliseconds = checkMilliseconds
    }

    private func disown(firstStatus: Bool = false) {
        focus = FocusBinding()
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
        focus = FocusBinding()
        let process = Process(), requests = Pipe(), replies = Pipe()
        process.executableURL = executable
        process.currentDirectoryURL = URL(fileURLWithPath: "/")
        process.arguments = ["--native-launcher"]
        process.environment = ["PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "LANG": "en_US.UTF-8", "WBP_BOOT_EVENTS": "1",
                               "TMPDIR": NSTemporaryDirectory(), "WBP_DRAFT_WINDOW": draftWindow]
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
                        if first && stage == 0 && [126, 127].contains(child.terminationStatus) {
                            return ["status": "blocked", "machine_error_code": "WBP_SETUP_RUNTIME",
                                    "human_message": "Среда Python этой сборки недоступна на Mac. Проверьте установку WBP."]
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
                    // A first-run check can end before a controller exists.
                    // No success, window reference or authority may cross a partial handshake.
                    if first, stage > 0, stage < stages.count, reply.isEmpty,
                       packet.count == 3, packet.s("status") == "blocked",
                       packet.s("machine_error_code").hasPrefix("WBP_SETUP_"),
                       !packet.s("human_message").isEmpty {
                        disown()
                        return packet
                    }
                    guard reply.isEmpty, stage == 0 || stage == stages.count else { return interrupted() }
                    if let action = packet["changeProfile"] as? String {
                        guard (["profile_add", "profile_switch"] + PersonalSetup.operations).contains(action),
                              request.s("action") == action,
                              packet.s("status") == "ok", packet.s("machine_error_code") == "OK",
                              let retiringChild = worker else { return interrupted() }
                        // The idle worker exits on this reply. Never reuse that process or its environment.
                        disown()
                        let deadline = DispatchTime.now() + .seconds(4)
                        while retiringChild.isRunning && DispatchTime.now() < deadline {
                            Thread.sleep(forTimeInterval: 0.02)
                        }
                        guard !retiringChild.isRunning, retiringChild.terminationReason == .exit,
                              retiringChild.terminationStatus == 0 else { return failure }
                    }
                    return packet
                }
            }
        } catch { return interrupted() }
    }
    func send(_ request: Packet, progress: @escaping (String) -> Void = { _ in },
              _ reply: @escaping (Packet) -> Void) {
        sendPanel(request, progress: progress) { packet, _ in reply(packet) }
    }
    func sendPanel(_ request: Packet, progress: @escaping (String) -> Void,
                   _ reply: @escaping (Packet, CustomProcess?) -> Void) {
        queue.async {
            let result = self.exchange(request, progress)
            let parent = self.worker.flatMap { $0.isRunning ? $0.processIdentifier : nil }
            let child = parent.flatMap { self.focus.confirm(request.s("action"), result, parent: $0) }
            DispatchQueue.main.async { reply(result, child) }
        }
    }
}

// AppKit unregisters KVO on the observed object. Keep it alive until both
// registrations are explicitly removed, including when a window is replaced.
final class TrackedDesktop {
    let application: NSRunningApplication
    let helper: Bool
    private var observations = [NSKeyValueObservation]()

    init(_ app: NSRunningApplication, helper: Bool = false, change: @escaping () -> Void) {
        application = app
        self.helper = helper
        let notify: (NSRunningApplication, NSKeyValueObservedChange<Bool>) -> Void = { [weak self] _, _ in
            DispatchQueue.main.async { [weak self] in
                guard self != nil else { return }
                change()
            }
        }
        observations = [
            app.observe(\.isActive, options: [.new], changeHandler: notify),
            app.observe(\.isTerminated, options: [.new], changeHandler: notify),
        ]
    }

    deinit {
        withExtendedLifetime(application) {
            for observation in observations { observation.invalidate() }
        }
    }
}

// An updater can replace the app after the original process has exited.
// A metadata change is only a reason to request status from the controller.
// It cannot approve a build, start a process or attach to a relaunched one.
final class ExitReview {
    enum Step { case wait, status, finish }
    private let deadline: DispatchTime
    private var first = true
    private var previous: String?
    private var candidate: String?
    private var settled = false
    private var cleanupChecks = 0

    let helper: Bool
    init(now: DispatchTime = .now(), helper: Bool = false) {
        self.helper = helper
        deadline = now + .seconds(30)
    }

    static func image() -> String? {
        var info = stat()
        guard lstat("/Applications/ChatGPT.app/Contents/Info.plist", &info) == 0,
              info.st_mode & S_IFMT == S_IFREG else { return nil }
        return "\(info.st_dev)/\(info.st_ino)/\(info.st_size)/\(info.st_mtimespec.tv_sec)/\(info.st_mtimespec.tv_nsec)"
    }

    func step(_ area: BoarPanel, now: DispatchTime = .now(),
              read: () -> String? = ExitReview.image) -> Step {
        guard now < deadline, area.snapshot.b("official") else { return .finish }
        if helper {
            // Refresh the roster when the local helper closes. Never probe
            // the vendor image or bring the launcher forward on this path.
            guard area.opened, !area.snapshot.s("helperMode").isEmpty, cleanupChecks < 4 else { return .finish }
            guard area.waiting.isEmpty, !area.editingInstruction else { return .wait }
            cleanupChecks += 1
            return .status
        }
        guard (!area.standaloneAgents || area.live), !area.verifyingUpdate else { return .finish }
        guard area.waiting.isEmpty, !area.editingInstruction else { return .wait }
        if first || area.opened {
            // An in-flight tool can delay the controller's cleanup on exit.
            guard cleanupChecks < 4 else { return .finish }
            first = false
            cleanupChecks += 1
            previous = read()
            return .status
        }
        guard !settled else { return .finish }
        guard let current = read(), current != previous else { candidate = nil; return .wait }
        // Never treat a briefly absent or half-replaced file as the new build.
        guard current == candidate else { candidate = current; return .wait }
        settled = true
        return .status
    }
}

func installationAlert(for bundle: URL) -> NSAlert? {
    let values = try? bundle.resourceValues(forKeys: [.volumeIsReadOnlyKey])
    guard values?.volumeIsReadOnly == true else { return nil }
    let alert = NSAlert()
    alert.messageText = "Перенесите Кабана в «Программы»"
    alert.informativeText = "Перетащите WildBoarProxy из окна образа или распакованной папки в «Программы». Если открыли DMG, извлеките его после копирования. Затем запустите Кабана из «Программ»."
    alert.addButton(withTitle: "Открыть «Программы»")
    alert.addButton(withTitle: "Готово")
    return alert
}

final class StartApplication: NSObject, NSApplicationDelegate, NSWindowDelegate {
    let area = BoarPanel(frame: NSRect(origin:.zero, size:Graphite.windowSize()))
    private var expandedFrame: NSRect?
    let channel: ControllerPipe
    let window: NSWindow
    private let setup: PersonalSetup
    private var tracked: TrackedDesktop?
    private var viewer: TrackedDesktop?
    private var desktop: NSRunningApplication? { tracked?.application }
    private var indicator: NSStatusItem?
    private var exitReview: ExitReview?
    private var graphTimer: Timer?
    private var graphPending: TimeInterval?
    private var graphStale = false

    private func refreshGraph() {
        guard window.isVisible, !window.isMiniaturized, window.occlusionState.contains(.visible),
              let request = area.metricRequest else { return }
        let now = ProcessInfo.processInfo.systemUptime
        if let began = graphPending {
            if !graphStale && now - began > 4 {
                graphStale = true
                area.receiveMetrics([:], for: request)
            }
            return
        }
        // At most one memory snapshot on the existing serialized pipe.
        // Never start the controller, queue timer ticks or issue a status check here.
        graphPending = now
        graphStale = false
        channel.send(request) { [weak self] reply in
            guard let self else { return }
            self.graphPending = nil
            self.area.receiveMetrics(reply, for: request)
        }
    }

    func windowDidChangeOcclusionState(_ notification: Notification) { refreshGraph() }
    func windowDidDeminiaturize(_ notification: Notification) { refreshGraph() }

    init(_ executable: URL) {
        channel = ControllerPipe(executable)
        window = NSWindow(contentRect: area.frame, styleMask: [.titled, .closable, .miniaturizable, .resizable, .fullSizeContentView],
                          backing: .buffered, defer: false)
        setup = PersonalSetup(executable, in: window)
        super.init()
        area.beginSetup = { [weak self] done in self?.setup.begin(done) }
        area.addProfile = { [weak self] revision, done in self?.setup.begin(addingTo: revision, done) }
        area.manageProfile = { [weak self] action, revision, done in
            self?.setup.manage(action, selection: revision, done)
        }
    }
    func applicationDidFinishLaunching(_ notification: Notification) {
        area.presetDefaults = .standard
        let bar = NSMenu(), app = NSMenu(), actions = NSMenu(title: "Файл"), edit = NSMenu(title: "Правка")
        bar.addItem(withTitle: "Wild Boar Proxy", action: nil, keyEquivalent: "").submenu = app
        let about = app.addItem(withTitle: "О программе", action: #selector(NSApplication.orderFrontStandardAboutPanel(_:)),
                                keyEquivalent: "")
        about.target = NSApp
        app.addItem(.separator())
        app.addItem(withTitle: "Настройки…", action: #selector(settings), keyEquivalent: ",").target = self
        app.addItem(withTitle: "Обновления WBP…", action: #selector(updates), keyEquivalent: "").target = self
        app.addItem(.separator())
        app.addItem(withTitle: "Скрыть Wild Boar Proxy", action: #selector(NSApplication.hide(_:)), keyEquivalent: "h")
        app.addItem(withTitle: "Завершить Wild Boar Proxy", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        bar.addItem(withTitle: "Файл", action: nil, keyEquivalent: "").submenu = actions
        actions.addItem(withTitle: "Выполнить основное действие", action: #selector(open), keyEquivalent: "o").target = self
        actions.addItem(withTitle: "Проверить статус", action: #selector(refresh), keyEquivalent: "r").target = self
        actions.addItem(withTitle: "Открыть цепочки и историю API в WBP", action: #selector(workspace), keyEquivalent: "").target = self
        actions.addItem(withTitle: "Закрыть окно", action: #selector(NSWindow.performClose(_:)), keyEquivalent: "w")
        actions.addItem(.separator())
        actions.addItem(withTitle: "Сохранить настройки команды…", action: #selector(saveTeam), keyEquivalent: "").target = self
        actions.addItem(withTitle: "Импортировать настройки команды…", action: #selector(loadTeam), keyEquivalent: "").target = self
        actions.addItem(.separator())
        actions.addItem(withTitle: "Создать копию для отката…", action: #selector(backupTeam), keyEquivalent: "").target = self
        actions.addItem(withTitle: "Восстановить из копии…", action: #selector(restoreTeam), keyEquivalent: "").target = self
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
        window.appearance = NSAppearance(named: .darkAqua)
        window.backgroundColor = Graphite.back
        window.titlebarAppearsTransparent = true
        window.contentMinSize = NSSize(width: 976, height: 560)
        area.resizePanel = { [weak self] compact in
            guard let self else { return }
            self.window.contentMinSize = NSSize(width: compact ? 465 : 976, height: 560)
            if compact {
                self.expandedFrame = self.window.frame
                self.window.setContentSize(NSSize(width:560,height:self.area.bounds.height))
            } else if let frame = self.expandedFrame {
                self.window.setFrame(self.window.constrainFrameRect(frame, to:self.window.screen), display:true)
            }
        }
        window.contentView = area
        window.center()
        area.adjustSize = { [weak self] in self?.fitTeam() }
        area.chooseStorage = { [weak self] reply in
            guard let self else { reply(false); return }
            DeploymentPicker.choose(in: self.window, completion: reply)
        }
        area.refreshMetrics = { [weak self] in self?.refreshGraph() }
        graphTimer = Timer.scheduledTimer(withTimeInterval: 1.2, repeats: true) { [weak self] _ in
            self?.refreshGraph()
        }
        area.deliver = { [weak self] request in
            if request.s("action") != "status" { self?.exitReview = nil }
            if request.s("action") == "status" {
                DispatchQueue.main.asyncAfter(deadline: .now() + 4) { [weak self] in
                    self?.area.explainWait()
                }
            }
            self?.channel.sendPanel(request, progress: { [weak self] stage in
                self?.area.explainWait(stage)
            }) { [weak self] packet, child in
                guard let self else { return }
                self.area.receive(packet)
                self.fitTeam()
                self.refreshGraph()
                if self.exitReview != nil && request.s("action") == "status" {
                    if packet.s("status") != "ok" { self.exitReview = nil }
                    if self.area.verifyingUpdate && self.exitReview?.helper == false {
                        self.exitReview = nil
                        self.front()
                    }
                }
                if packet.s("status") == "ok", packet.s("desktopState") == "running",
                   ["open", "focus"].contains(request.s("action")) {
                    self.focusCustom(child)
                } else if packet.s("status") == "ok", packet.b("opened"),
                          ["open", "workspace", "settings", "focus"].contains(request.s("action")),
                          ["settings", "api_only"].contains(packet.s("helperMode")),
                          let pid = packet["helperPid"] as? Int32, pid > 1,
                          let app = NSRunningApplication(processIdentifier: pid), !app.isTerminated,
                          app.bundleIdentifier == "com.kirponomarev.wildboarproxy.custom",
                          app.executableURL?.path == Bundle.main.bundlePath + "/Contents/Helpers/Codex Custom.app/Contents/MacOS/CodexCustom" {
                    if packet.b("inspectSettings") {
                        self.viewer = TrackedDesktop(app, helper: true) { [weak self] in self?.viewerChanged() }
                        self.viewerChanged()
                    } else {
                        self.track(app, helper: true)
                    }
                }
                self.updateIndicator()
            }
        }
        front()
        area.check()
    }

    private func focusCustom(_ child: CustomProcess?) {
        let revision = area.focusRevision
        guard area.live, let child, child.current,
              let app = NSRunningApplication(processIdentifier: child.pid), !app.isTerminated,
              app.bundleIdentifier == "com.openai.codex",
              app.executableURL?.path == "/Applications/ChatGPT.app/Contents/MacOS/ChatGPT",
              desktop == nil || desktop?.isTerminated == true || desktop?.isEqual(app) == true,
              child.current else {
            area.reportFocusFailure(revision, verified: false)
            return
        }
        track(app)
        if app.isActive { return }
        if #available(macOS 14.0, *), NSApp.isActive { NSApp.yieldActivation(to: app) }
        guard app.activate(options: []) else {
            area.reportFocusFailure(revision, verified: child.current)
            return
        }
        // Successful activation means a request was sent. Observe the actual
        // result without raising another app or stealing focus on a timer.
        DispatchQueue.main.asyncAfter(deadline: .now() + 1.2) { [weak self, weak target = tracked] in
            guard let self, let target, self.tracked === target,
                  !target.application.isActive, !target.application.isTerminated else { return }
            self.area.reportFocusFailure(revision, verified: child.current)
        }
    }

    // A read-only viewer must not replace the identity observer on the desktop.
    private func viewerChanged() {
        guard viewer?.application.isTerminated == true else { return }
        viewer = nil
        refreshAfterViewer(ExitReview(helper: true))
    }
    private func refreshAfterViewer(_ review: ExitReview) {
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.6) { [weak self] in
            guard let self, self.viewer == nil, self.area.snapshot.b("inspectSettings") else { return }
            switch review.step(self.area) {
            case .finish: return
            case .wait: break
            case .status: self.area.check()
            }
            self.refreshAfterViewer(review)
        }
    }

    // Both clients have the same Dock icon. Follow only the process obtained
    // from a successful private launch. Never adopt a system relaunch.
    private func track(_ app: NSRunningApplication, helper: Bool = false) {
        exitReview = nil
        if let current = desktop, !current.isTerminated, current.isEqual(app) { return }
        tracked = TrackedDesktop(app, helper: helper) { [weak self] in self?.updateIndicator() }
    }

    private func updateIndicator() {
        let helper = tracked?.helper == true
        let gone = desktop != nil && (desktop?.isTerminated == true || !area.opened)
        if gone { tracked = nil }
        if !helper && desktop?.isActive == true { area.confirmedFocus() }
        let name = area.indicatorName(active: !helper && desktop?.isActive == true)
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
            if !helper && area.verifyingUpdate { front(); return }
            let review = ExitReview(helper: helper)
            exitReview = review
            observeExit(review)
        }
    }

    private func observeExit(_ review: ExitReview) {
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.8) { [weak self, weak review] in
            guard let self, let review, self.exitReview === review, self.desktop == nil else { return }
            switch review.step(self.area) {
            case .finish: self.exitReview = nil; return
            case .wait: break
            case .status: self.area.check()
            }
            self.observeExit(review)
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
    @objc func workspace() { area.openWorkspace() }
    @objc func settings() { area.settings() }
    @objc func saveTeam() { area.transfer(.exportFile) }
    @objc func loadTeam() { area.transfer(.importFile) }
    @objc func backupTeam() { area.transfer(.backup) }
    @objc func restoreTeam() { area.transfer(.restore) }
    @objc func updates() { WBPUpdates.show(in: window) }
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
        if area.refreshOnActivation { area.check() }
        else if area.settingsOpen && tracked == nil {
            // A helper can exit before AppKit registers it in the application
            // list. Recheck on return even if there was no exit observer.
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.6) { [weak self] in
                guard let self, self.area.settingsOpen, self.tracked == nil,
                      self.window.attachedSheet == nil, !self.area.editingInstruction else { return }
                self.area.check()
            }
        } else { refreshGraph() }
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
        if let alert = installationAlert(for: Bundle.main.bundleURL) {
            app.activate(ignoringOtherApps: true)
            if alert.runModal() == .alertFirstButtonReturn {
                NSWorkspace.shared.open(URL(fileURLWithPath: "/Applications", isDirectory: true))
            }
            return
        }
        let delegate = StartApplication(executable)
        app.delegate = delegate
        withExtendedLifetime(delegate) { app.run() }
    }
}
#endif
