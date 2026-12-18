// SPDX-FileCopyrightText: 2026 Kirill Ponomarev
// SPDX-License-Identifier: AGPL-3.0-or-later
import AppKit
import UniformTypeIdentifiers

// The file picker and preview stay in WBP. The native controller owns the schema and the roster.
enum SettingsTransfer {
    static let limit = 48 * 1024
    enum Operation { case exportFile, importFile, backup, restore }

    static func read(_ url: URL) throws -> String {
        guard url.isFileURL, url.pathExtension.lowercased() == "json" else { throw CocoaError(.fileReadUnsupportedScheme) }
        let fd = Darwin.open(url.path, O_RDONLY | O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK)
        guard fd >= 0 else { throw CocoaError(.fileReadNoPermission) }
        let file = FileHandle(fileDescriptor: fd, closeOnDealloc: true)
        defer { try? file.close() }
        var info = stat()
        guard fstat(fd, &info) == 0, info.st_mode & S_IFMT == S_IFREG, (1...limit).contains(Int(info.st_size)),
              let raw = try file.read(upToCount: limit + 1), raw.count == info.st_size,
              let text = String(data: raw, encoding: .utf8) else { throw CocoaError(.fileReadCorruptFile) }
        return text
    }

    static func write(_ text: String, to url: URL) throws {
        guard url.isFileURL, url.pathExtension.lowercased() == "json",
              (1...limit).contains(text.utf8.count) else { throw CocoaError(.fileWriteUnknown) }
        // Never overwrite an earlier backup, even when the save panel offers to replace it.
        let fd = Darwin.open(url.path, O_WRONLY | O_CLOEXEC | O_CREAT | O_EXCL | O_NOFOLLOW, 0o600)
        guard fd >= 0 else { throw CocoaError(.fileWriteFileExists) }
        let file = FileHandle(fileDescriptor: fd, closeOnDealloc: true)
        defer { try? file.close() }
        try file.write(contentsOf: Data(text.utf8))
        try file.synchronize()
    }

    static func review(in window: NSWindow, summary: String, operation: Operation, done: @escaping (Bool) -> Void) {
        let prompt = NSAlert()
        let action: String
        switch operation {
        case .exportFile:
            prompt.messageText = "Сохранить настройки команды?"
            prompt.informativeText = "Проверьте содержимое файла. Аккаунт, ключи, история и разрешения остаются на этом Mac."
            action = "Сохранить как…"
        case .importFile:
            prompt.messageText = "Применить настройки команды?"
            prompt.informativeText = "Проверьте участников, инструкции и адреса API на этом Mac. Роли и график на пульте изменятся. Запросы к моделям не отправляются."
            action = "Применить"
        case .backup:
            prompt.messageText = "Создать копию для отката?"
            prompt.informativeText = "Копия сохранится только на этом Mac в выбранном отдельном профиле WBP. Проверьте настройки и текст инструкций перед сохранением."
            action = "Создать копию"
        case .restore:
            prompt.messageText = "Восстановить настройки из копии?"
            prompt.informativeText = "Копия заменит текущие настройки команды в этом профиле. Проверьте состав, инструкции и адреса API. Запросы к моделям не отправляются."
            action = "Восстановить"
        }
        let box = NSScrollView(frame: NSRect(x: 0, y: 0, width: 376, height: 205))
        box.hasVerticalScroller = true
        box.borderType = .bezelBorder
        let text = NSTextView(frame: NSRect(origin: .zero, size: box.contentSize))
        text.isEditable = false
        text.isRichText = false
        text.isVerticallyResizable = true
        text.autoresizingMask = [.width]
        text.textContainer?.widthTracksTextView = true
        text.textContainerInset = NSSize(width: 6, height: 6)
        text.font = .monospacedSystemFont(ofSize: 12, weight: .regular)
        text.string = summary
        box.documentView = text
        prompt.accessoryView = box
        prompt.addButton(withTitle: "Отмена")
        prompt.addButton(withTitle: action)
        prompt.beginSheetModal(for: window) { response in
            done(response == .alertSecondButtonReturn)
        }
    }

    static func chooseBackup(in window: NSWindow, backups: [Packet], done: @escaping (String) -> Void) {
        let prompt = NSAlert()
        prompt.messageText = "Выберите копию для восстановления"
        prompt.informativeText = "Доступны копии этого профиля на этом Mac. Сначала вы увидите состав и настройки."
        let picker = NSPopUpButton(frame: NSRect(x: 0, y: 0, width: 380, height: 28), pullsDown: false)
        picker.setAccessibilityLabel("Копии для отката")
        for item in backups {
            // Captions can coincide. Bind the choice to the row, never to its title.
            picker.menu?.addItem(withTitle: item.s("caption"), action: nil, keyEquivalent: "")
        }
        picker.selectItem(at: 0)
        prompt.accessoryView = picker
        prompt.addButton(withTitle: "Отмена")
        prompt.addButton(withTitle: "Посмотреть")
        prompt.beginSheetModal(for: window) { response in
            let index = picker.indexOfSelectedItem
            guard response == .alertSecondButtonReturn, backups.indices.contains(index) else { return }
            done(backups[index].s("id"))
        }
    }

    static func chooseTeam(in window: NSWindow, local: [String], incoming: [String], unavailable: [String],
                           done: @escaping (([Int], [Int])?) -> Void) {
        let prompt = NSAlert()
        prompt.messageText = "Выберите до трёх участников API"
        prompt.informativeText = "Отметьте хотя бы одного участника из файла. Перед применением вы увидите, кто покинет команду и как изменятся номера."
        if !unavailable.isEmpty {
            prompt.informativeText += "\n\nНедоступные подключения будут пропущены — " + unavailable.joined(separator: ", ")
        }
        prompt.addButton(withTitle: "Отмена")
        let next = prompt.addButton(withTitle: "Посмотреть")
        let selection = TeamSelection(local: local, incoming: incoming, next: next)
        prompt.accessoryView = selection.view
        prompt.beginSheetModal(for: window) { response in
            done(response == .alertSecondButtonReturn && selection.valid ? (selection.keep, selection.take) : nil)
        }
    }

    private final class TeamSelection: NSObject {
        let view: NSView
        private let next: NSButton
        private let count = NSTextField(labelWithString: "")
        private var local = [NSButton](), incoming = [NSButton]()
        var keep: [Int] { local.indices.filter { local[$0].state == .on } }
        var take: [Int] { incoming.indices.filter { incoming[$0].state == .on } }
        var valid: Bool { !take.isEmpty && keep.count + take.count <= 3 }

        init(local: [String], incoming: [String], next: NSButton) {
            self.next = next
            let height = CGFloat(local.count + incoming.count + (local.isEmpty ? 2 : 3)) * 26
            view = NSView(frame: NSRect(x: 0, y: 0, width: 400, height: height))
            super.init()
            var y = height
            func add(_ field: NSView) {
                y -= 26
                field.frame = NSRect(x: 0, y: y, width: 400, height: 24)
                view.addSubview(field)
            }
            func group(_ title: String, _ names: [String], selected: Bool) -> [NSButton] {
                let heading = NSTextField(labelWithString: title)
                heading.font = .boldSystemFont(ofSize: 13)
                add(heading)
                return names.map { name in
                    let button = NSButton(checkboxWithTitle: name, target: self, action: #selector(update))
                    button.state = selected ? .on : .off
                    button.toolTip = name
                    button.setAccessibilityLabel(title + " · " + name)
                    button.cell?.lineBreakMode = .byTruncatingMiddle
                    add(button)
                    return button
                }
            }
            if !local.isEmpty { self.local = group("Оставить в команде", local, selected: true) }
            self.incoming = group("Добавить из файла", incoming, selected: false)
            add(count)
            update()
        }

        @objc private func update() {
            let total = keep.count + take.count
            count.stringValue = take.isEmpty ? "Выберите участника из файла." :
                total > 3 ? "Выбрано \(total). Оставьте не больше трёх." : "Выбрано \(total) из 3"
            next.isEnabled = valid
        }
    }

    static func save(in window: NSWindow, contents: String, report: @escaping (Bool) -> Void) {
        let panel = NSSavePanel()
        panel.allowedContentTypes = [.json]
        panel.nameFieldStringValue = "WBP-settings.json"
        panel.message = "Выберите новое имя. Предыдущие копии не перезаписываются."
        panel.beginSheetModal(for: window) { response in
            guard response == .OK, let url = panel.url else { return }
            do { try write(contents, to: url); report(true) }
            catch { report(false) }
        }
    }

    static func choose(in window: NSWindow, completion: @escaping (String?) -> Void) {
        let panel = NSOpenPanel()
        panel.allowedContentTypes = [.json]
        panel.message = "Настройки команды WBP · Вход и ключи подключаются отдельно"
        panel.prompt = "Посмотреть"
        panel.resolvesAliases = false
        panel.beginSheetModal(for: window) { response in
            guard response == .OK, let url = panel.url else { return }
            completion(try? read(url))
        }
    }
}
