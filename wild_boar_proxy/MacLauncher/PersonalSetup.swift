// SPDX-FileCopyrightText: 2026 Kirill Ponomarev
// SPDX-License-Identifier: AGPL-3.0-or-later
import AppKit
import Darwin

/// A one-shot child with its own pipes. No login data enters ControllerPipe.
final class PersonalSetup {
    static let operations = ["profile_logout", "profile_renew", "profile_remove"]
    private var operation = ""
    private let executable: URL
    private let parent: NSWindow
    private var running: Process?
    private var input: FileHandle?
    private var progress: NSAlert?
    private var completion: ((String?) -> Void)?
    private enum Phase { case idle, label, confirming, requesting, device, review, saving }
    private var phase = Phase.idle

    init(_ executable: URL, in window: NSWindow) {
        self.executable = executable
        parent = window
    }

    private func send(_ packet: Packet) throws {
        guard let input else { throw CocoaError(.fileWriteUnknown) }
        var data = try JSONSerialization.data(withJSONObject: packet)
        data.append(10)
        try input.write(contentsOf: data)
    }

    func begin(addingTo revision: String? = nil, _ done: @escaping (String?) -> Void) {
        guard phase == .idle, parent.attachedSheet == nil else {
            done("Сначала закройте предыдущее окно входа.")
            return
        }
        completion = done
        phase = .label
        let sheet = NSAlert()
        sheet.messageText = revision == nil ? "Отдельный профиль Codex" : "Добавить профиль Codex"
        sheet.informativeText = "Назовите профиль на этом Mac. Вход пройдёт на сайте OpenAI. Проверьте там аккаунт перед подтверждением."
        let label = NSTextField(frame: NSRect(x: 0, y: 0, width: 310, height: 26))
        label.placeholderString = "Имя профиля"
        label.stringValue = revision == nil ? "Codex Custom" : ""
        label.setAccessibilityLabel("Имя профиля WBP")
        sheet.accessoryView = label
        sheet.addButton(withTitle: "Получить код")
        sheet.addButton(withTitle: "Отмена")
        sheet.window.initialFirstResponder = label
        sheet.beginSheetModal(for: parent) { [weak self] answer in
            guard let self, self.phase == .label else { return }
            guard answer == .alertFirstButtonReturn else { self.finish(nil); return }
            let name = label.stringValue.clean
            guard (1...40).contains(name.unicodeScalars.count) else {
                self.finish("Имя должно содержать от 1 до 40 символов.")
                return
            }
            self.start(label: name, addingTo: revision)
        }
    }

    func manage(_ action: String, selection: String, _ done: @escaping (String?) -> Void) {
        guard phase == .idle, parent.attachedSheet == nil, !selection.isEmpty,
              Self.operations.contains(action) else {
            done("Обновите список профилей и повторите действие.")
            return
        }
        operation = action
        completion = done
        start(label: "", addingTo: selection)
    }

    private func start(label: String, addingTo revision: String?) {
        let task = Process(), requests = Pipe(), replies = Pipe()
        task.executableURL = executable
        task.currentDirectoryURL = URL(fileURLWithPath: "/")
        task.arguments = ["--native-setup"]
        task.environment = ["PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "LANG": "en_US.UTF-8",
                            "TMPDIR": NSTemporaryDirectory(), "WBP_BOOT_EVENTS": "1"]
        task.standardInput = requests
        task.standardOutput = replies
        task.standardError = FileHandle.nullDevice
        phase = operation.isEmpty ? .requesting : .confirming
        do {
            try task.run()
            running = task
            input = requests.fileHandleForWriting
            if let revision, !operation.isEmpty {
                try send(["action":operation, "selection":revision])
            } else if let revision {
                try send(["action": "add", "label": label, "selection": revision])
            } else {
                try send(["action": "begin", "label": label])
            }
        } catch { finish("Не удалось начать отдельный вход."); return }
        if operation.isEmpty {
            showProgress("Получаю код входа…", "Проверяю установленное приложение и пустой профиль.")
        }
        let reader = replies.fileHandleForReading
        DispatchQueue.global(qos: .userInitiated).async { [weak self] in
            defer { try? reader.close() }
            var buffer = Data()
            var bytes = [UInt8](repeating: 0, count: 4096)
            while true {
                let read = bytes.withUnsafeMutableBytes { Darwin.read(reader.fileDescriptor, $0.baseAddress!, $0.count) }
                if read < 0 && errno == EINTR { continue }
                guard read > 0 else { break }
                buffer.append(contentsOf: bytes.prefix(read))
                if buffer.count > 8192 { break }
                while let end = buffer.firstIndex(of: 10) {
                    let line = Data(buffer[..<end])
                    buffer.removeSubrange(...end)
                    DispatchQueue.main.async { [weak self] in
                        guard let self, self.running === task else { return }
                        self.receive(line)
                    }
                }
            }
            DispatchQueue.main.async { [weak self] in
                guard let self, self.running === task else { return }
                self.finish("Не удалось подтвердить результат. Обновите статус.")
            }
        }
    }

    private func hideProgress() {
        guard let current = progress else { return }
        progress = nil
        if current.window.sheetParent === parent { parent.endSheet(current.window, returnCode: .abort) }
    }

    private func showProgress(_ title: String, _ detail: String) {
        if let sheet = progress {
            sheet.messageText = title
            sheet.informativeText = detail
            sheet.layout()
            return
        }
        let sheet = NSAlert()
        sheet.messageText = title
        sheet.informativeText = detail
        sheet.addButton(withTitle: "Отмена").keyEquivalent = "\u{1b}"
        progress = sheet
        sheet.beginSheetModal(for: parent) { [weak self, weak sheet] answer in
            guard let self, let sheet, self.progress === sheet, answer != .abort else { return }
            self.progress = nil
            self.finish(nil)
        }
    }

    private func receive(_ line: Data) {
        let failure = "Действие с профилем не подтверждено. Обновите статус."
        guard let packet = (try? JSONSerialization.jsonObject(with: line)) as? Packet else {
            finish(failure)
            return
        }
        if packet.s("status") == "blocked" {
            finish(packet.s("human_message").isEmpty ? failure : packet.s("human_message"))
            return
        }
        switch phase {
        case .confirming:
            let nonce = packet.s("nonce")
            guard packet.s("event") == "accountAction", packet.s("operation") == operation,
                  (1...32).contains(packet.n("number")), !packet.s("label").isEmpty,
                  nonce.range(of: "^[a-f0-9]{32}$", options: .regularExpression) != nil else {
                finish(failure)
                return
            }
            confirmAccount(packet, nonce: nonce)
        case .requesting:
            let code = packet.s("code")
            guard packet.s("event") == "device", packet.s("url") == "https://auth.openai.com/codex/device",
                  code.range(of: "^[A-Z0-9-]{6,20}$", options: .regularExpression) != nil else {
                finish(failure)
                return
            }
            phase = .device
            showProgress("Код входа  \(code)", "Откройте в приватном окне браузера\nhttps://auth.openai.com/codex/device\n\nВведите код только на этой странице OpenAI. Проверьте выбранный аккаунт. После входа вернитесь в WBP.")
        case .device:
            let nonce = packet.s("nonce")
            guard packet.s("event") == "review", !packet.s("label").isEmpty, !packet.s("account").isEmpty,
                  !packet.s("workspace").isEmpty, !packet.s("plan").isEmpty, packet.n("models") > 0,
                  nonce.range(of: "^[a-f0-9]{32}$", options: .regularExpression) != nil else {
                finish(failure)
                return
            }
            phase = .review
            hideProgress()
            let sheet = NSAlert()
            sheet.messageText = "Сохранить профиль «\(packet.s("label"))»?"
            sheet.informativeText = "\(packet.s("account"))  ·  \(packet.s("plan"))\nРабочая область \(packet.s("workspace"))\nДоступно моделей  \(packet.n("models"))\n\nПроверьте аккаунт. Запуск Codex выполняется отдельно. Внешние API могут получать задачи и списывать плату."
            let box = NSButton(checkboxWithTitle: "Разрешить внешние API в этом профиле", target: nil, action: nil)
            box.state = .off
            box.sizeToFit()
            sheet.accessoryView = box
            sheet.addButton(withTitle: "Сохранить профиль")
            sheet.addButton(withTitle: "Отмена")
            progress = sheet
            sheet.beginSheetModal(for: parent) { [weak self, weak sheet] answer in
                guard let self, let sheet, self.progress === sheet, self.phase == .review else { return }
                self.progress = nil
                guard answer == .alertFirstButtonReturn else { self.finish(nil); return }
                self.phase = .saving
                do { try self.send(["action": "confirm", "nonce": nonce, "external": box.state == .on]) }
                catch { self.finish(failure) }
            }
        case .saving:
            let committed = operation.isEmpty ? packet.b("created") : packet.s("completed") == operation
            guard packet.s("status") == "ok", packet.s("machine_error_code") == "OK", committed else {
                finish(failure)
                return
            }
            finish(nil)
        default:
            finish(failure)
        }
    }

    private func confirmAccount(_ packet: Packet, nonce: String) {
        let sheet = NSAlert()
        let label = "№\(packet.n("number")) «\(packet.s("label"))»"
        let title: String
        switch operation {
        case "profile_logout":
            title = "Выйти из аккаунта"
            sheet.messageText = "Выйти из \(label)?"
            sheet.informativeText = "Вход в Codex этого профиля завершится. История, настройки и ключи останутся на Mac. Внешние вызовы отключатся. Для возврата нужен тот же аккаунт и рабочая область."
        case "profile_renew":
            title = "Получить код"
            sheet.messageText = "Войти снова в \(label)?"
            sheet.informativeText = "Выберите прежний аккаунт и рабочую область. При несовпадении или отмене WBP завершит новый вход. Другие профили не изменятся."
        case "profile_remove":
            title = "Удалить локальный профиль"
            sheet.alertStyle = .warning
            sheet.messageText = "Удалить с этого Mac профиль \(label)?"
            sheet.informativeText = "Локальные чаты, настройки, ключи и файлы внутри папки профиля будут безвозвратно удалены. Аккаунт у провайдера и проекты вне этой папки сохранятся."
        default:
            finish("Обновите профиль.")
            return
        }
        // Return and Escape must never approve data loss.
        sheet.addButton(withTitle: "Отмена").keyEquivalent = "\r"
        sheet.addButton(withTitle: title).keyEquivalent = ""
        if operation == "profile_remove" { sheet.buttons.last?.hasDestructiveAction = true }
        progress = sheet
        sheet.beginSheetModal(for: parent) { [weak self, weak sheet] answer in
            guard let self, let sheet, self.progress === sheet, self.phase == .confirming else { return }
            self.progress = nil
            guard answer == .alertSecondButtonReturn else { self.finish(nil); return }
            let renew = self.operation == "profile_renew"
            self.phase = renew ? .requesting : .saving
            do { try self.send(["action":"approve", "operation":self.operation, "nonce":nonce]) }
            catch { self.finish("Повторите проверку статуса."); return }
            if renew { self.showProgress("Получаю код входа…", "Проверяю отдельный профиль.") }
        }
    }

    private func finish(_ message: String?) {
        phase = .idle
        operation = ""
        hideProgress()
        // EOF asks only our setup subprocess to discard the pending login.
        try? input?.close()
        input = nil
        let retiringSetup = running
        running = nil
        let done = completion
        completion = nil
        // Wait off the main queue until the one-shot child releases its installation lock.
        if let child = retiringSetup, child.isRunning {
            DispatchQueue.global(qos: .userInitiated).async {
                let limit = DispatchTime.now() + .seconds(5)
                while child.isRunning && DispatchTime.now() < limit { Thread.sleep(forTimeInterval: 0.02) }
                DispatchQueue.main.async {
                    done?(child.isRunning ? "Вход завершается. Повторите проверку позже." : message)
                }
            }
        } else {
            done?(message)
        }
    }
}
