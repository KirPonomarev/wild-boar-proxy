// SPDX-FileCopyrightText: 2026 Kirill Ponomarev
// SPDX-License-Identifier: AGPL-3.0-or-later
import AppKit

final class Files: Surface, NSSearchFieldDelegate {
    unowned let app: Application
    var data: Packet
    var mode: String
    var file = ""
    var output = ""
    let back = Click("К чату", "filesBack", symbol: "chevron.left")
    let name = label("", 21, .semibold, .labelColor)
    let scope = label("", 13)
    let folder = Click("Сменить", "changeFolder", symbol: "folder")
    let unlink = Click("Отключить", "closeProject")
    let panel = Surface(), previewPane = Surface()
    let search = NSSearchField()
    let list = NSScrollView(), entries = Surface()
    let count = label("", 12, .medium)
    let selected = label("", 12, .medium)
    let reload = Click("", "refreshFiles", symbol: "arrow.clockwise", flat: true)
    let select = Click("Прикрепить файл", "toggleFile", symbol: "paperclip")
    let clear = Click("Снять выбор", "clearFiles")
    let caption = label("", 14, .semibold, .labelColor)
    let contents = NSTextView()
    lazy var viewer = textArea(contents, false, "fileText", mono: true)
    let diff = Click("Изменения", "showDiff", symbol: "plus.forwardslash.minus")
    let apply = Click("Применить", "apply", primary: true)
    let discard = Click("Отклонить", "discard")
    let undo = Click("Откатить правку", "undo")
    let recipe = popup("recipe", "Проверка в изолированной копии")
    let run = Click("Проверить копию", "run", symbol: "play")
    let quote = Click("Вставить в чат", "quoteOutput")
    let status = wrap("")
    let recipes = ["syntax", "unittest", "pytest", "node"]
    var available: [String] { data.strings("files") }
    var attached: [String] { data.strings("selected") }
    var pending: Bool { !data.s("change").isEmpty }

    init(_ host: Application, _ project: Packet, _ start: String) {
        app = host
        data = project
        mode = start
        super.init(frame: .zero)
        add(back, name, scope, folder, unlink, panel, previewPane, diff, undo, discard, apply, recipe, run, quote, status)
        panel.add(search, list, selected, clear, count, reload)
        previewPane.add(caption, viewer, select)
        search.delegate = self
        search.placeholderString = "Фильтр файлов"
        search.identify("filterFiles")
        list.documentView = entries
        list.drawsBackground = false
        list.hasVerticalScroller = true
        reload.toolTip = "Обновить список"
        reload.setAccessibilityLabel("Обновить список")
        recipe.options(["Python · Синтаксис", "Python · unittest", "Python · pytest", "Node · test"])
        status.identify("filesStatus")
        scope.identify("scope")
        name.identify("projectName")
        count.identify("fileCount")
        selected.identify("selectedFiles")
        caption.identify("fileTitle")
        back.bind { [weak self] in self?.app.showChat() }
        folder.bind { [weak self] in self?.app.chat.chooseFolder() }
        unlink.bind { [weak self] in self?.app.request(["action": "closeProject"]) }
        reload.bind { [weak self] in self?.app.request(["action": "files"]) }
        select.bind { [weak self] in self?.toggle() }
        clear.bind { [weak self] in self?.app.request(["action": "attach", "files": [String]()]) }
        diff.bind { [weak self] in self?.showDiff() }
        discard.bind { [weak self] in self?.respondToDiff(false) }
        apply.bind { [weak self] in self?.respondToDiff(true) }
        undo.bind { [weak self] in self?.rollback() }
        run.bind { [weak self] in self?.check() }
        quote.bind { [weak self] in self?.insertResult() }
        status.stringValue = "Изолированные проверки выполняются на копии доступных исходников без сети."
        if mode == "diff" { showDiff() } else { showIntro() }
        updateList()
        refresh()
    }
    required init?(coder: NSCoder) { fatalError() }

    override func layout() {
        super.layout()
        let w = bounds.width, h = bounds.height
        let left = min(340, w * 0.3)
        fill(.textBackgroundColor)
        back.rect(19, 17, 107, 34)
        name.rect(142, 19, w - 460, 32)
        scope.rect(26, 61, w - 56, 32)
        folder.rect(w - 281, 17, 129, 34)
        unlink.rect(w - 151, 17, 132, 34)
        panel.rect(24, 97, left, h - 221)
        panel.fill(sidebarColor, radius: 13)
        previewPane.rect(left + 40, 97, w - left - 64, h - 221)
        previewPane.fill(.controlBackgroundColor, radius: 13, stroke: .separatorColor)
        search.rect(12, 12, left - 56, 27)
        reload.rect(left - 36, 13, 23, 24)
        count.rect(16, 49, left - 27, 21)
        list.rect(7, 75, left - 14, panel.bounds.height - 135)
        selected.rect(15, panel.bounds.height - 42, left - 157, 21)
        clear.rect(left - 141, panel.bounds.height - 50, 132, 32)
        let pw = previewPane.bounds.width
        caption.rect(17, 17, pw - (select.isHidden ? 34 : 212), 24)
        select.rect(pw - 189, 10, 178, 33)
        viewer.rect(9, 52, pw - 18, previewPane.bounds.height - 64)
        recipe.rect(21, h - 108, 188, 33)
        run.rect(210, h - 108, 170, 33)
        diff.rect(w - 417, h - 108, 137, 33)
        discard.rect(w - 277, h - 108, 121, 33)
        apply.rect(w - 155, h - 108, 137, 33)
        undo.rect(w - 196, h - 108, 178, 33)
        quote.rect(w - 190, h - 66, 171, 33)
        status.rect(26, h - 61, w - (quote.isHidden ? 55 : 235), 51)
        layoutFiles()
    }
    func controlTextDidChange(_ obj: Notification) { updateList() }
    func updateList() {
        entries.subviews.forEach { $0.removeFromSuperview() }
        let query = search.stringValue.clean.lowercased()
        let rows = available.filter { query.isEmpty || $0.lowercased().contains(query) }
        count.stringValue = rows.count > 250 ? "Первые 250 из \(rows.count) · уточните фильтр" :
            rows.isEmpty ? "Нет доступных файлов" : "Файлов · \(rows.count)"
        for (i, path) in rows.prefix(250).enumerated() {
            let item = Click((attached.contains(path) ? "  ✓  " : "    ") + path, "file-\(i)", flat: true)
            item.toolTip = path
            item.cell?.lineBreakMode = .byTruncatingMiddle
            item.bind { [weak self] in self?.open(path) }
            item.contentTintColor = attached.contains(path) ? accent : .labelColor
            entries.addSubview(item)
        }
        layoutFiles()
    }
    func layoutFiles() {
        let w = max(list.contentSize.width, 1)
        entries.rect(0, 0, w, max(1, CGFloat(entries.subviews.count) * 32))
        for (i, button) in entries.subviews.enumerated() {
            button.rect(0, CGFloat(i) * 32, w, 31)
            button.fill(button.toolTip == file && mode == "source" ? accent.withAlphaComponent(0.13) : .clear, radius: 7)
        }
    }
    func refresh() {
        let busy = app.busyNow
        name.stringValue = data.s("project")
        scope.stringValue = data.b("recovery") ? "Запись прервалась. Нажмите «Откатить правку», чтобы восстановить файлы. Более поздние изменения защищены." :
            pending ? "Проверьте разницу и запустите тесты на копии с правками. Запись произойдёт только после подтверждения." :
            data.b("writable") ? "Git · Выберите файлы и вернитесь к чату. Для изменения кода включите «Правки»." :
            "Только чтение · Применение изменений доступно в рабочей копии Git."
        selected.stringValue = "Выбрано · \(attached.count)"
        for v in [back, folder, unlink, select, clear, reload, diff, apply, discard, undo, recipe, quote] as [NSControl] {
            v.isEnabled = !busy
        }
        folder.isEnabled = !busy && !pending
        unlink.isEnabled = !busy && !pending
        clear.isEnabled = !busy && !pending && !attached.isEmpty
        select.isHidden = mode != "source" || file.isEmpty || pending
        select.title = attached.contains(file) ? "Открепить файл" : "Прикрепить файл"
        for button in [diff, apply, discard] { button.isHidden = !pending }
        apply.isEnabled = !busy && mode == "diff" && data.b("writable")
        undo.isHidden = pending || !data.b("undo")
        quote.isHidden = mode != "test" || output.isEmpty
        run.title = app.busy == "check" ? "Остановить" : "Проверить копию"
        run.isEnabled = !busy || app.busy == "check"
        needsLayout = true
    }
    func open(_ name: String) {
        guard !app.busyNow else { return }
        app.request(["action": "preview", "file": name])
    }
    func toggle() {
        var next = attached.filter { $0 != file }
        if !attached.contains(file) { next.append(file) }
        app.request(["action": "attach", "files": next])
    }
    func text(_ title: String, _ value: String) {
        caption.stringValue = title
        caption.toolTip = title
        contents.textStorage?.setAttributedString(NSAttributedString(string: value, attributes: [
            .font: NSFont.monospacedSystemFont(ofSize: 13, weight: .regular), .foregroundColor: NSColor.textColor]))
        contents.scrollToBeginningOfDocument(nil)
    }
    func showIntro() {
        mode = ""
        text("Просмотр файлов", "Выберите исходник слева.\n\nВ чат попадёт только текст прикреплённых файлов.\nСкрытые папки и файлы доступа исключены.\n\nЛимит вложений — 16 файлов и 32 000 символов.")
        refresh()
    }
    func showDiff() {
        mode = "diff"
        text("Предложенные изменения", "")
        for line in data.s("diff").components(separatedBy: "\n") {
            let color: NSColor = line.hasPrefix("+") ? accent : line.hasPrefix("-") ? .systemRed :
                line.hasPrefix("@@") ? .systemIndigo : .textColor
            contents.textStorage?.append(NSAttributedString(string: line + "\n", attributes: [
                .font: NSFont.monospacedSystemFont(ofSize: 13, weight: .regular), .foregroundColor: color]))
        }
        contents.scrollToBeginningOfDocument(nil)
        refresh()
    }
    func respondToDiff(_ accept: Bool) {
        if accept && !app.confirm("Применить изменения в \(data.s("project"))?",
            "Будут записаны показанные правки. Сохранится один уровень отката.", "Применить") { return }
        app.request(["action": accept ? "apply" : "discard", "change": data.s("change")])
    }
    func rollback() {
        if app.confirm("Отменить последнее применение?", "Изменённые после применения файлы не будут перезаписаны.",
                       "Откатить") { app.request(["action": "undo"]) }
    }
    func check() {
        if app.busy == "check" { app.stop(); return }
        let id = recipes[max(0, recipe.indexOfSelectedItem)]
        status.stringValue = "Работаю с временной копией…"
        app.request(["action": "check", "recipe": id])
    }
    func insertResult() {
        let chat = app.chat!
        chat.input.string += (chat.input.string.isEmpty ? "" : "\n\n") + String(output.prefix(6000))
        app.showChat()
    }
    func receive(_ reply: Packet) {
        let action = reply.s("action")
        status.textColor = .secondaryLabelColor
        guard reply.s("status") == "ok" else {
            if let latest = reply["project"] as? Packet { data = latest }
            status.textColor = .systemRed
            status.stringValue = reply.s("human_message")
            refresh()
            return
        }
        if let latest = reply["project"] as? Packet {
            data = latest
            updateList()
        }
        switch action {
        case "closeProject":
            app.chat.code.state = .off
            app.showChat()
        case "preview":
            file = reply.s("file")
            mode = "source"
            text(file, reply.s("contents"))
        case "project", "files":
            search.stringValue = ""
            file = ""
            updateList()
            if pending { showDiff() } else { showIntro() }
        case "apply", "discard", "undo":
            showIntro()
            status.stringValue = action == "apply" ? "Изменения записаны и проверены." :
                action == "undo" ? "Исходное содержимое восстановлено." : "Правки отклонены. Файлы не изменены."
        case "check":
            let check = reply.p("check")
            mode = "test"
            let exitCode = check.n("exit")
            let title = check.b("preview") ? "Копия с правками" : "Копия проекта"
            output = "\(recipe.titleOfSelectedItem ?? "") · Код выхода \(exitCode)\n\n" + check.s("output")
            text(title, output)
            status.stringValue = "Скопировано файлов — \(check.n("files")). Пропущено — \(check.n("skipped")). " +
                (exitCode == 0 ? "Процесс завершился успешно." : "Проверьте вывод процесса.")
            status.textColor = exitCode == 0 ? accent : .systemRed
        case "attach":
            status.stringValue = attached.isEmpty ? "Файлы откреплены." : "Будет передано файлов — \(attached.count). Вернитесь к чату."
        default: break
        }
        refresh()
    }
}
