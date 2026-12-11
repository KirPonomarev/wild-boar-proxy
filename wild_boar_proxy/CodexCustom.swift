// SPDX-FileCopyrightText: 2026 Kirill Ponomarev
// SPDX-License-Identifier: AGPL-3.0-or-later
import AppKit

// The parent supplies public actor metadata once. No account files, network or browser session.
typealias Packet = [String: Any]
struct Actor: Decodable {
    let primary: Bool
    let alias: String
    let aliases: [String]
    let provider: String
    var name: String { primary ? "Luna" : (provider == "deepseek" ? "DeepSeek · " + alias : alias) }
}
struct Role: Decodable { let id: String; let title: String }
struct Setup: Decodable {
    let label: String
    let actors: [Actor]
    let roles: [Role]
    let selected: [String: String]
    let delegate: Bool
}

func emit(_ packet: Packet) {
    guard var data = try? JSONSerialization.data(withJSONObject: packet) else { exit(1) }
    data.append(10)
    FileHandle.standardOutput.write(data)
}

func label(_ title: String, _ size: CGFloat, _ weight: NSFont.Weight = .regular) -> NSTextField {
    let field = NSTextField(labelWithString: title)
    field.font = .systemFont(ofSize: size, weight: weight)
    field.textColor = .secondaryLabelColor
    field.lineBreakMode = .byTruncatingTail
    return field
}

func textArea(_ view: NSTextView, _ editable: Bool, _ name: String) -> NSScrollView {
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
    view.allowsUndo = editable
    view.isVerticallyResizable = true
    view.isHorizontallyResizable = false
    view.autoresizingMask = [.width]
    view.textContainer?.containerSize = NSSize(width: 0, height: CGFloat.greatestFiniteMagnitude)
    view.textContainer?.widthTracksTextView = true
    view.font = .systemFont(ofSize: 16)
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

final class Chat: NSView, NSTextViewDelegate {
    override var isFlipped: Bool { true }
    let setup: Setup
    let profile = label("", 13, .medium)
    let heading = label("Codex Custom", 21, .semibold)
    let roleLabel = label("Роль", 13, .medium)
    let role = NSPopUpButton()
    let history = NSTextView()
    let input = Prompt()
    let placeholder = label("Напишите сообщение…", 16)
    let hint = label("", 13)
    let state = label("", 13, .medium)
    let send = NSButton(title: "Отправить", target: nil, action: nil)
    let quote = NSButton(title: "Вставить ответ", target: nil, action: nil)
    var lastReply = ""
    let composer = NSView()
    let empty = label("С чего начнём?", 28, .medium)
    let intro = label("", 14)
    let rule = NSBox()
    var tabs: [NSButton] = []
    lazy var transcript = textArea(history, false, "transcript")
    lazy var editor = textArea(input, true, "prompt")
    var choices: [String: String]
    var selected = 0
    var active = 0
    var waiting = false
    var options: [Role] = []
    var current: Actor { setup.actors[active == setup.actors.count ? 0 : active] }
    var joint: Bool { active == setup.actors.count }
    var roleTarget: String { joint ? "DIP" : current.alias }
    var recipient: String { joint ? "Luna + DIP" : current.name }
    var body = ""

    init(_ config: Setup) {
        setup = config
        choices = config.selected
        super.init(frame: NSRect(x: 0, y: 0, width: 900, height: 712))
        heading.textColor = .labelColor
        profile.stringValue = config.label + (config.actors.contains(where: { $0.primary }) ? "   ·   gpt-6-luna" : "")
        profile.alignment = .right
        rule.boxType = .separator
        intro.stringValue = config.delegate ? "Спросите Luna или DeepSeek. Для общей задачи выберите «Luna + DIP»." :
            "Сообщения остаются в этом окне до закрытия. Доступа к файлам нет."
        for item in [empty, intro] { item.alignment = .center }
        empty.textColor = .labelColor
        placeholder.textColor = .placeholderTextColor
        composer.wantsLayer = true
        composer.layer?.cornerRadius = 16
        composer.layer?.borderWidth = 1
        role.target = self
        role.action = #selector(changeRole)
        role.setAccessibilityIdentifier("roles")
        role.setAccessibilityLabel("Роль")
        send.bezelStyle = .rounded
        send.controlSize = .large
        send.bezelColor = .systemTeal
        send.target = self
        send.action = #selector(submit)
        send.setAccessibilityIdentifier("send")
        quote.target = self
        quote.action = #selector(insertReply)
        quote.setAccessibilityIdentifier("quote")
        quote.toolTip = "Вставляет последний ответ в черновик. Отправьте его выбранному участнику после проверки."
        input.delegate = self
        input.submit = { [weak self] in self?.submit() }
        state.setAccessibilityIdentifier("status")
        hint.setAccessibilityIdentifier("destination")
        for item in [heading, profile, roleLabel, role, rule, empty, intro, transcript, composer,
                     placeholder, editor, send, hint, state, quote] as [NSView] { addSubview(item) }
        let names = config.actors.map { $0.name } + (config.delegate ? ["Luna + DIP"] : [])
        for (i, title) in names.enumerated() {
            let button = NSButton(title: title, target: self, action: #selector(choose(_:)))
            button.tag = i
            button.bezelStyle = .rounded
            button.controlSize = .large
            button.setButtonType(.pushOnPushOff)
            button.setAccessibilityIdentifier("tab-\(i)")
            tabs.append(button)
            addSubview(button)
        }
        refresh()
    }

    required init?(coder: NSCoder) { fatalError() }

    override func layout() {
        super.layout()
        let w = min(960, bounds.width - 64), x = (bounds.width - w) / 2, h = bounds.height
        func put(_ v: NSView, _ left: CGFloat, _ top: CGFloat, _ width: CGFloat, _ height: CGFloat) {
            v.frame = NSRect(x: x + left, y: top, width: width, height: height)
        }
        put(heading, 0, 19, 255, 31)
        put(profile, 260, 25, w-260, 22)
        let tw = min(151, (w - 252) / CGFloat(tabs.count))
        for (i, tab) in tabs.enumerated() { put(tab, CGFloat(i)*tw - 4, 60, tw, 40) }
        put(roleLabel, w-237, 71, 66, 20)
        put(role, w-172, 65, 176, 30)
        put(rule, 0, 111, w, 1)
        put(empty, 0, (h-152)/2, w, 44)
        put(intro, 0, (h-152)/2+48, w, 24)
        put(transcript, -8, 118, w+16, h-307)
        put(state, 1, h-186, w-146, 22)
        put(quote, w-135, h-190, 140, 30)
        put(composer, 0, h-155, w, 133)
        put(placeholder, 18, h-141, w-40, 24)
        put(editor, 5, h-150, w-10, 78)
        put(hint, 18, h-57, w-185, 23)
        put(send, w-155, h-67, 148, 40)
        updateColors()
    }

    func updateColors() {
        composer.layer?.backgroundColor = NSColor.textBackgroundColor.cgColor
        composer.layer?.borderColor = NSColor.separatorColor.cgColor
    }
    override func viewDidChangeEffectiveAppearance() {
        super.viewDidChangeEffectiveAppearance()
        updateColors()
    }
    @objc func choose(_ button: NSButton) {
        selected = button.tag
        refresh()
        window?.makeFirstResponder(input)
    }
    @objc func changeRole() {
        choices[roleTarget] = options[role.indexOfSelectedItem].id
        refresh()
        window?.makeFirstResponder(input)
    }
    func textDidChange(_ notification: Notification) { refresh() }

    // Display the effective recipient before sending. A delegation requires a dedicated tab
    // or an explicit imperative addressed to Luna. Merely mentioning DIP is a direct turn.
    func refresh() {
        let text = input.string.trimmingCharacters(in: .whitespacesAndNewlines)
        placeholder.isHidden = !input.string.isEmpty
        body = text
        active = selected
        let fields = text.split(separator: ":", maxSplits: 1, omittingEmptySubsequences: false)
        if fields.count == 2 {
            let name = fields[0].trimmingCharacters(in: .whitespaces).lowercased()
            let matches = setup.actors.indices.filter { i in
                let a = setup.actors[i]
                let extra = a.primary ? ["luna", "луна"] : (a.provider == "deepseek" ? ["deepseek"] : [])
                return (a.aliases + extra).contains { $0.lowercased() == name }
            }
            if matches.count == 1 {
                active = matches[0]
                body = fields[1].trimmingCharacters(in: .whitespacesAndNewlines)
            }
        }
        if !joint && current.primary && setup.delegate && choices[current.alias] == "orchestrator" &&
            body.range(of: #"^(?:(?:луна|luna|codex)[, ]+)?(?:забрифуй|поручи|спроси|попроси|передай|делегируй)\s+(?:у\s+)?(?:deepseek|дипсик[ау]?|dip|дип[ау]?)\b"#,
                       options: [.regularExpression, .caseInsensitive]) != nil {
            active = setup.actors.count
        }
        for tab in tabs { tab.state = tab.tag == active ? .on : .off; tab.isEnabled = !waiting }
        roleLabel.stringValue = joint ? "Роль DIP" : "Роль"
        var next = setup.roles
        if setup.selected[roleTarget] == "custom" { next.append(Role(id: "custom", title: "Своя инструкция")) }
        if options.count != next.count {
            options = next
            role.removeAllItems()
            role.addItems(withTitles: options.map { $0.title })
        }
        role.selectItem(at: options.firstIndex { $0.id == choices[roleTarget] } ?? 0)
        role.isEnabled = !waiting
        quote.isHidden = lastReply.isEmpty
        quote.isEnabled = !waiting
        input.isEditable = !waiting
        send.isEnabled = !waiting && !body.isEmpty && body.unicodeScalars.count <= 8000
        send.title = waiting ? "Ожидаю…" : (joint ? "Поручить DIP" : "Отправить")
        hint.stringValue = joint ? "Luna → DeepSeek → Luna  ·  1 платный запрос API" :
            current.primary ? "Luna  ·  Enter отправляет, Shift + Enter переносит строку" :
            current.name + "  ·  1 платный запрос API"
        if !waiting {
            state.textColor = .secondaryLabelColor
            state.stringValue = body.unicodeScalars.count > 8000 ? "Сократите сообщение до 8 000 символов." :
                (joint ? "Luna составит задание из этого сообщения и проверит ответ DIP." :
                current.primary ? "Личный диалог с Luna. Доступа к файлам нет." : "Провайдер получит только это сообщение и роль.")
        }
    }

    func append(_ title: String, _ text: String, _ color: NSColor) {
        empty.isHidden = true
        intro.isHidden = true
        let value = NSMutableAttributedString(string: title + "\n", attributes: [
            .font: NSFont.systemFont(ofSize: 13, weight: .semibold), .foregroundColor: color])
        let style = NSMutableParagraphStyle()
        style.paragraphSpacingBefore = 4
        style.lineSpacing = 3
        value.append(NSAttributedString(string: text + "\n\n", attributes: [
            .font: NSFont.systemFont(ofSize: 16), .foregroundColor: NSColor.labelColor, .paragraphStyle: style]))
        history.textStorage?.append(value)
        history.scrollToEndOfDocument(nil)
    }

    @objc func insertReply() {
        guard !waiting, !lastReply.isEmpty else { return }
        let block = lastReply.components(separatedBy: "\n").map { "> " + $0 }.joined(separator: "\n")
        input.string += (input.string.isEmpty ? "" : "\n\n") + block + "\n\n"
        window?.makeFirstResponder(input)
        input.setSelectedRange(NSRange(location: (input.string as NSString).length, length: 0))
        input.scrollToEndOfDocument(nil)
        refresh()
    }

    @objc func submit() {
        guard send.isEnabled && !waiting, options.indices.contains(role.indexOfSelectedItem) else { return }
        let visible = options[role.indexOfSelectedItem]
        choices[roleTarget] = visible.id
        waiting = true
        append("Вы  →  " + recipient + "   ·   " + visible.title, body, .secondaryLabelColor)
        state.stringValue = joint ? "Luna готовит задание, ожидаю ответ DIP и проверку…" : "Жду ответ · " + recipient
        refresh()
        emit(["action": joint ? "delegate" : "message", "alias": current.alias, "role": visible.id, "text": body])
    }

    func reply(_ packet: Packet) {
        guard waiting else { return }
        if let task = packet["task"] as? String, let dip = packet["dip"] as? String {
            lastReply = dip
            append("Luna  →  DIP", task, .systemTeal)
            append("DeepSeek · DIP  →  Luna", dip, .systemIndigo)
        }
        let success = packet["status"] as? String == "ok"
        if success, let result = packet["output_text"] as? String {
            lastReply = result
            append(joint ? "Luna  ·  Проверка" : current.name, result, current.primary ? .systemTeal : .systemIndigo)
        }
        waiting = false
        if success || packet["dip"] != nil {
            input.string = ""
            input.undoManager?.removeAllActions()
        }
        refresh()
        if !success {
            let error = packet["human_message"] as? String ?? "Ответ не подтверждён."
            append(packet["dip"] != nil ? "DIP ответил. Проверка не завершена" : "Ошибка", error, .systemRed)
            state.textColor = .systemRed
            state.stringValue = error
        }
        window?.makeFirstResponder(input)
    }
}

final class Application: NSObject, NSApplicationDelegate, NSWindowDelegate {
    let chat: Chat
    let window: NSWindow

    init(_ setup: Setup) {
        chat = Chat(setup)
        window = NSWindow(contentRect: chat.frame, styleMask: [.titled, .closable, .miniaturizable, .resizable],
                          backing: .buffered, defer: false)
        super.init()
    }

    func focus() {
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
        window.makeFirstResponder(chat.input)
    }

    func applicationDidFinishLaunching(_ notification: Notification) {
        let menu = NSMenu()
        let app = menu.addItem(withTitle: "Codex Custom", action: nil, keyEquivalent: "")
        let main = NSMenu()
        main.addItem(withTitle: "Закрыть окно", action: #selector(NSWindow.performClose(_:)), keyEquivalent: "w")
        main.addItem(withTitle: "Завершить Codex Custom", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        app.submenu = main
        let edit = menu.addItem(withTitle: "Правка", action: nil, keyEquivalent: "")
        let actions = NSMenu(title: "Правка")
        for (title, command, key) in [("Отменить","undo:","z"), ("Вырезать","cut:","x"),
                                     ("Копировать","copy:","c"), ("Вставить","paste:","v"),
                                     ("Выделить всё","selectAll:","a")] {
            actions.addItem(withTitle: title, action: NSSelectorFromString(command), keyEquivalent: key)
        }
        edit.submenu = actions
        NSApp.mainMenu = menu
        let icon = NSImage(size: NSSize(width: 128, height: 128), flipped: false) { _ in
            NSColor(calibratedRed: 0.11, green: 0.31, blue: 0.25, alpha: 1).setFill()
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
        window.contentView = chat
        window.contentMinSize = NSSize(width: 790, height: 500)
        window.center()
        focus()
        emit(["event": "ready", "window": window.windowNumber])
        DispatchQueue.global(qos: .userInitiated).async {
            while let line = readLine(), let obj = try? JSONSerialization.jsonObject(with: Data(line.utf8)) as? Packet {
                DispatchQueue.main.async {
                    if obj["event"] as? String == "focus" { self.focus() }
                    else if obj["event"] as? String == "reply" { self.chat.reply(obj) }
                }
            }
            DispatchQueue.main.async { NSApp.terminate(nil) }
        }
    }

    func windowWillClose(_ notification: Notification) { NSApp.terminate(nil) }
    func applicationSupportsSecureRestorableState(_ app: NSApplication) -> Bool { true }
}

guard let first = readLine(), let setup = try? JSONDecoder().decode(Setup.self, from: Data(first.utf8)),
      !setup.actors.isEmpty else { exit(1) }
let app = NSApplication.shared
app.setActivationPolicy(.regular)
let delegate = Application(setup)
app.delegate = delegate
app.run()
