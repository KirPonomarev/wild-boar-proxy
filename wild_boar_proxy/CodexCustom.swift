// SPDX-FileCopyrightText: 2026 Kirill Ponomarev
// SPDX-License-Identifier: AGPL-3.0-or-later
import AppKit

func textArea(_ view: NSTextView, _ editable: Bool, _ name: String, mono: Bool = false) -> NSScrollView {
    let scroll = NSScrollView()
    scroll.drawsBackground = false
    scroll.hasVerticalScroller = true
    view.drawsBackground = false
    view.isRichText = false
    view.isEditable = editable
    view.isSelectable = true
    view.isAutomaticQuoteSubstitutionEnabled = false
    view.isAutomaticDashSubstitutionEnabled = false
    view.isAutomaticTextReplacementEnabled = false
    view.isContinuousSpellCheckingEnabled = false
    view.isGrammarCheckingEnabled = false
    view.isAutomaticLinkDetectionEnabled = false
    view.allowsUndo = editable
    view.isVerticallyResizable = true
    view.isHorizontallyResizable = false
    view.autoresizingMask = [.width]
    view.textContainer?.containerSize = NSSize(width: 0, height: CGFloat.greatestFiniteMagnitude)
    view.textContainer?.widthTracksTextView = true
    view.font = mono ? .monospacedSystemFont(ofSize: 13, weight: .regular) : .systemFont(ofSize: 16)
    view.textContainerInset = NSSize(width: 8, height: 8)
    view.setAccessibilityIdentifier(name)
    view.setAccessibilityLabel(editable ? "Сообщение" : "Переписка")
    scroll.documentView = view
    return scroll
}
final class Prompt: NSTextView {
    var submit: (() -> Void)?
    override func keyDown(with event: NSEvent) {
        if event.keyCode == 36 && !event.modifierFlags.contains(.shift) && !hasMarkedText() {
            submit?()
        } else { super.keyDown(with: event) }
    }
}

func emit(_ packet: Packet) {
#if CUSTOM_CONTROL_TESTS
    // Test target only. No pipe, account, network or user window is involved.
    ControlFixture.packets.append(packet)
#else
    guard var data = try? JSONSerialization.data(withJSONObject: packet) else { exit(1) }
    data.append(10)
    FileHandle.standardOutput.write(data)
#endif
}

final class Application: NSObject, NSApplicationDelegate, NSWindowDelegate {
    var setup: Packet
    let window: NSWindow
    var chat: Chat!
    var settings: Settings?
    var files: Files?
    var sequences: Sequences?
    var page: Surface? { window.contentView as? Surface }
    var busy = ""
    private var closing = false
    var busyNow: Bool { !busy.isEmpty }
    var windowName: String {
        if setup.b("settingsOnly") { return "Настройки WBP" }
        return setup.rows("actors").contains { $0.b("primary") } ? "Codex Custom" : "Участники API · WBP"
    }

    init(_ packet: Packet) {
        setup = packet
        let box = NSScreen.main?.visibleFrame.size ?? NSSize(width: 1220, height: 820)
        let size = packet.b("settingsOnly") ? Graphite.windowSize() : NSSize(width: min(1190, box.width - 44), height: min(800, box.height - 68))
        window = NSWindow(contentRect: NSRect(origin: .zero, size: size),
                          styleMask: packet.b("settingsOnly")
                            ? [.titled, .closable, .miniaturizable, .resizable, .fullSizeContentView]
                            : [.titled, .closable, .miniaturizable, .resizable], backing: .buffered, defer: false)
        super.init()
    }

    func display(_ view: Surface) {
        let size = window.contentView?.bounds.size ?? window.contentLayoutRect.size
        view.frame = NSRect(origin: .zero, size: size)
        view.autoresizingMask = [.width, .height]
        window.contentView = view
        view.needsLayout = true
        focus()
    }
    func focus() {
#if !CUSTOM_CONTROL_TESTS
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
#endif
        if let chat, page === chat { window.makeFirstResponder(chat.input) }
    }
    func showChat() {
        guard !busyNow else { return }
        guard !setup.b("settingsOnly"), let chat else { window.performClose(nil); return }
        settings = nil
        files = nil
        sequences = nil
        chat.refresh()
        display(chat)
    }
    func preferences() {
        guard !busyNow else { return }
        if let settings { display(settings); return }
        settings = Settings(self, setup)
        display(settings!)
        request(["action": "settings"])
    }
    func showFiles(_ mode: String = "") {
        guard !busyNow, let chat else { return }
        files = Files(self, chat.project, mode)
        display(files!)
    }
    func workflows(_ template: [Packet] = []) {
        guard !busyNow, chat != nil else { return }
        sequences = Sequences(self)
        display(sequences!)
        if !template.isEmpty { sequences?.loadTemplate(template) }
    }
    @objc func showCommands() {
        guard !busyNow, let chat else { return }
        if page is CommandList { showChat() }
        else if page === chat { chat.showCommands() }
    }
    func confirm(_ prompt: String, _ description: String, _ action: String, cancelFirst: Bool = false) -> Bool {
#if CUSTOM_CONTROL_TESTS
        ControlFixture.confirmations.append(prompt)
        return ControlFixture.accept
#else
        let dialog = NSAlert()
        dialog.messageText = prompt
        dialog.informativeText = description
        dialog.addButton(withTitle: cancelFirst ? "Отмена" : action)
        dialog.addButton(withTitle: cancelFirst ? action : "Отмена")
        return dialog.runModal() == (cancelFirst ? .alertSecondButtonReturn : .alertFirstButtonReturn)
#endif
    }
    func request(_ packet: Packet) {
        guard !busyNow else { NSSound.beep(); return }
        busy = packet.s("action")
        chat?.beginProgress(packet)
        chat?.refresh()
        settings?.refresh()
        sequences?.refresh()
        files?.refresh()
        emit(packet)
    }
    func stop() {
        guard busyNow else { return }
        chat?.stopProgress()
        emit(["action": "stop"])
    }
    func receive(_ data: Packet) {
        switch data.s("event") {
        case "metrics": settings?.panel?.receiveGraph(data.p("data"))
        case "focus": focus()
        case "settings":
            focus()
            // A second click on the launcher must leave the pending sheet and
            // its parent pane intact, even after the secure field was cleared.
            guard settings?.awaitingProviderReply != true else { return }
            preferences()
            if setup.b("settingsOnly") && !busyNow && settings?.secret.stringValue.isEmpty == true {
                settings?.show(data.s("pane") == "profiles" ? 2 : 0)
            }
        case "device": settings?.device(data)
        case "step":
            let row = data.p("row")
            chat?.append(row)
            chat?.advanceProgress(row.p("delivery"))
        case "result":
            chat?.endProgress()
            busy = ""
            let stale = data.s("machine_error_code") == "WBP_CUSTOM_PROFILE_CHANGED"
            if stale || data.b("reset") {
                window.makeFirstResponder(nil)
                window.undoManager?.removeAllActions()
                setup = ["settingsOnly": true]
                chat = nil
                sequences = nil
                files = nil
                if stale {
                    settings = nil
                    window.contentView = nil
                    let alert = NSAlert()
                    alert.messageText = "Профиль изменился"
                    alert.informativeText = "Проверьте профиль в WBP и заново откройте нужное окно."
                    alert.addButton(withTitle: "Закрыть")
                    alert.runModal()
                    window.performClose(nil)
                    return
                }
            } else if let updated = data["setup"] as? Packet {
                window.makeFirstResponder(nil)
                window.undoManager?.removeAllActions()
                let previous = chat
                let recovery = previous.flatMap {
                    ChatRecovery(action: data.s("action"), previous: setup, thread: $0.data.s("thread"),
                                 updated: updated, model: $0.selectedModel.id, effort: $0.effortName)
                }
                setup = updated
                chat = Chat(self, updated)
                if let previous, let recovery { chat.restore(previous, recovery) }
                if settings == nil { display(chat) }
            }
            if settings != nil { settings?.receive(data) }
            if let chat, data["setup"] == nil {
                chat.receive(data)
                files?.receive(data)
                sequences?.receive(data)
            }
        default: break
        }
    }

    @objc func newThread() { if let chat, page === chat { chat.openThread("") } }
    @objc func openPreferences() { if page === chat { preferences() } }
    @objc func search() { if let chat, page === chat { window.makeFirstResponder(chat.search) } }
    @objc func openProject() { if let chat, page === chat { chat.chooseFolder() } }
    @objc func back() { if page !== chat { showChat() } }

    func applicationDidFinishLaunching(_ notification: Notification) {
        let menu = NSMenu()
        let main = NSMenu()
        menu.addItem(withTitle: windowName, action: nil, keyEquivalent: "").submenu = main
        main.addItem(withTitle: "Настройки…", action: #selector(openPreferences), keyEquivalent: ",").target = self
        main.addItem(.separator())
        main.addItem(withTitle: "Закрыть окно", action: #selector(NSWindow.performClose(_:)), keyEquivalent: "w")
        main.addItem(withTitle: "Закрыть окно WBP", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        let nav = NSMenu(title: "Файл")
        menu.addItem(withTitle: "Файл", action: nil, keyEquivalent: "").submenu = nav
        for (name, action, key) in [("Команды…", #selector(showCommands), "k"),
                                    ("Новый чат", #selector(newThread), "n"),
                                    ("Выбрать проект…", #selector(openProject), "o"),
                                    ("Найти чат", #selector(search), "f"),
                                    ("К чату", #selector(back), "[")] {
            nav.addItem(withTitle: name, action: action, keyEquivalent: key).target = self
        }
        let actions = NSMenu(title: "Правка")
        menu.addItem(withTitle: "Правка", action: nil, keyEquivalent: "").submenu = actions
        for (title, command, key) in [("Отменить","undo:","z"), ("Вырезать","cut:","x"),
                                     ("Копировать","copy:","c"), ("Вставить","paste:","v"),
                                     ("Выделить всё","selectAll:","a")] {
            actions.addItem(withTitle: title, action: NSSelectorFromString(command), keyEquivalent: key)
        }
        let windows = NSMenu(title: "Окно")
        menu.addItem(withTitle: "Окно", action: nil, keyEquivalent: "").submenu = windows
        windows.addItem(withTitle: "Свернуть", action: #selector(NSWindow.performMiniaturize(_:)), keyEquivalent: "m")
        windows.addItem(withTitle: "Масштаб", action: #selector(NSWindow.performZoom(_:)), keyEquivalent: "")
        NSApp.windowsMenu = windows
        NSApp.mainMenu = menu
        let icon = NSImage(size: NSSize(width: 128, height: 128), flipped: false) { _ in
            onAccent.setFill()
            NSBezierPath(roundedRect: NSRect(x: 8, y: 8, width: 112, height: 112), xRadius: 26, yRadius: 26).fill()
            ("›_" as NSString).draw(at: NSPoint(x: 26, y: 36), withAttributes: [
                .foregroundColor: NSColor.white, .font: NSFont.monospacedSystemFont(ofSize: 61, weight: .semibold)])
            return true
        }
        NSApp.applicationIconImage = icon
        window.isRestorable = false
        window.delegate = self
        window.isReleasedWhenClosed = false
        window.title = windowName
        window.contentMinSize = NSSize(width: 976, height: setup.b("settingsOnly") ? 560 : 628)
        window.center()
        if setup.b("settingsOnly") {
            window.appearance = NSAppearance(named: .darkAqua)
            window.backgroundColor = Graphite.back
            window.titleVisibility = .hidden
            window.titlebarAppearsTransparent = true
            if let logo = Graphite.logo { NSApp.applicationIconImage = logo }
            settings = Settings(self, setup)
            display(settings!)
        } else {
            chat = Chat(self, setup)
            display(chat)
        }
        emit(["event": "ready", "window": window.windowNumber])
        DispatchQueue.global(qos: .userInitiated).async {
            while let line = readLine(), let obj = try? JSONSerialization.jsonObject(with: Data(line.utf8)) as? Packet {
                DispatchQueue.main.async { self.receive(obj) }
            }
            DispatchQueue.main.async { self.closing = true; NSApp.terminate(nil) }
        }
    }

    func windowDidChangeOcclusionState(_ notification: Notification) { settings?.panel?.refreshGraph() }
    func windowDidDeminiaturize(_ notification: Notification) { settings?.panel?.refreshGraph() }

    func windowShouldClose(_ sender: NSWindow) -> Bool {
        if busyNow {
            if busy == "discover" || busy == "settings" { return true }
            if ["apply", "undo", "saveSlots", "resetSlots", "storeKey", "connectionKey", "serviceKey", "activate"].contains(busy) { return false }
            return confirm("Остановить текущую задачу?", "Уже отправленный запрос может быть оплачен.", "Остановить и закрыть")
        }
        if let chat, !chat.project.s("change").isEmpty {
            return confirm("Закрыть без применения правок?", "Предложение останется неприменённым.", "Закрыть")
        }
        return true
    }
    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        if closing { return .terminateNow }
        guard windowShouldClose(window) else { return .terminateCancel }
        closing = true
        stop()
        return .terminateNow
    }
    func windowWillClose(_ notification: Notification) { closing = true; stop(); NSApp.terminate(nil) }
    func applicationSupportsSecureRestorableState(_ app: NSApplication) -> Bool { true }
}

#if !CUSTOM_UNIT_TESTS
@main
#endif
struct CustomApp {
    static func main() {
        guard let first = readLine(),
              let setup = try? JSONSerialization.jsonObject(with: Data(first.utf8)) as? Packet,
              setup.b("settingsOnly") || !setup.rows("actors").isEmpty else { exit(1) }
        let app = NSApplication.shared
        app.setActivationPolicy(.regular)
        let delegate = Application(setup)
        app.delegate = delegate
        withExtendedLifetime(delegate) { app.run() }
    }
}
