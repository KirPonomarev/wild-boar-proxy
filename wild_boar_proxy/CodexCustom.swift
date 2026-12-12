// SPDX-FileCopyrightText: 2026 Kirill Ponomarev
// SPDX-License-Identifier: AGPL-3.0-or-later
import AppKit

// No URLs are opened and no account files are read by this process.
typealias Packet = [String: Any]
extension Dictionary where Key == String, Value == Any {
    func s(_ key: String) -> String { self[key] as? String ?? "" }
    func b(_ key: String) -> Bool { self[key] as? Bool == true }
    func n(_ key: String) -> Int { self[key] as? Int ?? 0 }
    func p(_ key: String) -> Packet { self[key] as? Packet ?? [:] }
    func rows(_ key: String) -> [Packet] { self[key] as? [Packet] ?? [] }
    func strings(_ key: String) -> [String] { self[key] as? [String] ?? [] }
}
extension String {
    var clean: String { trimmingCharacters(in: .whitespacesAndNewlines) }
}
extension NSView {
    func rect(_ x: CGFloat, _ y: CGFloat, _ w: CGFloat, _ h: CGFloat) {
        frame = NSRect(x: x.rounded(), y: y.rounded(), width: max(w.rounded(), 0), height: max(h.rounded(), 0))
    }
    func add(_ views: NSView...) { for view in views { addSubview(view) } }
    func identify(_ name: String) { setAccessibilityIdentifier(name) }
    func fill(_ color: NSColor, radius: CGFloat = 0, stroke: NSColor? = nil) {
        wantsLayer = true
        layer?.backgroundColor = color.cgColor
        layer?.cornerRadius = radius
        layer?.cornerCurve = .continuous
        layer?.borderColor = stroke?.cgColor
        layer?.borderWidth = stroke == nil ? 0 : 1
    }
}
extension NSPopUpButton {
    func options(_ titles: [String], value: String? = nil) {
        let desired = value ?? titleOfSelectedItem ?? ""
        if itemTitles != titles {
            removeAllItems()
            for title in titles { menu?.addItem(withTitle: title, action: nil, keyEquivalent: "") }
        }
        if let index = titles.firstIndex(of: desired) { selectItem(at: index) }
        else if !titles.isEmpty { selectItem(at: 0) }
    }
}

let accent = NSColor(name: nil) { a in
    a.bestMatch(from: [.darkAqua, .aqua]) == .darkAqua
        ? NSColor(calibratedRed: 0.39, green: 0.83, blue: 0.72, alpha: 1)
        : NSColor(calibratedRed: 0.07, green: 0.40, blue: 0.32, alpha: 1)
}
let sidebarColor = NSColor(name: nil) { a in
    a.bestMatch(from: [.darkAqua, .aqua]) == .darkAqua ? NSColor(white: 0.145, alpha: 1)
        : NSColor(calibratedRed: 0.961, green: 0.967, blue: 0.965, alpha: 1)
}
let onAccent = NSColor(calibratedRed: 0.07, green: 0.39, blue: 0.31, alpha: 1)
class Surface: NSView {
    override var isFlipped: Bool { true }
    override func viewDidChangeEffectiveAppearance() {
        super.viewDidChangeEffectiveAppearance()
        needsLayout = true
    }
}
final class Click: NSButton {
    var callback: () -> Void = {}
    var highlightedRow = false
    private var usesAccent = false
    override var isEnabled: Bool {
        didSet { if usesAccent { alphaValue = isEnabled ? 1 : 0.62 } }
    }
    init(_ title: String, _ id: String, symbol: String = "", flat: Bool = false, primary: Bool = false) {
        super.init(frame: .zero)
        self.title = title
        identify(id)
        font = .systemFont(ofSize: 13, weight: primary ? .semibold : .regular)
        bezelStyle = .rounded
        target = self
        action = #selector(pressed)
        if flat {
            isBordered = false
            bezelStyle = .regularSquare
            focusRingType = .exterior
            alignment = .left
            contentTintColor = .labelColor
        }
        if primary {
            // A rounded AppKit bezel becomes grey in an inactive window
            // even with a custom bezelColor. Keep white labels readable.
            usesAccent = true
            isBordered = false
            bezelStyle = .regularSquare
            fill(onAccent, radius: 9)
            contentTintColor = .white
            emphasize(title)
        }
        if !symbol.isEmpty {
            image = NSImage(systemSymbolName: symbol, accessibilityDescription: nil)
            imagePosition = title.isEmpty ? .imageOnly : .imageLeading
            imageScaling = .scaleProportionallyDown
        }
        if !title.isEmpty { setAccessibilityLabel(title) }
        cell?.lineBreakMode = .byTruncatingTail
    }
    required init?(coder: NSCoder) { fatalError() }
    @objc func pressed() { callback() }
    func emphasize(_ value: String) {
        attributedTitle = NSAttributedString(string: value, attributes: [
            .font: NSFont.systemFont(ofSize: 13, weight: .semibold),
            .foregroundColor: NSColor.white])
        setAccessibilityLabel(value)
    }
    func bind(_ action: @escaping () -> Void) { callback = action }
}
func label(_ title: String, _ size: CGFloat = 13, _ weight: NSFont.Weight = .regular,
           _ color: NSColor = .secondaryLabelColor) -> NSTextField {
    let v = NSTextField(labelWithString: title)
    v.font = .systemFont(ofSize: size, weight: weight)
    v.textColor = color
    v.lineBreakMode = .byTruncatingTail
    return v
}
func wrap(_ title: String, _ size: CGFloat = 13) -> NSTextField {
    let v = NSTextField(wrappingLabelWithString: title)
    v.font = .systemFont(ofSize: size)
    v.textColor = .secondaryLabelColor
    v.isSelectable = true
    return v
}
func entry(_ id: String, _ placeholder: String, secure: Bool = false) -> NSTextField {
    let v: NSTextField = secure ? NSSecureTextField() : NSTextField()
    v.identify(id)
    v.placeholderString = placeholder
    v.setAccessibilityLabel(placeholder)
    v.font = .systemFont(ofSize: 14)
    v.bezelStyle = .roundedBezel
    v.isBezeled = true
    v.cell?.isScrollable = true
    return v
}
func popup(_ id: String, _ title: String) -> NSPopUpButton {
    let p = NSPopUpButton()
    p.setAccessibilityIdentifier(id)
    p.setAccessibilityLabel(title)
    p.font = .systemFont(ofSize: 13)
    return p
}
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

    init(_ packet: Packet) {
        setup = packet
        let box = NSScreen.main?.visibleFrame.size ?? NSSize(width: 1220, height: 820)
        let size = NSSize(width: min(1190, box.width - 44), height: min(800, box.height - 68))
        window = NSWindow(contentRect: NSRect(origin: .zero, size: size),
                          styleMask: [.titled, .closable, .miniaturizable, .resizable], backing: .buffered, defer: false)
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
        case "focus": focus()
        case "settings": focus(); preferences()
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
                    alert.informativeText = "Проверьте выбранный аккаунт в WBP и откройте Codex Custom заново."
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
        menu.addItem(withTitle: "Codex Custom", action: nil, keyEquivalent: "").submenu = main
        main.addItem(withTitle: "Настройки…", action: #selector(openPreferences), keyEquivalent: ",").target = self
        main.addItem(.separator())
        main.addItem(withTitle: "Закрыть окно", action: #selector(NSWindow.performClose(_:)), keyEquivalent: "w")
        main.addItem(withTitle: "Завершить Codex Custom", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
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
        window.title = "Codex Custom"
        window.contentMinSize = NSSize(width: 976, height: 628)
        window.center()
        if setup.b("settingsOnly") {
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

    func windowShouldClose(_ sender: NSWindow) -> Bool {
        if busyNow {
            if busy == "discover" || busy == "settings" { return true }
            if ["apply", "undo", "saveSlots", "resetSlots", "storeKey", "activate"].contains(busy) { return false }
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
