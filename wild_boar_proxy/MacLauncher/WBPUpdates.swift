// SPDX-FileCopyrightText: 2026 Kirill Ponomarev
// SPDX-License-Identifier: AGPL-3.0-or-later
import AppKit
import CryptoKit
import UniformTypeIdentifiers

// Manual handoff only. Never mount, execute, replace or upload the selected file.
enum WBPUpdates {
    private static let beforeReplacement =
        "Перед заменой завершите запросы, сохраните черновики и закройте Custom. " +
        "В WBP выберите «Файл → Создать копию для отката…». Убедитесь, что копия сохранена на этом Mac, " +
        "затем закройте WBP. Оставьте прежний DMG для возврата."

    enum Channel: String, CaseIterable {
        case stable, beta
        var title: String { self == .stable ? "Стабильный" : "Тестовый" }
        var page: URL {
            let base = "https://github.com/KirPonomarev/wild-boar-proxy/releases"
            return URL(string: self == .stable ? base + "/latest" : base)!
        }
    }

    struct Image {
        let url: URL
        let version: String

        init?(_ url: URL, channel: Channel) {
            let name = url.lastPathComponent
            let prefix = "WildBoarProxy-", suffix = "-arm64-\(channel.rawValue).dmg"
            guard url.isFileURL, name.hasPrefix(prefix), name.hasSuffix(suffix) else { return nil }
            let value = String(name.dropFirst(prefix.count).dropLast(suffix.count))
            let part = "(0|[1-9][0-9]{0,5})"
            guard value.range(of: "\\A\(part)\\.\(part)\\.\(part)\\z", options: .regularExpression) != nil
            else { return nil }
            self.url = url
            version = value
        }

        func checksum(_ text: String) -> String? {
            guard text.utf8.count <= 256 else { return nil }
            let parts = text.split(whereSeparator: \.isWhitespace)
            guard parts.count == 1 || (parts.count == 2 && parts[1] == url.lastPathComponent),
                  parts[0].utf8.count == 64, parts[0].allSatisfy({ $0.isASCII && $0.isHexDigit })
            else { return nil }
            return parts[0].lowercased()
        }

        func matches(_ expected: String) -> Bool {
            let fd = Darwin.open(url.path, O_RDONLY | O_NOFOLLOW | O_NONBLOCK | O_CLOEXEC)
            guard fd >= 0 else { return false }
            let file = FileHandle(fileDescriptor: fd, closeOnDealloc: true)
            defer { try? file.close() }
            var before = stat(), after = stat()
            guard fstat(fd, &before) == 0, before.st_mode & S_IFMT == S_IFREG,
                  (1...150 * 1024 * 1024).contains(before.st_size) else { return false }
            var hash = SHA256(), remaining = before.st_size
            while remaining > 0 {
                guard let block = try? file.read(upToCount: min(1024 * 1024, Int(remaining))),
                      !block.isEmpty else { return false }
                remaining -= off_t(block.count)
                hash.update(data: block)
            }
            guard lstat(url.path, &after) == 0, before.st_dev == after.st_dev,
                  before.st_ino == after.st_ino, before.st_size == after.st_size,
                  before.st_mtimespec.tv_sec == after.st_mtimespec.tv_sec,
                  before.st_mtimespec.tv_nsec == after.st_mtimespec.tv_nsec else { return false }
            return hash.finalize().map { String(format: "%02x", $0) }.joined() == expected
        }

        func caption(current: String) -> String {
            switch version.compare(current, options: .numeric) {
            case .orderedAscending: return "Возврат к \(version). Проверьте совместимость настроек."
            case .orderedSame: return "Версия \(version) уже установлена."
            case .orderedDescending: return "Обновление с \(current) до \(version)."
            }
        }
    }

    private static var current: String {
        Bundle.main.infoDictionary?["CFBundleShortVersionString"] as? String ?? "—"
    }

    static func show(in window: NSWindow, open: @escaping (URL) -> Bool = { NSWorkspace.shared.open($0) },
                     select: @escaping (NSWindow, Channel) -> Void = choose) {
        guard window.attachedSheet == nil else { return }
        let alert = NSAlert()
        alert.messageText = "Обновления WBP"
        alert.informativeText = "Установлена версия \(current) · Apple Silicon\n\nЗагрузите DMG из GitHub Releases. Для тестовой версии выберите выпуск с пометкой Pre-release.\n\n" + beforeReplacement
        let choice = NSSegmentedControl(labels: Channel.allCases.map(\.title), trackingMode: .selectOne, target: nil, action: nil)
        choice.selectedSegment = 0
        choice.sizeToFit()
        alert.accessoryView = choice
        alert.addButton(withTitle: "Открыть GitHub")
        alert.addButton(withTitle: "Сверить DMG…")
        alert.addButton(withTitle: "Отмена")
        alert.beginSheetModal(for: window) { response in
            guard Channel.allCases.indices.contains(choice.selectedSegment) else { return }
            let channel = Channel.allCases[choice.selectedSegment]
            if response == .alertFirstButtonReturn {
                if !open(channel.page) { notice(window, "Не удалось открыть GitHub", channel.page.absoluteString) }
            } else if response == .alertSecondButtonReturn {
                select(window, channel)
            }
        }
    }

    private static func choose(in window: NSWindow, channel: Channel) {
        let panel = NSOpenPanel()
        panel.message = "\(channel.title) канал · Выберите DMG для Apple Silicon"
        panel.prompt = "Выбрать"
        panel.resolvesAliases = false
        panel.allowedContentTypes = [.diskImage]
        panel.beginSheetModal(for: window) { response in
            guard response == .OK, let url = panel.url else { return }
            guard let image = Image(url, channel: channel) else {
                notice(window, "Проверьте канал и имя файла", "Ожидается WildBoarProxy-X.Y.Z-arm64-\(channel.rawValue).dmg")
                return
            }
            requestChecksum(in: window, image: image)
        }
    }

    static func requestChecksum(in window: NSWindow, image: Image, retry: Bool = false) {
        let form = NSAlert()
        form.messageText = retry ? "Проверьте формат SHA-256" : "Сверить SHA-256"
        form.informativeText = "\(image.url.lastPathComponent)\n\(image.caption(current: current))\n\nСкопируйте 64 знака из описания этой версии на GitHub или строку из её файла .sha256."
        let field = NSTextField(frame: NSRect(x: 0, y: 0, width: 330, height: 24))
        field.placeholderString = "SHA-256 из GitHub Releases"
        field.cell?.isScrollable = true
        form.accessoryView = field
        form.window.initialFirstResponder = field
        form.addButton(withTitle: "Сверить")
        form.addButton(withTitle: "Отмена")
        form.beginSheetModal(for: window) { response in
            guard response == .alertFirstButtonReturn else { return }
            guard let expected = image.checksum(field.stringValue) else {
                requestChecksum(in: window, image: image, retry: true)
                return
            }
            DispatchQueue.global(qos: .userInitiated).async {
                let ok = image.matches(expected)
                DispatchQueue.main.async {
                    if ok {
                        notice(window, "SHA-256 совпадает", "\(image.url.lastPathComponent)\n\nПодпись локальная. Проверяйте источник загрузки.\n\n" + beforeReplacement)
                    } else {
                        notice(window, "Проверка не пройдена", "Файл недоступен или его SHA-256 отличается. Не устанавливайте этот образ.")
                    }
                }
            }
        }
    }

    private static func notice(_ window: NSWindow, _ title: String, _ details: String) {
        let alert = NSAlert()
        alert.messageText = title
        alert.informativeText = details
        alert.addButton(withTitle: "Закрыть")
        alert.beginSheetModal(for: window)
    }
}
