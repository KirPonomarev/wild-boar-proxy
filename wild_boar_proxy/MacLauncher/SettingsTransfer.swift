// SPDX-FileCopyrightText: 2026 Kirill Ponomarev
// SPDX-License-Identifier: AGPL-3.0-or-later
import AppKit
import UniformTypeIdentifiers

// The file picker and preview stay in WBP. The native controller owns the schema and the roster.
enum SettingsTransfer {
    static let limit = 48 * 1024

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

    static func review(in window: NSWindow, summary: String, exporting: Bool, done: @escaping (Bool) -> Void) {
        let prompt = NSAlert()
        prompt.messageText = exporting ? "Сохранить настройки команды?" : "Применить настройки команды?"
        prompt.informativeText = exporting
            ? "Проверьте содержимое файла. Аккаунт, ключи, история и разрешения остаются на этом Mac."
            : "Проверьте имена и инструкции. Знак + отмечает новых участников. Для них нужны местные подключения. Роли и график на пульте изменятся. Запросы отправлены не будут."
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
        prompt.addButton(withTitle: exporting ? "Сохранить как…" : "Применить")
        prompt.beginSheetModal(for: window) { response in
            done(response == .alertSecondButtonReturn)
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
