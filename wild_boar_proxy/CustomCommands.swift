// SPDX-FileCopyrightText: 2026 Kirill Ponomarev
// SPDX-License-Identifier: AGPL-3.0-or-later
import AppKit

// This catalogue contains only local actions. A template opens an editor,
// a role changes an instruction, and only the ordinary composer can send.
struct LocalCommand {
    enum Action {
        case show(String), new, project, files, diff, fork, settings, search, history, workflow
        case participant(Int), role(Int), model(Int), effort(Int), template([Packet])
    }
    let id: String
    let group: String
    let title: String
    let detail: String
    let action: Action
    let problem: String

    init(_ id: String, _ group: String, _ title: String, _ detail: String, _ action: Action, _ problem: String = "") {
        self.id = id
        self.group = group
        self.title = title
        self.detail = detail
        self.action = action
        self.problem = problem
    }
    var shortcut: String { id.contains("-") ? "" : "/" + id }
}

enum TeamRecipe: String, CaseIterable {
    case build, audit, handoff

    var title: String {
        switch self {
        case .build: return "План → реализация → ревью"
        case .audit: return "Сканирование → анализ → тесты"
        case .handoff: return "Исследование → проверка"
        }
    }

    // Always use the actual slot identities. A one-member team can still do
    // separate, fresh steps. The recipient of every step is shown before run.
    func steps(_ actors: [Packet]) -> [Packet] {
        guard let first = actors.first else { return [] }
        let primary = actors.first { $0.b("primary") }
        let outside = actors.filter { !$0.b("primary") }
        let initial = outside.count > 1 ? outside[0] : first
        let worker = outside.count > 1 ? outside[1] : outside.first ?? first
        let final = primary ?? outside.last ?? first
        func step(_ actor: Packet, _ role: String, _ source: Int, _ task: String) -> Packet {
            ["alias": actor.s("alias"), "role": role, "from": source, "text": task]
        }
        switch self {
        case .build:
            return [
                step(initial, "planner", 0, ""),
                step(worker, "developer", 1, "По плану предложи рабочую реализацию. Сохрани цель и критерии приёмки. Не утверждай, что код уже запущен."),
                step(final, "reviewer", 2, "Независимо проверь реализацию и критерии. Исправь найденные ошибки и приведи итог с проверками.")
            ]
        case .audit:
            return [
                step(initial, "scanner", 0, ""),
                step(worker, "reasoner", 1, "Проверь найденные риски. Выдели причины, контрпримеры и условия воспроизведения."),
                step(outside.count > 2 ? outside[2] : final, "tester", 2, "Составь проверки для подтверждённых рисков. Укажи ожидаемые результаты и границы покрытия.")
            ]
        case .handoff:
            return [
                step(outside.first ?? first, "researcher", 0, ""),
                step(final, "reviewer", 1, "Сверь выводы с переданными фактами, отдели допущения и предложи следующий проверяемый шаг.")
            ]
        }
    }
}

extension Chat {
    var catalogue: [LocalCommand] {
        let work = "Чат", team = "Участники", role = "Роли", models = "Модели", chains = "Цепочки"
        var items: [LocalCommand] = [
            .init("status", work, "Профиль и команда", "Текущий состав, адреса и роли", .show(team)),
            .init("team", work, "Выбрать адресата",
                  groups.isEmpty ? "Имена и роли участников" : "Один участник или поручение через Codex", .show(team)),
            .init("roles", work, "Выбрать роль", "Для \(roleTarget)", .show(role)),
            .init("model", work, "Модель и рассуждение", "Список текущего профиля", .show(models),
                  primary ? "" : "В режиме «Только API» модель выбирается в настройках участника."),
            .init("chains", work, "Готовые цепочки", "Открыть, проверить и изменить шаги", .show(chains)),
            .init("workflow", work, "Редактор цепочек", "Создать или загрузить из профиля", .workflow),
            .init("context", work, "Контекст", "Выбрать, какие сообщения можно передать", .history),
            .init("new", work, "Новый чат", "⌘N", .new),
            .init("search", work, "Поиск чатов", "⌘F", .search),
            .init("fork", work, "Ветка", "От выделенного сообщения или последнего ответа", .fork,
                  data.rows("messages").isEmpty ? "Сначала откройте чат с сообщениями." : ""),
            .init("project", work, "Выбрать проект", "⌘O", .project),
            .init("files", work, "Файлы и проверки", "Выбрать исходники или проверить копию", .files),
            .init("diff", work, "Изменения", "Посмотреть предложенные правки", .diff,
                  project.s("change").isEmpty ? "Нет предложенных правок." : ""),
            .init("settings", work, "Настройки", "Участники, провайдеры и аккаунты", .settings)
        ]
        let addresses = ChatAddress.labels(actors, selectedModel)
        for (i, actor) in actors.enumerated() {
            let alias = actor.s("alias")
            let roleName = options.first { $0.s("id") == choices[alias] }?.s("title") ?? ""
            let detail = roleName + "   ·   " + addresses[i].joined(separator: ", ")
            items.append(.init("to-\(i)", team, actorTitle(actor), detail, .participant(i)))
        }
        for (i, targets) in groups.enumerated() {
            let route = ([primaryName] + targets + [primaryName]).joined(separator: " → ")
            items.append(.init("delegate-\(i)", team, "Поручить через Codex", route, .participant(actors.count + i)))
        }
        let keys = ["planner": "plan", "developer": "code", "reviewer": "review", "tester": "test",
                    "orchestrator": "lead", "scanner": "scan", "reasoner": "think", "researcher": "research",
                    "": "plain", "free": "free", "custom": "custom"]
        for (i, option) in options.enumerated() {
            let desc = option.s("description")
            let note = option.s("id") == "free" ? "Передать задание без инструкций WBP" :
                option.s("id") == "orchestrator" ? "Готовит бриф для исполнителя и независимо проверяет результат." :
                desc.isEmpty ? (option.s("id") == "custom" ? "Введите свою инструкцию" : "Убрать роль") : desc
            items.append(.init(keys[option.s("id")] ?? "role-\(i)", role, option.s("title"), note, .role(i)))
        }
        for (i, row) in app.setup.rows("models").enumerated() where primary {
            let item = NativeModel(row)
            items.append(.init("model-\(i)", models, item.title, item.id + (selectedModel.id == item.id ? "   ·   Выбрана" : ""), .model(i)))
        }
        for (i, name) in selectedModel.labels.enumerated() where primary && hasModel {
            items.append(.init("effort-\(i)", models, name, "Рассуждение   ·   " + primaryName, .effort(i)))
        }
        for recipe in TeamRecipe.allCases {
            let steps = recipe.steps(actors)
            let detail = steps.map { $0.s("alias") }.joined(separator: " → ")
            items.append(.init(recipe.rawValue, chains, recipe.title, detail, .template(steps)))
        }
        return items
    }

    var localCommand: LocalCommand? {
        let raw = input.string.clean
        guard raw.hasPrefix("/") else { return nil }
        if ["/", "/help", "/commands"].contains(raw.lowercased()) {
            return LocalCommand("help", "Чат", "Команды", "", .show(""))
        }
        if let match = catalogue.first(where: { $0.shortcut == raw.lowercased() }) { return match }
        return LocalCommand("invalid", "", "Неизвестная команда", "", .show(""),
                            "Введите / без аргументов для списка команд. Запрос не отправлен.")
    }

    func showCommands(_ category: String = "") {
        guard !app.busyNow else { return }
        let view = CommandList(self, category)
        app.display(view)
        app.window.makeFirstResponder(view.search)
    }
    func perform(_ item: LocalCommand) {
        guard !app.busyNow, app.chat === self, item.problem.isEmpty else { return }
        if case .show(let group) = item.action { showCommands(group); return }
        if app.page !== self { app.showChat() }
        switch item.action {
        case .new: openThread("")
        case .project: chooseFolder()
        case .files: openFiles()
        case .diff: app.showFiles("diff")
        case .settings: app.preferences()
        case .search: app.window.makeFirstResponder(search)
        case .history: app.window.makeFirstResponder(policy)
        case .fork: branch()
        case .workflow: app.workflows()
        case .participant(let index): choose(index)
        case .role(let index): roles.selectItem(at: index); roleChanged()
        case .model(let index): model.selectItem(at: index); modelChanged()
        case .effort(let index): effort.selectItem(at: index); refresh()
        case .template(let steps): app.workflows(steps)
        case .show: break
        }
    }
}

// Only complete a leading, unfinished address. Preserve everything inside
// tasks and quotes, and never submit a message from this list.
final class RecipientMenu: Surface {
    var insert: ((Int, String, String) -> Void)?
    private(set) var rows = [Click]()
    private var cursor = 0
    private var dismissed = false
    var height: CGFloat { isHidden ? 0 : CGFloat(rows.count) * 38 + 12 }

    func resume() { dismissed = false }
    func dismiss() { dismissed = true; isHidden = true }
    func accept() {
        if !isHidden && rows.indices.contains(cursor) { rows[cursor].pressed() }
    }
    func move(_ step: Int) {
        guard !rows.isEmpty else { return }
        cursor = (cursor + step + rows.count) % rows.count
        needsLayout = true
    }
    override func layout() {
        super.layout()
        fill(.controlBackgroundColor, radius: 12, stroke: .separatorColor)
        for (i, button) in rows.enumerated() {
            button.rect(6, 6 + CGFloat(i) * 38, bounds.width - 12, 36)
            button.fill(i == cursor ? accent.withAlphaComponent(0.13) : .clear, radius: 7)
            button.contentTintColor = i == cursor ? accent : .labelColor
        }
    }
    func refresh(_ chat: Chat) {
        let prefix = chat.input.string
        rows.forEach { $0.removeFromSuperview() }
        rows.removeAll()
        isHidden = true
        cursor = 0
        guard !dismissed, !chat.app.busyNow, prefix.hasPrefix("@") || prefix.hasPrefix("＠"), !chat.input.hasMarkedText(),
              prefix.count <= 64, !prefix.contains("\n"), !prefix.contains("\r") else { return }
        let query = ChatAddress.normalized(prefix.dropFirst())
        let actors = chat.actors
        for (index, names) in ChatAddress.labels(actors, chat.selectedModel).enumerated() {
            let exact = names.first { ChatName.key($0) == query }
            guard let match = exact ?? names.first(where: { ChatName.key($0).hasPrefix(query) }) else { continue }
            let actor = actors[index]
            let role = chat.options.first { $0.s("id") == chat.choices[actor.s("alias")] }?.s("title") ?? ""
            let title = chat.actorTitle(actor, omitAlias: ChatName.key(actor.s("alias")) == ChatName.key(match))
            let label = ["@\(match)", ChatName.key(title) == ChatName.key(match) ? "" : title, role]
                .filter { !$0.isEmpty }.joined(separator: "   ·   ")
            let button = Click("   " + label, "mention-\(index)", flat: true)
            button.toolTip = names.joined(separator: ", ")
            button.setAccessibilityLabel(label)
            button.bind { [weak self] in self?.insert?(index, match, prefix) }
            if exact != nil { rows.insert(button, at: 0) } else { rows.append(button) }
            addSubview(button)
        }
        isHidden = rows.isEmpty
        needsLayout = true
    }
}

// Separate native screen. No dispatch, network or system command runner.
final class CommandList: Surface, NSSearchFieldDelegate {
    unowned let chat: Chat
    let close = Click("К чату", "commandsBack", symbol: "chevron.left")
    let title = label("Команды", 22, .semibold, .labelColor)
    let account = label("", 13, .medium)
    let search = NSSearchField()
    let list = NSScrollView(), document = Surface()
    let hint = label("↑ ↓  Выбор      ↵  Открыть      Esc  Назад", 12)
    let empty = label("Совпадений нет", 14)
    var category: String
    let items: [LocalCommand]
    let groups: [String]
    var selectors: [Click] = []
    private(set) var filtered: [LocalCommand] = []
    private(set) var rows: [Click] = []
    private var cursor = 0

    init(_ host: Chat, _ category: String) {
        chat = host
        items = host.catalogue
        self.category = category
        var seen = Set<String>()
        groups = [""] + items.map { $0.group }.filter { seen.insert($0).inserted }
        super.init(frame: .zero)
        account.alignment = .right
        account.stringValue = [host.profile.stringValue, host.primary ? host.primaryName : "",
                               "Роль для " + host.roleTarget].filter { !$0.isEmpty }.joined(separator: "   ·   ")
        account.toolTip = account.stringValue
        close.bind { [weak host] in host?.app.showChat() }
        add(close, title, account, search, list, empty, hint)
        search.identify("commandSearch")
        search.placeholderString = "Поиск по командам, ролям и именам участников"
        search.setAccessibilityLabel("Поиск по командам")
        search.delegate = self
        list.documentView = document
        list.hasVerticalScroller = true
        list.drawsBackground = false
        for (i, group) in groups.enumerated() {
            let item = Click(group.isEmpty ? "Все" : group, "commandGroup-\(i)", flat: true)
            item.alignment = .center
            item.bind { [weak self] in
                guard let self else { return }
                self.category = group
                self.search.stringValue = ""
                self.reload()
                self.window?.makeFirstResponder(self.search)
            }
            selectors.append(item)
            addSubview(item)
        }
        reload()
    }
    required init?(coder: NSCoder) { fatalError() }

    override func layout() {
        super.layout()
        fill(.textBackgroundColor)
        let w = min(900, bounds.width - 64), left = (bounds.width - w) / 2
        close.rect(left - 6, 16, 105, 34)
        title.rect(left + 115, 18, 182, 32)
        account.rect(left + 300, 22, w - 304, 21)
        search.rect(left, 68, w, 30)
        let width = (w + 7) / CGFloat(groups.count)
        for (i, button) in selectors.enumerated() { button.rect(left + CGFloat(i) * width, 112, width - 7, 29) }
        list.rect(left, 157, w, bounds.height - 211)
        hint.rect(left, bounds.height - 37, w, 19)
        empty.rect(left + 12, 180, w - 24, 21)
        layoutRows()
    }

    private func layoutRows() {
        let w = max(1, list.contentSize.width - 7)
        document.rect(0, 0, w, max(1, CGFloat(rows.count) * 58))
        for (i, row) in rows.enumerated() { row.rect(0, CGFloat(i) * 58, w, 55) }
        highlight()
    }
    private func highlight() {
        for (i, row) in rows.enumerated() {
            row.fill(i == cursor ? accent.withAlphaComponent(0.12) : .clear, radius: 8)
        }
    }
    func reload() {
        cursor = 0
        for (i, button) in selectors.enumerated() {
            let selected = groups[i] == category
            button.fill(selected ? accent.withAlphaComponent(0.14) : sidebarColor, radius: 7)
            button.contentTintColor = selected ? accent : .secondaryLabelColor
        }
        let query = search.stringValue.clean.lowercased()
        filtered = items.filter { command in
            (category.isEmpty || category == command.group) &&
            (query.isEmpty || [command.title, command.detail, command.shortcut, command.group].joined(separator: " ").lowercased().contains(query))
        }
        empty.isHidden = !filtered.isEmpty
        rows.forEach { $0.removeFromSuperview() }
        rows = filtered.enumerated().map { i, command in
            let detail = command.problem.isEmpty ? command.detail : command.problem
            let row = Click("", "command-" + command.id, flat: true)
            let head = command.title + (command.shortcut.isEmpty ? "" : "     " + command.shortcut)
            let style = NSMutableParagraphStyle()
            style.lineBreakMode = .byTruncatingTail
            style.firstLineHeadIndent = 12
            style.paragraphSpacing = 3
            let text = NSMutableAttributedString(string: head + "\n", attributes: [
                .font: NSFont.systemFont(ofSize: 14, weight: .medium),
                .foregroundColor: NSColor.labelColor, .paragraphStyle: style])
            text.append(NSAttributedString(string: detail, attributes: [
                .font: NSFont.systemFont(ofSize: 12), .foregroundColor: NSColor.secondaryLabelColor, .paragraphStyle: style]))
            row.attributedTitle = text
            row.toolTip = detail
            row.setAccessibilityLabel(head + ". " + detail)
            row.isEnabled = command.problem.isEmpty
            row.bind { [weak self] in self?.choose(i) }
            document.addSubview(row)
            return row
        }
        layoutRows()
        document.scroll(.zero)
    }
    func choose(_ index: Int) {
        guard filtered.indices.contains(index), rows[index].isEnabled, chat.app.page === self else { return }
        chat.perform(filtered[index])
    }
    func controlTextDidChange(_ obj: Notification) { reload() }
    func control(_ control: NSControl, textView: NSTextView, doCommandBy selector: Selector) -> Bool {
        switch selector {
        case #selector(NSResponder.moveDown(_:)), #selector(NSResponder.moveUp(_:)):
            guard !rows.isEmpty else { return true }
            let delta = selector == #selector(NSResponder.moveDown(_:)) ? 1 : -1
            cursor = (cursor + delta + rows.count) % rows.count
            highlight()
            document.scrollToVisible(rows[cursor].frame)
        case #selector(NSResponder.insertNewline(_:)): choose(cursor)
        case #selector(NSResponder.cancelOperation(_:)): chat.app.showChat()
        default: return false
        }
        return true
    }
}
