// SPDX-FileCopyrightText: 2026 Kirill Ponomarev
// SPDX-License-Identifier: AGPL-3.0-or-later
import AppKit

// The WBP settings window reuses the native controls and all their original
// validation, confirmation and secure delivery paths. The chat editor is independent.
final class SettingsPanel: NSObject, NSTextFieldDelegate {
    unowned let host: Settings
    let brand = Wordmark()
    let menuTitle = Graphite.micro("Настройки")
    let subtitle = label("", 13, .regular, Graphite.small)
    let profile = Click("", "profile-summary")
    let graphLink = Click("График", "settings-graph")
    let team = Surface()
    let columns = ["Участник", "Модель", "Имена в чате"].map { Graphite.micro($0) }
    let names = (0...3).map { _ in label("", 15.5, .medium, Graphite.ink) }
    let ids = (1...4).map { label("Агент \($0)", 12.5, .regular, Graphite.small) }
    let models = (0...3).map { _ in label("", 13, .regular, Graphite.text) }
    let routes = (0...3).map { _ in label("", 12.5, .regular, Graphite.small) }
    let aliases = (0...3).map { _ in label("", 13, .regular, Graphite.text) }
    let actions = (0...3).map { Click("", "participant-\($0)") }
    let lines = (0...4).map { _ in Surface() }
    let add = Click("Добавить участника", "add-participant")
    let cancel = Click("Отмена", "cancel-participant")
    let findLabel = Graphite.micro("Проверить имя")
    let lookup = entry("alias-preview", "@Дип")
    let match = label("", 13, .regular, Graphite.text)
    let note = label("Без отправки запроса", 13, .regular, Graphite.small)
    let accountInfo = label("Отдельный профиль", 13, .regular, Graphite.small)
    let keyProvider = Graphite.micro("Провайдер")
    let keyRegion = Graphite.micro("Регион API")
    let graph = Surface()
    let period = GraphiteSegments(
        labels: ["6 ч", "12 ч", "24 ч", "48 ч"], trackingMode: .selectOne, target: nil, action: nil)
    let periodTitle = Graphite.micro("Период")
    let plot = Spectrum()
    let switchLabels = ["Координатная сетка", "Подписи пиков", "Среднее за период"].map {
        label($0, 13, .regular, Graphite.text)
    }
    let switches = (0...2).map { _ in NSSwitch() }
    let defaults = Click("Исходный вид", "graph-reset")
    let graphCaption = label("", 12, .regular, Graphite.small)
    private var graphTimer: Timer?
    private var pendingSince: TimeInterval?
    private var staleShown = false
    var editing: Int?
    var links: [Click] { host.links + [graphLink] }
    private var active: [Slot] { host.slots.filter { $0.active } }
    private var profileName: String {
        host.profiles.first(where: { $0.b("selected") })?.s("label") ?? "Профили Codex"
    }

    init(_ view: Settings, _ config: Packet) {
        host = view
        super.init()
        view.appearance = NSAppearance(named: .darkAqua)
        view.fill(Graphite.back)
        view.add(brand, menuTitle, profile, accountInfo, subtitle, graphLink, graph, add, cancel)
        view.panes[0].add(team)
        view.panes[1].add(keyProvider, keyRegion)
        view.teamIntro.isHidden = true
        view.heading.font = Graphite.mono(19, medium: true)
        view.heading.textColor = Graphite.ink
        view.back.title = "К пульту"
        view.back.setAccessibilityLabel(view.back.title)
        view.back.style(.plain, "arrow.left")
        view.links[2].title = "Профили Codex"
        view.links[2].setAccessibilityLabel(view.links[2].title)
        for (i, b) in links.enumerated() {
            b.style(
                .tab,
                ["person.2", "point.3.connected.trianglepath.dotted", "person.crop.circle", "waveform.path"][i],
                size: 13)
        }
        profile.style(.plain, "person.crop.circle")
        profile.bind { [weak self] in self?.host.show(2) }
        graphLink.bind { [weak self] in self?.host.show(3) }
        for b in [view.provider, view.region, view.chosen, view.keyActions, view.addService] { b.graphiteStyle() }
        for slot in view.slots {
            for b in [slot.provider, slot.region, slot.transport, slot.thinking] { b.graphiteStyle() }
            slot.useNameFields()
            slot.nameEdited = { [weak self] in self?.previewEditor() }
            slot.heading.textColor = Graphite.ink
            slot.heading.font = Graphite.mono(15, medium: true)
        }
        for field in [view.credentialHeading, view.accountHeading, view.catalogHeading, view.addTitle] {
            field.font = Graphite.mono(15, medium: true)
            field.textColor = Graphite.ink
        }
        for t in [view.providerIntro, view.catalogInfo, view.notice] { t.textColor = Graphite.small }
        view.apply.style(.action)
        view.restore.style(.plain, "arrow.uturn.backward")
        view.login.style(.action)
        view.activate.style(.field)
        view.saveKey.style(.action)
        view.discover.style(.field, "arrow.clockwise")
        view.current.textColor = Graphite.text
        for button in view.use { button.style(.field) }
        add.style(.action, "plus")
        cancel.style(.field)
        cancel.bind { [weak self] in self?.discard() }
        add.bind { [weak self] in
            guard let self, !self.host.inspectOnly,
                  let i = self.host.slots.firstIndex(where: { !$0.active }) else { return }
            if self.host.needsFirstConnection {
                self.host.show(1)
                return
            }
            self.host.slots[i].enabled.state = .on
            self.edit(i)
        }
        team.add(findLabel, lookup, match, note)
        note.alignment = .right
        let inputs =
            [view.loginName, view.workspace, view.secret, lookup]
            + view.slots.flatMap { [$0.alias, $0.shortNames, $0.workspace] }
        for field in inputs {
            field.controlSize = .large
            field.font = .systemFont(ofSize: 13)
            field.backgroundColor = Graphite.field
            field.textColor = Graphite.text
            field.focusRingType = .exterior
        }
        for combo in [view.list] + view.slots.map({ $0.model }) {
            combo.controlSize = .large
            combo.font = .systemFont(ofSize: 13)
            combo.textColor = Graphite.text
        }
        lookup.delegate = self
        lookup.stringValue = "@Дип"
        lookup.setAccessibilityLabel("Проверить адресата в сохранённой команде")
        lookup.toolTip = "Введите одно имя или сокращение. Например, @Синий Кит. Проверка не отправляет сообщение."
        lookup.setAccessibilityHelp(lookup.toolTip)
        for field in columns { team.add(field) }
        for line in lines {
            line.fill(Graphite.line)
            team.add(line)
        }
        for i in 0...3 {
            ids[i].font = Graphite.mono(12.5)
            let button = actions[i]
            button.style(.plain, i == 0 ? "chevron.right" : "pencil")
            button.setAccessibilityLabel(i == 0 ? "Профили Codex" : "Изменить участника \(i+1)")
            button.bind { [weak self] in
                if i == 0 { self?.host.show(2) } else { self?.edit(i - 1) }
            }
            team.add(names[i], ids[i], models[i], routes[i], aliases[i], button)
        }
        graph.add(plot, periodTitle, period, defaults, graphCaption)
        period.identify("settings-period")
        period.setAccessibilityLabel("Период графика")
        period.target = self
        period.action = #selector(updatePlot)
        period.segmentDistribution = .fillEqually
        for (i, control) in switches.enumerated() {
            control.target = self
            control.action = #selector(updatePlot)
            control.identify("graph-option-\(i)")
            control.setAccessibilityLabel(switchLabels[i].stringValue)
            graph.add(switchLabels[i], control)
        }
        defaults.style(.plain, "arrow.uturn.backward")
        defaults.bind { [weak self] in self?.graphOptions(GraphOptions(), notify: true) }
        graphOptions(GraphOptions(config["graph"] as? Int ?? 31), notify: false)
        plot.setAccessibilityElement(true)
        plot.identify("settings-spectrum")
        plot.hover = { [weak self] _ in self?.describeGraph() }
        describeGraph()
    }

    private func describeGraph() {
        graphCaption.stringValue = plot.detailText
        graphCaption.toolTip = plot.detailText
        if host.index == 3 {
            subtitle.stringValue = plot.statusText.isEmpty ? "Время полного ответа API, \(plot.unit)" : plot.statusText
            subtitle.toolTip = subtitle.stringValue
        }
    }

    func clearGraph() {
        plot.clearMetrics()
        describeGraph()
    }

    // Only the visible settings graph polls. Keep the helper's command and
    // confirmation state independent from this small read-only side message.
    func updateVisibility() {
        if host.index != 3 {
            graphTimer?.invalidate()
            graphTimer = nil
            return
        }
        describeGraph()
        if graphTimer == nil {
            graphTimer = Timer.scheduledTimer(withTimeInterval: 1.2, repeats: true) { [weak self] timer in
                guard let self else { timer.invalidate(); return }
                self.refreshGraph()
            }
        }
        refreshGraph()
    }

    func refreshGraph() {
        guard host.index == 3, let window = host.window, window.isVisible, !window.isMiniaturized,
              window.occlusionState.contains(.visible), !host.app.busyNow else { return }
        let now = ProcessInfo.processInfo.systemUptime
        if let began = pendingSince {
            if !staleShown && now - began > 4 {
                staleShown = true
                plot.applyMetrics(["stale":true, "hours":plot.options.hours])
                describeGraph()
            }
            return
        }
        pendingSince = now
        staleShown = false
        emit(["metrics":plot.options.hours])
    }

    func receiveGraph(_ packet: Packet) {
        pendingSince = nil
        guard host.index == 3 else { return }
        if packet.n("hours") != plot.options.hours { refreshGraph(); return }
        if plot.applyMetrics(packet) { describeGraph() }
    }

    private func graphOptions(_ g: GraphOptions, notify: Bool) {
        period.selectedSegment = g.period
        period.needsDisplay = true
        for (i, b) in [g.grid, g.markers, g.mean].enumerated() { switches[i].state = b ? .on : .off }
        let changedPeriod = plot.options.period != g.period
        plot.options = g
        describeGraph()
        if notify {
            emit(["graph": g.bits])
            if changedPeriod { refreshGraph() }
        }
    }
    @objc func updatePlot() {
        var g = GraphOptions()
        g.period = period.selectedSegment
        g.grid = switches[0].state == .on
        g.markers = switches[1].state == .on
        g.mean = switches[2].state == .on
        graphOptions(g, notify: true)
    }
    func controlTextDidChange(_ notification: Notification) { checkName() }
    func checkName() {
        // The preview takes a single addressee. Accept the same trailing
        // delimiter as a chat address, without guessing at a list or body.
        var q = ChatName.spaced(lookup.stringValue)
        if let end = q.last, ":,–—".contains(end) {
            q.removeLast()
        }
        let key = ChatName.key(ChatName.entered(q))
        let found = host.data.rows("addresses").filter { row in
            row.strings("names").contains { ChatName.key($0) == key }
        }
        var result = key.isEmpty ? "Введите имя" : found.isEmpty ? "Имя не найдено" : "Несколько участников"
        if found.count == 1 {
            let alias = found[0].s("alias")
            let address = ChatName.key(alias)
            let model = host.data.rows("slots").first {
                ChatName.key($0.s("alias")) == address
            }?.s("model") ?? "Модель профиля"
            result = alias + "   →   " + (model.isEmpty ? "CLI" : model)
        }
        match.stringValue = "→     " + result
        match.toolTip = result
    }
    func edit(_ i: Int) {
        guard !host.inspectOnly, host.slots.indices.contains(i) else { return }
        editing = i
        host.refresh()
        host.window?.makeFirstResponder(host.slots[i].alias)
    }
    func discard() {
        host.window?.makeFirstResponder(nil)
        editing = nil
        host.status.stringValue = ""
        host.populate(false)
        host.refresh()
    }

    // Use the same reserved names and spoken forms as the controller. No
    // request is sent on a keystroke. Saving still validates the full roster.
    private func nameProblem() -> String? {
        let owners = host.data.p("nameOwners")
        let forms = host.data.p("nameForms")
        let families = host.data.p("gatewayFamilies")
        var declared = Set<String>()
        var spokenBy = [String: Int]()
        for entry in active {
            let row = entry.payload()
            let provider = row.s("provider"), model = row.s("model")
            let family = ["vercel", "openrouter"].contains(provider) ? families.keys.first(where: {
                model.hasPrefix($0) && model.count > $0.count && !model.dropFirst($0.count).contains("/")
            }).map { families.s($0) } : nil
            let extra = row.strings("nicknames")
            if extra.count > 3 { return "Можно указать до трёх дополнительных имён." }
            for name in [row.s("alias")] + extra {
                if name.isEmpty { return "Укажите имя после @ и проверьте, нет ли лишних запятых." }
                if name.contains("@") { return "Знак @ можно поставить только один раз в начале имени." }
                if !ChatName.validSpelling(name) {
                    return "До 30 символов. Начните с буквы. Допустимы цифры, пробелы, дефис и _."
                }
                if ChatName.mixedScripts(name) {
                    return "В одном слове используйте буквы одного алфавита."
                }
                let key = ChatName.key(name)
                if ChatName.reserved(key, provider: provider, owners: owners) &&
                    (family == nil || family != owners.s(key)) {
                    return "Имя уже закреплено за другим участником."
                }
                if !declared.insert(key).inserted {
                    return "Имя повторяется. У каждого участника должны быть свои имена."
                }
                for form in [key] + forms.strings(key).map(ChatName.key) {
                    if let other = spokenBy[form], other != entry.position {
                        return "Обращение «\(form)» подходит двум участникам."
                    }
                    spokenBy[form] = entry.position
                }
            }
        }
        return nil
    }

    @discardableResult
    func previewEditor() -> Bool {
        guard let i = editing else { return true }
        let slot = host.slots[i]
        let saved = host.data.rows("slots")
        var problem = nameProblem()
        if !slot.active, !saved.indices.contains(i) || saved[i].s("alias").isEmpty
            || active.map(\.position) != saved.indices.filter({ $0 != i }) {
            problem = "Состав команды изменился. Отмените правку и проверьте участников."
        }
        if problem == nil && slot.active && slot.isGateway {
            let only = slot.workspace.stringValue.clean
            if !only.isEmpty && only.range(of: "^[a-z][a-z0-9-]{0,62}$", options: .regularExpression) == nil {
                problem = "Укажите один ID исполнителя Vercel или оставьте поле пустым."
            }
        }
        if let problem {
            subtitle.stringValue = problem
        } else if slot.active {
            let previous = saved.indices.contains(i) ? saved[i].s("alias") : ""
            let source = !previous.isEmpty && previous != slot.draftName ? "\(previous) → \(slot.draftName)" :
                (slot.automaticName ? "Автоимя" : "Имя в чате")
            subtitle.stringValue = "\(source)   ·   «\(slot.draftName), проверь расчёт»"
        } else if i + 1 < saved.count {
            subtitle.stringValue = "После отключения изменятся номера следующих участников."
        } else {
            subtitle.stringValue = "После сохранения участник перестанет получать задания."
        }
        subtitle.textColor = problem == nil ? Graphite.small : Graphite.alert
        subtitle.toolTip = subtitle.stringValue
        host.apply.isEnabled = problem == nil && !host.app.busyNow && host.loaded && !host.inspectOnly
        return problem == nil
    }

    func sync(_ ready: Bool) {
        let v = host
        let index = v.index
        let editor = editing != nil
        v.heading.stringValue = editor ? "Настройки участника" : links[index].title
        subtitle.textColor = Graphite.small
        let first = v.needsFirstConnection
        add.title = first ? "Подключить API" : "Добавить участника"
        add.setAccessibilityLabel(add.title)
        subtitle.stringValue = [
            first ? "Для первого участника подключите провайдера." : "Роли можно менять на пульте WBP.",
            first ? "Сохраните или включите ключ, затем выберите модель." : "Подключения API и модели для команды.",
            "У каждого профиля свой вход и своя история.", "Время полного ответа API",
        ][index]
        previewEditor()
        if v.inspectOnly && index != 3 {
            subtitle.stringValue = "Для изменений закройте Custom и снова откройте настройки."
        }
        graph.isHidden = index != 3
        if index == 3 { describeGraph() }
        subtitle.toolTip = subtitle.stringValue
        v.status.toolTip = v.status.stringValue
        profile.title = profileName
        profile.setAccessibilityLabel(profileName)
        profile.isEnabled = ready && !editor
        for (i, b) in links.enumerated() {
            b.isEnabled = ready && !editor
            b.highlightedRow = i == index
            b.needsDisplay = true
        }
        v.back.isEnabled = !v.app.busyNow && !editor
        v.back.isHidden = editor
        team.isHidden = editor
        add.isHidden = index != 0 || editor || active.count >= 3
        add.isEnabled = ready && !v.inspectOnly
        cancel.isHidden = !editor
        cancel.isEnabled = ready
        v.apply.isHidden = !editor
        if let position = editing, !v.slots[position].active {
            v.apply.emphasize("Отключить участника")
        }
        v.restore.isHidden = editor || v.data.p("defaults").s("id").isEmpty
        v.keyStatus.textColor = Graphite.text
        v.current.textColor = Graphite.text
        v.status.isHidden = index == 3
        if v.status.textColor != .systemRed && v.status.textColor != Graphite.alert {
            v.status.textColor = Graphite.small
        } else {
            v.status.textColor = Graphite.alert
        }
        for (i, slot) in v.slots.enumerated() {
            slot.isHidden = editing != i
            slot.enabled.title = "Подключить"
            slot.hint.textColor = slot.hint.textColor == .systemOrange ? Graphite.alert : Graphite.small
        }
        let addresses = v.data.rows("addresses")
        let slots = v.data.rows("slots")
        for i in 0...3 {
            let shown = i <= slots.count
            let views: [NSView] = [names[i], ids[i], models[i], routes[i], aliases[i], actions[i]]
            for item in views { item.isHidden = !shown }
            lines[i + 1].isHidden = !shown
            guard shown else { continue }
            let row: Packet = i == 0 ? [:] : slots[i - 1]
            let primary = i == 0
            let cli = row.s("transport") == "cli"
            names[i].stringValue = primary ? (addresses.first?.s("alias") ?? "Codex") : row.s("alias")
            let service = row.p("service").s("name")
            let provider = v.providers.first {
                $0.s("id") == row.s("provider") && $0.s("name") == service
            }?.s("label") ?? row.s("provider")
            let model = row.s("model").replacingOccurrences(of: "-", with: " ")
            let display =
                model.lowercased().hasPrefix(provider.lowercased() + " ")
                ? provider + " " + model.dropFirst(provider.count + 1).capitalized : row.s("model")
            models[i].stringValue = primary ? "Модель профиля" : cli ? provider : display
            routes[i].stringValue = primary ? profileName : cli ? "CLI" : "API · " + row.s("region")
            if row.s("provider") == "vercel" {
                let only = row.s("gatewayOnly")
                routes[i].stringValue = only.isEmpty ? "Vercel · авто" : "Vercel · только " + only
            }
            if !service.isEmpty { routes[i].stringValue = service + " · " + routes[i].stringValue }
            let extra = row.strings("nicknames")
            let fallback = ["deepseek": "Дип   Deep   Дипсик", "kimi": "Кими", "qwen": "Квен", "glm": "ГЛМ"]
            aliases[i].stringValue =
                primary
                ? "GPT   Кодекс   ГПТ"
                : extra.isEmpty ? fallback[row.s("provider")] ?? provider : extra.joined(separator: "   ")
            for item in [names[i], models[i], routes[i], aliases[i]] { item.toolTip = item.stringValue }
            actions[i].isEnabled = ready && (primary || !v.inspectOnly)
        }
        checkName()
    }

    func arrange() {
        let v = host
        let width = v.bounds.width
        let height = v.bounds.height
        let side: CGFloat = width < 1050 ? 32 : 40
        let section: CGFloat = height < 600 ? 132 : 148
        let nav = min(228, round(width * 0.205))
        let x = side + nav + round(width * 0.05)
        let w = width - side - x
        brand.rect(side, 52, 162, 69)
        menuTitle.rect(side - 2, section, nav, 18)
        for (i, b) in links.enumerated() {
            b.rect(side, section + 26 + CGFloat(i) * 46, nav, 38)
        }
        profile.rect(side, height - 79, nav, 32)
        accountInfo.alignment = .center
        accountInfo.rect(side, height - 42, nav, 18)
        let trailing: CGFloat = !add.isHidden || !graph.isHidden ? 212 : 0
        v.heading.rect(x - 2, 56, w - trailing, 26)
        subtitle.rect(x - 2, 90, w - trailing, 22)
        v.back.rect(width - side - 100, 6, 106, 28)
        add.rect(width - side - 196, 67, 196, 38)

        let area = height - section
        for pane in v.panes { pane.rect(x, section, w, area) }
        v.status.rect(x, height - 62, w, 54)
        v.status.maximumNumberOfLines = 3
        v.status.font = .systemFont(ofSize: 13)

        // Reserve room for the name preview, restore action and status even with four rows.
        team.rect(0, 0, w, area - 108)
        let n = CGFloat(min(4, 1 + v.data.rows("slots").count))
        let step = min(78, floor((team.bounds.height - 110) / n))
        let modelX = round(w * 0.28)
        let aliasesX = round(w * 0.61)
        let starts: [CGFloat] = [0, modelX, aliasesX]
        for (i, c) in columns.enumerated() { c.rect(starts[i] - 2, 0, w * 0.27, 18) }
        lines[0].rect(0, 27, w, 1)
        for i in 0...3 {
            let y = 27 + step * CGFloat(i)
            let mid = y + step / 2
            names[i].rect(-2, mid - 20, modelX - 10, 20)
            ids[i].rect(-2, mid + 2, modelX - 10, 18)
            models[i].rect(modelX - 2, mid - 18, aliasesX - modelX - 13, 18)
            routes[i].rect(modelX - 2, mid + 2, aliasesX - modelX - 13, 18)
            aliases[i].rect(aliasesX - 2, mid - 9, w - aliasesX - 44, 19)
            actions[i].rect(w - 34, mid - 16, 32, 32)
            lines[i + 1].rect(0, y + step, w, 1)
        }
        let searchY = min(team.bounds.height - 62, 27 + step * n + 34)
        findLabel.rect(-2, searchY, w / 2, 18)
        note.rect(w - 221, searchY, 221, 18)
        lookup.rect(0, searchY + 23, w * 0.35, 32)
        match.rect(w * 0.39, searchY + 30, w * 0.61, 20)
        v.restore.rect(0, area - 103, 180, 32)
        if let position = editing {
            v.slots[position].rect(0, 0, w, area - 120)
            v.apply.rect(w - 202, area - 110, 202, 38)
            cancel.rect(x + w - 314, height - 110, 100, 38)
        }
        let half = floor((w - 24) / 2)
        keyProvider.rect(-2, 0, half, 19)
        keyRegion.rect(half + 22, 0, half, 19)
        v.column.rect(0, 24, half, area - 92)
        v.right.rect(half + 24, 24, half, area - 92)
        v.provider.rect(0, 0, v.addService.isHidden ? half : half - 122, 32)
        v.addService.rect(half - 112, 0, 112, 32)
        v.region.rect(half + 24, 24, half, 32)
        v.credentialHeading.rect(-2, 52, half, 22)
        v.catalogHeading.rect(-2, 52, half, 22)
        v.secret.rect(0, 80, half, 32)
        v.list.rect(0, 80, half, 32)
        v.keyStatus.rect(0, 121, half, 20)
        v.catalogInfo.rect(0, 121, half, 51)
        v.providerIntro.rect(0, 148, half, 68)
        v.workspace.rect(0, 222, half, 32)
        let actionY: CGFloat = v.workspace.isHidden ? 222 : 266
        v.saveKey.rect(0, actionY, v.keyActions.isHidden ? half : half - 122, 38)
        v.keyActions.rect(half - 112, actionY, 112, 38)
        v.discover.rect(0, 178, half, 32)
        for (i, b) in v.use.enumerated() { b.rect(0, 222 + CGFloat(i) * 40, half, 32) }

        v.accountHeading.rect(-2, 0, w, 22)
        v.chosen.rect(0, 30, half, 32)
        v.activate.rect(half + 24, 30, 196, 32)
        v.current.rect(0, 72, w, 22)
        v.addTitle.rect(-2, 124, w, 22)
        v.notice.rect(-1, 154, w, 56)
        v.loginName.rect(0, 221, half, 32)
        v.login.rect(half + 24, 218, 196, 38)
        v.deviceLogin.rect(0, 271, w, 76)

        graph.rect(x, 56, w, height - 56)
        periodTitle.rect(w - 198, 0, 196, 18)
        period.rect(w - 196, 24, 196, 32)
        plot.rect(0, section - 56, w, area - 194)
        for (i, b) in switches.enumerated() {
            let py = graph.bounds.height - 180 + CGFloat(i) * 38
            switchLabels[i].rect(0, py + 4, w - 60, 20)
            b.rect(w - 44, py, 42, 28)
        }
        defaults.rect(0, graph.bounds.height - 52, 130, 32)
        graphCaption.alignment = .right
        graphCaption.rect(144, graph.bounds.height - 45, w - 144, 23)
    }
    func layoutEditor(_ s: Slot) {
        let w = s.bounds.width
        let half = floor((w - 24) / 2)
        s.heading.rect(-2, 0, half, 24)
        s.enabled.rect(w - 132, 0, 132, 28)
        s.provider.rect(0, 34, half, 32)
        s.transport.rect(half + 24, 34, half, 32)
        let step = min(72, floor((s.bounds.height - 70) / 4))
        let second = half + 24
        for (i, pair) in [(s.aliasLabel, s.shortLabel), (s.modelLabel, s.regionLabel)].enumerated() {
            let y = 73 + CGFloat(i) * step
            pair.0.rect(-2, y, half, 18)
            pair.1.rect(second - 2, y, half, 18)
        }
        s.alias.rect(0, 92, half, 32)
        s.shortNames.rect(second, 92, half, 32)
        s.model.rect(0, 92 + step, half, 32)
        s.region.rect(second, 92 + step, half, 32)
        s.thinkingLabel.rect(-2, 73 + 2 * step, half, 18)
        s.thinking.rect(0, 92 + 2 * step, half, 32)
        s.workspace.rect(second, 92 + 2 * step, half, 32)
        let hintY = 132 + 2 * step
        s.hint.rect(0, hintY, w, max(32, s.bounds.height - hintY))
    }
}
