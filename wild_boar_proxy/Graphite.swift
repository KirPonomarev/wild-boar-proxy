// SPDX-FileCopyrightText: 2026 Kirill Ponomarev
// SPDX-License-Identifier: AGPL-3.0-or-later
import AppKit
import CoreText

// The launcher and the sandboxed settings helper each own their assets.
enum Graphite {
    static let directory: URL = {
        let root = Bundle.main.resourceURL ?? Bundle.main.bundleURL
        let outer = root.appendingPathComponent("app/wild_boar_proxy/Graphite")
        if Bundle.main.bundleIdentifier == "com.kirponomarev.wildboarproxy.workflow" { return outer }
        return root.appendingPathComponent("Graphite")
    }()
    static func color(_ rgb: Int) -> NSColor {
        NSColor(
            srgbRed: CGFloat(rgb >> 16) / 255, green: CGFloat(rgb >> 8 & 255) / 255,
            blue: CGFloat(rgb & 255) / 255, alpha: 1)
    }
    static let back = color(0x202125), ink = color(0xbfc3cd), small = color(0x989da9)
    static let line = color(0x38393e), field = color(0x2b2c31), rule = color(0x52535a)
    static let text = color(0xb1b5c0), numbers = color(0xb6bac5), labelColor = color(0x9da1ad)
    static let button = color(0x393b42), bright = color(0xdadce2)
    static let selected = color(0x48494f), alert = color(0xf09883)
    static let logo = NSImage(contentsOf: directory.appendingPathComponent("Boar.png"))
    private static let registered: Void = {
        for name in ["Extended", "ExtendedMedium"] {
            let path = directory.appendingPathComponent(name + ".ttf")
            CTFontManagerRegisterFontsForURL(path as CFURL, .process, nil)
        }
    }()
    static func mono(_ size: CGFloat, medium: Bool = false) -> NSFont {
        _ = registered
        return NSFont(name: medium ? "Iosevka-Term-Medium-Extended" : "Iosevka-Term-Extended", size: size)
            ?? .monospacedSystemFont(ofSize: size * 0.87, weight: medium ? .medium : .regular)
    }
    static func heading(_ value: String) -> NSTextField {
        let v = label(value, 19, .medium, ink)
        v.font = mono(19, medium: true)
        return v
    }
    static func micro(_ value: String, _ size: CGFloat = 11.5) -> NSTextField {
        let v = label("")
        v.attributedStringValue = NSAttributedString(
            string: value.uppercased(),
            attributes: [
                .font: mono(size, medium: true), .kern: size * 0.085, .foregroundColor: labelColor,
            ])
        return v
    }
    static func panel(_ r: NSRect, _ bg: NSColor, bottom: NSColor? = nil, radius: CGFloat = 8,
                      pressed: Bool = false) {
        let path = NSBezierPath(roundedRect: r, xRadius: radius, yRadius: radius)
        NSGraphicsContext.saveGraphicsState()
        path.addClip()
        if let bottom, let shading = NSGradient(starting: bg, ending: bottom) {
            shading.draw(in: r, angle: NSGraphicsContext.current?.isFlipped == true ? 90 : -90)
            NSColor.white.withAlphaComponent(0.08).setFill()
            NSRect(x: r.minX, y: NSGraphicsContext.current?.isFlipped == true ? r.minY : r.maxY - 0.5,
                   width: r.width, height: 0.5).fill()
        } else {
            bg.setFill()
            path.fill()
        }
        if pressed {
            NSColor.white.withAlphaComponent(0.09).setFill()
            path.fill()
        }
        NSColor.white.withAlphaComponent(bottom == nil ? 0.055 : 0.085).setStroke()
        path.lineWidth = 1
        path.stroke()
        NSGraphicsContext.restoreGraphicsState()
    }
    static func word(_ string: String, in box: NSRect, font: NSFont, ink: NSColor, align: NSTextAlignment = .left)
    {
        let style = NSMutableParagraphStyle()
        style.alignment = align
        style.lineBreakMode = .byTruncatingTail
        let a = NSAttributedString(
            string: string, attributes: [.font: font, .foregroundColor: ink, .paragraphStyle: style])
        let h = ceil(a.size().height)
        a.draw(in: NSRect(x: box.minX, y: (box.midY - h / 2).rounded(), width: max(0, box.width), height: h))
    }
    static func symbol(_ name: String, in r: NSRect, ink: NSColor) {
        guard
            let image = NSImage(systemSymbolName: name, accessibilityDescription: nil)?
                .withSymbolConfiguration(.init(pointSize: r.height * 0.82, weight: .regular))
        else { return }
        let scale = min(r.width / image.size.width, r.height / image.size.height)
        let size = NSSize(width: scale * image.size.width, height: scale * image.size.height)
        let icon = NSImage(size: image.size, flipped: false) { rect in
            image.draw(in: rect)
            ink.setFill()
            rect.fill(using: .sourceAtop)
            return true
        }
        icon.draw(
            in: NSRect(
                x: r.midX - size.width / 2, y: r.midY - size.height / 2, width: size.width, height: size.height),
            from: .zero, operation: .sourceOver, fraction: 1, respectFlipped: true, hints: nil)
    }
    static func windowSize() -> NSSize {
        let box = NSScreen.main?.visibleFrame.size ?? NSSize(width: 1444, height: 850)
        return NSSize(width: min(1180, box.width - 36), height: min(620, box.height - 42))
    }
}

final class Wordmark: Surface {
    let image = NSImageView()
    let words = ["WILD", "BOAR", "PROXY"].map { label($0) }
    override init(frame: NSRect) {
        super.init(frame: frame)
        image.image = Graphite.logo
        image.imageScaling = .scaleProportionallyUpOrDown
        image.setAccessibilityElement(false)
        add(image)
        words.forEach {
            $0.maximumNumberOfLines = 1
            $0.lineBreakMode = .byClipping
            addSubview($0)
        }
    }
    required init?(coder: NSCoder) { fatalError() }
    override func layout() {
        super.layout()
        let k = min(1, min(bounds.width / 162, bounds.height / 69))
        image.rect(-16 * k, -16 * k, 102 * k, 102 * k)
        for (i, word) in words.enumerated() {
            word.attributedStringValue = NSAttributedString(
                string: ["WILD", "BOAR", "PROXY"][i],
                attributes: [
                    .font: Graphite.mono(18 * k, medium: true), .kern: 2.45 * k,
                    .foregroundColor: Graphite.color([0xbec4d0, 0xb2b9c8, 0xa6aebf][i]),
                ])
            word.rect(82 * k, (4 + CGFloat(i) * 19.35) * k, 80 * k, 25 * k)
        }
    }
}

enum GraphiteStyle { case plain, field, action, tab, small, recheck }
extension Click {
    func style(_ type: GraphiteStyle, _ symbol: String = "", size: CGFloat? = nil) {
        graphic = type
        glyph = symbol
        let standard: CGFloat = (type == .action || type == .tab) ? 14 : (type == .field ? 13 : 12.5)
        font = .systemFont(ofSize: size ?? standard, weight: type == .action || type == .recheck ? .medium : .regular)
        isBordered = false
        bezelStyle = .regularSquare
        focusRingType = .exterior
        imagePosition = .noImage
        needsDisplay = true
    }
    func paint(_ type: GraphiteStyle) {
        let active = isEnabled && isHighlighted
        var ink = highlightedRow ? Graphite.bright : Graphite.text
        switch type {
        case .action:
            ink = Graphite.color(0xc3c6ce)
            Graphite.panel(bounds, Graphite.color(0x3c3e45), bottom: Graphite.color(0x383a41), radius: 12, pressed: active)
        case .field:
            ink = Graphite.color(0xc4c7d0)
            Graphite.panel(bounds, Graphite.color(0x34353b), bottom: Graphite.color(0x303137), radius: 9, pressed: active)
        case .small:
            ink = Graphite.ink
            Graphite.panel(bounds, .white.withAlphaComponent(0.055), radius: bounds.height / 2, pressed: active)
        case .recheck:
            ink = Graphite.color(0xc9cdd5)
            Graphite.panel(bounds, Graphite.color(0x3b3c42), bottom: Graphite.color(0x36373d),
                           radius: bounds.height / 2, pressed: active)
        case .plain, .tab:
            if highlightedRow || active { Graphite.panel(bounds, active ? Graphite.button : Graphite.selected) }
        }
        if !isEnabled { ink = type == .action ? Graphite.color(0xacafba) : Graphite.small }
        let profile = type == .field && glyph == "person.crop.circle"
        let f = font ?? .systemFont(ofSize: 13)
        let titleWidth = ceil((title as NSString).size(withAttributes: [.font: f]).width)
        let side: CGFloat = profile ? 16 : (type == .small && !title.isEmpty || type == .recheck ? 13 : 15)
        let gap: CGFloat = glyph.isEmpty || title.isEmpty ? 0 : (type == .action || profile ? 8 : 6)
        let prefix: CGFloat = glyph.isEmpty ? 0 : side + gap
        let left: CGFloat = profile ? 12 : (type == .tab ? 16 : max(2, (bounds.width - titleWidth - prefix) / 2))
        if !glyph.isEmpty {
            let iconX = type == .recheck ? bounds.width - left - side : left
            Graphite.symbol(
                glyph, in: NSRect(x: iconX, y: bounds.midY - side / 2, width: side, height: side),
                ink: profile ? Graphite.text : ink)
        }
        let x = type == .recheck ? left : left + prefix
        let end: CGFloat = profile || (type == .tab && highlightedRow) ? 29 : (type == .recheck ? prefix : 3)
        Graphite.word(
            title, in: NSRect(x: x, y: 0, width: bounds.width - x - end, height: bounds.height), font: f, ink: ink)
        if profile {
            Graphite.symbol("chevron.up.chevron.down",
                            in: NSRect(x: bounds.width - 23, y: bounds.midY - 7.5, width: 12, height: 15),
                            ink: Graphite.text)
        } else if type == .tab && highlightedRow {
            Graphite.symbol(
                "chevron.right", in: NSRect(x: bounds.width - 26, y: bounds.midY - 6, width: 12, height: 12),
                ink: ink)
        }
    }
}

final class GraphiteSelect: NSPopUpButton {
    var graphite = false
    override func draw(_ dirtyRect: NSRect) {
        guard graphite else {
            super.draw(dirtyRect)
            return
        }
        Graphite.panel(bounds, Graphite.color(0x34353b), bottom: Graphite.color(0x303137), radius: 9,
                       pressed: isHighlighted)
        let c = isEnabled ? Graphite.color(0xc4c7d0) : Graphite.labelColor
        let inset = min(12, bounds.width * 0.07)
        Graphite.word(
            titleOfSelectedItem ?? "",
            in: NSRect(x: inset, y: 0, width: bounds.width - inset - 28, height: bounds.height),
            font: .systemFont(ofSize: 13), ink: c)
        Graphite.symbol(
            "chevron.up.chevron.down", in: NSRect(x: bounds.width - 23, y: bounds.midY - 7.5, width: 12, height: 15),
            ink: c)
    }
}
extension NSPopUpButton {
    func graphiteStyle() {
        (self as? GraphiteSelect)?.graphite = true
        isBordered = false
        bezelStyle = .regularSquare
        focusRingType = .exterior
    }
}

final class GraphiteSegments: NSSegmentedControl {
    override func layout() {
        super.layout()
        guard segmentCount > 0 else { return }
        let width = floor((bounds.width - 2) / CGFloat(segmentCount)) - 2
        for i in 0..<segmentCount where self.width(forSegment: i) != width && width > 0 {
            setWidth(width, forSegment: i)
        }
    }
    override func draw(_ dirtyRect: NSRect) {
        guard segmentCount > 0 else { return }
        Graphite.panel(bounds, .white.withAlphaComponent(0.047), radius: 10)
        let width = (bounds.width - 2) / CGFloat(segmentCount)
        for i in 0..<segmentCount {
            let rect = NSRect(x: 2 + width * CGFloat(i), y: 2, width: width - 2, height: bounds.height - 4)
            let active = selectedSegment == i
            if active { Graphite.panel(rect, Graphite.color(0x505159), bottom: Graphite.selected) }
            let f =
                segmentCount == 4
                ? Graphite.mono(13, medium: active)
                : NSFont.systemFont(ofSize: width < 110 ? 12 : 13, weight: active ? .medium : .regular)
            Graphite.word(
                label(forSegment: i) ?? "", in: rect, font: f,
                ink: !isEnabled ? Graphite.small : (active ? Graphite.bright : Graphite.text), align: .center)
        }
    }
}

// This fixture is never a health signal. It is not fed into launch checks or diagnostics.
struct GraphOptions: Equatable {
    static let periods = [6, 12, 24, 48]
    var period = 3
    var grid = true, markers = true, mean = true
    init(_ bits: Int = 31) {
        period = bits & 3
        grid = bits & 4 != 0
        markers = bits & 8 != 0
        mean = bits & 16 != 0
    }
    var bits: Int { period | (grid ? 4 : 0) | (markers ? 8 : 0) | (mean ? 16 : 0) }
    var hours: Int { Self.periods[period] }
}

final class Spectrum: Surface {
    struct Sample: Decodable {
        let ms, state, hits: Int
        init(from decoder: Decoder) throws {
            var c = try decoder.unkeyedContainer()
            ms = try c.decode(Int.self)
            state = try c.decode(Int.self)
            hits = try c.decode(Int.self)
        }
    }
    static let series: [Sample] = {
        guard let file = try? Data(contentsOf: Graphite.directory.appendingPathComponent("Example.json")),
            let list = try? JSONDecoder().decode([Sample].self, from: file), list.count == 192
        else { return [] }
        return list
    }()
    static let colors = [0x61c8a9, 0x61c8a9, 0xe6ae55, 0xff876c].map(Graphite.color)
    static let categories = ["В норме", "В норме", "Повтор", "Ошибка"]
    var options = GraphOptions() { didSet { if options != oldValue { reset() } } }
    var samples: ArraySlice<Sample> { Self.series.suffix(options.hours * 4) }
    var total: Int { samples.reduce(0) { $0 + $1.hits } }
    var errors: Int { samples.filter { $0.state == 3 }.count }
    var avg: Int { Int((Double(samples.reduce(0) { $0 + $1.hits * $1.ms }) / Double(max(1, total))).rounded()) }
    var values: [String] {
        guard total > 0 else { return ["—", "—", "—"] }
        let count = total >= 1000 ? "\(total/1000) " + String(format: "%03d", total % 1000) : "\(total)"
        let ratio = String(format: "%.1f", 100 - Double(errors) * 100 / Double(total)).replacingOccurrences(
            of: ".", with: ",")
        return [count, ratio, String(avg)]
    }
    var selected: Int?
    var pinned = false
    var hover: ((String) -> Void)?
    private var tracking: NSTrackingArea?
    func reset() {
        pinned = false
        selected = nil
        setAccessibilityValue(nil)
        hover?("")
        needsDisplay = true
    }
    override func updateTrackingAreas() {
        super.updateTrackingAreas()
        if let old = tracking { removeTrackingArea(old) }
        let area = NSTrackingArea(
            rect: .zero, options: [.activeInKeyWindow, .mouseMoved, .mouseEnteredAndExited, .inVisibleRect],
            owner: self, userInfo: nil)
        addTrackingArea(area)
        tracking = area
    }
    var plot: NSRect { NSRect(x: 44, y: 24, width: max(1, bounds.width - 50), height: max(1, bounds.height - 62)) }
    override var acceptsFirstResponder: Bool { true }
    func select(_ index: Int) {
        guard index >= 0 && index < samples.count else {
            reset()
            return
        }
        let point = samples[samples.startIndex + index]
        let delta = 15 * (samples.count - 1 - index)
        let time = delta == 0 ? "Сейчас" : String(format: "−%d ч %02d мин", delta / 60, delta % 60)
        let text = "\(time)   ·   \(point.ms) мс   ·   " + Self.categories[point.state]
        selected = index
        setAccessibilityValue(text)
        hover?(text)
        needsDisplay = true
    }
    override func mouseMoved(with event: NSEvent) {
        guard !pinned else { return }
        let p = convert(event.locationInWindow, from: nil)
        if plot.contains(p) {
            select(Int((p.x - plot.minX) * CGFloat(samples.count) / plot.width))
        } else {
            reset()
        }
    }
    override func mouseExited(with event: NSEvent) { if !pinned { reset() } }
    override func mouseDown(with event: NSEvent) {
        window?.makeFirstResponder(self)
        let old = pinned ? selected : nil
        pinned = false
        mouseMoved(with: event)
        pinned = selected != nil && selected != old
    }
    override func keyDown(with event: NSEvent) {
        switch event.keyCode {
        case 123: select(max(0, (selected ?? samples.count) - 1))
        case 124: select(min(samples.count - 1, (selected ?? -1) + 1))
        case 53:
            reset()
            return
        default:
            super.keyDown(with: event)
            return
        }
        pinned = true
    }
    override func draw(_ dirty: NSRect) {
        guard !samples.isEmpty else {
            Graphite.word(
                "Нет данных для примера", in: bounds, font: Graphite.mono(14), ink: Graphite.small, align: .center)
            return
        }
        let box = plot
        let list = Array(samples)
        let dx = box.width / CGFloat(list.count)
        let high = list.map(\.ms).max() ?? 800
        let tick = high > 540 ? 200 : (high > 320 ? 150 : 100)
        let top = max(tick, Int(ceil(Double(high) / Double(tick) + 0.055)) * tick)
        let font = Graphite.mono(11.5)
        func y(_ n: Int) -> CGFloat { box.maxY - box.height * CGFloat(n) / CGFloat(top) }
        func x(_ i: Int) -> CGFloat { box.minX + (CGFloat(i) + 0.5) * dx }
        func line(_ a: CGFloat, _ b: CGFloat, _ c: CGFloat, _ d: CGFloat, _ color: NSColor, _ dash: Bool = false) {
            color.setStroke()
            let path = NSBezierPath()
            path.move(to: .init(x: a, y: b))
            path.line(to: .init(x: c, y: d))
            if dash { path.setLineDash([4, 4], count: 2, phase: 0) }
            path.stroke()
        }
        for n in stride(from: 0, through: top, by: tick) {
            let py = y(n)
            if options.grid { line(box.minX, py, box.maxX, py, Graphite.line) }
            Graphite.word(
                String(n), in: NSRect(x: 0, y: py - 11, width: 27, height: 22), font: font, ink: Graphite.small,
                align: .right)
        }
        for i in 0...4 {
            let px = box.minX + box.width * CGFloat(i) / 4
            if options.grid {
                line(px, box.minY, px, box.maxY, Graphite.line, true)
                for n in stride(from: 0, through: top, by: tick) {
                    line(px - 2.5, y(n), px + 2.5, y(n), Graphite.small)
                    line(px, y(n) - 2.5, px, y(n) + 2.5, Graphite.small)
                }
            }
            let t = options.hours * (4 - i) * 15
            let time = i == 4 ? "Сейчас" : "−\(t/60)" + (t % 60 == 0 ? "" : ",5") + " ч"
            Graphite.word(
                time,
                in: NSRect(x: px - (i == 4 ? 72 : (i == 0 ? 0 : 36)), y: box.maxY + 17, width: 72, height: 22),
                font: font, ink: Graphite.small, align: i == 4 ? .right : (i == 0 ? .left : .center))
        }
        if options.grid {
            for i in 0...options.hours {
                let px = box.minX + box.width * CGFloat(i) / CGFloat(options.hours)
                line(px, box.maxY, px, box.maxY + (i % 12 == 0 ? 8 : 4), Graphite.line)
            }
        }
        let width = min(10, dx * 0.585)
        for (i, p) in list.enumerated() {
            Self.colors[p.state].setFill()
            NSRect(x: x(i) - width / 2, y: y(p.ms), width: width, height: box.maxY - y(p.ms)).fill()
        }
        if options.mean {
            let py = y(avg)
            line(box.minX, py, box.maxX, py, Graphite.text.withAlphaComponent(0.85), true)
            let rect = NSRect(x: box.minX + 2, y: py - 22, width: 54, height: 20)
            Graphite.back.withAlphaComponent(0.92).setFill()
            rect.fill()
            Graphite.word("μ = \(avg)", in: rect, font: font, ink: Graphite.text, align: .center)
        }
        if options.markers {
            var peaks = [CGFloat]()
            for i in list.indices.sorted(by: { list[$0].ms > list[$1].ms }) where peaks.count < 3 {
                let px = x(i)
                let py = y(list[i].ms)
                guard i > 0, i < list.count - 1, list[i].ms >= list[i - 1].ms, list[i].ms >= list[i + 1].ms,
                    !peaks.contains(where: { abs($0 - px) < max(64, box.width / 10) })
                else { continue }
                peaks.append(px)
                let ink = Self.colors[list[i].state]
                line(px, py - 19, px, py - 5, ink.withAlphaComponent(0.65))
                ink.setFill()
                NSBezierPath(ovalIn: NSRect(x: px - 2.5, y: py - 6.5, width: 5, height: 5)).fill()
                Graphite.word(
                    String(list[i].ms),
                    in: NSRect(x: min(bounds.width - 42, px - 21), y: max(0, py - 38), width: 42, height: 20),
                    font: font, ink: ink, align: .center)
            }
        }
        if let i = selected, list.indices.contains(i) {
            line(x(i), box.minY, x(i), box.maxY, Graphite.ink)
        }
    }
}
