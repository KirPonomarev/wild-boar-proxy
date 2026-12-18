// SPDX-FileCopyrightText: 2026 Kirill Ponomarev
// SPDX-License-Identifier: AGPL-3.0-or-later
import AppKit

// Draw a non-interactive hint so the first click goes straight into the task.
private final class StepInput: NSTextView {
    override func draw(_ dirtyRect: NSRect) {
        super.draw(dirtyRect)
        if string.isEmpty {
            let origin = NSPoint(x: textContainerInset.width + (textContainer?.lineFragmentPadding ?? 0),
                                 y: textContainerInset.height)
            ("Опишите задачу шага…" as NSString).draw(at: origin, withAttributes: [
                .font: font ?? NSFont.systemFont(ofSize: 14), .foregroundColor: NSColor.placeholderTextColor])
        }
    }
    override func didChangeText() {
        super.didChangeText()
        needsDisplay = true
    }
}

final class Step: Surface {
    static let checks = ["", "line", "json", "contains", "carry", "same"]
    static let labels = ["Без проверки", "Одна строка", "JSON", "Включает ответ", "Строка с ответом", "Точная копия"]
    static func labelFor(_ value: String) -> String {
        guard let i = checks.firstIndex(of: value) else { return "" }
        return labels[i]
    }
    let order = label("", 13, .semibold, accent)
    let target = popup("", "Участник шага")
    let role = popup("", "Роль в этом шаге")
    let context = popup("", "Ответ с шага")
    let rule = popup("", "Проверка ответа")
    var ruleID: String { Self.checks[max(0, rule.indexOfSelectedItem)] }
    var missingInput: Bool { ["contains", "carry", "same"].contains(ruleID) && context.indexOfSelectedItem <= 0 }
    let task: NSTextView = StepInput()
    lazy var input = textArea(task, true, "task")
    let instruction = entry("", "Своя инструкция для участника")
    let remove = Click("", "", symbol: "minus.circle", flat: true)
    let options: [Packet]
    private var displayedActor = ""
    private var rolesByActor = [String: (id: String, instruction: String)]()
    var position = 0
    var useCustom: Bool { options.indices.contains(role.indexOfSelectedItem) && options[role.indexOfSelectedItem].s("id") == "custom" }
    var resize: () -> Void = {}

    init(_ chat: Chat, _ value: Packet, _ index: Int) {
        options = chat.options
        super.init(frame: .zero)
        add(order, target, role, context, input, instruction, rule, remove)
        reset(index)
        target.options(chat.actors.map { $0.s("alias") })
        let alias = value.s("alias")
        if value.b("stale") { target.selectItem(at: -1) }
        else if target.itemTitles.contains(alias) { target.selectItem(withTitle: alias) }
        else if !alias.isEmpty { target.selectItem(at: -1) }
        else if index == 1, chat.actors.count > 1 { target.selectItem(at: 1) }
        for actor in chat.actors {
            let name = actor.s("alias")
            let saved = name == alias && !value.b("stale") ? value["role"] : nil
            let choice = saved ?? chat.choice(name)
            rolesByActor[name] = (choice as? String ?? "custom", (choice as? Packet)?.s("custom") ?? "")
        }
        target.target = self
        target.action = #selector(changeActor)
        role.options(options.map { $0.s("title") })
        role.target = self
        role.action = #selector(update)
        context.selectItem(at: min(index, value.isEmpty ? index : value.n("from")))
        context.target = self
        context.action = #selector(update)
        rule.options(Self.labels, value: Self.labelFor(value.s("rule")))
        rule.target = self
        rule.action = #selector(update)
        rule.toolTip = "«Строка с ответом» требует одну строку с ответом выбранного шага. Можно менять регистр букв."
        task.string = value.s("text")
        task.textContainerInset = NSSize(width: 6, height: 5)
        task.font = .systemFont(ofSize: 14)
        task.setAccessibilityLabel("Задание шага")
        remove.toolTip = "Удалить шаг"
        remove.setAccessibilityLabel("Удалить шаг")
        changeActor()
    }
    required init?(coder: NSCoder) { fatalError() }
    @objc func changeActor() {
        // A step can change recipients. Keep each draft role with its own
        // actor, and never forward a private instruction to a replacement.
        if !displayedActor.isEmpty && options.indices.contains(role.indexOfSelectedItem) {
            rolesByActor[displayedActor] = (options[role.indexOfSelectedItem].s("id"), instruction.stringValue)
        }
        displayedActor = target.titleOfSelectedItem ?? ""
        let current = rolesByActor[displayedActor]
        role.selectItem(at: options.firstIndex { $0.s("id") == (current?.id ?? "") } ?? 0)
        instruction.stringValue = current?.instruction ?? ""
        update()
    }
    func reset(_ index: Int) {
        position = index
        order.stringValue = "\(index + 1)"
        context.options(["Только задание"] + (0..<index).map { "Ответ шага \($0 + 1)" })
        for (j, view) in [target, role, context, task, instruction, remove, rule].enumerated() {
            view.identify("step\(index)-" + ["actor", "role", "context", "text", "instruction", "remove", "rule"][j])
        }
        updateRule()
    }
    func updateRule() {
        order.textColor = missingInput ? .systemRed : accent
        rule.menu?.autoenablesItems = false
        for item in rule.itemArray.suffix(3) { item.isEnabled = context.indexOfSelectedItem > 0 }
    }
    @objc func update() {
        instruction.isHidden = !useCustom
        updateRule()
        resize()
    }
    var height: CGFloat { useCustom ? 172 : 137 }
    override func layout() {
        super.layout()
        let w = bounds.width
        fill(sidebarColor, radius: 11)
        order.rect(18, 19, 28, 22)
        target.rect(40, 10, 168, 34)
        role.rect(214, 10, 192, 34)
        context.rect(412, 10, 178, 34)
        rule.rect(596, 10, min(226, w - 647), 34)
        remove.rect(w - 43, 13, 30, 29)
        instruction.rect(45, 50, w - 67, 27)
        input.rect(45, useCustom ? 85 : 50, w - 67, 72)
        input.fill(.textBackgroundColor, radius: 6, stroke: .separatorColor)
    }
    func payload() -> Packet {
        let i = role.indexOfSelectedItem
        let r: Any = useCustom ? ["custom": instruction.stringValue.clean] : (options.indices.contains(i) ? options[i].s("id") : "")
        var result: Packet = ["alias": target.titleOfSelectedItem ?? "", "role": r,
                              "from": max(0, context.indexOfSelectedItem), "text": task.string.clean]
        if !ruleID.isEmpty { result["rule"] = ruleID }
        return result
    }
}

final class Sequences: Surface {
    unowned let app: Application
    let back = Click("К чату", "sequencesBack", symbol: "chevron.left")
    let title = label("Цепочки заданий", 22, .semibold, .labelColor)
    let help = wrap("Выберите участника, роль и источник данных. Проверка остановит цепочку, если ответ не подходит. «Включает ответ» допускает смену регистра.")
    let choose = popup("savedSequence", "Сохранённые цепочки")
    let name = entry("sequenceName", "Название цепочки")
    let save = Click("Сохранить", "saveSequence")
    let delete = Click("Удалить", "deleteSequence")
    let list = NSScrollView(), document = Surface()
    var steps = [Step]()
    let addStep = Click("Добавить шаг", "addStep", symbol: "plus")
    let run = Click("Запустить", "runSequence", primary: true)
    let note = wrap("")
    var savedNames: [String] { app.chat.saved.keys.sorted() }

    init(_ host: Application) {
        app = host
        super.init(frame: .zero)
        add(back, title, help, choose, name, save, delete, list, addStep, run, note)
        list.documentView = document
        list.drawsBackground = false
        list.hasVerticalScroller = true
        choose.target = self
        choose.action = #selector(loadSteps)
        back.bind { [weak self] in self?.app.showChat() }
        addStep.bind { [weak self] in self?.append([:]) }
        delete.bind { [weak self] in self?.removeSaved() }
        save.bind { [weak self] in self?.saveCurrent() }
        run.bind { [weak self] in self?.start() }
        note.identify("sequenceStatus")
        refresh()
        append([:])
    }
    required init?(coder: NSCoder) { fatalError() }
    override func layout() {
        super.layout()
        let w = bounds.width, h = bounds.height
        fill(.textBackgroundColor)
        back.rect(17, 18, 104, 34)
        title.rect(137, 21, w - 180, 32)
        help.rect(24, 67, w - 52, 48)
        choose.rect(18, 109, 228, 34)
        name.rect(256, 113, w - 531, 27)
        save.rect(w - 269, 109, 124, 34)
        delete.rect(w - 139, 109, 120, 34)
        list.rect(22, 162, w - 44, h - 253)
        positionRows()
        addStep.rect(18, h - 66, 166, 35)
        run.rect(w - 180, h - 66, 162, 35)
        note.rect(201, h - 64, w - 396, 57)
    }
    func positionRows() {
        var top: CGFloat = 0
        for row in steps {
            row.rect(0, top, max(680, list.contentSize.width - 9), row.height)
            top += row.height + 12
        }
        document.rect(0, 0, list.contentSize.width, max(top, 1))
    }
    func refresh() {
        let ready = !app.busyNow
        choose.options(["Новая цепочка"] + savedNames)
        for v in [back, save, choose, name, delete, run, addStep] as [NSControl] { v.isEnabled = ready }
        delete.isEnabled = ready && choose.indexOfSelectedItem > 0
        run.isEnabled = ready && !steps.isEmpty
        addStep.isEnabled = ready && steps.count < 8
        for row in steps {
            row.remove.isEnabled = ready && steps.count > 1
            row.task.isEditable = ready
            for v in [row.target, row.role, row.context, row.rule, row.instruction] as [NSControl] { v.isEnabled = ready }
        }
        needsLayout = true
    }
    func append(_ value: Packet) {
        guard steps.count < 8 else { return }
        let view = Step(app.chat, value, steps.count)
        steps.append(view)
        document.addSubview(view)
        view.resize = { [weak self] in self?.positionRows() }
        view.remove.bind { [weak self, weak view] in
            guard let self, let view else { return }
            self.steps.removeAll { $0 === view }
            view.removeFromSuperview()
            for (i, row) in self.steps.enumerated() {
                let old = row.context.indexOfSelectedItem
                row.reset(i)
                row.context.selectItem(at: old > view.position + 1 ? old - 1 : old == view.position + 1 ? 0 : old)
                row.updateRule()
            }
            self.refresh()
        }
        refresh()
        positionRows()
        document.scrollToVisible(view.frame)
        window?.makeFirstResponder(view.task)
    }
    @objc func loadSteps() {
        let key = choose.indexOfSelectedItem > 0 ? choose.titleOfSelectedItem ?? "" : ""
        name.stringValue = key
        for view in steps { view.removeFromSuperview() }
        steps.removeAll()
        let rows = app.chat.saved.rows(key)
        for row in rows.isEmpty ? [Packet()] : rows { append(row) }
        note.stringValue = rows.contains { $0.b("stale") } ?
            "Подключение изменилось. Заново выберите участников в пустых полях." : ""
        note.textColor = .systemOrange
        refresh()
        focusFirstStep()
    }
    func loadTemplate(_ rows: [Packet]) {
        guard !rows.isEmpty, rows.count <= 8 else { return }
        for view in steps { view.removeFromSuperview() }
        steps.removeAll()
        for row in rows { append(row) }
        choose.selectItem(at: 0)
        name.stringValue = ""
        note.stringValue = "Допишите задачу в первом шаге. Проверьте получателей и роли перед запуском."
        note.textColor = .secondaryLabelColor
        focusFirstStep()
    }
    func focusFirstStep() {
        if let first = steps.first {
            // Appending selects the last row. Settle the clip view size before
            // taking the user back to the first editable step of a template.
            layoutSubtreeIfNeeded()
            window?.makeFirstResponder(first.task)
            first.task.setSelectedRange(NSRange(location: (first.task.string as NSString).length, length: 0))
            document.scroll(.zero)
        }
    }
    func validate() -> Bool {
        if let row = steps.first(where: { $0.missingInput }) {
            document.scrollToVisible(row.frame)
            note.stringValue = "Шаг \(row.position + 1). Выберите ответ предыдущего шага или измените проверку."
            note.textColor = .systemRed
            return false
        }
        guard !steps.isEmpty, steps.allSatisfy({ !$0.task.string.clean.isEmpty && $0.target.indexOfSelectedItem >= 0
            && (!$0.useCustom || !$0.instruction.stringValue.clean.isEmpty) }) else {
            note.stringValue = "Заполните задания и проверьте участников каждого шага."
            note.textColor = .systemRed
            return false
        }
        return true
    }
    func saveCurrent() {
        let id = name.stringValue.clean
        if id.isEmpty { note.stringValue = "Введите название цепочки."; return }
        guard validate() else { return }
        if savedNames.contains(id) && !app.confirm("Обновить цепочку?", id, "Обновить") { return }
        app.request(["action": "saveSequence", "name": id, "steps": steps.map { $0.payload() }])
    }
    func removeSaved() {
        guard let id = choose.titleOfSelectedItem, savedNames.contains(id),
              app.confirm("Удалить цепочку?", id, "Удалить") else { return }
        app.request(["action": "removeSequence", "name": id])
    }
    func start() {
        guard validate() else { return }
        guard app.chat.hasModel else {
            note.stringValue = "Выберите подтверждённую модель для этого профиля."
            note.textColor = .systemRed
            return
        }
        let payload = steps.map { $0.payload() }
        let names = payload.map { $0.s("alias") }
        let route = names.compactMap { name in
            app.chat.actors.first { $0.s("alias") == name }.map { app.chat.actorTitle($0) }
        }
        let paid = names.filter { name in app.chat.external.contains { $0.s("alias") == name } }.count
        if !app.chat.attached.isEmpty { note.stringValue = "Для запуска снимите выбор файлов проекта."; return }
        guard route.count == steps.count else { note.stringValue = "Проверьте участников шагов."; return }
        let summary = steps.enumerated().map { i, step in
            let input = step.context.indexOfSelectedItem
            let check = step.ruleID.isEmpty ? "" : " · " + Step.labelFor(step.ruleID)
            let role = step.role.titleOfSelectedItem ?? ""
            return "\(i + 1). " + route[i] + " · " + role + (input > 0 ? " · ответ шага \(input)" : "") + check
        }
        if !app.confirm("Выполнить цепочку?", summary.joined(separator: "\n") +
                        "\nВнешних запросов по тарифам провайдеров — \(paid). При ошибке цепочка остановится.", "Запустить") { return }
        var packet = app.chat.turn()
        packet["action"] = "sequence"
        packet["steps"] = payload
        let host = app
        host.showChat()
        host.request(packet)
    }
    func receive(_ reply: Packet) {
        refresh()
        if reply.s("status") != "ok" {
            note.stringValue = reply.s("human_message")
            note.textColor = .systemRed
            return
        }
        if reply.s("action") == "removeSequence" {
            choose.selectItem(at: 0)
            loadSteps()
        } else {
            choose.selectItem(withTitle: name.stringValue.clean)
        }
        note.textColor = accent
        note.stringValue = reply.s("action") == "removeSequence" ? "Цепочка удалена." : "Цепочка сохранена в профиле."
        refresh()
    }
}
