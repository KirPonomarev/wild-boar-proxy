// SPDX-FileCopyrightText: 2026 Kirill Ponomarev
// SPDX-License-Identifier: AGPL-3.0-or-later
import AppKit

// This view only holds the public roster and local, unsent role selections.
final class RoleRow: Surface, NSTextFieldDelegate {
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
    var selected: () -> Void = {}
    private let defaultIndex: Int
    private var direct = false
    private var pickedJoint = false, pickedDirect = false
    private var otherMode: (index: Int, text: String)?
    var custom: Bool { roleMenu.indexOfSelectedItem == ids.count }
    var rowHeight: CGFloat { baseHeight + (custom ? 40 : 0) }
    var alias: String { actor.s("alias") }
    var choice: Any {
        if custom { return ["custom": instruction.stringValue.clean] }
        return ids.indices.contains(roleMenu.indexOfSelectedItem) ? ids[roleMenu.indexOfSelectedItem] : ""
    }

    var hasCustomChoice: Bool { custom || otherMode?.index == ids.count }

    func transferChoice(directAPI: Bool, includeText: Bool) -> Any {
        if directAPI == direct { return custom && !includeText ? "" : choice }
        let selection = otherMode ?? (index: defaultIndex, text: "")
        if ids.indices.contains(selection.index) { return ids[selection.index] }
        if includeText { return ["custom": selection.text.clean] }
        return ""
    }

    func importChoices(_ joint: Any, directAPI: Any?) {
        func selectChoice(_ value: Any) {
            let custom = (value as? Packet)?.s("custom")
            guard let index = custom == nil ? ids.firstIndex(of: value as? String ?? "-") : ids.count else { return }
            roleMenu.selectItem(at: index)
            instruction.stringValue = custom ?? ""
            instruction.isHidden = custom == nil
            needsLayout = true
        }
        if let directAPI, ids.contains("free") {
            let wasDirect = direct
            useDirectRole(false)
            selectChoice(joint)
            useDirectRole(true)
            selectChoice(directAPI)
            useDirectRole(wasDirect)
        } else {
            selectChoice(joint)
        }
    }

    init(_ actor: Packet, _ available: [Packet], _ number: Int) {
        self.actor = actor
        let roles = available.filter {
            $0.s("id") != "free" || (!actor.b("primary") && actor.s("transport") == "api")
        }
        ids = roles.map { $0.s("id") }
        let preferred = actor.s("provider") == "deepseek" && ids.contains("free") ? "free" : "developer"
        defaultIndex = ids.firstIndex(of: actor.b("primary") ? "orchestrator" : preferred) ?? 0
        let alias = actor.s("alias")
        roleMenu = popup("start-role-\(number)", "Роль для \(alias)")
        instruction = entry("start-instruction-\(number)", "Инструкция для \(alias)")
        super.init(frame: .zero)
        name.stringValue = alias
        name.toolTip = alias
        let route = actor.s("model").replacingOccurrences(of: "-", with: " ")
        var detail: String?
        if actor.b("primary") {
            source.stringValue = "Модель профиля"
        } else {
            let kind = actor.s("transport") == "cli" ? "CLI" : "API"
            let provider = ["deepseek": "DeepSeek", "kimi": "Kimi", "glm": "GLM", "qwen": "Qwen",
                            "openrouter": "OpenRouter", "vercel": "Vercel", "mistral": "Mistral", "groq": "Groq",
                            "cerebras": "Cerebras", "gemini": "Gemini"][actor.s("provider")] ?? actor.s("provider")
            let version = route.lowercased().hasPrefix(provider.lowercased() + " ")
                ? provider + " " + route.dropFirst(provider.count + 1).capitalized : actor.s("model")
            let model = kind == "CLI" || version.isEmpty ? provider : version
            let service = actor.s("serviceName").isEmpty ? provider : actor.s("serviceName")
            let routeLabel = !actor.s("serviceName").isEmpty || actor.s("provider") == "vercel" ? service : kind
            if actor.b("ready") {
                source.stringValue = "\(model) · \(routeLabel)"
            } else {
                switch actor.s("connectionHint") {
                case "key_missing": source.stringValue = "Нужен API-ключ"
                case "disabled": source.stringValue = "Отключено"
                default: source.stringValue = "Проверьте \(kind)"
                }
                source.textColor = .systemRed
                detail = "\(service) · \(source.stringValue)"
            }
        }
        source.toolTip = detail ?? source.stringValue
        roleMenu.options(roles.map { $0.s("title") } + ["Своя инструкция"])
        if let index = ids.firstIndex(of: "free") {
            roleMenu.item(at: index)?.toolTip = "Только ваш запрос или бриф Codex. WBP не добавляет инструкций."
        }
        roleMenu.selectItem(at: defaultIndex)
        roleMenu.target = self
        roleMenu.action = #selector(select)
        instruction.isHidden = true
        instruction.cell?.usesSingleLineMode = true
        instruction.delegate = self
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

    struct Draft {
        let alias: String
        let ids: [String]
        let direct: Bool
        let index: Int
        let text: String
        let other: (index: Int, text: String)?
    }

    func draft() -> Draft {
        let text = (instruction.currentEditor() as? NSTextView)?.string ?? instruction.stringValue
        return Draft(alias: alias, ids: ids, direct: direct, index: roleMenu.indexOfSelectedItem,
                     text: custom ? text : "", other: otherMode)
    }

    func restore(_ choice: Draft) {
        direct = choice.direct
        otherMode = choice.other
        roleMenu.selectItem(at: choice.index)
        instruction.stringValue = choice.text
        instruction.isHidden = !custom
        needsLayout = true
    }

    func clearDraft() {
        otherMode = nil
        instruction.stringValue = ""
    }

    // Keep an explicit choice (and any unsent instruction) with its mode.
    // Never carry private instruction text between the two API modes.
    func useDirectRole(_ enabled: Bool) {
        guard direct != enabled, ids.contains("free") else { return }
        if instruction.currentEditor() != nil {
            instruction.validateEditing()
            window?.makeFirstResponder(nil)
        }
        let next = otherMode ?? (index: defaultIndex, text: "")
        otherMode = (roleMenu.indexOfSelectedItem, instruction.stringValue)
        direct = enabled
        roleMenu.selectItem(at: next.index)
        instruction.stringValue = next.text
        instruction.isHidden = !custom
        needsLayout = true
    }

    func restorePresets(joint: String?, directAPI: String?) {
        // Verification may finish after a switch or an edit. Fill only the
        // untouched mode, leaving any in-progress selection intact.
        let pair = pickedJoint ? nil : joint
        let single = pickedDirect ? nil : directAPI
        if let id = direct ? single : pair, let index = ids.firstIndex(of: id) {
            roleMenu.selectItem(at: index)
        }
        if ids.contains("free"), let id = direct ? pair : single, let index = ids.firstIndex(of: id) {
            otherMode = (index, "")
        }
    }

    func controlTextDidChange(_ obj: Notification) { changed() }

    @objc func select() {
        if direct { pickedDirect = true } else { pickedJoint = true }
        instruction.isHidden = !custom
        if !custom { instruction.stringValue = "" }
        selected()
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
        let w = bounds.width, x = round(w * 0.55)
        let h: CGFloat = 32, y = round(baseHeight / 2)
        name.font = .systemFont(ofSize: 15.5, weight: .semibold)
        source.font = .systemFont(ofSize: w < 350 ? 11.5 : 12.5)
        icon.font = Graphite.mono(16)
        icon.rect(-1,y-11,28,23)
        arrow.rect(x-37,y-12,31,24)
        name.rect(27,y-20,x-64,21)
        source.rect(27,y+2,x-34,18)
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
    var refreshMetrics: () -> Void = {}
    private var metricRevision: String { valid ? snapshot.s("revision") : "" }
    var metricRequest: Packet? {
        guard waiting.isEmpty, !compact, !metricRevision.isEmpty, !(opened && officialState == "blocked") else { return nil }
        return ["action": "metrics", "revision": metricRevision, "hours": monitor.plot.options.hours]
    }

    // Polls have no access to the launch state machine. An old answer must
    // never paint a different interval, profile or a pending selection.
    func receiveMetrics(_ response: Packet, for request: Packet) {
        guard let current = metricRequest, request.s("revision") == current.s("revision"),
              request.n("hours") == current.n("hours") else { return }
        let hours = request.n("hours")
        var data = response.p("metrics")
        if response.s("machine_error_code") == "WBP_METRICS_UNAVAILABLE" {
            monitor.clearMetrics()
            return
        }
        if response.s("status") != "ok" || data.n("hours") != hours {
            data = ["hours": hours, "stale": true]
        }
        if live && snapshot.s("liveMode") == "chatgpt_only" { data["directCodex"] = true }
        monitor.applyMetrics(data)
    }
    private var awaitingPreferences = false
    let storage = Click("Подтвердить папку WBP…", "start-storage", symbol: "folder")
    let mode = GraphiteSegments(labels: ["Codex + API", "Только Codex", "Только API"],
                                  trackingMode: .selectOne, target: nil, action: nil)
    let list = NSScrollView()
    let roster = Surface()
    let info = wrap("", 12)
    let checked = NSImageView()
    let recheck = Click("Проверить", "start-recheck")
    let cost = label("", 12, .regular, Graphite.small)
    private var preview = false
    private var canRestore: Bool { preview && snapshot.b("canRestore") && !opened }
    private var canRepairConfig: Bool { canRestore && snapshot.s("recoveryKind") == "local_config" }
    var confirmRestore: (@escaping (Bool) -> Void) -> Void = { $0(false) }
    var confirmDirectTest: (@escaping (Bool) -> Void) -> Void = { $0(false) }
    let preferences = Click("Настройки", "start-settings", symbol: "gearshape", flat: true)
    let start = Click("Открыть Codex", "start-open", primary: true)
    let progress = NSProgressIndicator()
    let modes = ["chatgpt_plus_api", "chatgpt_only", "api_only"]
    var deliver: (Packet) -> Void = { _ in }
    var adjustSize: () -> Void = {}
    var chooseStorage: (@escaping (Bool?) -> Void) -> Void = { $0(false) }
    var beginSetup: (@escaping (String?) -> Void) -> Void = { $0("Повторите проверку установки.") }
    private static let codexDownloadURL = URL(string: "https://chatgpt.com/download/")!
    var openDownloadPage: (URL) -> Bool = { NSWorkspace.shared.open($0) }
    var addProfile: (String, @escaping (String?) -> Void) -> Void = { _, done in done("Повторите проверку установки.") }
    var manageProfile: (String, String, @escaping (String?) -> Void) -> Void = {
        _, _, done in done("Не удалось открыть управление профилем.")
    }
    private var accountState: String { snapshot.s("accountState") }
    private var profileMessage: String?
    private enum ProviderSetup {
        case consent
        case refresh(selection: String)
    }
    private var providerSetup: ProviderSetup?
    private var offerFolder = false
    private(set) var rows = [RoleRow]()
    private struct DraftScope: Equatable {
        let tag: String
        let profile: String
        let actors: NSArray
    }
    private typealias RoleDraft = (scope: DraftScope, mode: Int, choices: [RoleRow.Draft])
    private var suspendedRoles: RoleDraft?
    var presetDefaults: UserDefaults?
    private var presetScope: String?
    private static let presetKey = "WBP.RolePresets.v1"
    private(set) var snapshot = Packet()
    private(set) var waiting = ""
    private(set) var opened = false
    private var valid = false
    private var setupCode = ""
    private var clientMissing: Bool { setupCode == "WBP_SETUP_CLIENT_MISSING" }
    private var note = ""
    private var noteError = false
    private(set) var focusRevision = 0
    private var checkedAt = ""
    private var refreshedAt: TimeInterval?
    var refreshOnActivation: Bool {
        // A status request would consume a pending settings confirmation.
        if window?.attachedSheet != nil { return false }
        if opened && !live && !settingsOpen { return true }
        guard snapshot.b("official"), !editingInstruction else { return false }
        // An activation is also the first mouse-down or shortcut. Avoid
        // disabling the control under the pointer for an identical fresh check.
        // Every launch still obtains its own independent controller proof.
        guard let refreshedAt else { return true }
        return ProcessInfo.processInfo.systemUptime - refreshedAt >= 30
    }

    override init(frame: NSRect) {
        super.init(frame: frame)
        appearance = NSAppearance(named: .darkAqua)
        fill(Graphite.back)
        toggle.style(.plain,"sidebar.right",size:12)
        toggle.bind { [weak self] in self?.togglePlot() }
        compactRefresh.style(.small,"arrow.clockwise")
        compactRefresh.bind { [weak self] in self?.check() }
        monitor.expand.bind { [weak self] in self?.toggleFull() }
        monitor.diagnostics.bind { [weak self] in self?.details() }
        monitor.optionsChanged = { [weak self] in
            guard let self else { return }
            self.plotChoice = self.monitor.plot.options.bits
            self.saveGraph()
            self.refreshMetrics()
        }
        profileButton.style(.field,"person.crop.circle")
        profileButton.bind { [weak self] in self?.settings(profile: true) }
        profileButton.toolTip = "Профили Codex"
        preferences.style(.plain,"gearshape")
        storage.style(.action,"folder")
        start.style(.action,"play")
        recheck.style(.recheck,"arrow.right")
        recheck.bind { [weak self] in self?.review() }
        confirmRestore = { [weak self] reply in
            guard let self, let window = self.window else { reply(false); return }
            let alert = NSAlert()
            alert.messageText = self.canRepairConfig ? "Восстановить настройки запуска?" : "Завершить прерванный сеанс WBP?"
            alert.informativeText = self.canRepairConfig
                ? "Кабан сохранит копию текущего файла и вернёт исходные настройки запуска отдельного Codex. Выбор модели и другие настройки Codex из этого файла придётся применить заново. Вход, чаты и ключи API сохранятся."
                : "WBP уберёт свои временные настройки из отдельного профиля и заново проверит его. Вход и история сохранятся. Codex останется закрытым."
            alert.addButton(withTitle: "Восстановить")
            alert.addButton(withTitle: "Отмена")
            alert.beginSheetModal(for: window) { reply($0 == .alertFirstButtonReturn) }
        }
        confirmDirectTest = { [weak self] reply in
            guard let window = self?.window else { reply(false); return }
            let alert = NSAlert()
            alert.messageText = "Проверить «Только API» в Codex Custom?"
            alert.informativeText = "В этой сборке режим предназначен для испытаний. Сообщения могут оплачиваться у сервиса. В новом чате отправьте две реплики и сверьте число запросов с графиком и кабинетом сервиса. Если их больше двух, остановите проверку."
            alert.addButton(withTitle: "Отмена")
            alert.addButton(withTitle: "Открыть для проверки")
            alert.beginSheetModal(for: window) { reply($0 == .alertSecondButtonReturn) }
        }
        cost.alignment = .right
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
        checked.setAccessibilityElement(false)
        refresh.bind { [weak self] in self?.check() }
        storage.bind { [weak self] in self?.confirmStorage() }
        preferences.bind { [weak self] in self?.settings() }
        start.bind { [weak self] in self?.launch() }
        refresh.toolTip = "Проверить локальные настройки (⌘R)"
        preferences.toolTip = "Профили и провайдеры WBP (⌘,)"
        start.toolTip = "Открыть отдельное окно (⌘O)"
        add(brand, profileCaption, profileButton, modeCaption, actorCaption, roleCaption, mode,
            list, accessCaption, storage, info, progress, preferences, start, monitor, toggle, compactRefresh,
            recheck, checked, cost)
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
        if opened { return snapshot.s("desktopState") }
        return standaloneAgents ? "" : snapshot.s("desktopState")
    }
    // A settings viewer can coexist with the verified desktop. It is never
    // the target for a role change, focus or the menu-bar identity indicator.
    var live: Bool {
        valid && opened && snapshot.b("official") && officialState == "running"
            && modes.contains(snapshot.s("liveMode")) && !snapshot.p("liveRoles").isEmpty
    }
    var settingsOpen: Bool {
        opened && snapshot.s("helperMode") == "settings" && officialState.isEmpty
    }
    private var nextMode: Bool { live && selectedMode != snapshot.s("liveMode") }
    private var appliedInstructions = [String:String]()
    private var rolesChanged: Bool {
        guard live, !nextMode else { return false }
        let current = snapshot.p("liveRoles")
        return activeRows.contains { row in
            if row.custom {
                return current.s(row.alias) != "custom" || appliedInstructions[row.alias] != row.instruction.stringValue.clean
            }
            return current[row.alias] as? String != row.choice as? String
        }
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
    private var needsAPISetup: Bool {
        snapshot["externalConsent"] as? Bool == false || (rows.count == 1 && rows[0].actor.b("primary"))
    }
    private var canConfigureAPI: Bool {
        valid && waiting.isEmpty && !opened && (!snapshot.b("official") || officialState == "ready")
    }
    private var offerAPISetup: Bool {
        snapshot.b("official") && canConfigureAPI && selectedMode != "chatgpt_only" && !snapshot.b("apiReady")
    }
    @objc func selectLaunchMode() {
        if needsAPISetup && mode.selectedSegment != 1 {
            mode.selectedSegment = 1
            guard valid, waiting.isEmpty else { return }
            if settingsOpen {
                send(["action": "focus"])
            } else if opened {
                show("Закройте окно Codex Custom, затем снова выберите режим с API.")
            } else if canConfigureAPI {
                settings(providers: true)
            }
            return
        }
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
    func confirmedFocus() {
        focusRevision &+= 1
        if note == Self.backgroundHint { show("") }
    }
    private static let backgroundHint = "Окно Custom открыто в фоне. Нажмите «Перейти в Codex Custom» ещё раз."
    func reportFocusFailure(_ revision: Int, verified: Bool) {
        guard revision == focusRevision, live, waiting.isEmpty, note.isEmpty else { return }
        if verified {
            guard !rolesChanged, !nextMode else { return }
            show(Self.backgroundHint)
        } else {
            show("Не удалось подтвердить процесс Custom. Проверьте статус.", error: true)
        }
    }
    func update() {
        let idle = waiting.isEmpty
        let canEdit = idle && (valid || preview) && (!opened || live || settingsOpen)
        let visible = activeRows
        mode.isEnabled = canEdit
        let canSetUpAPI = valid && (live || settingsOpen || canConfigureAPI)
        for i in [0, 2] { mode.setEnabled(!needsAPISetup || canSetUpAPI, forSegment: i) }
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
        preferences.isEnabled = canEdit || (idle && valid && !snapshot.b("official"))
        start.isEnabled = idle && (canRepairConfig || !setupCode.isEmpty || verifyingUpdate || offerAPISetup || ((opened || ready) && officialState != "blocked"
            && (valid || snapshot.s("helperMode") == "settings")))
        profileButton.isEnabled = preferences.isEnabled || (idle && !accountState.isEmpty)
        profileButton.title = valid || !accountState.isEmpty || (preview && !snapshot.s("profile").isEmpty) ? profile.stringValue :
            (!idle ? "Проверка…" : "Не подтверждён")
        profileButton.toolTip = valid ? "Профили Codex" : profile.stringValue
        profileButton.setAccessibilityLabel("Профили Codex, " + profile.stringValue)
        let official = snapshot.b("official")
        let destination: String
        if !valid && !preview { destination = "Codex Custom" }
        else if !official || live { destination = "Codex Custom" }
        else if opened && snapshot.s("helperMode") == "settings" { destination = "настройки" }
        else if standaloneAgents { destination = "окно агентов" }
        else if opened && snapshot.s("helperMode") == "api_only" { destination = "окно API" }
        else { destination = "Codex Custom" }
        let storageCheck = snapshot.s("desktopCode") == "WBP_DESKTOP_VOLUME_REPROOF_REQUIRED"
        let verificationTitle = storageCheck ? "Проверить профиль" : "Проверить обновление"
        start.emphasize(verifyingUpdate ? verificationTitle : (opened ? "Перейти в " : "Открыть ") + destination)
        start.toolTip = verifyingUpdate ? "\(verificationTitle) без открытия окна (⌘O)" :
            (opened ? "Вернуться в своё окно (⌘O)" : "Открыть отдельное окно (⌘O)")
        if offerAPISetup {
            start.emphasize("Настроить API")
            start.toolTip = "Открыть настройки провайдера и модели"
        }
        if canRepairConfig {
            start.emphasize("Восстановить профиль")
            start.toolTip = "Проверить и восстановить настройки запуска отдельного Codex"
        }
        if opened && !valid && !preview {
            start.isEnabled = idle
            start.emphasize("Проверить статус")
            start.toolTip = "Повторить проверку отдельного окна (⌘O)"
        }
        start.glyph = clientMissing ? "arrow.up.right" : canRepairConfig ? "arrow.uturn.backward" : "play"
        info.isSelectable = clientMissing
        if clientMissing {
            start.emphasize("Скачать Codex")
            start.toolTip = "Открыть официальную страницу загрузки ChatGPT с Codex для macOS"
        } else if setupCode == "WBP_SETUP_PROFILE_REQUIRED" {
            start.emphasize("Войти в отдельный профиль")
            start.toolTip = "Получить код входа через OpenAI"
        } else if !setupCode.isEmpty {
            start.emphasize("Проверить ещё раз")
            start.toolTip = "Повторить проверку установки без запуска Codex"
        }
        if !accountState.isEmpty {
            start.isEnabled = idle
            let title = ["select":"Выбрать профиль", "out":"Войти снова", "expired":"Завершить выход",
                         "locked":"Завершить выход", "removing":"Завершить удаление"][accountState] ?? "Проверить"
            start.emphasize(title)
            start.toolTip = title + " (⌘O)"
        }
        cost.stringValue = selectedMode != "chatgpt_only" && visible.contains { $0.actor.s("transport") == "api" }
            ? "Запросы к API платные" : ""
        recheck.isEnabled = idle && (!opened || nextMode || rolesChanged)
        recheck.title = nextMode ? "Вернуть" : rolesChanged ? "Применить" :
            canRestore && !canRepairConfig ? "Восстановить" : "Проверить"
        recheck.setAccessibilityLabel(recheck.title)
        recheck.toolTip = nextMode ? "Показать режим открытого окна" :
            rolesChanged ? "Применить роли в открытом окне без перезапуска" :
            canRestore && !canRepairConfig ? "Проверить и убрать только временные настройки WBP" : "Повторить проверку"
        info.textColor = .secondaryLabelColor
        var detail: String?
        if !idle {
            info.stringValue = waiting == "folder" ? "Ожидаю подтверждения папки WBP…" :
                waiting == "profile_setup" ? "Ожидаю подтверждения профиля…" :
                waiting == "profile_switch" || waiting == "profile_add" ? "Проверяю профили Codex…" :
                waiting == "status" ? "Проверяю настройки…" :
                waiting == "verify_update" ? "Сверяю подпись, профиль и доступные модели…" :
                waiting == "restore_profile" ? "Проверяю временные настройки…" :
                waiting == "apply_roles" ? "Проверяю и применяю роли…" :
                waiting == "settings" ? "Открываю настройки…" : "Проверяю профиль…"
            progress.startAnimation(nil)
        } else {
            progress.stopAnimation(nil)
            if preview && !opened {
                info.stringValue = canRepairConfig ? "Проверьте настройки запуска" :
                    canRestore ? "Сеанс WBP не завершён" : "Профиль не подтверждён"
                info.textColor = .systemRed
            } else if !note.isEmpty {
                info.stringValue = note
                if noteError { info.textColor = .systemRed }
            } else if verifyingUpdate && storageCheck {
                info.stringValue = "Подтвердите профиль на подключённом диске.\nОкно Codex останется закрытым."
            } else if verifyingUpdate {
                info.stringValue = "Codex \(snapshot.s("desktopVersion")) обновлён. Окно после перезапуска вне WBP.\nПроверьте версию и откройте Codex здесь."
            } else if officialState == "blocked" {
                info.stringValue = snapshot.s("desktopMessage")
                info.textColor = .systemRed
            } else if nextMode, let index = modes.firstIndex(of: snapshot.s("liveMode")) {
                let current = mode.label(forSegment: index) ?? ""
                info.stringValue = "Сейчас «\(current)».\nВыбор для следующего запуска."
            } else if rolesChanged {
                info.stringValue = "Примените новые роли для следующих запросов."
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
            } else if settingsOpen {
                info.stringValue = "Сохраните ключ и участника. Затем нажмите «К пульту» в настройках."
            } else if opened {
                info.stringValue = official ? "Закройте дополнительное окно, чтобы изменить команду." :
                    "Показаны роли при запуске. Текущие роли можно изменить в Codex Custom."
            } else if !valid {
                info.stringValue = "Проверьте статус перед запуском."
            } else if needsAPITeam && snapshot.b("apiReady") && snapshot.b("primaryReady") && officialState == "ready" {
                info.stringValue = "Для Codex выберите API вместо CLI в настройках.\nС CLI доступен режим «Только агенты»."
            } else if !ready && selectedMode != "chatgpt_only" && !snapshot.b("apiReady"),
                      let row = visible.first(where: { !$0.actor.b("primary") && !$0.actor.b("ready")
                          && !$0.actor.s("connectionHint").isEmpty }) {
                info.stringValue = row.actor.s("connectionHint") == "key_missing"
                    ? "Добавьте или включите ключ API.\nНастройки → Провайдеры"
                    : "Отключено подключение API.\nПроверьте «Настройки → Провайдеры»."
            } else if !ready {
                info.stringValue = selectedMode != "chatgpt_only" && !snapshot.b("apiReady")
                    ? "Проверьте подключения в настройках или выберите «Только Codex»."
                    : "Проверьте профиль и участников в настройках."
            } else {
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
                } else if official && selectedMode != "api_only" {
                    if needsAPISetup {
                        info.stringValue = snapshot["externalConsent"] as? Bool == false
                            ? "Внешние API отключены. Выберите режим с API, чтобы разрешить доступ."
                            : "Для подключения участника выберите режим с API."
                    } else {
                        info.stringValue = "Отдельный профиль готов к запуску"
                    }
                    detail = check + "\nВ активном окне ищите «WBP» в строке меню."
                } else {
                    info.stringValue = check
                }
            }
        }
        info.toolTip = preview && idle && !opened ? snapshot.s("reason") : (detail ?? info.stringValue)
        let warning = info.textColor == .systemRed
        checked.isHidden = !idle || (!warning && !ready)
        checked.image = NSImage(systemSymbolName: warning ? "exclamationmark.circle" : "checkmark.circle",
                                accessibilityDescription: nil)
        checked.contentTintColor = warning ? Graphite.alert : Graphite.text
        if info.textColor == .systemRed { info.textColor = Graphite.alert }
        else { info.textColor = Graphite.small }
        monitor.state.stringValue = !idle ? "●  Проверка…" :
            (warning || officialState == "blocked") ? "●  Не готов" :
            verifyingUpdate ? "●  Обновление" :
            settingsOpen ? "●  Настройки" : opened ? "●  Открыто" : ready ? "●  Готов" : "●  Не готов"
        monitor.state.textColor = info.textColor == Graphite.alert ? Graphite.alert : Graphite.text
        monitor.stamp.stringValue = valid ? String(checkedAt.prefix(5)) : ""
        mode.needsDisplay = true
        needsLayout = true
    }
    private var bootPhase = ""
    private func confirmStorage() {
        guard storage.isEnabled, !storage.isHidden, waiting.isEmpty, !opened, !valid else { return }
        suspendedRoles = nil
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
    private var canTransfer: Bool {
        valid && waiting.isEmpty && !opened && officialState == "ready" && !snapshot.s("revision").isEmpty
    }

    private var transferRequest: (revision: String, confirm: String)?

    func transfer(_ operation: SettingsTransfer.Operation) {
        guard let window, window.attachedSheet == nil else { return }
        guard canTransfer else {
            show("Закройте окно Custom и настройки. Проверьте статус отдельного профиля.", error: true)
            return
        }
        let revision = snapshot.s("revision")
        if operation == .restore {
            send(["action": "settings_backups", "revision": revision])
        } else if operation == .importFile {
            SettingsTransfer.choose(in: window) { [weak self] text in
                self?.previewSettings(text, revision: revision)
            }
        } else if rows.contains(where: { $0.hasCustomChoice }) {
            let alert = NSAlert()
            alert.messageText = "Сохранить свои инструкции?"
            alert.informativeText = "В них могут быть личные сведения. Без текста для этих участников сохранится «Без роли». Перед записью вы увидите содержимое."
            alert.addButton(withTitle: "Без текста")
            alert.addButton(withTitle: "Включить и проверить")
            alert.addButton(withTitle: "Отмена")
            alert.beginSheetModal(for: window) { [weak self] response in
                guard let self, self.canTransfer, self.snapshot.s("revision") == revision,
                      response == .alertFirstButtonReturn || response == .alertSecondButtonReturn else { return }
                self.exportSettings(operation, instructions: response == .alertSecondButtonReturn)
            }
        } else {
            exportSettings(operation, instructions: false)
        }
    }

    func previewSettings(_ text: String?, revision: String) {
        guard canTransfer, snapshot.s("revision") == revision else { return }
        guard let text else {
            show("Выберите небольшой файл JSON, сохранённый в WBP.", error: true)
            return
        }
        send(["action": "settings_preview", "revision": revision, "contents": text, "interactive": true])
    }

    private func exportSettings(_ operation: SettingsTransfer.Operation, instructions: Bool) {
        var roles = Packet(), directRoles = Packet()
        for row in rows {
            if row.custom && row.instruction.currentEditor() != nil { row.instruction.validateEditing() }
            roles[row.alias] = row.transferChoice(directAPI: false, includeText: instructions)
            if !row.actor.b("primary") {
                directRoles[row.alias] = row.transferChoice(directAPI: true, includeText: instructions)
            }
        }
        send(["action": operation == .backup ? "settings_backup" : "settings_export", "revision": snapshot.s("revision"),
              "graph": monitor.plot.options.bits, "roles": roles, "directRoles": directRoles])
    }

    private func reviewTransfer(_ result: Packet, request: String) {
        show("")
        guard let window, canTransfer, let transferRequest, transferRequest.revision == snapshot.s("revision") else {
            show("Профиль изменился. Откройте настройки заново.", error: true)
            return
        }
        let revision = transferRequest.revision, confirm = result.s("confirm"), generation = focusRevision
        let invalid = "Не удалось проверить настройки. Обновите статус и повторите просмотр."
        if request == "settings_cancel" { show("Действие отменено."); return }
        if request == "settings_apply" {
            if result.b("backupSaved") && !result.s("caption").isEmpty {
                show("Копия сохранена на этом Mac · " + result.s("caption"))
            } else if result["importedRoles"] is Packet && result["importedGraph"] is Int {
                transferred(result)
            } else { show(invalid, error: true) }
            return
        }
        if request == "settings_backups" {
            guard let copies = result["backups"] as? [Packet],
                  copies.allSatisfy({ !$0.s("id").isEmpty && !$0.s("caption").isEmpty }) else {
                show(invalid, error: true)
                return
            }
            guard !copies.isEmpty else { show("В этом профиле пока нет копий для отката."); return }
            SettingsTransfer.chooseBackup(in: window, backups: copies) { [weak self] id in
                guard let self, self.canTransfer, self.snapshot.s("revision") == revision,
                      self.focusRevision == generation else { return }
                self.send(["action": "settings_restore", "revision": revision, "backup": id])
            }
            return
        }
        guard request == "settings_export" || (!confirm.isEmpty && confirm != transferRequest.confirm) else {
            show(invalid, error: true)
            return
        }
        if request == "settings_preview", result["localChoices"] != nil || result["importChoices"] != nil {
            let local = result.strings("localChoices"), incoming = result.strings("importChoices")
            let unavailable = result.strings("unavailable")
            guard result["localChoices"] is [String], (0...3).contains(local.count),
                  !local.isEmpty || !unavailable.isEmpty, !incoming.isEmpty,
                  incoming.count + unavailable.count <= 3,
                  (local + incoming + unavailable).allSatisfy({ !$0.clean.isEmpty }) else {
                show(invalid, error: true)
                return
            }
            SettingsTransfer.chooseTeam(in: window, local: local, incoming: incoming,
                                        unavailable: unavailable) { [weak self] selection in
                guard let self, self.canTransfer, self.snapshot.s("revision") == revision,
                      self.focusRevision == generation else { return }
                if let (keep, take) = selection {
                    self.send(["action": "settings_select", "revision": revision, "confirm": confirm,
                               "keep": keep, "take": take])
                } else {
                    self.send(["action": "settings_cancel", "revision": revision, "confirm": confirm])
                }
            }
            return
        }
        let operation: SettingsTransfer.Operation
        switch request {
        case "settings_export": operation = .exportFile
        case "settings_backup": operation = .backup
        case "settings_restore": operation = .restore
        case "settings_preview", "settings_select": operation = .importFile
        default: show(invalid, error: true); return
        }
        guard !result.s("summary").clean.isEmpty,
              operation != .exportFile || !result.s("contents").isEmpty else {
            show(invalid, error: true)
            return
        }
        SettingsTransfer.review(in: window, summary: result.s("summary"), operation: operation) { [weak self] accepted in
            guard let self, self.canTransfer, self.snapshot.s("revision") == revision,
                  self.focusRevision == generation else { return }
            if operation == .exportFile {
                guard accepted else { return }
                SettingsTransfer.save(in: window, contents: result.s("contents")) { [weak self] ok in
                    self?.show(ok ? "Копия настроек сохранена." : "Не удалось сохранить. Выберите новое имя файла.", error: !ok)
                }
            } else {
                self.send(["action": accepted ? "settings_apply" : "settings_cancel", "revision": revision,
                           "confirm": result.s("confirm")])
            }
        }
    }

    private func transferred(_ result: Packet) {
        let choices = result.p("importedRoles")
        let directChoices = result.p("importedDirectRoles")
        let kept = rows.map { $0.draft() }
        var status = result
        status.removeValue(forKey: "importedRoles")
        status.removeValue(forKey: "importedDirectRoles")
        status.removeValue(forKey: "importedGraph")
        applyTeam(status, request: "settings_apply", restricted: false)
        guard canTransfer, let bits = result["importedGraph"] as? Int, (0...31).contains(bits) else { return }
        for row in rows {
            if let value = choices[row.alias] {
                row.importChoices(value, directAPI: directChoices[row.alias])
            } else if let saved = kept.first(where: { $0.alias == row.alias && $0.ids == row.ids }) {
                row.restore(saved)
            }
        }
        monitor.apply(GraphOptions(bits))
        monitor.optionsChanged()
        updatePreferences { record in
            for (i, row) in rows.enumerated() where choices[row.alias] != nil {
                let key = (directAPI && !row.actor.b("primary") && directChoices[row.alias] == nil ? "direct" : "joint")
                record[key + String(i)] = choices[row.alias] as? String
                if let role = directChoices[row.alias] { record["direct" + String(i)] = role as? String }
            }
        }
        show("Проверьте роли и подключения. Текст своих инструкций действует до закрытия пульта.")
        adjustSize()
    }

    func send(_ packet: Packet) {
        send(packet, providerSetup: nil)
    }

    private func send(_ packet: Packet, providerSetup: ProviderSetup?) {
        guard waiting.isEmpty else { return }
        focusRevision &+= 1
        self.providerSetup = providerSetup
        offerFolder = false
        waiting = packet.s("action")
        transferRequest = waiting.hasPrefix("settings_") ? (packet.s("revision"), packet.s("confirm")) : nil
        bootPhase = ""
        note = ""
        update()
        deliver(packet)
    }
    func check() { send(["action": "status"]) }
    private func review() {
        guard recheck.isEnabled && !recheck.isHidden else { return }
        if nextMode, let index = modes.firstIndex(of: snapshot.s("liveMode")) {
            mode.selectedSegment = index
            selectLaunchMode()
            return
        }
        if rolesChanged { sendRoles("apply_roles"); return }
        guard canRestore && !canRepairConfig else { check(); return }
        restoreProfile()
    }
    private func restoreProfile() {
        let kind = snapshot.s("recoveryKind")
        confirmRestore { [weak self] confirmed in
            guard let self, confirmed, self.waiting.isEmpty, self.canRestore,
                  self.snapshot.s("recoveryKind") == kind else { return }
            self.send(["action": "restore_profile"])
        }
    }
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
    private func chooseProfile() {
        // AppKit still reports the closing consent sheet inside its completion.
        // The next sheet is queued by beginSheetModal on that same parent.
        guard let window, !opened, waiting.isEmpty,
              (valid && officialState == "ready") || !accountState.isEmpty else { return }
        let revision = snapshot.s("revision"), selection = snapshot.s("selection")
        let current = snapshot.n("personalIndex"), names = snapshot.rows("personalChoices")
        guard !selection.isEmpty, names.indices.contains(current) || accountState == "select" else { return }
        let alert = NSAlert()
        alert.messageText = "Профили Codex"
        alert.informativeText = (accountState == "select" ? "Выберите профиль." : "Сейчас выбран \(profile.stringValue).") +
            " Каждый профиль хранит свои чаты, команду и доступ к API. После смены проверьте роли."
        let picker = NSPopUpButton(frame: NSRect(x: 0, y: 0, width: 310, height: 28))
        picker.setAccessibilityLabel("Другой профиль Codex")
        for (index, item) in names.enumerated() where index != current && !item.s("label").isEmpty {
            let suffix = item.b("inactive") ? "нужен вход" : item.s("plan").capitalized
            picker.addItem(withTitle: "№\(index + 1)  \(item.s("label")) · \(suffix)")
            picker.lastItem?.tag = index
        }
        var actions = [String]()
        if picker.numberOfItems > 0 {
            picker.selectItem(at: 0)
            alert.accessoryView = picker
            alert.addButton(withTitle: "Переключить")
            actions.append("profile_switch")
        }
        if snapshot.b("canAddPersonal") {
            alert.addButton(withTitle: "Добавить профиль")
            actions.append("profile_add")
        }
        if accountState == "out" {
            alert.addButton(withTitle: "Удалить локальный профиль…")
            actions.append("profile_remove")
        }
        alert.addButton(withTitle: "Отмена")
        alert.beginSheetModal(for: window) { [weak self] answer in
            let index = answer.rawValue - NSApplication.ModalResponse.alertFirstButtonReturn.rawValue
            guard let self, actions.indices.contains(index), !self.opened,
                  self.valid || !self.accountState.isEmpty, self.waiting.isEmpty,
                  self.snapshot.s("revision") == revision, self.snapshot.s("selection") == selection else { return }
            let action = actions[index]
            var packet: Packet = ["action":action, "revision":revision, "selection":selection]
            if action == "profile_switch" {
                guard let target = picker.selectedItem?.tag, names.indices.contains(target), target != current else { return }
                packet["position"] = target
            }
            self.send(packet)
        }
    }

    func settings(profile: Bool = false, providers: Bool = false) {
        if profile && !accountState.isEmpty && profileButton.isEnabled {
            if snapshot.rows("personalChoices").isEmpty { launch() } else { chooseProfile() }
            return
        }
        guard preferences.isEnabled else { return }
        if let allowed = snapshot["externalConsent"] as? Bool, profile || !allowed {
            guard let window, window.attachedSheet == nil else { return }
            let sheet = NSAlert()
            sheet.messageText = profileButton.title
            let locked = opened || !valid || officialState != "ready"
            let openProviders = !profile && !allowed
            sheet.informativeText = (allowed ? "Внешние API разрешены." : "Включён только Codex.") +
                "\n\nЗадачи, отправленные участникам API, обрабатываются внешними сервисами и могут быть платными." +
                (openProviders && !locked ? "\n\nПосле подтверждения откроются настройки провайдеров." : "") +
                (locked ? "\n\nСохраните черновик, дождитесь ответа и закройте отдельное окно перед изменением профиля или доступа." : "")
            let revision = snapshot.s("revision")
            let manage = !locked && !snapshot.s("selection").isEmpty
            if !locked { sheet.addButton(withTitle: allowed ? "Отключить API" : "Разрешить API") }
            if manage {
                sheet.addButton(withTitle: "Профили…")
                sheet.addButton(withTitle: "Выйти из аккаунта…")
            }
            sheet.addButton(withTitle: locked ? "Готово" : "Отмена")
            sheet.beginSheetModal(for: window) { [weak self] answer in
                guard let self, !locked, !self.opened,
                      revision == self.snapshot.s("revision") else { return }
                if manage && answer == .alertSecondButtonReturn { self.chooseProfile(); return }
                if manage && answer == .alertThirdButtonReturn {
                    self.accountRequest("profile_logout")
                    return
                }
                guard answer == .alertFirstButtonReturn else { return }
                self.send(["action":"api_consent", "enabled": !allowed, "revision":revision],
                          providerSetup: openProviders ? .consent : nil)
            }
            return
        }
        var packet: Packet = ["action": "settings"]
        if profile { packet["pane"] = "profiles" }
        else if providers { packet["pane"] = "providers" }
        if let plotChoice { packet["graph"] = plotChoice }
        send(packet)
    }
    func toggleFull() {
        guard !compact else { return }
        full.toggle()
        toggle.title = full ? "К пульту" : "Свернуть график"
        toggle.setAccessibilityLabel(toggle.title)
        needsLayout = true
    }
    func togglePlot() {
        if full { toggleFull(); return }
        compact.toggle()
        toggle.title = compact ? "Показать график" : "Свернуть график"
        toggle.setAccessibilityLabel(toggle.title)
        resizePanel(compact)
        if !compact { refreshMetrics() }
        needsLayout = true
    }
    private func downloadCodex() {
        guard clientMissing, waiting.isEmpty, !opened else { return }
        if openDownloadPage(Self.codexDownloadURL) {
            show("После установки ChatGPT в папку «Программы» вернитесь сюда и нажмите «Обновить».")
        } else {
            show("Не удалось открыть браузер. Скопируйте адрес и откройте его вручную.\n\(Self.codexDownloadURL.absoluteString)", error: true)
        }
    }

    func details() {
        let sheet = NSAlert()
        let system = ProcessInfo.processInfo.operatingSystemVersionString
        let release = "Wild Boar Proxy \(WBPUpdates.current) · macOS \(system)"
        if !setupCode.isEmpty {
            sheet.messageText = "Проверка установки WBP"
            let help: String
            switch setupCode {
            case "WBP_SETUP_CLIENT_MISSING", "WBP_SETUP_CLIENT_UNVERIFIED":
                help = "Официальное приложение должно находиться в папке «Приложения». После установки повторите проверку."
            case "WBP_SETUP_RUNTIME":
                help = "Этой локальной сборке нужен Python, выбранный при сборке WBP."
            case "WBP_SETUP_PROFILE_REQUIRED":
                help = "Нажмите «Войти в отдельный профиль». После входа на сайте OpenAI сверьте аккаунт и подтвердите сохранение."
            case "WBP_SETUP_STORAGE_MISSING":
                help = "Убедитесь, что диск с данными WBP подключён и разблокирован. Вторая папка создана не будет."
            case "WBP_SETUP_BINDING_INVALID", "WBP_SETUP_CONFIG_INVALID":
                help = "Проверьте исходную установку. Существующие файлы WBP сохранены."
            default:
                help = "Для этой сборки требуется предварительная настройка отдельного профиля. Основной вход ChatGPT не используется."
            }
            sheet.informativeText = [release, "Код проверки    " + setupCode, note, help]
                .joined(separator: "\n\n")
            sheet.addButton(withTitle: "Готово")
            if clientMissing {
                sheet.addButton(withTitle: "Сайт загрузки OpenAI")
            }
            if let window {
                sheet.beginSheetModal(for: window) { [weak self] answer in
                    if answer == .alertSecondButtonReturn { self?.downloadCodex() }
                }
            }
            return
        }
        sheet.messageText = "Проверка запуска WBP"
        let name = valid ? profile.stringValue : "Не подтверждён"
        let api = !valid ? "Не проверено" : snapshot.b("apiReady") ? "Настроено" : "Проверьте подключения"
        sheet.informativeText = [
            release,
            "Профиль    " + name, "Подключение API    " + api,
            valid ? "Последняя проверка    " + checkedAt : "",
            info.toolTip ?? info.stringValue,
            preview ? "Код проверки    WBP_LAUNCHER_PROFILE" : monitor.plot.statusText,
            "График учитывает обращения к API через WBP. Обычные ответы Codex идут напрямую. " +
            "Среднее время рассчитано по успешным ответам. Отмены не входят в долю успеха."
        ].filter { !$0.isEmpty }.joined(separator: "\n\n")
        sheet.addButton(withTitle:"Готово")
        if let window { sheet.beginSheetModal(for: window) }
    }
    private func accountRequest(_ action: String) {
        guard !opened, waiting.isEmpty, !snapshot.s("selection").isEmpty,
              !snapshot.s("revision").isEmpty, PersonalSetup.operations.contains(action) else { return }
        send(["action": action, "revision": snapshot.s("revision"), "selection": snapshot.s("selection")])
    }

    func launch() {
        guard start.isEnabled else { return }
        if clientMissing { downloadCodex(); return }
        if canRepairConfig { restoreProfile(); return }
        switch accountState {
        case "select": chooseProfile(); return
        case "out": accountRequest("profile_renew"); return
        case "expired", "locked": accountRequest("profile_logout"); return
        case "removing": accountRequest("profile_remove"); return
        default: break
        }
        if setupCode == "WBP_SETUP_PROFILE_REQUIRED" {
            waiting = "profile_setup"
            update()
            beginSetup { [weak self] error in
                guard let self, self.waiting == "profile_setup" else { return }
                self.waiting = ""
                if let error { self.show(error, error: true) } else { self.check() }
            }
            return
        }
        if !setupCode.isEmpty || (opened && !valid) { check(); return }
        if opened { send(["action": "focus"]); return }
        if offerAPISetup { settings(providers: true); return }
        if verifyingUpdate {
            send(["action": "verify_update", "version": snapshot.s("desktopVersion"),
                  "revision": snapshot.s("revision")])
            return
        }
        guard ready else { return }
        if directAPI {
            let revision = snapshot.s("revision")
            confirmDirectTest { [weak self] accepted in
                guard let self, accepted, self.waiting.isEmpty, self.directAPI,
                      self.ready, !self.opened, self.snapshot.s("revision") == revision else { return }
                self.sendRoles("open")
            }
            return
        }
        sendRoles("open")
    }
    func openWorkspace() {
        guard valid && waiting.isEmpty && !opened && !needsAPISetup && mode.isEnabled && mode.isEnabled(forSegment: 2) else { return }
        mode.selectedSegment = 2
        selectLaunchMode()
        guard snapshot.b("apiReady") && !activeRows.isEmpty else { return }
        sendRoles("workspace")
    }
    private func sendRoles(_ action: String) {
        var values = Packet()
        for row in activeRows {
            if row.custom {
                if row.instruction.currentEditor() != nil { row.instruction.validateEditing() }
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
    // Store values only, never views or the packet that allowed a previous
    // launch. The new controller still has to issue a fresh revision.
    private func validDigest(_ token: String) -> Bool {
        token.utf8.count == 64 && token.utf8.allSatisfy({ (48...57).contains($0) || (97...102).contains($0) })
    }

    private func draftScope(_ packet: Packet) -> DraftScope? {
        let scope = packet.s("draftScope")
        let actors = packet.rows("actors")
        guard packet.s("status") == "ok", packet.s("machine_error_code") == "OK",
              packet.b("official"), packet.s("desktopState") == "ready", packet["opened"] as? Bool == false,
              !packet.s("profile").isEmpty, packet.b("primaryReady"), actors.first?.b("primary") == true,
              actors.dropFirst().allSatisfy({ !$0.b("primary") && $0.s("transport") == "api" }),
              !packet.s("revision").isEmpty, validDigest(scope) else { return nil }
        return DraftScope(tag: scope, profile: packet.s("profile"), actors: NSArray(array: actors))
    }
    private func currentDraft() -> RoleDraft? {
        guard valid, !opened, let scope = draftScope(snapshot) else { return nil }
        return (scope, mode.selectedSegment, rows.map { $0.draft() })
    }

    // A record contains only an opaque roster digest, chart bits and menu IDs by slot.
    // The empty string is a real preset ("Без роли"). A custom choice removes
    // the old preset and its instruction never enters the preferences store.
    private var presetRecords: [[String: String]] {
        presetDefaults?.array(forKey: Self.presetKey) as? [[String: String]] ?? []
    }

    private func updatePreferences(_ update: (inout [String:String]) -> Void) {
        guard let scope = presetScope, let defaults = presetDefaults, valid, !preview,
              scope == snapshot.s("presetScope") else { return }
        var records = presetRecords
        var record = records.first { $0["scope"] == scope } ?? ["scope": scope]
        update(&record)
        records.removeAll { $0["scope"] == scope }
        records.insert(record, at: 0)
        defaults.set(Array(records.prefix(16)), forKey: Self.presetKey)
    }

    private func rememberPresets(only selected: RoleRow? = nil) {
        guard selected != nil ? !opened && officialState == "ready" : live && !nextMode && !rolesChanged else { return }
        updatePreferences { record in
            for (i, row) in rows.enumerated() where activeRows.contains(row) && (selected == nil || selected === row) {
                let key = (directAPI ? "direct" : "joint") + String(i)
                record[key] = row.choice as? String
            }
        }
    }

    private func saveGraph() {
        if let bits = plotChoice, (0...31).contains(bits) {
            updatePreferences { $0["graph"] = String(bits) }
        }
    }

    private func bindPresets(_ result: Packet, restoring: Bool) {
        let token = result.s("presetScope")
        guard draftScope(result) != nil, validDigest(token),
              presetScope != token else { return }
        presetScope = token
        guard restoring, let saved = presetRecords.first(where: { $0["scope"] == token }) else { return }
        if let raw = saved["graph"], let bits = Int(raw), (0...31).contains(bits) {
            monitor.apply(GraphOptions(bits))
            plotChoice = bits
        }
        for (i, row) in rows.enumerated() {
            row.restorePresets(joint: saved["joint" + String(i)], directAPI: saved["direct" + String(i)])
        }
    }

    private func reset(keepHistory: Bool = false, loadingGraph: Bool = false) {
        presetScope = nil
        if !keepHistory { suspendedRoles = nil }
        setupCode = ""
        window?.makeFirstResponder(nil)
        for row in rows {
            row.clearDraft()
            row.removeFromSuperview()
        }
        rows = []
        appliedInstructions = [:]
        if keepHistory {
            monitor.applyMetrics(["hours": monitor.plot.options.hours, "stale": true])
        } else {
            monitor.clearMetrics(loading: loadingGraph)
        }
        snapshot = [:]
        valid = false
        preview = false
        refreshedAt = nil
    }
    func receive(_ result: Packet) {
        let request = waiting
        let resumeProviders = providerSetup
        providerSetup = nil
        waiting = ""
        if request == "profile_switch" || request == "profile_add" || PersonalSetup.operations.contains(request) {
            let selection = snapshot.s("selection")
            reset()
            profile.stringValue = "Проверяю профиль…"
            profile.toolTip = profile.stringValue
            mode.selectedSegment = 1
            plotChoice = nil
            // A fresh controller starts with the default interval until it
            // supplies preferences for this profile.
            monitor.apply(GraphOptions())
            awaitingPreferences = true
            guard result.s("status") == "ok", result.s("machine_error_code") == "OK",
                  result.s("changeProfile") == request else {
                profileMessage = "Смена профиля не подтверждена. Проверьте выбранное имя."
                check()
                return
            }
            if request == "profile_switch" { check(); return }
            waiting = "profile_setup"
            update()
            let finish: (String?) -> Void = { [weak self] message in
                guard let self, self.waiting == "profile_setup" else { return }
                self.waiting = ""
                self.profileMessage = message
                self.check()
            }
            if request == "profile_add" { addProfile(selection, finish) }
            else { manageProfile(request, selection, finish) }
            return
        }
        if request == "api_consent" && result.b("consentSaved") && result.s("status") == "ok" {
            let selection = result.s("selection")
            let continuation: ProviderSetup?
            if case .consent = resumeProviders, result.s("machine_error_code") == "OK", validDigest(selection) {
                continuation = .refresh(selection: selection)
            } else {
                continuation = nil
            }
            send(["action": "status"], providerSetup: continuation)
            return
        }
        if request == "restore_profile" && result.b("restored") && result.s("status") == "ok" {
            check()
            return
        }
        guard result.s("status") == "ok" else {
            let code = result.s("machine_error_code")
            if request == "status", result.s("status") == "blocked", code.hasPrefix("WBP_SETUP_"), !opened {
                reset()
                setupCode = code
                offerFolder = false
                profile.stringValue = "Отдельный профиль не подтверждён"
                show(result.s("human_message"), error: true)
                return
            }
            offerFolder = request == "status" && !opened && code == "WBP_LAUNCHER_OFFLINE" && result.b("offerFolder")
            if request == "status", code == "WBP_LAUNCHER_PROFILE", result.p("preview").b("official") {
                var publicTeam = result.p("preview")
                publicTeam["reason"] = result.s("human_message")
                applyTeam(publicTeam, request: request, restricted: true)
                return
            }
            if request == "verify_update" || code == "WBP_TRANSFER_RECHECK" {
                monitor.clearMetrics()
                // The controller consumed the previous approval attempt.
                // Keep drafts only until a fresh status checks the revision.
                valid = false
                profile.stringValue = "Обновите статус"
            }
            if code == "WBP_LAUNCHER_OFFLINE", let draft = currentDraft() {
                suspendedRoles = draft
            }
            if code == "WBP_LAUNCHER_OFFLINE" || code == "WBP_CONTROLLER_BUSY" { opened = false }
            if request == "status" || request == "restore_profile" || code == "WBP_CUSTOM_LAUNCH_CHANGED" || code == "WBP_LAUNCHER_PROFILE"
                || code == "WBP_LAUNCHER_OFFLINE" || code == "WBP_CONTROLLER_BUSY" {
                reset(keepHistory: code == "WBP_LAUNCHER_OFFLINE")
                profile.stringValue = "Профиль не подтверждён"
            }
            if !valid { profile.toolTip = profile.stringValue }
            if code == "WBP_DESKTOP_PROFILE" && live {
                monitor.clearMetrics()
                snapshot["desktopState"] = "blocked"
                snapshot["desktopMessage"] = result.s("human_message")
            }
            if code == "WBP_CUSTOM_CLOSED" || code == "WBP_DESKTOP_CHECK_REQUIRED" {
                opened = false
                check()
                return
            }
            show(result.s("human_message").isEmpty ? "Не удалось проверить запуск. Повторите проверку статуса."
                 : result.s("human_message"), error: true)
            return
        }
        if request.hasPrefix("settings_") {
            reviewTransfer(result, request: request)
            return
        }
        if request == "status", !result.s("accountState").isEmpty {
            applyOffline(result)
            return
        }
        if request != "status" && request != "verify_update" {
            opened = result.b("opened")
            if request == "settings" && opened { awaitingPreferences = true }
            if request == "settings" && live {
                // The helper may have exited between acknowledging its window and this reply.
                if result.b("inspectSettings") {
                    snapshot["inspectSettings"] = true
                    snapshot["helperMode"] = "settings"
                }
                show("")
                return
            }
            for key in ["desktopState", "desktopVersion", "toolsConnected", "answers", "directModel", "liveMode", "liveRoles"] {
                snapshot[key] = result[key]
            }
            if !live || !snapshot.b("inspectSettings") {
                snapshot["helperMode"] = result["helperMode"]
                snapshot["inspectSettings"] = result["inspectSettings"]
            }
            if live && (request == "open" || request == "apply_roles") {
                appliedInstructions = [:]
                for row in activeRows where row.custom && snapshot.p("liveRoles").s(row.alias) == "custom" {
                    appliedInstructions[row.alias] = row.instruction.stringValue.clean
                }
                rememberPresets()
                if request == "apply_roles" {
                    show("Роли применены для следующих запросов.")
                    return
                }
            }
            show(opened ? "" : "Проверьте статус окна.", error: !opened)
            return
        }
        applyTeam(result, request: request, restricted: false)
        if case .refresh(let selection) = resumeProviders, request == "status", canConfigureAPI,
           result.s("machine_error_code") == "OK", snapshot.b("externalConsent"), snapshot.s("selection") == selection {
            settings(providers: true)
        }
    }

    private func applyOffline(_ result: Packet) {
        reset()
        let hints = [
            "select":"Выберите нужный профиль. Автоматический вход отключён.",
            "out":"Вы вышли. Данные этого профиля сохранены на Mac. Внешние API отключены.",
            "expired":"Вход изменился. Завершите выход, затем подтвердите прежний аккаунт.",
            "locked":"Выход не подтверждён. Завершите его перед новым входом.",
            "removing":"Удаление прервано. Подтвердите его повторно."
        ]
        guard !opened, result.s("machine_error_code") == "OK", !result.s("revision").isEmpty,
              !result.s("selection").isEmpty, !result.b("opened"), !result.b("primaryReady"),
              !result.b("apiReady"), let hint = hints[result.s("accountState")] else {
            show("Обновите список профилей.", error: true)
            return
        }
        snapshot = result
        refreshedAt = ProcessInfo.processInfo.systemUptime
        let current = result.n("personalIndex"), names = result.rows("personalChoices")
        profile.stringValue = names.indices.contains(current) ? "№\(current + 1)  " + names[current].s("label") : "Профили…"
        profile.toolTip = profile.stringValue
        mode.selectedSegment = 1
        let message = profileMessage
        profileMessage = nil
        show(message ?? hint, error: message != nil)
    }

    private func applyTeam(_ result: Packet, request: String, restricted: Bool) {
        let actors = result.rows("actors"), roles = result.rows("roles")
        guard restricted || (!result.s("revision").isEmpty && !result.s("profile").isEmpty), !roles.isEmpty,
              actors.count <= 4, Set(actors.map { $0.s("alias") }).count == actors.count else {
            reset()
            profile.stringValue = "Профиль не подтверждён"
            show("Проверьте настройки участников.", error: true)
            return
        }
        let changed = !snapshot.isEmpty && (snapshot.s("revision") != result.s("revision")
            || (restricted && (snapshot.s("profile") != result.s("profile")
                || !NSArray(array: snapshot.rows("actors")).isEqual(to: actors)
                || !NSArray(array: snapshot.rows("roles")).isEqual(to: roles))))
        var restoredDraft = false
        if changed || rows.isEmpty {
            // A replacement worker can answer the first status successfully.
            // Capture the active editor before reset even without an offline reply.
            let draft = suspendedRoles ?? currentDraft()
            reset(loadingGraph: !restricted)
            for (i, actor) in actors.enumerated() {
                let row = RoleRow(actor, roles, i)
                row.selected = { [weak self, weak row] in
                    if let row { self?.rememberPresets(only: row) }
                }
                row.changed = { [weak self] in
                    self?.show("")
                    self?.adjustSize()
                }
                roster.addSubview(row)
                rows.append(row)
            }
            if let draft, !restricted, request == "status", draftScope(result) == draft.scope,
               modes.indices.contains(draft.mode), draft.choices.count == rows.count,
               zip(rows, draft.choices).allSatisfy({ row, saved in
                   row.alias == saved.alias && row.ids == saved.ids &&
                       (0...row.ids.count).contains(saved.index)
               }) {
                mode.selectedSegment = draft.mode
                for (row, saved) in zip(rows, draft.choices) { row.restore(saved) }
                restoredDraft = true
            }
        }
        if !restricted { bindPresets(result, restoring: !restoredDraft && request != "settings_apply") }
        opened = result.b("opened")
        snapshot = result
        let preferencesClosed = !opened || (result.s("desktopState") == "running" && !result.b("inspectSettings"))
        if awaitingPreferences && preferencesClosed, let bits = result["graph"] as? Int, (0...31).contains(bits) {
            monitor.apply(GraphOptions(bits))
            plotChoice = bits
            saveGraph()
        }
        if preferencesClosed { awaitingPreferences = false }
        if !opened { appliedInstructions = [:] }
        valid = !restricted
        if restricted || (opened && result.s("desktopState") == "blocked") { monitor.clearMetrics() }
        preview = restricted
        refreshedAt = ProcessInfo.processInfo.systemUptime
        let clock = DateFormatter()
        clock.dateFormat = "HH:mm:ss"
        checkedAt = clock.string(from: Date())
        let name = result.s("profile"), plan = result.s("plan")
        profile.stringValue = plan.isEmpty || name.lowercased().hasSuffix(" " + plan.lowercased())
            ? name : "\(name) · \(plan.capitalized)"
        if name.isEmpty { profile.stringValue = "Профиль не подтверждён" }
        else if result.rows("personalChoices").count > 1 {
            profile.stringValue = "№\(result.n("personalIndex") + 1)  " + profile.stringValue
        }
        profile.toolTip = profile.stringValue
        let anyCLI = actors.contains { $0.s("transport") == "cli" }
        if needsAPISetup { mode.selectedSegment = 1 }
        mode.toolTip = needsAPISetup ? "Выберите режим с API, чтобы настроить подключение." : nil
        mode.setLabel(anyCLI && !result.b("official") ? "Codex + агенты" : "Codex + API", forSegment: 0)
        mode.setLabel(anyCLI ? "Только агенты" : "Только API", forSegment: 2)
        if let message = profileMessage {
            profileMessage = nil
            show(message, error: true)
        } else if request == "verify_update" && result.s("desktopState") == "ready" && !changed && ready {
            show("Версия \(result.s("desktopVersion")) проверена · \(name). Можно открыть Codex.")
        } else {
            show(changed && ready && !opened ? "Профиль или команда изменились. Проверьте роли." : "")
        }
    }

    override func layout() {
        super.layout()
        let w = bounds.width, h = bounds.height
        let side = compact ? 28 : round(w * 40 / 1180)
        let col = compact ? w - side * 2 : max(330, round(w * 380 / 1180))
        let top = round(h * 58 / 620), section = round(h * 149 / 620)
        let x = full ? side : max(side + col + 34, round(w * 484 / 1180))
        for v in [brand,profileCaption,profileButton,modeCaption,mode,
                  info,preferences,start,cost] as [NSView] { v.isHidden = full }
        let empty = !valid && rows.isEmpty
        accessCaption.isHidden = full || !empty
        for v in [actorCaption,roleCaption,list] as [NSView] { v.isHidden = full || empty }
        storage.isHidden = full || !offerFolder || valid || opened
        progress.isHidden = full || waiting.isEmpty
        recheck.isHidden = full || empty || !waiting.isEmpty ||
            (opened ? !(nextMode || rolesChanged) : (!preview && officialState != "blocked"))
        checked.isHidden = full || empty || !waiting.isEmpty || (info.textColor != Graphite.alert && !ready)
        monitor.isHidden = compact
        compactRefresh.isHidden = !compact
        compactRefresh.rect(max(86,side),6,106,28)
        toggle.rect(w-side-126,4,132,32)
        monitor.position(x, w-side-x, h, top, section, full)
        if full { return }
        let pw = min(180, round(col*0.45)), roleX = round(col*0.55)
        let logoSize = min(162,col-pw-17)
        brand.rect(side,top+28-logoSize*0.213,logoSize,logoSize*0.426)
        profileCaption.rect(side+col-pw-2,top,pw,18)
        profileButton.rect(side+col-pw,top+23,pw,32)
        profileButton.font = .systemFont(ofSize:col < 350 ? 12 : 13)
        modeCaption.rect(side-2,section,col,18)
        mode.rect(side,section+24,col,32)
        let header = round(h * 245.5 / 620)
        actorCaption.rect(side-2,header-8,155,18)
        roleCaption.rect(side+roleX-2,header-8,130,18)
        let buttonY = h-110, statusY = buttonY-36
        list.rect(side,header+22,col,max(1,statusY-28-header-22))
        let active = activeRows
        let room = list.contentSize.height
        let count = max(1,active.count)
        let normal = max(46,min(78,(room-CGFloat(active.filter { $0.custom }.count)*40)/CGFloat(count)))
        for row in active { row.baseHeight = normal }
        let height = active.reduce(CGFloat.zero) { $0 + $1.rowHeight }
        roster.rect(0,0,list.contentSize.width,max(room,height))
        var y: CGFloat = max(0,(room-height)/2 - (active.count == 2 ? 11 : 0))
        for row in active {
            row.rect(0,y,roster.bounds.width,row.rowHeight)
            y += row.rowHeight
        }
        start.rect(side,buttonY,col,38)
        preferences.rect(side-4,h-53,100,32)
        cost.rect(side+102,h-46,col-102,20)
        info.alignment = .left
        if empty {
            accessCaption.rect(side-2,header-8,col,20)
            let shift: CGFloat = waiting.isEmpty ? 0 : 25
            progress.rect(side,header+30,16,16)
            info.font = .systemFont(ofSize: 13)
            info.maximumNumberOfLines = 5
            info.rect(side-2+shift,header+28,col-shift,min(100,buttonY-header-92))
            storage.rect(side,buttonY-58,min(col,242),34)
            return
        }
        progress.rect(side,statusY-8,16,16)
        checked.rect(side,statusY-7,14,14)
        let buttonWidth: CGFloat = canRestore && !canRepairConfig ? 127 : 109
        recheck.rect(side+col-buttonWidth,statusY-14,buttonWidth,28)
        let shift: CGFloat = checked.isHidden && progress.isHidden ? 0 : 22
        let available = col-shift-(recheck.isHidden ? 0 : buttonWidth+8)
        info.font = .systemFont(ofSize: (available >= 185 && (!recheck.isHidden || (ready && !opened && !directAPI))) ? 12.5 : 11.5)
        info.maximumNumberOfLines = 3
        let box = NSSize(width: available,height: 48)
        let lines = min(46,ceil(info.cell?.cellSize(forBounds: NSRect(origin:.zero,size:box)).height ?? 18))
        info.rect(side+shift-2,round(statusY-lines/2),available,lines)
    }
}
