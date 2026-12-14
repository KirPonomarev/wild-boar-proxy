// SPDX-FileCopyrightText: 2026 Kirill Ponomarev
// SPDX-License-Identifier: AGPL-3.0-or-later
import AppKit

// This view only holds the public roster and local, unsent role selections.
final class RoleRow: Surface {
    let actor: Packet
    let ids: [String]
    let name = label("", 14, .semibold, .labelColor)
    let source = label("", 12)
    let roleMenu: NSPopUpButton
    let instruction: NSTextField
    let icon = label("", 21, .medium, Graphite.text)
    let arrow = label("⟶", 16, .regular, Graphite.labelColor)
    var baseHeight: CGFloat = 80
    var changed: () -> Void = {}
    private var direct = false
    private var otherMode: (index: Int, text: String)?
    var custom: Bool { roleMenu.indexOfSelectedItem == ids.count }
    var rowHeight: CGFloat { baseHeight + (custom ? 40 : 0) }
    var alias: String { actor.s("alias") }
    var choice: Any {
        if custom { return ["custom": instruction.stringValue.clean] }
        return ids.indices.contains(roleMenu.indexOfSelectedItem) ? ids[roleMenu.indexOfSelectedItem] : ""
    }

    init(_ actor: Packet, _ available: [Packet], _ number: Int) {
        self.actor = actor
        let roles = available.filter {
            $0.s("id") != "free" || (!actor.b("primary") && actor.s("transport") == "api")
        }
        ids = roles.map { $0.s("id") }
        let alias = actor.s("alias")
        roleMenu = popup("start-role-\(number)", "Роль для \(alias)")
        instruction = entry("start-instruction-\(number)", "Инструкция для \(alias)")
        super.init(frame: .zero)
        name.stringValue = alias
        name.toolTip = alias
        let route = actor.s("model").replacingOccurrences(of: "-", with: " ")
        if actor.b("primary") {
            source.stringValue = "Модель профиля"
        } else {
            let kind = actor.s("transport") == "cli" ? "CLI" : "API"
            let provider = ["deepseek": "DeepSeek", "kimi": "Kimi", "glm": "GLM", "qwen": "Qwen",
                            "openrouter": "OpenRouter", "mistral": "Mistral", "groq": "Groq",
                            "cerebras": "Cerebras", "gemini": "Gemini"][actor.s("provider")] ?? actor.s("provider")
            let version = route.lowercased().hasPrefix(provider.lowercased() + " ")
                ? provider + " " + route.dropFirst(provider.count + 1).capitalized : actor.s("model")
            let model = kind == "CLI" || version.isEmpty ? provider : version
            source.stringValue = actor.b("ready") ? "\(model) · \(kind)" : "\(provider) · Проверьте подключение"
            if !actor.b("ready") { source.textColor = .systemRed }
        }
        source.toolTip = source.stringValue
        roleMenu.options(roles.map { $0.s("title") } + ["Своя инструкция"])
        if let index = ids.firstIndex(of: "free") {
            roleMenu.item(at: index)?.toolTip = "Только ваш запрос или бриф Codex. WBP не добавляет инструкций."
        }
        roleMenu.selectItem(at: ids.firstIndex(of: actor.b("primary") ? "orchestrator" : "developer") ?? 0)
        roleMenu.target = self
        roleMenu.action = #selector(select)
        instruction.isHidden = true
        instruction.cell?.usesSingleLineMode = true
        icon.stringValue = actor.b("primary") ? "›_" : "{}"
        icon.font = Graphite.mono(22)
        name.textColor = Graphite.ink
        source.textColor = actor.b("primary") || actor.b("ready") ? Graphite.small : Graphite.alert
        if actor.b("ready") && actor.s("transport") == "api" {
            source.stringValue = source.stringValue.replacingOccurrences(of: " · API", with: "")
        }
        roleMenu.graphiteStyle()
        add(name, source, roleMenu, instruction, icon, arrow)
    }
    required init?(coder: NSCoder) { fatalError() }

    // Keep an explicit choice (and any unsent instruction) with its mode.
    // Rebuilding the row for a different launch revision forgets both.
    func useDirectRole(_ enabled: Bool) {
        guard direct != enabled, actor.s("provider") == "deepseek",
              let free = ids.firstIndex(of: "free") else { return }
        if instruction.currentEditor() != nil {
            instruction.validateEditing()
            window?.makeFirstResponder(nil)
        }
        let next = otherMode ?? (index: free, text: "")
        otherMode = (roleMenu.indexOfSelectedItem, instruction.stringValue)
        direct = enabled
        roleMenu.selectItem(at: next.index)
        instruction.stringValue = next.text
        instruction.isHidden = !custom
        needsLayout = true
    }

    @objc func select() {
        instruction.isHidden = !custom
        if !custom { instruction.stringValue = "" }
        changed()
        needsLayout = true
        if custom {
            window?.contentView?.layoutSubtreeIfNeeded()
            layoutSubtreeIfNeeded()
            scrollToVisible(bounds)
            window?.makeFirstResponder(instruction)
        }
    }
    override func layout() {
        super.layout()
        let w = bounds.width, x = round(w * 0.51)
        let h = min(47, baseHeight - 8), y = baseHeight / 2
        let tight = w < 414 || baseHeight < 75
        name.font = .systemFont(ofSize: tight ? 16 : 20, weight: .medium)
        source.font = .systemFont(ofSize: tight ? 12 : 14)
        icon.rect(-1,y-16,31,32)
        arrow.rect(x-37,y-15,33,30)
        name.rect(36,y-(tight ? 22 : 25),x-71,tight ? 21 : 26)
        source.rect(36,y+1,x-44,20)
        roleMenu.rect(x,y-h/2,w-x,h)
        instruction.rect(1,baseHeight,w-3,31)
    }
}

final class BoarPanel: Surface {
    let brand = Wordmark()
    let profile = label("Проверяю профиль…", 13)
    let profileButton = Click("", "start-profile-settings")
    let profileCaption = Graphite.micro("Профиль Codex")
    let modeCaption = Graphite.micro("Режим работы")
    let actorCaption = Graphite.micro("Участник")
    let roleCaption = Graphite.micro("Роль")
    let accessCaption = Graphite.micro("Проверка запуска")
    let monitor = Monitor()
    var refresh: Click { monitor.refresh }
    let toggle = Click("Свернуть график","graph-toggle")
    let compactRefresh = Click("Обновить","compact-refresh")
    var full = false, compact = false
    var resizePanel: (Bool) -> Void = { _ in }
    private var plotChoice: Int?
    private var awaitingPreferences = false
    let storage = Click("Подтвердить папку WBP…", "start-storage", symbol: "folder")
    let mode = GraphiteSegments(labels: ["Codex + API", "Только Codex", "Только API"],
                                  trackingMode: .selectOne, target: nil, action: nil)
    let list = NSScrollView()
    let roster = Surface()
    let info = wrap("", 12)
    let checked = NSImageView()
    let preferences = Click("Настройки", "start-settings", symbol: "gearshape", flat: true)
    let start = Click("Открыть Codex", "start-open", primary: true)
    let progress = NSProgressIndicator()
    let modes = ["chatgpt_plus_api", "chatgpt_only", "api_only"]
    var deliver: (Packet) -> Void = { _ in }
    var adjustSize: () -> Void = {}
    var chooseStorage: (@escaping (Bool?) -> Void) -> Void = { $0(false) }
    private var offerFolder = false
    private(set) var rows = [RoleRow]()
    private(set) var snapshot = Packet()
    private(set) var waiting = ""
    private(set) var opened = false
    private var valid = false
    private var note = ""
    private var noteError = false
    private var checkedAt = ""

    override init(frame: NSRect) {
        super.init(frame: frame)
        appearance = NSAppearance(named: .darkAqua)
        fill(Graphite.back)
        toggle.style(.plain,"sidebar.right")
        toggle.bind { [weak self] in self?.togglePlot() }
        compactRefresh.style(.small,"arrow.clockwise")
        compactRefresh.bind { [weak self] in self?.check() }
        monitor.expand.bind { [weak self] in self?.toggleFull() }
        monitor.diagnostics.bind { [weak self] in self?.details() }
        monitor.optionsChanged = { [weak self] in self?.plotChoice = self?.monitor.plot.options.bits }
        profileButton.style(.field,"person.crop.circle")
        profileButton.bind { [weak self] in self?.settings(profile: true) }
        profileButton.toolTip = "Профили Codex"
        preferences.style(.plain,"gearshape")
        storage.style(.action,"folder")
        start.style(.action,"play",size:17)
        profile.identify("start-profile")
        mode.identify("start-mode")
        mode.setAccessibilityLabel("Режим работы")
        mode.segmentStyle = .rounded
        mode.selectedSegment = 0
        mode.target = self
        mode.action = #selector(selectLaunchMode)
        mode.segmentDistribution = .fillEqually
        list.drawsBackground = false
        list.hasVerticalScroller = true
        list.autohidesScrollers = true
        list.documentView = roster
        info.identify("start-status")
        info.maximumNumberOfLines = 2
        info.isSelectable = false
        progress.style = .spinning
        progress.controlSize = .small
        progress.isDisplayedWhenStopped = false
        checked.image = NSImage(systemSymbolName: "checkmark.circle.fill", accessibilityDescription: nil)
        checked.contentTintColor = accent
        checked.setAccessibilityElement(false)
        refresh.bind { [weak self] in self?.check() }
        storage.bind { [weak self] in self?.confirmStorage() }
        preferences.bind { [weak self] in self?.settings() }
        start.bind { [weak self] in self?.launch() }
        refresh.toolTip = "Проверить локальные настройки (⌘R)"
        preferences.toolTip = "Профили и провайдеры WBP (⌘,)"
        start.toolTip = "Открыть отдельное окно (⌘O)"
        add(brand, profileCaption, profileButton, modeCaption, actorCaption, roleCaption, mode,
            list, accessCaption, storage, info, progress, preferences, start, monitor, toggle, compactRefresh)
        update()
    }
    required init?(coder: NSCoder) { fatalError() }

    var selectedMode: String { modes.indices.contains(mode.selectedSegment) ? modes[mode.selectedSegment] : "" }
    var activeRows: [RoleRow] {
        rows.filter { selectedMode != ($0.actor.b("primary") ? "api_only" : "chatgpt_only") }
    }
    var editingInstruction: Bool {
        rows.contains { $0.custom && $0.instruction.currentEditor() != nil }
    }
    var standaloneAgents: Bool {
        selectedMode == "api_only" && activeRows.contains { $0.actor.s("transport") == "cli" }
    }
    var directAPI: Bool {
        snapshot.b("official") && selectedMode == "api_only" && !standaloneAgents
    }
    var officialState: String {
        standaloneAgents || (opened && !snapshot.s("helperMode").isEmpty) ? "" : snapshot.s("desktopState")
    }
    var verifyingUpdate: Bool { valid && !opened && officialState == "update" }
    var needsAPITeam: Bool {
        snapshot.b("official") && (selectedMode == "chatgpt_plus_api" || directAPI)
            && !snapshot.b("desktopTeamSupported")
    }
    func indicatorName(active: Bool) -> String {
        guard active && valid && opened && snapshot.b("official") && officialState == "running" else { return "" }
        return "WBP · " + profile.stringValue
    }
    var ready: Bool {
        valid && !selectedMode.isEmpty && !activeRows.isEmpty && !needsAPITeam
            && (!snapshot.b("official") || standaloneAgents || officialState == "ready")
            && (selectedMode == "api_only" || snapshot.b("primaryReady"))
            && (selectedMode == "chatgpt_only" || snapshot.b("apiReady"))
    }
    @objc func selectLaunchMode() {
        note = ""
        roster.scroll(.zero)
        update()
        adjustSize()
    }
    private func show(_ text: String, error: Bool = false) {
        note = text
        noteError = error
        update()
    }
    func update() {
        let idle = waiting.isEmpty
        let canEdit = idle && valid && !opened
        let visible = activeRows
        mode.isEnabled = canEdit
        for row in rows {
            row.useDirectRole(directAPI)
            let hidden = !visible.contains(row)
            // Until the field loses focus AppKit holds new text in the
            // window editor. Disabling it can revert to a previous value.
            if row.custom && (hidden || !canEdit) && row.instruction.currentEditor() != nil {
                row.instruction.validateEditing()
            }
            row.isHidden = hidden
            row.roleMenu.isEnabled = canEdit
            row.instruction.isEnabled = canEdit
        }
        refresh.isEnabled = idle
        compactRefresh.isEnabled = idle
        storage.isHidden = !offerFolder || valid || opened
        storage.isEnabled = idle && !storage.isHidden
        preferences.isEnabled = idle && valid && (!opened || !snapshot.b("official"))
        start.isEnabled = idle && (verifyingUpdate || ((opened || ready) && officialState != "blocked"))
        profileButton.isEnabled = preferences.isEnabled
        profileButton.title = valid ? profile.stringValue + "  ›" :
            (!idle ? "Проверка…" : "Не подтверждён")
        profileButton.toolTip = valid ? "Профили Codex" : profile.stringValue
        profileButton.setAccessibilityLabel("Профили Codex, " + profile.stringValue)
        let official = snapshot.b("official")
        let destination: String
        if !valid { destination = "Codex Custom" }
        else if !official { destination = "Codex Custom" }
        else if opened && snapshot.s("helperMode") == "settings" { destination = "настройки" }
        else if standaloneAgents { destination = "окно агентов" }
        else if opened && snapshot.s("helperMode") == "api_only" { destination = "окно API" }
        else { destination = "Codex Custom" }
        let storageCheck = snapshot.s("desktopCode") == "WBP_DESKTOP_VOLUME_REPROOF_REQUIRED"
        let verificationTitle = storageCheck ? "Проверить профиль" : "Проверить обновление"
        start.emphasize(verifyingUpdate ? verificationTitle : (opened ? "Перейти в " : "Открыть ") + destination)
        start.toolTip = verifyingUpdate ? "\(verificationTitle) без открытия окна (⌘O)" :
            (opened ? "Вернуться в своё окно (⌘O)" : "Открыть отдельное окно (⌘O)")
        info.textColor = .secondaryLabelColor
        checked.isHidden = true
        if !idle {
            info.stringValue = waiting == "folder" ? "Ожидаю подтверждения папки WBP…" :
                waiting == "status" ? "Проверяю настройки…" :
                waiting == "verify_update" ? "Сверяю подпись, профиль и доступные модели…" :
                waiting == "settings" ? "Открываю настройки…" : "Проверяю профиль…"
            progress.startAnimation(nil)
        } else {
            progress.stopAnimation(nil)
            if !note.isEmpty {
                info.stringValue = note
                if noteError { info.textColor = .systemRed }
            } else if verifyingUpdate && storageCheck {
                info.stringValue = "Подтвердите профиль на подключённом диске.\nОкно Codex останется закрытым."
            } else if verifyingUpdate {
                info.stringValue = "Codex \(snapshot.s("desktopVersion")) обновлён. Окно после перезапуска вне WBP.\nПроверьте версию и откройте Codex здесь."
            } else if officialState == "blocked" {
                info.stringValue = snapshot.s("desktopMessage")
                info.textColor = .systemRed
            } else if opened && officialState == "running" {
                let count = snapshot.n("answers")
                let tools = count > 0 ? "Ответов API · \(count)" :
                    snapshot.b("toolsConnected") ? "Роли подключены" : "Роли ожидают подключения"
                if directAPI {
                    let name = snapshot.s("directModel")
                    let state = count > 0 ? tools : "Новый чат · Текст без вложений · API платный"
                    info.stringValue = "Codex · Только API · \(name)\n\(state)"
                } else {
                    info.stringValue = "Штатный Codex открыт · \(tools)\nПосле обновления откройте его заново через WBP."
                }
            } else if opened {
                info.stringValue = official ? "Закройте дополнительное окно, чтобы изменить команду." :
                    "Показаны роли при запуске. Текущие роли можно изменить в Codex Custom."
            } else if !valid {
                info.stringValue = "Проверьте статус перед запуском."
            } else if needsAPITeam && snapshot.b("apiReady") && snapshot.b("primaryReady") && officialState == "ready" {
                info.stringValue = "Для Codex выберите API вместо CLI в настройках.\nС CLI доступен режим «Только агенты»."
            } else if !ready {
                info.stringValue = selectedMode != "chatgpt_only" && !snapshot.b("apiReady")
                    ? "Проверьте подключения в настройках или выберите «Только Codex»."
                    : "Проверьте профиль и участников в настройках."
            } else {
                checked.isHidden = false
                let hint: String
                if directAPI {
                    hint = "Codex · Только API · Платно"
                } else if official && selectedMode != "api_only" {
                    hint = selectedMode == "chatgpt_only" ? "Штатный Codex" : "Штатный Codex · API платный"
                } else if selectedMode == "api_only" && visible.allSatisfy({ $0.actor.s("transport") == "cli" }) {
                    hint = "CLI · По тарифу провайдера"
                } else {
                    hint = selectedMode == "chatgpt_only" ? "Отдельный профиль" : "Запросы к API платные"
                }
                let check = "Проверено в \(checkedAt) · \(hint)"
                if directAPI {
                    info.stringValue = check + "\nТекст в новом чате получит выбранная API-модель."
                } else {
                    info.stringValue = official && selectedMode != "api_only"
                        ? check + "\nВ активном окне ищите «WBP» в строке меню." : check
                }
            }
        }
        info.toolTip = info.stringValue
        if info.textColor == .systemRed { info.textColor = Graphite.alert }
        else { info.textColor = Graphite.small }
        monitor.state.stringValue = !idle ? "●  Проверка…" :
            (noteError || officialState == "blocked") ? "●  Не готов" :
            verifyingUpdate ? "●  Обновление" :
            opened ? "●  Открыто" : ready ? "●  Готов" : "●  Не готов"
        monitor.state.textColor = info.textColor == Graphite.alert ? Graphite.alert : Graphite.text
        monitor.stamp.stringValue = valid ? String(checkedAt.prefix(5)) : ""
        mode.needsDisplay = true
        needsLayout = true
    }
    private var bootPhase = ""
    private func confirmStorage() {
        guard storage.isEnabled, !storage.isHidden, waiting.isEmpty, !opened, !valid else { return }
        waiting = "folder"
        update()
        chooseStorage { [weak self] accepted in
            guard let self, self.waiting == "folder" else { return }
            self.waiting = ""
            switch accepted {
            case true?: self.check()
            case false?: self.show("Не удалось подтвердить папку WBP. Проверьте диск и настройки.", error: true)
            case nil: self.show("Папка не подтверждена. Запуск отменён.")
            }
        }
    }
    func send(_ packet: Packet) {
        guard waiting.isEmpty else { return }
        offerFolder = false
        waiting = packet.s("action")
        bootPhase = ""
        note = ""
        update()
        deliver(packet)
    }
    func check() { send(["action": "status"]) }
    func explainWait(_ stage: String = "") {
        guard waiting == "status", !opened else { return }
        if !stage.isEmpty { bootPhase = stage }
        switch bootPhase {
        case "settings": info.stringValue = "Читаю настройки WBP на этом Mac…"
        case "storage": info.stringValue = "Проверяю диск с данными WBP…"
        case "profile": info.stringValue = "Читаю привязку отдельного профиля…"
        case "controller": info.stringValue = "Запускаю локальный контроллер WBP…"
        case "checking": info.stringValue = "Проверяю профиль и подпись Codex…"
        default: info.stringValue = "Проверяю локальный запуск…"
        }
        if stage.isEmpty && ["", "profile", "storage"].contains(bootPhase) {
            info.stringValue += "\nЕсли macOS запрашивает доступ к диску, ответьте в системном окне."
        }
        info.toolTip = info.stringValue
    }
    func settings(profile: Bool = false) {
        guard preferences.isEnabled else { return }
        var packet: Packet = ["action": "settings"]
        if profile { packet["pane"] = "profiles" }
        if let plotChoice { packet["graph"] = plotChoice }
        send(packet)
    }
    func toggleFull() {
        guard !compact else { return }
        full.toggle()
        toggle.title = full ? "Вернуться к пульту" : "Свернуть график"
        needsLayout = true
    }
    func togglePlot() {
        if full { toggleFull(); return }
        compact.toggle()
        toggle.title = compact ? "Показать график" : "Свернуть график"
        toggle.setAccessibilityLabel(toggle.title)
        resizePanel(compact)
        needsLayout = true
    }
    func details() {
        let sheet = NSAlert()
        sheet.messageText = "Проверка запуска WBP"
        let name = valid ? profile.stringValue : "Не подтверждён"
        let api = !valid ? "Не проверено" : snapshot.b("apiReady") ? "Настроено" : "Проверьте подключения"
        sheet.informativeText = [
            "Профиль    " + name, "Подключение API    " + api,
            valid ? "Последняя проверка    " + checkedAt : "",
            info.stringValue,
            "На графике показан пример. Время ответа и ошибки реальных запросов пока не измеряются."
        ].filter { !$0.isEmpty }.joined(separator: "\n\n")
        sheet.addButton(withTitle:"Готово")
        if let window { sheet.beginSheetModal(for: window) }
    }
    func launch() {
        guard start.isEnabled else { return }
        if opened { send(["action": "focus"]); return }
        if verifyingUpdate {
            send(["action": "verify_update", "version": snapshot.s("desktopVersion"),
                  "revision": snapshot.s("revision")])
            return
        }
        guard ready else { return }
        sendRoles("open")
    }
    func openWorkspace() {
        guard valid && waiting.isEmpty && !opened && mode.isEnabled else { return }
        mode.selectedSegment = 2
        selectLaunchMode()
        guard snapshot.b("apiReady") && !activeRows.isEmpty else { return }
        sendRoles("workspace")
    }
    private func sendRoles(_ action: String) {
        var values = Packet()
        for row in activeRows {
            if row.custom {
                let text = row.instruction.stringValue.clean
                if text.isEmpty || text.unicodeScalars.count > 4096 {
                    show("Укажите инструкцию для \(row.alias) длиной от 1 до 4096 символов.", error: true)
                    row.scrollToVisible(row.bounds)
                    window?.makeFirstResponder(row.instruction)
                    return
                }
            }
            values[row.alias] = row.choice
        }
        send(["action": action, "mode": selectedMode, "roles": values, "revision": snapshot.s("revision")])
    }
    private func reset() {
        window?.makeFirstResponder(nil)
        for row in rows {
            row.instruction.stringValue = ""
            row.removeFromSuperview()
        }
        rows = []
        snapshot = [:]
        valid = false
    }
    func receive(_ result: Packet) {
        let request = waiting
        waiting = ""
        guard result.s("status") == "ok" else {
            let code = result.s("machine_error_code")
            offerFolder = request == "status" && !opened && code == "WBP_LAUNCHER_OFFLINE" && result.b("offerFolder")
            if request == "verify_update" {
                // The controller consumed the previous approval attempt.
                // Keep drafts only until a fresh status checks the revision.
                valid = false
                profile.stringValue = "Обновите статус"
            }
            if code == "WBP_LAUNCHER_OFFLINE" || code == "WBP_CONTROLLER_BUSY" { opened = false }
            if request == "status" || code == "WBP_CUSTOM_LAUNCH_CHANGED" || code == "WBP_LAUNCHER_PROFILE"
                || code == "WBP_LAUNCHER_OFFLINE" || code == "WBP_CONTROLLER_BUSY" {
                reset()
                profile.stringValue = "Профиль не подтверждён"
            }
            if !valid { profile.toolTip = profile.stringValue }
            if code == "WBP_CUSTOM_CLOSED" || code == "WBP_DESKTOP_CHECK_REQUIRED" {
                opened = false
                check()
                return
            }
            show(result.s("human_message").isEmpty ? "Не удалось проверить запуск. Повторите проверку статуса."
                 : result.s("human_message"), error: true)
            return
        }
        if request != "status" && request != "verify_update" {
            opened = result.b("opened")
            if request == "settings" && opened { awaitingPreferences = true }
            for key in ["desktopState", "desktopVersion", "toolsConnected", "answers", "helperMode", "directModel"] {
                snapshot[key] = result[key]
            }
            show(opened ? "" : "Проверьте статус окна.", error: !opened)
            return
        }
        let actors = result.rows("actors"), roles = result.rows("roles")
        guard !result.s("revision").isEmpty, !result.s("profile").isEmpty, !roles.isEmpty,
              actors.count <= 4, Set(actors.map { $0.s("alias") }).count == actors.count else {
            reset()
            profile.stringValue = "Профиль не подтверждён"
            show("Проверьте настройки участников.", error: true)
            return
        }
        let changed = !snapshot.isEmpty && snapshot.s("revision") != result.s("revision")
        if changed || rows.isEmpty {
            reset()
            for (i, actor) in actors.enumerated() {
                let row = RoleRow(actor, roles, i)
                row.changed = { [weak self] in
                    self?.show("")
                    self?.adjustSize()
                }
                roster.addSubview(row)
                rows.append(row)
            }
        }
        opened = result.b("opened")
        snapshot = result
        if awaitingPreferences && !opened, let bits = result["graph"] as? Int, (0...31).contains(bits) {
            monitor.apply(GraphOptions(bits))
            plotChoice = bits
        }
        if !opened { awaitingPreferences = false }
        valid = true
        let clock = DateFormatter()
        clock.dateFormat = "HH:mm:ss"
        checkedAt = clock.string(from: Date())
        let name = result.s("profile"), plan = result.s("plan")
        profile.stringValue = plan.isEmpty || name.lowercased().hasSuffix(" " + plan.lowercased())
            ? name : "\(name) · \(plan.capitalized)"
        profile.toolTip = profile.stringValue
        let anyCLI = actors.contains { $0.s("transport") == "cli" }
        mode.setLabel(anyCLI && !result.b("official") ? "Codex + агенты" : "Codex + API", forSegment: 0)
        mode.setLabel(anyCLI ? "Только агенты" : "Только API", forSegment: 2)
        if request == "verify_update" && result.s("desktopState") == "ready" && !changed && ready {
            show("Версия \(result.s("desktopVersion")) проверена · \(name). Можно открыть Codex.")
        } else {
            show(changed && ready && !opened ? "Профиль или команда изменились. Проверьте роли." : "")
        }
    }

    override func layout() {
        super.layout()
        let w = bounds.width, h = bounds.height
        let side = round(w*0.04), col = compact ? w-side*2 : round(w*0.341)
        let top = round(h*0.118), section = round(h*0.28)
        let x = full ? side : round(w*0.45)
        for v in [brand,profileCaption,profileButton,modeCaption,mode,
                  info,preferences,start] as [NSView] { v.isHidden = full }
        let empty = !valid && rows.isEmpty
        accessCaption.isHidden = full || !empty
        for v in [actorCaption,roleCaption,list] as [NSView] { v.isHidden = full || empty }
        storage.isHidden = full || !offerFolder || valid || opened
        progress.isHidden = full || waiting.isEmpty
        monitor.isHidden = compact
        compactRefresh.isHidden = !compact
        compactRefresh.rect(side,9,112,32)
        toggle.rect(w-side-164,8,172,32)
        monitor.position(x, w-side-x, h, top, section, full)
        if full { return }
        let pw = min(179,col*0.43)
        let logoSize = min(192,col-pw-26)
        brand.rect(side,top+33-logoSize*0.224,logoSize,logoSize*0.448)
        profileCaption.rect(side+col-pw-2,top,pw,19)
        profileButton.rect(side+col-pw,top+26,pw,41)
        profileButton.font = .systemFont(ofSize:col < 410 ? 12 : 14)
        modeCaption.rect(side-2,section,col,19)
        mode.rect(side,section+32,col,min(51,h*0.065))
        let header = round(h*0.431)
        actorCaption.rect(side-2,header,155,20)
        roleCaption.rect(side+round(col*0.51)-2,header,130,20)
        let buttonY = round(h*0.814)
        list.rect(side,header+28,col,buttonY-header-51)
        storage.rect(side+(col-263)/2,list.frame.midY-21,263,42)
        let active = activeRows
        let room = list.contentSize.height
        let count = max(1,active.count)
        let normal = max(46,min(110,(room-CGFloat(active.filter { $0.custom }.count)*40)/CGFloat(count)))
        for row in active { row.baseHeight = normal }
        let height = active.reduce(CGFloat.zero) { $0 + $1.rowHeight }
        roster.rect(0,0,list.contentSize.width,max(room,height))
        var y: CGFloat = max(0,(room-height)/2)
        for row in active {
            row.rect(0,y,roster.bounds.width,row.rowHeight)
            y += row.rowHeight
        }
        start.rect(side,buttonY,col,min(59,h*0.076))
        preferences.rect(side-3,h-61,107,36)
        // Keep a failed check visible where the roster would otherwise be empty.
        // Never show cached participants while their profile is unconfirmed.
        if empty {
            accessCaption.rect(side-2,header,col,20)
            let shift: CGFloat = waiting.isEmpty ? 0 : 25
            progress.rect(side,header+36,16,16)
            info.alignment = .left
            info.font = .systemFont(ofSize: col < 420 ? 13 : 14)
            info.maximumNumberOfLines = 5
            info.rect(side-2+shift,header+33,col-shift,min(100,buttonY-header-110))
            storage.rect(side,buttonY-78,min(col,263),42)
            return
        }
        progress.rect(side+112,h-51,16,16)
        let offset: CGFloat = waiting.isEmpty ? 110 : 134
        info.alignment = .right
        info.font = .systemFont(ofSize: col < 420 ? 11 : 12)
        info.maximumNumberOfLines = 3
        info.rect(side+offset,h-61,col-offset,55)
    }
}
