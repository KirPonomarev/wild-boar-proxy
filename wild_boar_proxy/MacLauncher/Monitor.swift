// SPDX-FileCopyrightText: 2026 Kirill Ponomarev
// SPDX-License-Identifier: AGPL-3.0-or-later
import AppKit

final class Monitor: Surface {
    let title = Graphite.heading("Состояние прокси")
    let state = label("", 14, .medium, Graphite.text)
    let stamp = label("", 14)
    let example = label("Демоданные", 13, .medium, Graphite.numbers)
    let refresh = Click("Обновить", "start-refresh")
    let periodTitle = Graphite.micro("Период")
    let periods = GraphiteSegments(
        labels: ["6 ч", "12 ч", "24 ч", "48 ч"], trackingMode: .selectOne, target: nil, action: nil)
    let labels = ["Запросов", "Успешных", "Средний отклик"].map { Graphite.micro($0) }
    let metrics = (0..<3).map { _ in label("") }
    let legend = label("")
    let plot = Spectrum()
    let caption = label("Время ответа, мс", 16, .semibold, Graphite.text)
    let detail = label("", 14, .regular, Graphite.small)
    let expand = Click("", "graph-expand")
    let diagnostics = Click("Диагностика ↗", "graph-details")
    var optionsChanged: () -> Void = {}
    override init(frame: NSRect) {
        super.init(frame: frame)
        add(
            title, state, stamp, example, refresh, periodTitle, periods, caption, legend, expand, plot, detail,
            diagnostics)
        for i in labels.indices { add(labels[i], metrics[i]) }
        stamp.font = Graphite.mono(14)
        stamp.textColor = Graphite.small
        example.font = Graphite.mono(13)
        example.toolTip = "Все числа и столбцы приведены для примера. Проверка запуска WBP выполняется отдельно."
        example.alignment = .right
        periods.identify("graph-period")
        periods.setAccessibilityLabel("Период примера")
        periods.target = self
        periods.action = #selector(periodChanged)
        periods.segmentDistribution = .fillEqually
        plot.setAccessibilityElement(true)
        plot.setAccessibilityLabel("Пример графика времени ответа, мс")
        plot.identify("graph-spectrum")
        plot.hover = { [weak self] value in self?.hint(value) }
        detail.font = Graphite.mono(14)
        refresh.style(.small, "arrow.clockwise")
        diagnostics.style(.plain, "waveform.path")
        expand.style(.small, "viewfinder")
        expand.setAccessibilityLabel("Развернуть график")
        expand.toolTip = "Развернуть график"
        let key = NSMutableAttributedString()
        for (prefix, name, color) in [
            ("✓ ", "В норме", Graphite.text), ("     ■  ", "Повтор", Spectrum.colors[2]),
            ("     ■  ", "Ошибка", Spectrum.colors[3]),
        ] {
            key.append(
                .init(string: prefix, attributes: [.foregroundColor: color, .font: NSFont.systemFont(ofSize: 13)]))
            key.append(
                .init(
                    string: name,
                    attributes: [.foregroundColor: Graphite.text, .font: NSFont.systemFont(ofSize: 14)]))
        }
        legend.attributedStringValue = key
        legend.alignment = .right
        apply(GraphOptions())
    }
    required init?(coder: NSCoder) { fatalError() }
    func hint(_ value: String) {
        detail.stringValue = value.isEmpty ? "1 столбец = 15 мин    ┄ μ — среднее" : value
    }
    @objc func periodChanged() {
        var opt = plot.options
        opt.period = periods.selectedSegment
        apply(opt)
        optionsChanged()
    }
    func apply(_ opt: GraphOptions) {
        plot.options = opt
        periods.selectedSegment = opt.period
        periods.needsDisplay = true
        let v = plot.values
        for (i, m) in metrics.enumerated() {
            let str = NSMutableAttributedString(
                string: v[i],
                attributes: [
                    .font: Graphite.mono(25, medium: true), .foregroundColor: Graphite.numbers,
                ])
            str.append(
                NSAttributedString(
                    string: ["", " %", " мс"][i],
                    attributes: [.font: Graphite.mono(15), .foregroundColor: Graphite.labelColor]))
            m.attributedStringValue = str
        }
        hint("")
    }
    func position(_ x: CGFloat, _ w: CGFloat, _ h: CGFloat, _ top: CGFloat, _ section: CGFloat, _ isFull: Bool) {
        rect(x, 0, w, h)
        let narrow = w < 590
        example.rect(w - 335, 17, 151, 28)
        title.rect(-2, top, w - 216, 31)
        let sw = min(state.intrinsicContentSize.width + 7, 146)
        state.rect(-1, top + 42, sw, 22)
        stamp.isHidden = w - min(238, w * 0.398) < sw + 177
        stamp.rect(sw + 8, top + 42, 55, 22)
        refresh.rect(sw + (stamp.isHidden ? 4 : 63), top + 36, 104, 30)
        let pw = min(238, w * 0.398)
        periodTitle.rect(w - pw - 2, top, pw, 18)
        periods.rect(w - pw, top + 26, pw, 41)
        let mx = [0, (w - 130) * 0.49, w - 149]
        for (i, m) in metrics.enumerated() {
            labels[i].rect(mx[i] - 2, section, 151, 18)
            m.rect(mx[i] - 2, section + 37, 140, 36)
        }
        let chart = h * 0.444
        caption.rect(-2, chart - 13, w - 262, 27)
        legend.rect(w - 314, chart - 12, 267, 24)
        expand.rect(w - 32, chart - 16, 32, 32)
        expand.glyph = isFull ? "arrow.down.right.and.arrow.up.left" : "viewfinder"
        expand.needsDisplay = true
        expand.toolTip = isFull ? "Вернуться к пульту" : "Развернуть график"
        expand.setAccessibilityLabel(expand.toolTip)
        let y = chart + 26
        plot.rect(0, y, w, h - 114 - y)
        detail.font = Graphite.mono(narrow ? 12 : 14)
        detail.rect(-2, h - 55, w - 153, 24)
        diagnostics.rect(w - 144, h - 61, 149, 36)
    }
}
