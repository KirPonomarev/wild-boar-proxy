// SPDX-FileCopyrightText: 2026 Kirill Ponomarev
// SPDX-License-Identifier: AGPL-3.0-or-later
import AppKit

final class Slot: Surface {
    let second: Bool
    var providers = [Packet]()
    let heading: NSTextField
    let alias = entry("", "Имя в чате")
    let provider = popup("", "Провайдер")
    let transport = popup("", "Подключение")
    let region = popup("", "Регион API")
    let workspace = entry("", "ID пространства Qwen, если нужен")
    let model = NSComboBox()
    let thinking = popup("", "Рассуждение")
    let aliasLabel = label("Имя участника", 12)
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
    var active: Bool { !second || enabled.state == .on }
    var on = true
    init(_ index: Int) {
        second = index == 1
        heading = label("Агент \(index + 2)", 17, .semibold, .labelColor)
        super.init(frame: .zero)
        add(heading, aliasLabel, alias, provider, transport, regionLabel, region, workspace, modelLabel,
            model, thinking, thinkingLabel, enabled, hint)
        for (i, view) in [alias, provider, transport, region, workspace, model, thinking, enabled, hint].enumerated() {
            view.identify("slot\(index)-" + ["alias", "provider", "transport", "region", "workspace",
                                           "model", "thinking", "enabled", "hint"][i])
        }
        enabled.isHidden = !second
        enabled.target = self
        enabled.action = #selector(update)
        provider.target = self
        provider.action = #selector(pickProvider)
        transport.target = self
        transport.action = #selector(update)
        model.placeholderString = "Выберите или введите ID модели"
        model.completes = true
        model.numberOfVisibleItems = 8
        model.target = self
        model.action = #selector(update)
        model.setAccessibilityLabel("Модель API")
    }
    required init?(coder: NSCoder) { fatalError() }
    override func layout() {
        super.layout()
        let w = bounds.width
        fill(sidebarColor, radius: 13)
        heading.rect(20, 17, w - 178, 26)
        enabled.rect(w - 147, 18, 131, 25)
        provider.rect(14, 53, w - 157, 31)
        transport.rect(w - 139, 53, 124, 31)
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
        providers = specs
        if !keep || provider.numberOfItems == 0 {
            provider.options(specs.map { $0.s("label") })
            if !specs.isEmpty {
                provider.selectItem(at: specs.firstIndex { $0.s("id") == slot.s("provider") } ?? (second ? 1 : 0))
            }
            enabled.state = second && slot.isEmpty ? .off : .on
            pickProvider()
            if !slot.isEmpty {
                alias.stringValue = slot.s("alias")
                transport.selectItem(at: slot.s("transport") == "cli" && transport.numberOfItems > 1 ? 1 : 0)
                region.options(selected.strings("regions"), value: slot.s("region"))
                workspace.stringValue = slot.s("workspace")
                model.stringValue = slot.s("model")
                update()
                let i = ["off", "high", "max"].firstIndex(of: slot.s("thinking")) ?? 0
                if i < thinking.numberOfItems { thinking.selectItem(at: i) }
            }
        }
        update()
    }
    @objc func pickProvider() {
        if selected.isEmpty { return }
        let spec = selected
        alias.stringValue = spec.s("id") == "deepseek" ? "DIP" : spec.s("label")
        transport.options(spec.b("cli") ? ["API", "CLI"] : ["API"], value: "API")
        region.options(spec.strings("regions"))
        workspace.stringValue = ""
        setModels(spec.strings("models"))
        update()
    }
    func setModels(_ names: [String]) {
        let previous = model.stringValue
        model.removeAllItems()
        model.addItems(withObjectValues: names)
        model.stringValue = names.contains(previous) ? previous : names.first ?? ""
    }
    @objc func update() {
        enabled.isEnabled = on
        provider.isEnabled = active && on
        alias.isEnabled = active && on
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
        workspace.isHidden = key != "qwen" || isCLI
        hint.textColor = .secondaryLabelColor
        if !active { hint.stringValue = "Дополнительный участник отключён." }
        else if isCLI {
            hint.stringValue = selected.b("cliReady") ? "Одноразовый CLI с отдельным входом. Без доступа к проекту." :
                "CLI недоступен. Нужны проверенная установка и отдельный вход через WBP."
            if !selected.b("cliReady") { hint.textColor = .systemOrange }
        } else if selected.b("key") {
            hint.stringValue = "Ключ сохранён. Провайдер получит запросы только при выборе этого участника."
        } else {
            hint.stringValue = "Нет ключа. Добавьте его на вкладке «Провайдеры»."
            hint.textColor = .systemOrange
        }
        needsLayout = true
    }
    func payload() -> Packet {
        let effort = ["off", "high", "max"][max(0, thinking.indexOfSelectedItem)]
        return ["provider": selected.s("id"), "alias": alias.stringValue.clean,
                "transport": isCLI ? "cli" : "api", "model": isCLI ? "" : model.stringValue.clean,
                "region": isCLI ? "" : region.titleOfSelectedItem ?? "", "workspace": workspace.isHidden ? "" : workspace.stringValue.clean,
                "thinking": isCLI ? "" : effort]
    }
}

final class Settings: Surface {
    unowned let app: Application
    var data: Packet
    var index = 0
    var loaded = false
    var providers: [Packet] { data.rows("providers") }
    var profiles: [Packet] { data.rows("profiles") }
    var spec: Packet {
        let i = provider.indexOfSelectedItem
        return providers.indices.contains(i) ? providers[i] : [:]
    }
    let heading = label("Настройки Codex Custom", 23, .semibold, .labelColor)
    let back = Click("Готово", "settingsBack")
    let links = [Click("Участники", "participants", flat: true), Click("Провайдеры", "providers", flat: true),
                 Click("Аккаунты", "accounts", flat: true)]
    let panes = [Surface(), Surface(), Surface()]
    let teamIntro = wrap("Выберите до двух исполнителей для работы с Codex. Имя участника можно использовать в начале сообщения.")
    let slots = [Slot(0), Slot(1)]
    let apply = Click("Сохранить участников", "saveSlots", primary: true)
    let restore = Click("Вернуть команду WBP", "resetSlots", symbol: "arrow.uturn.backward")
    let provider = popup("provider", "Провайдер")
    let region = popup("region", "Регион API")
    let secret = entry("credential", "Вставьте ключ API", secure: true)
    let workspace = entry("workspace", "ID пространства Qwen, если нужен")
    let keyStatus = label("", 13, .medium, accent)
    let credentialHeading = label("Ключ доступа", 17, .semibold, .labelColor)
    let catalogHeading = label("Модели", 17, .semibold, .labelColor)
    let providerIntro = wrap("Ключ хранится в локальном хранилище WBP. Он не передаётся в чат, браузер или другим провайдерам.")
    let saveKey = Click("Сохранить ключ", "storeKey", primary: true)
    let discover = Click("Загрузить модели", "discover", symbol: "arrow.clockwise")
    let list = NSComboBox()
    let catalogInfo = wrap("Загружаются модели, доступные с вашим ключом. До проверки в списке показаны примеры ID.")
    let use1 = Click("Выбрать для агента 2", "useFirst")
    let use2 = Click("Выбрать для агента 3", "useSecond")
    let accountHeading = label("Активный профиль", 17, .semibold, .labelColor)
    let chosen = popup("accountsList", "Профиль")
    let current = label("", 13, .medium, accent)
    let activate = Click("Сделать активным", "activate")
    let addTitle = label("Отдельный вход", 17, .semibold, .labelColor)
    let loginName = entry("accountLabel", "Название нового профиля")
    let login = Click("Получить код", "enroll", primary: true)
    let notice = wrap("У каждого профиля свои вход и история. Для нового аккаунта используйте приватное окно браузера. Перед подтверждением проверьте, какой аккаунт выбран на сайте.")
    let deviceText = wrap("", 15)
    let status = wrap("", 13)
    let column = Surface(), right = Surface()

    init(_ host: Application, _ config: Packet) {
        app = host
        data = config
        super.init(frame: .zero)
        add(heading, back, status)
        for (i, button) in links.enumerated() {
            add(button, panes[i])
            button.alignment = .center
            button.font = .systemFont(ofSize: 14, weight: .medium)
            button.bind { [weak self] in self?.show(i) }
        }
        panes[0].add(teamIntro, slots[0], slots[1], apply, restore)
        panes[1].add(column, right)
        column.add(credentialHeading, provider, region, workspace, secret, keyStatus, providerIntro, saveKey)
        right.add(catalogHeading, list, discover, catalogInfo, use1, use2)
        panes[2].add(accountHeading, chosen, current, activate, addTitle, loginName, login, notice, deviceText)
        back.bind { [weak self] in self?.app.showChat() }
        status.identify("preferencesStatus")
        keyStatus.identify("keyStatus")
        current.identify("currentProfile")
        list.identify("modelList")
        list.completes = true
        list.numberOfVisibleItems = 12
        list.setAccessibilityLabel("Модели провайдера")
        deviceText.identify("deviceLogin")
        provider.target = self
        provider.action = #selector(changeProvider)
        region.target = self
        region.action = #selector(resetCatalog)
        chosen.target = self
        chosen.action = #selector(changeSelection)
        apply.bind { [weak self] in self?.saveSlots() }
        restore.bind { [weak self] in self?.restoreSlots() }
        login.bind { [weak self] in self?.beginLogin() }
        activate.bind { [weak self] in self?.switchAccount() }
        saveKey.bind { [weak self] in self?.storeKey() }
        discover.bind { [weak self] in self?.loadModels() }
        use1.bind { [weak self] in self?.assign(0) }
        use2.bind { [weak self] in self?.assign(1) }
        if !providers.isEmpty { populate(false) }
        show(0)
    }
    required init?(coder: NSCoder) { fatalError() }

    override func layout() {
        super.layout()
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
        for (i, slot) in slots.enumerated() {
            slot.rect(CGFloat(i) * (half + 20), 39, half, slotHeight)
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
        provider.rect(15, 64, half * 0.51 - 15, 34)
        region.rect(half * 0.51, 64, half * 0.49 - 15, 34)
        workspace.rect(20, 109, half - 40, 28)
        secret.rect(20, 149, half - 40, 29)
        keyStatus.rect(22, 189, half - 44, 23)
        providerIntro.rect(22, 224, half - 44, 79)
        saveKey.rect(15, 321, 189, 36)
        catalogHeading.rect(21, y, half - 44, 26)
        list.rect(20, 68, half - 40, 30)
        discover.rect(15, 108, 210, 35)
        catalogInfo.rect(22, 162, half - 44, 98)
        use1.rect(15, 270, 218, 34)
        use2.rect(15, 321, 218, 34)
        accountHeading.rect(0, 13, w, 27)
        chosen.rect(-5, 54, half, 35)
        activate.rect(half + 8, 54, 202, 35)
        current.rect(1, 101, w, 23)
        addTitle.rect(0, 163, w, 27)
        notice.rect(1, 204, w - 26, 73)
        loginName.rect(0, 279, half, 29)
        login.rect(half + 9, 275, 189, 36)
        deviceText.rect(1, 328, w, 82)
    }

    func show(_ i: Int) {
        if i != 1 { secret.stringValue = "" }
        index = i
        for (j, pane) in panes.enumerated() { pane.isHidden = i != j }
        refresh()
    }
    func populate(_ keep: Bool) {
        let list = data.rows("slots")
        for (i, slot) in slots.enumerated() {
            slot.configure(providers, list.indices.contains(i) ? list[i] : [:], keep: keep)
        }
        let prev = spec.s("id")
        provider.options(providers.map { $0.s("label") })
        if !loaded || spec.s("id") != prev { changeProvider() }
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
        slots.forEach { $0.on = ready; $0.update() }
        back.isEnabled = !app.busyNow
        restore.isEnabled = ready
        restore.isHidden = data.p("defaults").s("id").isEmpty
        apply.emphasize("Сохранить участников")
        for button in links { button.isEnabled = ready }
        for v in [provider, region, workspace, list, secret, saveKey, apply, chosen,
                  loginName, activate, use1, use2, discover] as [NSControl] { v.isEnabled = ready }
        region.isEnabled = ready && region.numberOfItems > 1
        discover.isEnabled = ready && spec.b("key")
        keyStatus.stringValue = spec.b("key") ? "Есть локальный ключ" : "Ключ не добавлен"
        keyStatus.textColor = spec.b("key") ? accent : .secondaryLabelColor
        saveKey.emphasize(spec.b("key") ? "Заменить ключ" : "Сохранить ключ")
        let pos = chosen.indexOfSelectedItem
        activate.isEnabled = ready && profiles.indices.contains(pos) && !profiles[pos].b("selected")
        login.emphasize(app.busy == "enroll" ? "Отменить вход" : "Получить код")
        login.isEnabled = ready || app.busy == "enroll"
        if app.busyNow {
            status.stringValue = app.busy == "enroll" ? "Ожидаю подтверждение отдельного входа…" : "Проверяю…"
            status.textColor = .secondaryLabelColor
        }
        needsLayout = true
    }
    @objc func changeSelection() { refresh() }
    @objc func changeProvider() {
        secret.stringValue = ""
        workspace.stringValue = ""
        workspace.isHidden = spec.s("id") != "qwen"
        region.options(spec.strings("regions"))
        resetCatalog()
        refresh()
    }
    @objc func resetCatalog() {
        list.removeAllItems()
        list.addItems(withObjectValues: spec.strings("models"))
        list.stringValue = spec.strings("models").first ?? ""
        catalogInfo.stringValue = "В списке примеры ID. Загрузите каталог провайдера или введите ID вручную."
    }
    func assign(_ position: Int) {
        let target = slots[position]
        guard provider.indexOfSelectedItem >= 0, !list.stringValue.clean.isEmpty else { return }
        target.provider.selectItem(at: provider.indexOfSelectedItem)
        target.enabled.state = .on
        target.pickProvider()
        target.region.selectItem(at: max(0, region.indexOfSelectedItem))
        target.workspace.stringValue = workspace.stringValue
        target.setModels(list.objectValues.compactMap { $0 as? String })
        target.model.stringValue = list.stringValue.clean
        target.update()
        status.textColor = .secondaryLabelColor
        status.stringValue = "Проверьте имя и модель, затем сохраните участников."
        show(0)
    }
    func loadModels() {
        app.request(["action": "discover", "provider": spec.s("id"), "region": region.titleOfSelectedItem ?? "",
                     "workspace": workspace.isHidden ? "" : workspace.stringValue.clean])
    }
    func storeKey() {
        let bytes = Data(secret.stringValue.clean.utf8)
        secret.stringValue = ""
        guard bytes.count >= 8, bytes.count <= 2048, CommandLine.arguments.count == 2,
              let fd = Int32(CommandLine.arguments[1]), fd > 2 else {
            status.textColor = .systemRed
            status.stringValue = "Укажите действующий ключ API."
            return
        }
        if spec.b("key") && !app.confirm("Заменить ключ \(spec.s("label"))?",
             "Предыдущий ключ в WBP будет заменён. Это затронет всех участников с этим провайдером.", "Заменить") { return }
        do {
            try FileHandle(fileDescriptor: fd, closeOnDealloc: false).write(contentsOf: bytes)
            app.request(["action": "storeKey", "provider": spec.s("id"), "replace": spec.b("key"), "size": bytes.count])
        } catch {
            status.textColor = .systemRed
            status.stringValue = "Защищённый канал недоступен. Откройте настройки заново."
        }
    }
    func beginLogin() {
        if app.busy == "enroll" { app.stop(); return }
        let name = loginName.stringValue.clean
        guard !name.isEmpty else {
            status.textColor = .systemRed
            status.stringValue = "Укажите имя нового профиля."
            return
        }
        app.request(["action": "enroll", "label": name])
    }
    func device(_ packet: Packet) {
        deviceText.stringValue = "В приватном окне откройте " + packet.s("url") + "\nВведите одноразовый код  " + packet.s("code")
    }
    func switchAccount() {
        let i = chosen.indexOfSelectedItem
        guard profiles.indices.contains(i), !profiles[i].b("selected") else { return }
        guard app.confirm("Перейти на \(profiles[i].s("label"))?",
            "Профиль будет проверен. Текущая переписка, файлы и черновики не переносятся.", "Подтвердить") else { return }
        app.request(["action": "activate", "profile": profiles[i].s("id")])
    }
    func saveSlots() {
        guard loaded else { return }
        app.request(["action": "saveSlots", "slots": slots.filter { $0.active }.map { $0.payload() },
                     "revision": data.n("revision")])
    }
    func restoreSlots() {
        let defaults = data.p("defaults")
        guard loaded, !defaults.s("id").isEmpty, app.confirm("Вернуть команду WBP?",
            "Настройки участников Custom заменятся исходными.\n" + defaults.strings("labels").joined(separator: "\n") +
            "\nАккаунты, ключи и чаты сохранятся.", "Вернуть") else { return }
        app.request(["action": "resetSlots", "revision": data.n("revision"), "defaults": defaults.s("id")])
    }
    func receive(_ reply: Packet) {
        if reply.s("action") == "enroll" { deviceText.stringValue = "" }
        if let providers = reply["providers"] as? [Packet], !providers.isEmpty {
            data = reply
            populate(loaded && !["saveSlots", "resetSlots", "activate"].contains(reply.s("action")))
        }
        if let names = reply["available"] as? [String], !names.isEmpty {
            let previous = list.stringValue
            list.removeAllItems()
            list.addItems(withObjectValues: names)
            list.stringValue = names.contains(previous) ? previous : names.first ?? ""
            catalogInfo.stringValue = "Список получен от \(spec.s("label")). Доступ к модели проверяется первым ответом."
        }
        status.textColor = reply.s("status") == "ok" ? accent : .systemRed
        status.stringValue = reply.s("status") == "ok" ? reply.s("message") : reply.s("human_message")
        refresh()
    }
}
