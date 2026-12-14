// SPDX-FileCopyrightText: 2026 Kirill Ponomarev
// SPDX-License-Identifier: AGPL-3.0-or-later
import AppKit

// The WBP settings window reuses the native controls and all their original
// validation, confirmation and secure delivery paths. The chat editor is independent.
final class SettingsPanel: NSObject, NSTextFieldDelegate {
    unowned let host: Settings
    let brand = Wordmark()
    let menuTitle = Graphite.micro("Настройки")
    let subtitle = label("", 14, .regular, Graphite.small)
    let profile = Click("", "profile-summary")
    let graphLink = Click("График", "settings-graph")
    let team = Surface()
    let columns = ["Участник", "Модель", "Имена в чате"].map { Graphite.micro($0) }
    let names = (0...3).map { _ in label("", 17, .medium, Graphite.ink) }
    let ids = (1...4).map { label("Агент \($0)", 13, .regular, Graphite.small) }
    let models = (0...3).map { _ in label("", 14, .regular, Graphite.text) }
    let routes = (0...3).map { _ in label("", 13, .regular, Graphite.small) }
    let aliases = (0...3).map { _ in label("", 14, .regular, Graphite.text) }
    let actions = (0...3).map { Click("", "participant-\($0)") }
    let lines = (0...4).map { _ in Surface() }
    let add = Click("Добавить участника", "add-participant")
    let cancel = Click("Отмена", "cancel-participant")
    let findLabel = Graphite.micro("Проверить имя")
    let lookup = entry("alias-preview", "@Дип")
    let match = label("", 14, .regular, Graphite.text)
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
        label($0, 15, .regular, Graphite.text)
    }
    let switches = (0...2).map { _ in NSSwitch() }
    let defaults = Click("Исходный вид", "graph-reset")
    let graphCaption = label("Демоданные", 13, .regular, Graphite.small)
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
        view.heading.font = Graphite.mono(22, medium: true)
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
                size: 15)
        }
        profile.style(.plain, "checkmark.shield")
        profile.bind { [weak self] in self?.host.show(2) }
        graphLink.bind { [weak self] in self?.host.show(3) }
        for b in [view.provider, view.region, view.chosen] { b.graphiteStyle() }
        for slot in view.slots {
            for b in [slot.provider, slot.region, slot.transport, slot.thinking] { b.graphiteStyle() }
            slot.aliasLabel.stringValue = "Имя и сокращения через запятую"
            slot.heading.textColor = Graphite.ink
            slot.heading.font = Graphite.mono(17, medium: true)
        }
        for field in [view.credentialHeading, view.accountHeading, view.catalogHeading, view.addTitle] {
            field.font = Graphite.mono(17, medium: true)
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
            guard let self, let i = self.host.slots.firstIndex(where: { !$0.active }) else { return }
            self.host.slots[i].enabled.state = .on
            self.edit(i)
        }
        team.add(findLabel, lookup, match, note)
        note.alignment = .right
        let inputs =
            [view.loginName, view.workspace, view.secret, lookup]
            + view.slots.flatMap { [$0.alias, $0.workspace] }
        for field in inputs {
            field.bezelStyle = .squareBezel
            field.isBezeled = false
            field.drawsBackground = false
            field.fill(Graphite.field, radius: 6, stroke: Graphite.rule)
            field.font = .systemFont(ofSize: 15)
            field.textColor = Graphite.text
            field.focusRingType = .exterior
        }
        for combo in [view.list] + view.slots.map({ $0.model }) {
            combo.controlSize = .large
            combo.font = .systemFont(ofSize: 14)
            combo.textColor = Graphite.text
        }
        lookup.delegate = self
        lookup.stringValue = "@Дип"
        lookup.setAccessibilityLabel("Проверить адресата в сохранённой команде")
        for field in columns { team.add(field) }
        for line in lines {
            line.fill(Graphite.line)
            team.add(line)
        }
        for i in 0...3 {
            ids[i].font = Graphite.mono(13)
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
        plot.hover = { [weak self] s in self?.graphCaption.stringValue = s.isEmpty ? "Демоданные" : s }
    }

    private func graphOptions(_ g: GraphOptions, notify: Bool) {
        period.selectedSegment = g.period
        period.needsDisplay = true
        for (i, b) in [g.grid, g.markers, g.mean].enumerated() { switches[i].state = b ? .on : .off }
        plot.options = g
        if notify { emit(["graph": g.bits]) }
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
        let q = lookup.stringValue.clean
        let key = (q.first == "@" ? String(q.dropFirst()) : q).lowercased()
            .split(whereSeparator: { $0.isWhitespace }).joined(separator: " ")
        let found = host.data.rows("addresses").filter { $0.strings("names").contains(key) }
        var result = key.isEmpty ? "Введите имя" : found.isEmpty ? "Имя не найдено" : "Несколько участников"
        if found.count == 1 {
            let alias = found[0].s("alias")
            let model =
                host.data.rows("slots").first(where: { $0.s("alias") == alias })?.s("model") ?? "Модель профиля"
            result = alias + "   →   " + (model.isEmpty ? "CLI" : model)
        }
        match.stringValue = "→     " + result
        match.toolTip = result
    }
    func edit(_ i: Int) {
        guard host.slots.indices.contains(i) else { return }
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
    func sync(_ ready: Bool) {
        let v = host
        let index = v.index
        let editor = editing != nil
        v.heading.stringValue = editor ? "Настройки участника" : links[index].title
        subtitle.stringValue =
            editor
            ? "Первое имя основное. Можно добавить до трёх сокращений."
            : [
                "Роли выбираются на пульте перед запуском.", "Подключения API и модели для команды.",
                "У каждого профиля свой вход и своя история.", "Время ответа в миллисекундах. Пример данных.",
            ][index]
        graph.isHidden = index != 3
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
        add.isEnabled = ready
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
            let provider = v.providers.first { $0.s("id") == row.s("provider") }?.s("label") ?? row.s("provider")
            let model = row.s("model").replacingOccurrences(of: "-", with: " ")
            let display =
                model.lowercased().hasPrefix(provider.lowercased() + " ")
                ? provider + " " + model.dropFirst(provider.count + 1).capitalized : row.s("model")
            models[i].stringValue = primary ? "Модель профиля" : cli ? provider : display
            routes[i].stringValue = primary ? profileName : cli ? "CLI" : "API · " + row.s("region")
            let extra = row.strings("nicknames")
            let fallback = ["deepseek": "Дип   Deep   Дипсик", "kimi": "Кими", "qwen": "Квен", "glm": "ГЛМ"]
            aliases[i].stringValue =
                primary
                ? "GPT   Кодекс   ГПТ"
                : extra.isEmpty ? fallback[row.s("provider")] ?? provider : extra.joined(separator: "   ")
            for item in [names[i], models[i], routes[i], aliases[i]] { item.toolTip = item.stringValue }
            actions[i].isEnabled = ready
        }
        checkName()
    }

    func arrange() {
        let v = host
        let width = v.bounds.width
        let height = v.bounds.height
        let side = round(width * 0.04)
        let top = round(height * 0.118)
        let section = round(height * 0.28)
        let x = round(width * 0.305)
        let w = width - side - x
        let nav = x - side - round(width * 0.05)
        let logoSize = min(192, round(width * 0.341) - min(179, round(width * 0.341) * 0.43) - 26)
        brand.rect(side, top + 33 - logoSize * 0.224, logoSize, logoSize * 0.448)
        menuTitle.rect(side - 2, section, nav, 19)
        for (i, b) in links.enumerated() {
            b.rect(side, section + 32 + CGFloat(i) * 60, nav, 47)
        }
        profile.rect(side - 4, height - 76, nav, 36)
        accountInfo.alignment = .center
        accountInfo.rect(side - 4, height - 40, nav, 18)
        v.heading.rect(x - 2, top, w - 234, 31)
        subtitle.rect(x - 2, top + 41, w - ((editing == nil && (v.index == 0 || v.index == 3)) ? 246 : 10), 32)
        v.back.rect(width - side - 117, 8, 121, 32)
        add.rect(width - side - 204, top + 7, 204, 47)
        let area = height - section
        for pane in v.panes { pane.rect(x, section, w, area) }
        v.status.rect(x, height - 69, w, 57)
        v.status.maximumNumberOfLines = 3
        v.status.font = .systemFont(ofSize: 13)
        team.rect(0, 0, w, area - 122)
        let n = CGFloat(min(4, 1 + v.data.rows("slots").count))
        let step = min(105, (team.bounds.height - 136) / n)
        let modelX = round(w * 0.297)
        let aliasesX = round(w * 0.612)
        let starts: [CGFloat] = [0, modelX, aliasesX]
        for (i, c) in columns.enumerated() { c.rect(starts[i] - 2, 0, w * 0.29, 20) }
        lines[0].rect(0, 36, w, 1)
        for i in 0...3 {
            let y = 36 + step * CGFloat(i)
            let mid = y + step / 2
            let tight = step < 66
            names[i].rect(14, mid - 22, modelX - 23, 24)
            ids[i].rect(14, mid + 4, modelX - 23, 20)
            models[i].rect(modelX - 2, mid - 21, aliasesX - modelX - 13, 21)
            routes[i].rect(modelX - 2, mid + 3, aliasesX - modelX - 13, 19)
            aliases[i].rect(aliasesX - 2, mid - 10, w - aliasesX - 50, 22)
            actions[i].rect(w - 42, mid - 19, 40, 38)
            lines[i + 1].rect(0, y + step, w, 1)
            names[i].font = .systemFont(ofSize: tight ? 15 : 17, weight: .medium)
        }
        let searchY = 36 + step * n + min((team.bounds.height - 36 - step * n - 74) * 0.5, 50)
        findLabel.rect(-2, searchY, w / 2, 18)
        note.rect(w - 221, searchY, 221, 18)
        lookup.rect(0, searchY + 29, w * 0.35, 34)
        match.rect(w * 0.39, searchY + 35, w * 0.61, 23)
        v.restore.rect(-5, area - 109, 208, 38)
        if let position = editing {
            v.slots[position].rect(0, 0, w, area - 125)
            v.apply.rect(w - 220, area - 115, 220, 43)
            cancel.rect(x + w - 345, height - 115, 112, 43)
        }
        let half = (w - 24) / 2
        let fieldHeight: CGFloat = min(47, area / 10)
        keyProvider.rect(-2, 0, half, 19)
        keyRegion.rect(half + 22, 0, half, 19)
        v.column.rect(0, 30, half, area - 98)
        v.right.rect(half + 24, 30, half, area - 98)
        v.provider.rect(0, 0, half, fieldHeight)
        v.region.rect(half + 24, 30, half, fieldHeight)
        let row: CGFloat = min(52, (area - 98 - fieldHeight - 178) / 3)
        let y = fieldHeight + 10
        v.credentialHeading.rect(-2, y, half, 26)
        v.catalogHeading.rect(-2, y, half, 26)
        v.secret.rect(0, y + 35, half, 31)
        v.list.rect(0, y + 35, half, 31)
        v.keyStatus.rect(0, y + 74, half, 20)
        v.catalogInfo.rect(0, y + 74, half, 45)
        v.providerIntro.rect(0, y + 100, half, 72)
        v.workspace.rect(0, y + 175, half, 30)
        v.saveKey.rect(0, y + 217, half, 38)
        v.discover.rect(0, y + 122, half, 37)
        for (i, b) in v.use.enumerated() { b.rect(0, y + 168 + CGFloat(i) * row, half, row - 5) }
        v.accountHeading.rect(-2, 0, w, 27)
        v.chosen.rect(0, 39, half, fieldHeight)
        v.activate.rect(half + 24, 39, 215, fieldHeight)
        v.current.rect(0, 96, w, 22)
        let loginY = min(176, area - 286)
        v.addTitle.rect(-2, loginY, w, 27)
        v.notice.rect(-1, loginY + 38, w, 56)
        v.loginName.rect(0, loginY + 100, half, 32)
        v.login.rect(half + 24, loginY + 96, 215, 40)
        v.deviceText.rect(0, loginY + 148, w, 75)
        graph.rect(x, top, w, height - top)
        let pw = min(238, (width - side - round(width * 0.45)) * 0.398)
        periodTitle.rect(w - pw - 2, 0, pw, 19)
        period.rect(w - pw, 26, pw, 41)
        let graphTop = section - top
        plot.rect(0, graphTop, w, area - 265)
        for (i, b) in switches.enumerated() {
            let py = graph.bounds.height - 255 + CGFloat(i) * 53
            switchLabels[i].rect(0, py, w - 60, 26)
            b.rect(w - 44, py, 42, 26)
        }
        defaults.rect(0, graph.bounds.height - 61, 135, 36)
        graphCaption.alignment = .right
        graphCaption.rect(w - 371, graph.bounds.height - 53, 370, 23)
    }
    func layoutEditor(_ s: Slot) {
        let w = s.bounds.width
        let half = (w - 24) / 2
        let step = min(84, (s.bounds.height - 78) / 3)
        s.heading.rect(-2, 0, half, 24)
        s.enabled.rect(w - 151, 0, 150, 24)
        s.provider.rect(0, 32, half, min(47, step - 24))
        s.transport.rect(half + 24, 32, half, min(47, step - 24))
        let y = step + 15
        s.aliasLabel.rect(-2, y, half, 18)
        s.modelLabel.rect(half + 22, y, half, 18)
        s.alias.rect(0, y + 22, half, 31)
        s.model.rect(half + 24, y + 22, half, 31)
        s.regionLabel.rect(-2, y + step, half, 18)
        s.thinkingLabel.rect(half + 22, y + step, half, 18)
        s.region.rect(0, y + step + 22, half, min(47, step - 28))
        s.thinking.rect(half + 24, y + step + 22, half, min(47, step - 28))
        s.workspace.rect(0, y + step * 2, half, 30)
        let offset: CGFloat = s.workspace.isHidden ? 0 : half + 24
        s.hint.rect(offset, y + step * 2, w - offset, 51)
    }
}
