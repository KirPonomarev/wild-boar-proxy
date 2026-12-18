// SPDX-FileCopyrightText: 2026 Kirill Ponomarev
// SPDX-License-Identifier: AGPL-3.0-or-later
import AppKit

// The controller verifies the selected service and destination before discovery.
struct CatalogEndpoint: Equatable {
    let provider: String
    let region: String
    let workspace: String
    var name: String = ""
    var base: String = ""

    func binding(in spec: Packet) -> Packet? {
        spec.rows("bindings").first {
            $0.s("provider") == provider && $0.s("region") == region && $0.s("workspace") == workspace &&
                $0.s("name") == name && (name.isEmpty || $0.s("base") == base)
        }
    }

    func connected(_ spec: Packet) -> Bool {
        if spec["bindings"] == nil { return spec.b("key") }
        return binding(in: spec)?.b("enabled") == true
    }

    var request: Packet {
        ["action": "discover", "provider": provider, "region": region, "workspace": workspace]
    }

    func models(_ result: Packet, current: CatalogEndpoint) -> [String]? {
        guard self == current, result.s("action") == (name.isEmpty ? "discover" : "discoverService"),
              name == result.s("name"), base == result.s("base"), result.s("status") == "ok",
              provider == result.s("provider"), region == result.s("region"),
              workspace == result["workspace"] as? String, !result.strings("available").isEmpty else { return nil }
        return result.strings("available")
    }
}

private extension NSComboBox {
    func manualValue(chosen: Bool) -> String {
        // A typed ID can still be in the field editor when the user requests a refresh.
        chosen || stringValue != (objectValues.first as? String) ? stringValue : ""
    }

    func displayModels(_ names: [String], keeping value: String = "") {
        removeAllItems()
        addItems(withObjectValues: names)
        stringValue = value.isEmpty ? names.first ?? "" : value
    }
}

// Match normalize_chat_name without rewriting an active field editor. Keep the
// public spelling separate from the case-folded address used for comparison.
enum ChatName {
    static func spaced(_ raw: String) -> String {
        guard raw.unicodeScalars.count <= 256 else { return raw }
        // NFKC maps space separators to spaces. Never fold control characters
        // or line breaks into an otherwise valid name.
        return raw.precomposedStringWithCompatibilityMapping.split(separator: " ").joined(separator: " ")
    }

    static func entered(_ raw: String) -> String {
        let text = spaced(raw)
        // A second @ must stay invalid even if the controller normalizes again.
        guard text.first == "@", !text.dropFirst().contains("@") else { return text }
        return String(text.dropFirst().drop(while: { $0 == " " }))
    }

    static func key(_ name: String) -> String {
        spaced(name).folding(options: .caseInsensitive, locale: Locale(identifier: "en_US_POSIX"))
    }

    static func validSpelling(_ name: String) -> Bool {
        name.unicodeScalars.count <= 30 &&
            name.range(of: #"^\p{L}[\p{L}\p{N}_ -]*\z"#, options: .regularExpression) != nil
    }

    static func mixedScripts(_ name: String) -> Bool {
        name.split(whereSeparator: { $0 == "-" || $0 == " " }).contains { word in
            word.range(of: #"\p{Latin}"#, options: .regularExpression) != nil &&
                word.range(of: #"[\p{Cyrillic}\p{Greek}]"#, options: .regularExpression) != nil
        }
    }

    static func reserved(_ key: String, provider: String, owners: Packet) -> Bool {
        let owner = owners.s(key)
        return (!owner.isEmpty && owner != provider) || key.hasPrefix("gpt-")
            || key.range(of: #"^(?:agent|агент)[ _-]?\d+$"#, options: .regularExpression) != nil
    }
}

final class Slot: Surface, NSComboBoxDelegate {
    let position: Int
    var changed: (() -> Void)?
    var nameEdited: (() -> Void)?
    var providers = [Packet]()
    var nameOwners = Packet()
    let heading: NSTextField
    let alias = entry("", "Имя в чате")
    let shortNames = entry("", "Например, Кит, @Blue, Синий-Кит")
    let shortLabel = label("До 3 сокращений через запятую", 12)
    let provider = popup("", "Провайдер")
    let transport = popup("", "Подключение")
    let region = popup("", "Регион API")
    let workspace = entry("", "ID пространства Qwen, если нужен")
    let model = NSComboBox()
    let thinking = popup("", "Рассуждение")
    let aliasLabel = label("Имена в чате через запятую", 12)
    let modelLabel = label("Модель", 12)
    let thinkingLabel = label("Рассуждение", 12)
    let regionLabel = label("Регион", 12)
    let enabled = NSButton(checkboxWithTitle: "Подключить", target: nil, action: nil)
    let hint = wrap("", 12)
    var selected: Packet {
        let i = provider.indexOfSelectedItem
        return providers.indices.contains(i) ? providers[i] : [:]
    }
    var isCLI: Bool { transport.indexOfSelectedItem == 1 }
    var isGateway: Bool { selected.s("id") == "vercel" }
    var active: Bool { (!separateNames && position == 0) || enabled.state == .on }
    var endpoint: CatalogEndpoint {
        let name = selected.s("name"), place = region.titleOfSelectedItem ?? ""
        return CatalogEndpoint(provider: selected.s("id"), region: place,
                        workspace: name.isEmpty ? (isGateway || workspace.isHidden ? "" : workspace.stringValue.clean) :
                            selected.s("workspace"), name:name, base:name.isEmpty ? "" : selected.p("bases").s(place))
    }
    private var chosenModel = false
    private var discoveredAt: CatalogEndpoint?
    private var workspaceChanged = false
    var on = true
    init(_ index: Int) {
        position = index
        heading = label("Агент \(index + 2)", 17, .semibold, .labelColor)
        super.init(frame: .zero)
        add(heading, aliasLabel, alias, provider, transport, regionLabel, region, workspace, modelLabel,
            model, thinking, thinkingLabel, enabled, hint)
        for (i, view) in [alias, provider, transport, region, workspace, model, thinking, enabled, hint].enumerated() {
            view.identify("slot\(index)-" + ["alias", "provider", "transport", "region", "workspace",
                                           "model", "thinking", "enabled", "hint"][i])
        }
        enabled.isHidden = position == 0
        alias.toolTip = "Имя и до трёх сокращений через запятую. До 30 символов каждое. Например, Синий Кит, Кит, @Blue."
        alias.setAccessibilityLabel("Имя и сокращения через запятую")
        alias.setAccessibilityHelp(alias.toolTip)
        alias.delegate = self
        shortNames.delegate = self
        for control in [enabled, transport, region] as [NSControl] {
            control.target = self
            control.action = #selector(endpointChanged)
        }
        workspace.delegate = self
        provider.target = self
        provider.action = #selector(providerChanged)
        model.placeholderString = "Выберите или введите ID модели"
        model.completes = true
        model.numberOfVisibleItems = 8
        model.delegate = self
        model.target = self
        model.action = #selector(chooseModel)
        model.setAccessibilityLabel("Модель API")
    }
    required init?(coder: NSCoder) { fatalError() }

    // The compact settings editor has two fields. The older three-column
    // workspace keeps its combined input and speaks the same roster format.
    private var separateNames: Bool { shortNames.superview != nil }
    func useNameFields() {
        add(shortNames, shortLabel)
        enabled.isHidden = false
        shortNames.identify("slot\(position)-nicknames")
        shortNames.setAccessibilityLabel("Сокращения имени в чате")
        shortNames.toolTip = "До трёх сокращений через запятую, каждое до 30 символов. Перед каждым можно поставить @."
        shortNames.setAccessibilityHelp(shortNames.toolTip)
        aliasLabel.stringValue = "Имя в чате · до 30 символов"
        alias.setAccessibilityLabel("Имя в чате")
        alias.toolTip = "Начните с буквы, до 30 символов. Можно использовать пробелы, цифры, дефис и _. Знак @ в начале необязателен. Для автоимени очистите поле."
        alias.setAccessibilityHelp(alias.toolTip)
    }

    private var suggestedName: String {
        let providerID = selected.s("id")
        if providerID == "compatible" {
            let name = ChatName.entered(selected.s("name"))
            guard ChatName.validSpelling(name), !ChatName.mixedScripts(name),
                  !ChatName.reserved(ChatName.key(name), provider: providerID, owners: nameOwners)
            else { return "Agent" }
            return name
        }
        let standard = providers.first { $0.s("id") == providerID && $0.s("name").isEmpty }
        var base = ["deepseek": "DIP", "kimi": "KIM", "qwen": "QW", "gemini": "GEM"][providerID]
            ?? standard?.s("label") ?? providerID
        if providerID == "openrouter" || isGateway {
            let family = model.stringValue.lowercased().split(separator: "/").last.map(String.init) ?? ""
            let names = ["deepseek": "DIP", "kimi": "KIM", "qwen": "QW", "glm": "GLM",
                         "gemini": "GEM", "mistral": "Mistral", "claude": "Claude"]
            if isGateway { base = "Vercel" }
            if let key = family.split(separator: "-").first, let name = names[String(key)] {
                base = name + (isGateway ? "-V" : "-OR")
            }
        }
        return base
    }

    var automaticName: Bool { separateNames && ChatName.spaced(alias.stringValue).isEmpty }
    var draftName: String { automaticName ? suggestedName : ChatName.entered(alias.stringValue) }

    private func previewName() {
        guard separateNames else { return }
        alias.placeholderString = suggestedName
        nameEdited?()
    }
    override func layout() {
        super.layout()
        let w = bounds.width
        if let panel = (superview?.superview as? Settings)?.panel {
            panel.layoutEditor(self)
            return
        }
        fill(sidebarColor, radius: 13)
        heading.rect(20, 17, w - 160, 26)
        enabled.rect(w - 140, 18, 129, 25)
        provider.rect(14, 53, w - 119, 31)
        transport.rect(w - 101, 53, 86, 31)
        aliasLabel.rect(20, 94, w - 45, 17)
        alias.rect(19, 113, w - 38, 27)
        modelLabel.rect(20, 150, w - 45, 17)
        model.rect(19, 169, w - 38, 27)
        regionLabel.rect(20, 207, w * 0.48 - 19, 17)
        thinkingLabel.rect(w * 0.5 + 6, 207, w * 0.5 - 24, 17)
        region.rect(14, 224, w * 0.5 - 14, 31)
        thinking.rect(w * 0.5, 224, w * 0.5 - 15, 31)
        workspace.rect(19, 263, w - 38, 27)
        hint.rect(20, workspace.isHidden ? 268 : 300, w - 40, workspace.isHidden ? 79 : 56)
    }
    func configure(_ specs: [Packet], _ slot: Packet, keep: Bool) {
        let sameProviders = providers.map { $0.s("label") } == specs.map { $0.s("label") }
        providers = specs
        if !keep || !sameProviders || provider.numberOfItems == 0 {
            provider.options(specs.map { $0.s("label") })
            if !specs.isEmpty {
                provider.selectItem(at: specs.firstIndex {
                    $0.s("id") == slot.s("provider") && $0.s("name") == slot.p("service").s("name")
                } ?? min(position, specs.count - 1))
            }
            enabled.state = (separateNames || position > 0) && slot.isEmpty ? .off : .on
            alias.stringValue = ""
            shortNames.stringValue = ""
            pickProvider()
            if !slot.isEmpty {
                transport.selectItem(at: slot.s("transport") == "cli" && transport.numberOfItems > 1 ? 1 : 0)
                region.options(selected.strings("regions"), value: slot.s("region"))
                workspace.stringValue = slot.s(isGateway ? "gatewayOnly" : "workspace")
                model.stringValue = slot.s("model")
                if separateNames {
                    // A legacy name, even if it matches today's suggestion, is
                    // preserved until its owner explicitly clears the field.
                    alias.stringValue = slot.b("automaticName") && slot.s("alias") == suggestedName ? "" : slot.s("alias")
                    shortNames.stringValue = slot.strings("nicknames").joined(separator: ", ")
                } else {
                    alias.stringValue = ([slot.s("alias")] + slot.strings("nicknames")).joined(separator: ", ")
                }
                chosenModel = !model.stringValue.isEmpty
                update()
                let i = ["off", "high", "max"].firstIndex(of: slot.s("thinking")) ?? 0
                if i < thinking.numberOfItems { thinking.selectItem(at: i) }
            }
        }
        update()
    }
    @objc func providerChanged() {
        pickProvider()
        changed?()
    }
    func pickProvider() {
        if selected.isEmpty { return }
        let spec = selected
        transport.options(spec.b("cli") ? ["API", "CLI"] : ["API"], value: "API")
        region.options(spec.strings("regions"))
        workspace.stringValue = ""
        chosenModel = false
        discoveredAt = nil
        model.displayModels(spec.strings("models"))
        if !separateNames {
            alias.stringValue = !spec.s("name").isEmpty ? suggestedName :
                isGateway ? "Vercel" : spec.s("id") == "deepseek" ? "DIP" : spec.s("label")
        }
        update()
    }
    @objc func chooseModel() {
        chosenModel = true
        update()
        previewName()
    }
    func controlTextDidChange(_ notification: Notification) {
        if notification.object as? NSTextField === workspace {
            workspaceChanged = !isGateway
            if isGateway { nameEdited?() }
        }
        else { previewName() }
    }
    func controlTextDidEndEditing(_ notification: Notification) {
        guard notification.object as? NSTextField === workspace else { return }
        defer { workspaceChanged = false }
        if workspaceChanged, !isGateway, endpoint != discoveredAt { endpointChanged() }
    }
    @objc func endpointChanged() {
        update()
        if discoveredAt != endpoint { resetCatalog() }
        changed?()
    }
    func resetCatalog() {
        discoveredAt = nil
        model.displayModels(selected.strings("models"), keeping: model.manualValue(chosen: chosenModel))
        update()
    }
    func setModels(_ names: [String], discovered: Bool, choice: String? = nil) {
        discoveredAt = discovered ? endpoint : nil
        model.displayModels(names, keeping: choice ?? model.manualValue(chosen: chosenModel))
        if choice != nil { chosenModel = true }
        update()
    }
    @objc func update() {
        provider.isEnabled = active && on
        alias.isEnabled = active && on
        shortNames.isEnabled = active && on
        if separateNames { alias.placeholderString = suggestedName }
        transport.isEnabled = active && on && selected.b("cli")
        for control in [model, region, thinking, workspace] as [NSControl] { control.isEnabled = active && on && !isCLI }
        region.isEnabled = region.isEnabled && region.numberOfItems > 1
        let key = selected.s("id")
        let name = model.stringValue
        let reason = key == "deepseek" || (key == "kimi" && name.hasPrefix("kimi-k3"))
        let binary = key == "glm" || (key == "kimi" && name.hasPrefix("kimi-k2.6")) || (key == "qwen" && name == "qwen3-max")
        thinking.options(reason ? [key == "kimi" ? "Низкое" : "Выкл.", "Высокое", "Максимум"] :
            binary ? ["Выкл.", "Вкл."] : ["От модели"])
        thinking.isEnabled = thinking.isEnabled && (reason || binary)
        workspace.isHidden = ((key != "qwen" || !selected.s("name").isEmpty) && !isGateway) || isCLI
        workspace.placeholderString = isGateway ? "Только исполнитель · ID" : "ID пространства Qwen, если нужен"
        workspace.setAccessibilityLabel(isGateway ? "Один исполнитель Vercel, необязательно" : "ID пространства Qwen")
        workspace.toolTip = isGateway ?
            "ID из каталога Vercel. Если оставить пустым, исполнителя выбирает Gateway." : nil
        hint.textColor = .secondaryLabelColor
        if !active { hint.stringValue = "Дополнительный участник отключён." }
        else if isCLI {
            hint.stringValue = selected.b("cliReady") ? "Одноразовый CLI с отдельным входом. Без доступа к проекту." :
                "CLI недоступен. Нужны проверенная установка и отдельный вход через WBP."
            if !selected.b("cliReady") { hint.textColor = .systemOrange }
        } else if isGateway && endpoint.connected(selected) {
            hint.stringValue = "Задайте ID исполнителя или оставьте выбор Vercel. Списание зависит от настроек Gateway."
        } else if endpoint.connected(selected) {
            hint.stringValue = discoveredAt == endpoint ?
                "Каталог загружен. Доступ к модели подтвердит ответ." :
                "Ключ сохранён. Выберите модель или введите её ID."
        } else {
            hint.stringValue = "Нет ключа. Добавьте его на вкладке «Провайдеры»."
            hint.textColor = .systemOrange
        }
        needsLayout = true
    }
    func payload() -> Packet {
        let effort = ["off", "high", "max"][max(0, thinking.indexOfSelectedItem)]
        let names: [String]
        if separateNames {
            let extra = shortNames.stringValue
            names = [draftName] + (ChatName.spaced(extra).isEmpty ? [] : extra.components(separatedBy: ",").map(ChatName.entered))
        } else {
            names = alias.stringValue.components(separatedBy: ",").map(ChatName.entered)
        }
        var result: Packet = ["provider": selected.s("id"), "alias": names.first ?? "",
                "transport": isCLI ? "cli" : "api", "model": isCLI ? "" : model.stringValue.clean,
                "region": isCLI ? "" : region.titleOfSelectedItem ?? "", "workspace": endpoint.workspace,
                "thinking": isCLI ? "" : effort]
        if isGateway && !workspace.stringValue.clean.isEmpty { result["gatewayOnly"] = workspace.stringValue.clean }
        if !endpoint.name.isEmpty { result["service"] = ["name":endpoint.name, "base":endpoint.base] }
        if names.count > 1 { result["nicknames"] = Array(names.dropFirst()) }
        if automaticName { result["automaticName"] = true }
        return result
    }
}

final class Settings: Surface, NSTextFieldDelegate {
    unowned let app: Application
    let inspectOnly: Bool
    var data: Packet
    var panel: SettingsPanel?
    var index = 0
    var loaded = false
    var personalKeys: Bool { !data.s("keyRevision").isEmpty }
    // The provider page requires a deliberate catalogue request in this mode.
    // Keep an existing roster editable even if all of its keys were removed.
    var needsFirstConnection: Bool {
        panel != nil && !inspectOnly && personalKeys && data.rows("slots").isEmpty
            && !data.rows("keyBindings").contains { $0.b("enabled") }
            && !data.rows("providers").contains { $0.b("cli") && $0.b("cliReady") }
    }
    var providers: [Packet] {
        guard personalKeys else { return data.rows("providers") }
        let bindings = data.rows("keyBindings")
        return data.rows("providers").map { info in
            var row = info
            row["bindings"] = bindings.filter { $0.s("provider") == info.s("id") }
            return row
        }
    }
    var profiles: [Packet] { data.rows("profiles") }
    private var pending: (endpoint: CatalogEndpoint, slot: Int?)?
    private var lastProbe: CatalogEndpoint?
    private var catalogFor: CatalogEndpoint?
    private var chosenModel = false
    private var workspaceChanged = false
    private var manualProvider: String?
    // These are local hints from public examples, never proof of access.
    // Never put this field or any part of it in the command packet.
    private var suggestedProvider: String? {
        let value = secret.stringValue.clean
        if value.hasPrefix("sk-or-v1-") { return "openrouter" }
        if value.hasPrefix("vck_") { return "vercel" }
        if value.hasPrefix("gsk_") { return "groq" }
        return nil
    }
    private var destination: String {
        let target = endpoint
        if !target.name.isEmpty { return target.base }
        if personalKeys && target.workspace.isEmpty { return spec.p("bases").s(target.region) }
        if target.workspace.isEmpty { return spec.p("domains").s(target.region) }
        let suffix = spec.p("workspaceDomains").s(target.region)
        guard !suffix.isEmpty, target.workspace.range(of: "^[a-z0-9][a-z0-9-]{0,58}$",
                                                      options: .regularExpression) != nil,
              target.workspace.range(of: #"\bsk-[a-z0-9-]{8,}\b"#,
                                     options: .regularExpression) == nil else { return "" }
        return (personalKeys ? "https://" : "") + target.workspace + "." + suffix
    }
    private var endpoint: CatalogEndpoint {
        let place = region.titleOfSelectedItem ?? "", name = spec.s("name")
        return CatalogEndpoint(provider: spec.s("id"), region: place,
                        workspace: name.isEmpty ? (workspace.isHidden ? "" : workspace.stringValue.clean) :
                            spec.s("workspace"), name:name, base:name.isEmpty ? "" : spec.p("bases").s(place))
    }
    var spec: Packet {
        let i = provider.indexOfSelectedItem
        return providers.indices.contains(i) ? providers[i] : [:]
    }
    let heading = label("Настройки WBP", 23, .semibold, .labelColor)
    let back = Click("Готово", "settingsBack")
    let links = [Click("Участники", "participants", flat: true), Click("Провайдеры", "providers", flat: true),
                 Click("Аккаунты", "accounts", flat: true)]
    let panes = [Surface(), Surface(), Surface()]
    let teamIntro = wrap("Первое имя станет основным. Можно добавить до трёх сокращений через запятую, например DIP, Scout, Скаут.")
    let slots = [Slot(0), Slot(1), Slot(2)]
    let apply = Click("Сохранить участников", "saveSlots", primary: true)
    let restore = Click("Вернуть команду WBP", "resetSlots", symbol: "arrow.uturn.backward")
    let provider = popup("provider", "Провайдер")
    let region = popup("region", "Регион API")
    let secret = entry("credential", "API-ключ из кабинета сервиса", secure: true)
    let workspace = entry("workspace", "ID пространства Qwen, если нужен")
    let keyStatus = label("", 13, .medium, accent)
    let credentialHeading = label("Подключить сервис по API-ключу", 17, .semibold, .labelColor)
    let catalogHeading = label("Модели", 17, .semibold, .labelColor)
    let providerIntro = wrap("Ключ хранится в локальном хранилище WBP. Он не передаётся в чат, браузер или другим провайдерам.")
    let saveKey = Click("Сохранить ключ", "storeKey", primary: true)
    let keyActions = popup("keyActions", "Действия с подключением")
    let addService = popup("addService", "Добавить подключение")
    let discover = Click("Загрузить модели", "discover", symbol: "arrow.clockwise")
    let list = NSComboBox()
    let catalogInfo = wrap("Загружаются модели, доступные с вашим ключом. До проверки в списке показаны примеры ID.")
    let use = [Click("Выбрать для агента 2", "useFirst"), Click("Выбрать для агента 3", "useSecond"),
               Click("Выбрать для агента 4", "useThird")]
    let accountHeading = label("Активный профиль", 17, .semibold, .labelColor)
    let chosen = popup("accountsList", "Профиль")
    let current = label("", 13, .medium, accent)
    let activate = Click("Сделать активным", "activate")
    let addTitle = label("Отдельный вход", 17, .semibold, .labelColor)
    let loginName = entry("accountLabel", "Название нового профиля")
    let login = Click("Получить код", "enroll", primary: true)
    let notice = wrap("У каждого профиля свои вход и история. Для нового аккаунта используйте приватное окно браузера. Перед подтверждением проверьте, какой аккаунт выбран на сайте.")
    let deviceLogin = DeviceLoginView()
    private var awaitingDevice = false
    let status = wrap("", 13)
    let column = Surface(), right = Surface()

    init(_ host: Application, _ config: Packet) {
        app = host
        inspectOnly = config.b("inspectOnly")
        data = config
        super.init(frame: .zero)
        add(heading, back, status)
        for (i, button) in links.enumerated() {
            add(button, panes[i])
            button.alignment = .center
            button.font = .systemFont(ofSize: 14, weight: .medium)
            button.bind { [weak self] in self?.show(i) }
        }
        panes[0].add(teamIntro, apply, restore)
        panes[1].add(column, right)
        column.add(credentialHeading, provider, region, workspace, secret, keyStatus, providerIntro, saveKey, keyActions)
        keyActions.isHidden = true
        keyActions.target = self
        keyActions.action = #selector(manageKey)
        column.add(addService)
        addService.isHidden = true
        addService.target = self
        addService.action = #selector(registerService)
        right.add(catalogHeading, list, discover, catalogInfo)
        panes[2].add(accountHeading, chosen, current, activate, addTitle, loginName, login, notice, deviceLogin)
        back.bind { [weak self] in
            self?.clearKeyDraft()
            self?.app.showChat()
        }
        status.identify("preferencesStatus")
        keyStatus.identify("keyStatus")
        current.identify("currentProfile")
        list.identify("modelList")
        list.completes = true
        list.numberOfVisibleItems = 12
        list.setAccessibilityLabel("Модели провайдера")
        list.target = self
        list.action = #selector(chooseModel)
        provider.target = self
        provider.action = #selector(changeProvider)
        region.target = self
        region.action = #selector(changeEndpoint)
        workspace.delegate = self
        secret.delegate = self
        chosen.target = self
        chosen.action = #selector(changeSelection)
        apply.bind { [weak self] in self?.saveSlots() }
        restore.bind { [weak self] in self?.restoreSlots() }
        login.bind { [weak self] in self?.beginLogin() }
        activate.bind { [weak self] in self?.switchAccount() }
        saveKey.bind { [weak self] in self?.storeKey() }
        discover.bind { [weak self] in self?.loadModels() }
        for (i, slot) in slots.enumerated() {
            panes[0].add(slot)
            right.add(use[i])
            use[i].bind { [weak self] in self?.assign(i) }
            slot.changed = { [weak self] in
                self?.refresh()
                if self?.personalKeys == false { self?.loadModels(slot: i) }
            }
        }
        if config.b("settingsOnly") {
            panes[1].add(region)
            panel = SettingsPanel(self, config)
        }
        if !providers.isEmpty { populate(false) }
        showPane(config.s("pane"))
    }
    required init?(coder: NSCoder) { fatalError() }

    override func layout() {
        super.layout()
        if let panel { panel.arrange(); return }
        let w = min(932, bounds.width - 50), x = (bounds.width - w) * 0.5
        let h = bounds.height
        fill(.textBackgroundColor)
        heading.rect(x, 23, w - 170, 35)
        back.rect(x + w - 125, 19, 132, 35)
        for (i, link) in links.enumerated() {
            link.rect(x + CGFloat(i) * 157, 72, 148, 32)
            link.fill(i == index ? accent.withAlphaComponent(0.13) : sidebarColor, radius: 8)
            link.contentTintColor = index == i ? accent : .secondaryLabelColor
            panes[i].rect(x, 119, w, h - 126)
        }
        teamIntro.rect(0, 0, w, 38)
        let half = (w - 20) / 2
        let slotHeight = min(h - 263, 397)
        let slotWidth = (w + 14) / CGFloat(slots.count)
        for (i, slot) in slots.enumerated() {
            slot.rect(CGFloat(i) * slotWidth, 39, slotWidth - 14, slotHeight)
        }
        apply.rect(w - 229, slotHeight + 54, 236, 35)
        restore.rect(w - 443, slotHeight + 54, 210, 35)
        status.rect(x, index == 0 ? 170 + slotHeight : h - 78, w - (index == 0 ? (restore.isHidden ? 244 : 452) : 10), 66)
        let y: CGFloat = 24
        column.rect(0, 7, half, 391)
        right.rect(half + 20, 7, half, 391)
        column.fill(sidebarColor, radius: 14)
        right.fill(sidebarColor, radius: 14)
        credentialHeading.rect(21, y, half - 44, 26)
        addService.rect(half - 124, y - 4, 108, 32)
        if !addService.isHidden { credentialHeading.rect(21, y, half - 148, 26) }
        provider.rect(15, 64, half * 0.51 - 15, 34)
        region.rect(half * 0.51, 64, half * 0.49 - 15, 34)
        workspace.rect(20, 109, half - 40, 28)
        secret.rect(20, 149, half - 40, 29)
        keyStatus.rect(22, 189, half - 44, 23)
        providerIntro.rect(22, 224, half - 44, 79)
        saveKey.rect(15, 321, 189, 36)
        keyActions.rect(208, 321, half - 222, 36)
        catalogHeading.rect(21, y, half - 44, 26)
        list.rect(20, 68, half - 40, 30)
        discover.rect(15, 108, 210, 35)
        catalogInfo.rect(22, 158, half - 44, 75)
        for (i, button) in use.enumerated() { button.rect(15, 238 + CGFloat(i) * 44, 218, 34) }
        accountHeading.rect(0, 13, w, 27)
        chosen.rect(-5, 54, half, 35)
        activate.rect(half + 8, 54, 202, 35)
        current.rect(1, 101, w, 23)
        addTitle.rect(0, 163, w, 27)
        notice.rect(1, 204, w - 26, 73)
        loginName.rect(0, 279, half, 29)
        login.rect(half + 9, 275, 189, 36)
        deviceLogin.rect(1, 328, w, 82)
    }

    func showPane(_ name: String) {
        guard panel?.editing == nil else { return }
        show(name == "profiles" ? 2 : (name == "providers" || needsFirstConnection ? 1 : 0))
    }

    func show(_ i: Int) {
        if i != 1 { clearKeyDraft() }
        if panel != nil && index != i && !app.busyNow { status.stringValue = "" }
        index = i
        for (j, pane) in panes.enumerated() { pane.isHidden = i != j }
        refresh()
        panel?.updateVisibility()
        if i == 1 && !personalKeys && lastProbe != endpoint { loadModels() }
    }
    func populate(_ keep: Bool) {
        let list = data.rows("slots")
        for (i, slot) in slots.enumerated() {
            slot.nameOwners = data.p("nameOwners")
            slot.configure(providers, list.indices.contains(i) ? list[i] : [:], keep: keep)
        }
        let prev = provider.titleOfSelectedItem
        provider.options(providers.map { $0.s("label") })
        if !keep || !loaded || provider.titleOfSelectedItem != prev { configureProvider() }
        chosen.options(profiles.map { $0.s("label") + "  ·  " + $0.s("plan").capitalized })
        if let position = profiles.firstIndex(where: { $0.b("selected") }) {
            chosen.selectItem(at: position)
            current.stringValue = "Сейчас выбран \(profiles[position].s("label"))"
        } else {
            current.stringValue = "Проверьте выбранный профиль."
        }
        loaded = true
    }
    func refresh() {
        let ready = !app.busyNow && loaded
        let editable = ready && !inspectOnly
        for (i, slot) in slots.enumerated() {
            slot.on = editable
            slot.update()
            // Only the single-participant editor confirms changes to numbered addresses.
            let previous = i == 0 || slots[i - 1].active
            let next = panel?.editing != i && i + 1 < slots.count && slots[i + 1].active
            slot.enabled.isEnabled = editable && previous && !next
            slot.enabled.toolTip = !previous ? "Сначала подключите предыдущего участника." :
                next ? "Сначала отключите следующего участника." : nil
        }
        back.isEnabled = !app.busyNow
        restore.isHidden = data.p("defaults").s("id").isEmpty
        apply.emphasize("Сохранить участников")
        for button in links { button.isEnabled = ready }
        for v in [provider, workspace, list, chosen] as [NSControl] { v.isEnabled = ready }
        for v in [secret, saveKey, apply, restore, loginName] as [NSControl] { v.isEnabled = editable }
        region.isEnabled = ready && region.numberOfItems > 1
        updateKeyPreview()
        let pos = chosen.indexOfSelectedItem
        let managed = data.b("managedProfile")
        for field in [activate, addTitle, loginName, login] as [NSView] { field.isHidden = managed }
        chosen.isEnabled = ready && !managed
        if managed {
            notice.stringValue = "Этот профиль закреплён за отдельным окном Codex. Чтобы изменить доступ к внешним API, закройте окно и нажмите на имя профиля в пульте WBP."
        }
        activate.isEnabled = editable && !managed && profiles.indices.contains(pos) && !profiles[pos].b("selected")
        login.emphasize(app.busy == "enroll" ? "Отменить вход" : "Получить код")
        login.isEnabled = !managed && (editable || app.busy == "enroll")
        if app.busyNow {
            status.stringValue = app.busy == "enroll" ? "Ожидаю подтверждение отдельного входа…" :
                app.busy == "discover" ? "Загружаю список моделей…" : "Проверяю…"
            status.textColor = .secondaryLabelColor
        }
        panel?.sync(ready)
        needsLayout = true
    }
    @objc func changeSelection() { refresh() }
    @objc func changeProvider() {
        configureProvider(keepingDraft: true)
        manualProvider = spec.s("id")
        refresh()
        if !personalKeys && secret.stringValue.isEmpty { loadModels() }
    }
    @objc func chooseModel() { chosenModel = true }
    private func clearKeyDraft() {
        // A tab switch can leave AppKit's field editor attached to a hidden field.
        if secret.currentEditor() != nil { _ = secret.abortEditing() }
        secret.stringValue = ""
        manualProvider = nil
    }
    private func updateKeyPreview() {
        let draft = !secret.stringValue.isEmpty
        let selected = spec.s("id"), label = spec.s("label")
        let known = suggestedProvider == selected
        let explicit = manualProvider == selected || !endpoint.name.isEmpty
        let ready = loaded && !app.busyNow
        let binding = endpoint.binding(in: spec)
        let saved = personalKeys ? hasItem : spec.b("key")
        addService.isHidden = !personalKeys || inspectOnly
        addService.isEnabled = ready && !draft && !addService.isHidden
        var choices = ["Добавить", "Другой совместимый API…"]
        if !destination.isEmpty && selected != "compatible" { choices.append("Ещё один ключ · " + label + "…") }
        addService.options(choices, value:choices[0])
        discover.isEnabled = ready && !draft && (endpoint.connected(spec) || (selected == "vercel" && endpoint.name.isEmpty))
        let needsKey = personalKeys && !endpoint.connected(spec)
        for (i, button) in use.enumerated() {
            let previous = i == 0 || slots[i - 1].active
            button.isEnabled = ready && !inspectOnly && previous && !draft && !needsKey
            button.toolTip = draft ? "Сначала сохраните или очистите введённый ключ." :
                needsKey ? "Сохраните или включите ключ для выбранного подключения." :
                previous ? nil : "Сначала подключите предыдущего участника."
        }
        saveKey.isEnabled = ready && !inspectOnly && ((!personalKeys && !draft) ||
            (draft && !selected.isEmpty && !destination.isEmpty))
        saveKey.emphasize(saved ? "Заменить ключ" : "Сохранить ключ")
        keyActions.isHidden = binding == nil || inspectOnly
        keyActions.isEnabled = ready && !draft && !keyActions.isHidden
        keyActions.options(saved ? ["Действия", "Проверить на Mac",
                            binding?.b("enabled") == true ? "Отключить" : "Включить", "Удалить ключ"] :
                           ["Действия","Удалить подключение"], value: "Действия")
        providerIntro.toolTip = destination
        keyStatus.textColor = .secondaryLabelColor
        if personalKeys && !draft {
            keyStatus.stringValue = saved ? (endpoint.connected(spec) ? "Подключение сохранено" : "Подключение отключено") :
                "Ключ не добавлен"
            let note = selected == "vercel" ? "Публичный каталог не проверяет ключ." :
                (saved ? affectedNames : "Вставьте ключ из кабинета сервиса. Хранение в Связке ключей Mac.")
            providerIntro.stringValue = destination.isEmpty ? "Проверьте регион и ID пространства." :
                "\(destination)\n\(note)"
        } else if !draft {
            keyStatus.stringValue = spec.b("key") ? "Есть локальный ключ" : "Ключ не добавлен"
            providerIntro.stringValue = selected == "vercel" ?
                "Один ключ для участников Vercel. Маршрут и списание зависят от настроек Gateway. Прямые ключи хранятся отдельно." :
                "Вставьте ключ для подсказки или выберите провайдера вручную. Ключ хранится локально в WBP."
        } else if !known && !explicit {
            keyStatus.stringValue = "Провайдер · \(label)"
            providerIntro.stringValue = destination.isEmpty ? "Проверьте регион и ID рабочего пространства." :
                "\(destination)\nНажмите «Сохранить ключ» и подтвердите сервис и адрес."
        } else {
            keyStatus.stringValue = known ? "По формату · \(label)" : "Выбрано вручную · \(label)"
            let note: String
            if selected == "vercel" { note = "Публичный каталог не проверяет ключ." }
            else if personalKeys { note = "Только для этого адреса." }
            else if region.numberOfItems > 1 { note = "Один ключ на все регионы этого провайдера." }
            else { note = "Доступ ещё не проверен." }
            providerIntro.stringValue = destination.isEmpty ? "Проверьте регион и ID рабочего пространства." :
                "\(destination)\nКлюч сохранится локально. \(note)"
        }
        needsLayout = true
    }
    private func configureProvider(keepingDraft: Bool = false) {
        if !keepingDraft { clearKeyDraft() }
        workspace.stringValue = ""
        workspace.isHidden = spec.s("id") != "qwen" || !spec.s("name").isEmpty
        region.options(spec.strings("regions"))
        chosenModel = false
        list.stringValue = ""
        lastProbe = nil
        resetCatalog()
    }
    private func resetCatalog() {
        catalogFor = nil
        list.displayModels(spec.strings("models"), keeping: list.manualValue(chosen: chosenModel))
        catalogInfo.stringValue = "В списке примеры ID. Загрузите каталог провайдера или введите ID вручную."
    }
    @objc func changeEndpoint() {
        resetCatalog()
        updateKeyPreview()
        if !personalKeys && secret.stringValue.isEmpty { loadModels() }
    }
    func controlTextDidChange(_ notification: Notification) {
        if notification.object as? NSTextField === secret {
            if secret.stringValue.isEmpty { manualProvider = nil }
            if manualProvider == nil, spec.s("name").isEmpty, let hint = suggestedProvider, spec.s("id") != hint,
               let i = providers.firstIndex(where: { $0.s("id") == hint }) {
                provider.selectItem(at: i)
                configureProvider(keepingDraft: true)
                refresh()
                return
            }
        } else {
            workspaceChanged = true
        }
        updateKeyPreview()
    }
    func controlTextDidEndEditing(_ notification: Notification) {
        guard notification.object as? NSTextField !== secret else { return }
        defer { workspaceChanged = false }
        if workspaceChanged, lastProbe != endpoint { changeEndpoint() }
    }
    func assign(_ position: Int) {
        let target = slots[position]
        guard use[position].isEnabled, provider.indexOfSelectedItem >= 0 else { return }
        guard !list.stringValue.clean.isEmpty else {
            status.textColor = .systemRed
            status.stringValue = "Выберите модель из списка или введите её ID."
            window?.makeFirstResponder(list)
            return
        }
        // Reassigning a model must not silently erase the user's chat name.
        // Validate reserved names against the new provider before saving.
        let alias = target.active ? target.alias.stringValue : ""
        let only = target.isGateway && spec.s("id") == "vercel" ? target.workspace.stringValue : ""
        target.provider.selectItem(at: provider.indexOfSelectedItem)
        target.enabled.state = .on
        target.pickProvider()
        if !alias.isEmpty { target.alias.stringValue = alias }
        target.region.selectItem(at: max(0, region.indexOfSelectedItem))
        target.workspace.stringValue = target.isGateway ? only : workspace.stringValue
        target.setModels(list.objectValues.compactMap { $0 as? String }, discovered: catalogFor == target.endpoint,
                         choice: list.stringValue.clean)
        show(0)
        status.textColor = .secondaryLabelColor
        status.stringValue = "Проверьте имя и модель, затем сохраните участников."
        panel?.edit(position)
    }
    func loadModels(slot: Int? = nil) {
        guard loaded, !app.busyNow, app.settings === self, app.page === self else { return }
        let requested: CatalogEndpoint
        if let slot {
            let target = slots[slot]
            guard target.active, !target.isCLI, target.endpoint.connected(target.selected) || target.isGateway else { return }
            requested = target.endpoint
        } else {
            guard secret.stringValue.isEmpty, endpoint.connected(spec) || spec.s("id") == "vercel" else { return }
            requested = endpoint
            lastProbe = requested
        }
        pending = (requested, slot)
        var request = requested.request
        if !requested.name.isEmpty {
            request["action"] = "discoverService"
            request["name"] = requested.name
            request["base"] = requested.base
            request["revision"] = data.s("keyRevision")
        }
        app.request(request)
    }
    private func receiveCatalog(_ reply: Packet) {
        defer { pending = nil }
        guard let pending, reply.s("status") == "ok" else { return }
        let current = pending.slot.map { slots[$0].endpoint } ?? endpoint
        guard let names = pending.endpoint.models(reply, current: current) else {
            status.textColor = .systemRed
            status.stringValue = "Каталог не соответствует выбранному подключению. Загрузите модели заново."
            return
        }
        if let i = pending.slot {
            let target = slots[i]
            guard target.active, !target.isCLI else { return }
            target.setModels(names, discovered: true)
        } else {
            list.displayModels(names, keeping: list.manualValue(chosen: chosenModel))
            catalogFor = current
            if reply.s("catalogueSource") == "cache" {
                catalogInfo.stringValue = "Сохранённый список от \(reply.s("catalogueDate")). Доступ не проверен."
            } else if current.provider == "vercel" {
                catalogInfo.stringValue = "Публичный каталог Vercel. Ключ и доступ к модели не проверялись."
            } else {
                catalogInfo.stringValue = "Список получен от \(spec.s("label")). Доступ к модели проверяется первым ответом."
            }
        }
    }
    private var affectedNames: String {
        let names = endpoint.binding(in: spec)?.strings("affected") ?? []
        return names.isEmpty ? "Нет подключённых участников." : "Участники · " + names.joined(separator: ", ")
    }

    private var hasItem: Bool {
        guard let item = endpoint.binding(in: spec) else { return false }
        return item["hasItem"] == nil || item.b("hasItem")
    }

    // Keep the approval on the settings window. A reply is usable once, and
    // only for the exact provider, address and revision shown to the user.
    private var providerPrompt: UUID?
    var awaitingProviderReply: Bool { providerPrompt != nil }
    private func providerSheet(_ dialog: NSAlert, cancelFirst: Bool = false,
                               completion: @escaping (Settings?) -> Void) {
        guard providerPrompt == nil, let owner = window, owner === app.window,
              owner.attachedSheet == nil, !app.busyNow, app.page === self,
              app.settings === self, index == 1, loaded, !inspectOnly else {
            completion(nil)
            return
        }
        let token = UUID(), route = endpoint, address = destination
        let revision = data.s("keyRevision"), team = data.n("revision")
        providerPrompt = token
        let finish: (NSApplication.ModalResponse) -> Void = { [weak self, weak owner] response in
            guard let self else { completion(nil); return }
            guard self.providerPrompt == token else { return }
            self.providerPrompt = nil
            guard response == (cancelFirst ? .alertSecondButtonReturn : .alertFirstButtonReturn),
                  let owner, self.window === owner, self.app.page === self, self.app.settings === self,
                  self.loaded, self.index == 1, !self.app.busyNow, self.secret.stringValue.isEmpty,
                  self.data.s("keyRevision") == revision, self.data.n("revision") == team,
                  self.endpoint == route, self.destination == address else {
                completion(nil)
                return
            }
            completion(self)
        }
#if CUSTOM_CONTROL_TESTS
        ControlFixture.present(dialog, cancelFirst: cancelFirst, finish: finish)
#else
        dialog.beginSheetModal(for: owner, completionHandler: finish)
#endif
    }

    @objc func registerService() {
        let option = addService.indexOfSelectedItem
        addService.selectItem(at: 0)
        guard index == 1, app.settings === self, app.page === self, !app.busyNow,
              !inspectOnly, personalKeys, secret.stringValue.isEmpty, option == 1 || option == 2 else { return }
        let other = option == 1
        let name = entry("serviceName", "Название подключения")
        let base = entry("serviceURL", "https://…/v1")
        if !other { base.stringValue = destination }
        base.isEditable = other
        let dialog = NSAlert()
        dialog.messageText = other ? "Другой совместимый API" : "Ещё одно подключение"
        dialog.informativeText = other ?
            "Укажите Base URL из документации сервиса OpenAI Chat Completions. Ключ добавляется на следующем шаге." :
            "Для отдельного ключа этого сервиса задайте новое название. Регион · \(endpoint.region)."
        let fields = NSView(frame:NSRect(x:0, y:0, width:365, height:78))
        name.rect(0, 44, 365, 30)
        base.rect(0, 4, 365, 30)
        fields.addSubview(name)
        fields.addSubview(base)
        dialog.accessoryView = fields
        dialog.addButton(withTitle:"Добавить")
        dialog.addButton(withTitle:"Отмена")
        dialog.window.initialFirstResponder = name
        providerSheet(dialog) { view in
            guard let view else { return }
            var url = other ? base.stringValue.clean : view.destination
            if other && url.hasSuffix("/") { url.removeLast() }
            view.app.request(["action":"serviceKey", "provider":other ? "compatible" : view.endpoint.provider,
                              "region":other ? "Global" : view.endpoint.region,
                              "workspace":other ? "" : view.endpoint.workspace,
                              "base":url, "name":name.stringValue.clean, "operation":"register",
                              "revision":view.data.s("keyRevision"), "size":0])
        }
    }

    private func keyRequest(_ operation: String, size: Int = 0) -> Packet {
        var packet: Packet = ["action":"connectionKey", "provider":endpoint.provider, "region":endpoint.region,
         "workspace":endpoint.workspace, "base":destination, "operation":operation,
         "revision":data.s("keyRevision"), "size":size]
        if !endpoint.name.isEmpty {
            packet["action"] = "serviceKey"
            packet["name"] = endpoint.name
        }
        return packet
    }

    @objc func manageKey() {
        let index = keyActions.indexOfSelectedItem
        keyActions.selectItem(at: 0)
        guard self.index == 1, app.settings === self, app.page === self, !app.busyNow,
              !inspectOnly, personalKeys, secret.stringValue.isEmpty, let item = endpoint.binding(in: spec),
              !destination.isEmpty, (1...3).contains(index) else { return }
        let operation = hasItem ? ["", "check", item.b("enabled") ? "disable" : "enable", "delete"][index] : "delete"
        let packet = keyRequest(operation)
        if operation == "check" {
            if providerPrompt == nil { app.request(packet) }
            return
        }
        let title = keyActions.itemTitle(at: index)
        let dialog = NSAlert()
        dialog.messageText = "\(title) · \(spec.s("label"))?"
        dialog.informativeText = "\(endpoint.region) · \(destination)\n\(affectedNames)"
        dialog.addButton(withTitle: "Отмена")
        dialog.addButton(withTitle: title)
        providerSheet(dialog, cancelFirst: true) { $0?.app.request(packet) }
    }

    func storeKey() {
        guard !app.busyNow, !inspectOnly, index == 1, app.settings === self, app.page === self else { return }
        updateKeyPreview()
        guard saveKey.isEnabled else { return }
        let hint = suggestedProvider
        var bytes = Data(secret.stringValue.clean.utf8)
        clearKeyDraft()
        updateKeyPreview()
        guard bytes.count >= 8, bytes.count <= 2048, CommandLine.arguments.count == 2,
              let fd = Int32(CommandLine.arguments[1]), fd > 2 else {
            bytes.resetBytes(in: 0..<bytes.count)
            status.textColor = .systemRed
            status.stringValue = "Укажите действующий ключ API."
            return
        }
        let mismatch = hint.flatMap { value in providers.first { $0.s("id") == value && value != spec.s("id") } }
        let saved = personalKeys ? hasItem : spec.b("key")
        let packet: Packet = personalKeys ? keyRequest(saved ? "replace" : "add", size: bytes.count) :
            ["action":"storeKey", "provider":spec.s("id"), "replace":saved, "size":bytes.count]
        let commit: (Settings?) -> Void = { view in
            defer { bytes.resetBytes(in: 0..<bytes.count) }
            guard let view else { return }
            do {
                try FileHandle(fileDescriptor: fd, closeOnDealloc: false).write(contentsOf: bytes)
                view.app.request(packet)
            } catch {
                view.status.textColor = .systemRed
                view.status.stringValue = "Защищённый канал недоступен. Откройте настройки заново."
            }
        }
        if personalKeys || saved || hint != spec.s("id") {
            let verb = saved ? "Заменить" : "Сохранить"
            var note = mismatch.map { "Формат похож на \($0.s("label")). Вы выбрали другой сервис.\n" } ?? ""
            if personalKeys {
                note += "\(endpoint.region) · \(destination)\nСвязка ключей macOS. Запрос к сервису не отправляется."
                if saved { note += "\n" + affectedNames }
            } else {
                note += destination
                if saved { note += "\nЗамена затронет всех участников с этим провайдером." }
            }
            let dialog = NSAlert()
            dialog.messageText = "\(verb) ключ \(spec.s("label"))?"
            dialog.informativeText = note
            dialog.addButton(withTitle: verb)
            dialog.addButton(withTitle: "Отмена")
            providerSheet(dialog, completion: commit)
        } else {
            commit(self)
        }
    }
    func beginLogin() {
        guard !inspectOnly, !data.b("managedProfile") else { return }
        if app.busy == "enroll" {
            awaitingDevice = false
            deviceLogin.clear()
            app.stop()
            return
        }
        let name = loginName.stringValue.clean
        guard !name.isEmpty else {
            status.textColor = .systemRed
            status.stringValue = "Укажите имя нового профиля."
            return
        }
        awaitingDevice = true
        app.request(["action": "enroll", "label": name])
    }
    func device(_ packet: Packet) {
        guard awaitingDevice, app.busy == "enroll" else { return }
        awaitingDevice = false
        if !deviceLogin.display(packet) {
            app.stop()
            status.stringValue = "Не удалось проверить адрес или код входа."
            status.textColor = .systemRed
        }
    }
    func switchAccount() {
        let i = chosen.indexOfSelectedItem
        guard !inspectOnly, profiles.indices.contains(i), !profiles[i].b("selected") else { return }
        guard app.confirm("Перейти на \(profiles[i].s("label"))?",
            "Профиль будет проверен. Текущая переписка, файлы и черновики не переносятся.", "Подтвердить") else { return }
        app.request(["action": "activate", "profile": profiles[i].s("id")])
    }
    func saveSlots() {
        guard loaded, !inspectOnly, !app.busyNow else { return }
        if let panel, panel.editing == nil || !panel.previewEditor() { return }
        let revision = data.n("revision")
        var proposed: [Packet]
        if let position = panel?.editing, !slots[position].active {
            // Hidden controls can round-trip differently from a saved connection.
            // Drop exactly this participant from the displayed revision.
            proposed = data.rows("slots")
            guard proposed.indices.contains(position) else { return }
            let removed = proposed.remove(at: position)
            if position < proposed.count {
                let changes = (position..<proposed.count).map { i in
                    "\(proposed[i].s("alias"))    @\(i + 3) → @\(i + 2)    agent_\(i + 2) → agent_\(i + 1)"
                }.joined(separator: "\n")
                guard app.confirm("Отключить участника «\(removed.s("alias"))»?",
                        "Имена и подключения остальных сохранятся. Номера агентов изменятся.\n\n" + changes,
                        "Отключить", cancelFirst: true),
                      app.settings === self, app.page === self, panel?.editing == position,
                      data.n("revision") == revision, !slots[position].active else { return }
            }
        } else {
            proposed = slots.filter { $0.active }.map { $0.payload() }
        }
        app.request(["action": "saveSlots", "slots": proposed, "revision": revision])
    }
    func restoreSlots() {
        let defaults = data.p("defaults")
        guard loaded, !inspectOnly, !defaults.s("id").isEmpty, app.confirm("Вернуть команду WBP?",
            "WBP вернёт исходный состав команды.\n" + defaults.strings("labels").joined(separator: "\n") +
            "\nАккаунты, ключи и чаты сохранятся.", "Вернуть") else { return }
        app.request(["action": "resetSlots", "revision": data.n("revision"), "defaults": defaults.s("id")])
    }
    func receive(_ reply: Packet) {
        if reply.s("action") == "activate" && reply.s("status") == "ok" { panel?.clearGraph() }
        if reply.s("action") == "enroll" {
            awaitingDevice = false
            deviceLogin.clear()
        }
        if reply.s("status") == "ok" && ["saveSlots","resetSlots"].contains(reply.s("action")) {
            panel?.editing = nil
        }
        if let providers = reply["providers"] as? [Packet], !providers.isEmpty {
            data = reply
            populate(loaded && !["saveSlots", "resetSlots", "activate"].contains(reply.s("action")))
            if !reply.s("selectedService").isEmpty,
               let i = providers.firstIndex(where:{ $0.s("name") == reply.s("selectedService") }) {
                provider.selectItem(at:i)
                configureProvider()
            }
        }
        status.textColor = reply.s("status") == "ok" ? accent : .systemRed
        status.stringValue = reply.s("status") == "ok" ? reply.s("message") : reply.s("human_message")
        if panel != nil {
            status.stringValue = status.stringValue.replacingOccurrences(of:"«Готово»",with:"«К пульту»")
        }
        if ["discover","discoverService"].contains(reply.s("action")) { receiveCatalog(reply) }
        refresh()
        if ["storeKey","connectionKey","serviceKey"].contains(reply.s("action")), reply.s("status") == "ok" {
            for slot in slots where slot.selected.s("id") == spec.s("id") { slot.resetCatalog() }
            resetCatalog()
            lastProbe = endpoint
        }
    }
}
