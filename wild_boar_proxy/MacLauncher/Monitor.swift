// SPDX-FileCopyrightText: 2026 Kirill Ponomarev
// SPDX-License-Identifier: AGPL-3.0-or-later
import AppKit

final class Monitor: Surface {
    let title = Graphite.heading("Состояние прокси")
    let state = label("", 12.5, .medium, Graphite.text)
    let stamp = label("", 14)
    let activity = label("", 11.5, .medium, Graphite.small)
    let refresh = Click("Обновить", "start-refresh")
    let periodTitle = Graphite.micro("Период")
    let periods = GraphiteSegments(
        labels: ["6 ч", "12 ч", "24 ч", "48 ч"], trackingMode: .selectOne, target: nil, action: nil)
    let labels = ["Запросов", "Успешных", "Средний отклик"].map { Graphite.micro($0) }
    let metrics = (0..<3).map { _ in label("") }
    let legend = label("")
    let plot = Spectrum()
    let caption = label("Время ответа, мс", 14, .semibold, Graphite.numbers)
    let detail = label("", 12, .regular, Graphite.labelColor)
    let expand = Click("", "graph-expand")
    let diagnostics = Click("Диагностика ↗", "graph-details")
    var optionsChanged: () -> Void = {}
    override init(frame: NSRect) {
        super.init(frame: frame)
        add(
            title, state, stamp, activity, refresh, periodTitle, periods, caption, legend, expand, plot, detail,
            diagnostics)
        for i in labels.indices { add(labels[i], metrics[i]) }
        stamp.font = Graphite.mono(12)
        stamp.textColor = Graphite.small
        activity.font = Graphite.mono(11.5)
        activity.alignment = .right
        periods.identify("graph-period")
        periods.setAccessibilityLabel("Период графика")
        periods.target = self
        periods.action = #selector(periodChanged)
        periods.segmentDistribution = .fillEqually
        plot.setAccessibilityElement(true)
        plot.setAccessibilityLabel("Время ответа API")
        plot.identify("graph-spectrum")
        plot.hover = { [weak self] _ in self?.updateDetail() }
        detail.font = Graphite.mono(12)
        refresh.style(.small, "arrow.clockwise")
        diagnostics.style(.plain, "waveform.path")
        expand.style(.small, "viewfinder")
        expand.setAccessibilityLabel("Развернуть график")
        expand.toolTip = "Развернуть график"
        let key = NSMutableAttributedString()
        for (prefix, name, color) in [
            ("✓ ", "Успех", Graphite.text), ("     ■  ", "В работе", Spectrum.working),
            ("     ■  ", "Ошибка", Spectrum.failure),
        ] {
            key.append(
                .init(string: prefix, attributes: [.foregroundColor: color, .font: NSFont.systemFont(ofSize: 12)]))
            key.append(
                .init(
                    string: name,
                    attributes: [.foregroundColor: Graphite.text, .font: NSFont.systemFont(ofSize: 12)]))
        }
        legend.attributedStringValue = key
        legend.alignment = .right
        apply(GraphOptions())
    }
    required init?(coder: NSCoder) { fatalError() }
    private func updateDetail() {
        let text = plot.detailText
        if detail.stringValue != text {
            detail.stringValue = text
            detail.toolTip = text
        }
    }
    @objc func periodChanged() {
        var opt = plot.options
        opt.period = periods.selectedSegment
        apply(opt)
        optionsChanged()
    }
    func apply(_ opt: GraphOptions) {
        plot.options = opt
        if periods.selectedSegment != opt.period {
            periods.selectedSegment = opt.period
            periods.needsDisplay = true
        }
        updateMetrics()
        updateDetail()
    }
    func applyMetrics(_ data: Packet) {
        if plot.applyMetrics(data) { updateMetrics() }
    }
    func clearMetrics(loading: Bool = false) {
        plot.clearMetrics(loading: loading)
        updateMetrics()
    }
    private func updateMetrics() {
        if activity.stringValue != plot.statusText {
            activity.stringValue = plot.statusText
            activity.toolTip = plot.statusText
            activity.textColor = plot.active > 0 ? Spectrum.working : (plot.stale ? Graphite.alert : Graphite.small)
        }
        let title = "Время ответа, " + plot.unit
        if caption.stringValue != title { caption.stringValue = title }
        let v = plot.values
        for (i, m) in metrics.enumerated() {
            let suffix = v[i] == "—" ? "" : ["", " %", " " + plot.averageUnit][i]
            if m.stringValue == v[i] + suffix { continue }
            let str = NSMutableAttributedString(
                string: v[i],
                attributes: [
                    .font: Graphite.mono(23, medium: true), .foregroundColor: Graphite.numbers,
                ])
            str.append(
                NSAttributedString(
                    string: suffix,
                    attributes: [.font: Graphite.mono(14), .foregroundColor: Graphite.labelColor]))
            m.attributedStringValue = str
        }
    }
    func position(_ x: CGFloat, _ w: CGFloat, _ h: CGFloat, _ top: CGFloat, _ section: CGFloat, _ isFull: Bool) {
        rect(x, 0, w, h)
        activity.rect(0, 12, w - 142, 18)
        let pw = min(196, w * 0.398)
        title.rect(-2, top - 2, w - pw - 8, 26)
        periodTitle.rect(w - pw - 2, top, pw, 18)
        periods.rect(w - pw, top + 23, pw, 32)
        // Round up and leave room for the symbol font's advance and text cell insets.
        let sw = min(ceil(state.intrinsicContentSize.width) + 10, 138)
        state.rect(-2, top + 34, sw, 20)
        stamp.isHidden = stamp.stringValue.isEmpty || w - pw < sw + 180
        stamp.rect(sw + 8, top + 34, 48, 20)
        refresh.rect(sw + (stamp.isHidden ? 13 : 62), top + 28, 100, 28)
        let mx = [0, (w - 122) / 2, w - 122]
        for (i, m) in metrics.enumerated() {
            labels[i].rect(mx[i] - 2, section, 126, 18)
            m.rect(mx[i] - 2, section + 23, 126, 36)
        }
        let chart = round(h * 245.5 / 620)
        caption.rect(-2, chart - 9, w - 275, 22)
        legend.rect(w - 268, chart - 8, 226, 20)
        expand.rect(w - 28, chart - 14, 28, 28)
        expand.glyph = isFull ? "arrow.down.right.and.arrow.up.left" : "viewfinder"
        expand.needsDisplay = true
        expand.toolTip = isFull ? "Вернуться к пульту" : "Развернуть график"
        expand.setAccessibilityLabel(expand.toolTip)
        let y = chart + 23
        plot.rect(0, y, w, h - 72 - y)
        detail.font = Graphite.mono(w < 490 ? 11 : 12)
        detail.rect(-2, h - 46, w - 128, 22)
        diagnostics.rect(w - 118, h - 54, 121, 34)
    }
}
