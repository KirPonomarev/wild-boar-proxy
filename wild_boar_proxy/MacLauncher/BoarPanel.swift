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
    let separator = NSBox()
    var changed: () -> Void = {}
    private var direct = false
    private var otherMode: (index: Int, text: String)?
    var custom: Bool { roleMenu.indexOfSelectedItem == ids.count }
    var rowHeight: CGFloat { custom ? 98 : 58 }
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
        separator.boxType = .separator
        roleMenu.options(roles.map { $0.s("title") } + ["Своя инструкция"])
        if let index = ids.firstIndex(of: "free") {
            roleMenu.item(at: index)?.toolTip = "Только ваш запрос или бриф Codex. WBP не добавляет инструкций."
        }
        roleMenu.selectItem(at: ids.firstIndex(of: actor.b("primary") ? "orchestrator" : "developer") ?? 0)
        roleMenu.target = self
        roleMenu.action = #selector(select)
        instruction.isHidden = true
        instruction.cell?.usesSingleLineMode = true
        add(name, source, roleMenu, instruction, separator)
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
        let w = bounds.width, menuWidth = min(206, w * 0.48)
        name.rect(0, 9, w - menuWidth - 14, 20)
        source.rect(0, 30, w - menuWidth - 14, 18)
        roleMenu.rect(w - menuWidth, 14, menuWidth, 30)
        instruction.rect(1, 53, w - 3, 29)
        separator.rect(0, rowHeight - 1, w, 1)
    }
}

final class BoarPanel: Surface {
    let mark = NSImageView()
    let title = label("Wild Boar Proxy", 21, .semibold, .labelColor)
    let profile = label("Проверяю профиль…", 13)
    let refresh = Click("Проверить статус", "start-refresh", symbol: "arrow.clockwise")
    let storage = Click("Подтвердить папку WBP…", "start-storage", symbol: "folder")
    let mode = NSSegmentedControl(labels: ["Codex + API", "Только Codex", "Только API"],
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
        if let assets = Bundle.main.resourceURL {
            mark.image = NSImage(contentsOf: assets.appendingPathComponent("app/wild_boar_proxy/web_design_ui/assets/boar_mark.png"))
        }
        mark.imageScaling = .scaleProportionallyUpOrDown
        mark.setAccessibilityElement(false)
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
        add(mark, title, profile, refresh, mode, list, storage, info, checked, progress, preferences, start)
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
            row.separator.isHidden = row === visible.last
        }
        refresh.isEnabled = idle
        storage.isHidden = !offerFolder || valid || opened
        storage.isEnabled = idle && !storage.isHidden
        preferences.isEnabled = idle && valid && (!opened || !snapshot.b("official"))
        start.isEnabled = idle && (verifyingUpdate || ((opened || ready) && officialState != "blocked"))
        let official = snapshot.b("official")
        let destination: String
        if !valid { destination = "Codex" }
        else if !official { destination = "Codex Custom" }
        else if opened && snapshot.s("helperMode") == "settings" { destination = "настройки" }
        else if standaloneAgents { destination = "окно агентов" }
        else if opened && snapshot.s("helperMode") == "api_only" { destination = "окно API" }
        else { destination = "Codex" }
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
    func settings() {
        if preferences.isEnabled { send(["action": "settings"]) }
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
    override func draw(_ dirtyRect: NSRect) {
        NSColor.windowBackgroundColor.setFill()
        dirtyRect.fill()
        super.draw(dirtyRect)
    }
    override func layout() {
        super.layout()
        let w = bounds.width, h = bounds.height, side: CGFloat = 24
        mark.rect(side - 11, 6, 74, 74)
        title.rect(side + 62, 18, w - 298, 26)
        profile.rect(side + 63, 47, w - 298, 18)
        refresh.rect(w - side - 165, 28, 166, 30)
        mode.rect(side - 2, 88, w - 2 * side + 4, 33)
        list.rect(side, 134, w - 2 * side, h - 252)
        storage.rect((w - 250) / 2, list.frame.midY - 17, 250, 34)
        let active = activeRows
        let yEnd = active.reduce(CGFloat.zero) { $0 + $1.rowHeight }
        roster.rect(0, 0, list.contentSize.width, max(list.contentSize.height, yEnd))
        var y: CGFloat = 0
        for row in active {
            row.rect(0, y, roster.bounds.width, row.rowHeight)
            y += row.rowHeight
        }
        progress.rect(side, h - 102, 16, 16)
        checked.rect(side, h - 102, 16, 16)
        let offset: CGFloat = waiting.isEmpty && checked.isHidden ? 0 : 22
        info.rect(side + offset, h - 102, w - 2 * side - offset, 36)
        preferences.rect(side, h - 55, 134, 34)
        start.rect(w - side - 234, h - 58, 234, 38)
    }
}
