// SPDX-FileCopyrightText: 2026 Kirill Ponomarev
// SPDX-License-Identifier: AGPL-3.0-or-later
import AppKit
import AuthenticationServices

typealias Packet = [String: Any]
extension Dictionary where Key == String, Value == Any {
    func s(_ key: String) -> String { self[key] as? String ?? "" }
    func b(_ key: String) -> Bool { self[key] as? Bool == true }
    func n(_ key: String) -> Int { self[key] as? Int ?? 0 }
    func p(_ key: String) -> Packet { self[key] as? Packet ?? [:] }
    func rows(_ key: String) -> [Packet] { self[key] as? [Packet] ?? [] }
    func strings(_ key: String) -> [String] { self[key] as? [String] ?? [] }
}
extension String {
    var clean: String { trimmingCharacters(in: .whitespacesAndNewlines) }
}
extension NSView {
    func rect(_ x: CGFloat, _ y: CGFloat, _ w: CGFloat, _ h: CGFloat) {
        frame = NSRect(x: x.rounded(), y: y.rounded(), width: max(w.rounded(), 0), height: max(h.rounded(), 0))
    }
    func add(_ views: NSView...) { for view in views { addSubview(view) } }
    func identify(_ name: String) { setAccessibilityIdentifier(name) }
    func fill(_ color: NSColor, radius: CGFloat = 0, stroke: NSColor? = nil) {
        wantsLayer = true
        layer?.backgroundColor = color.cgColor
        layer?.cornerRadius = radius
        layer?.cornerCurve = .continuous
        layer?.borderColor = stroke?.cgColor
        layer?.borderWidth = stroke == nil ? 0 : 1
    }
}
extension NSPopUpButton {
    func options(_ titles: [String], value: String? = nil) {
        let desired = value ?? titleOfSelectedItem ?? ""
        if itemTitles != titles {
            removeAllItems()
            for title in titles { menu?.addItem(withTitle: title, action: nil, keyEquivalent: "") }
        }
        if let index = titles.firstIndex(of: desired) { selectItem(at: index) }
        else if !titles.isEmpty { selectItem(at: 0) }
    }
}

let accent = NSColor(name: nil) { a in
    a.bestMatch(from: [.darkAqua, .aqua]) == .darkAqua
        ? NSColor(calibratedRed: 0.39, green: 0.83, blue: 0.72, alpha: 1)
        : NSColor(calibratedRed: 0.07, green: 0.40, blue: 0.32, alpha: 1)
}
let sidebarColor = NSColor(name: nil) { a in
    a.bestMatch(from: [.darkAqua, .aqua]) == .darkAqua ? NSColor(white: 0.145, alpha: 1)
        : NSColor(calibratedRed: 0.961, green: 0.967, blue: 0.965, alpha: 1)
}
let onAccent = NSColor(calibratedRed: 0.07, green: 0.39, blue: 0.31, alpha: 1)
class Surface: NSView {
    override var isFlipped: Bool { true }
    override func viewDidChangeEffectiveAppearance() {
        super.viewDidChangeEffectiveAppearance()
        needsLayout = true
    }
}
final class Click: NSButton {
    var graphic: GraphiteStyle? {
        didSet {
            if graphic != nil && usesAccent {
                usesAccent = false
                layer?.backgroundColor = nil
                alphaValue = 1
            }
        }
    }
    var glyph = ""
    override func draw(_ dirtyRect: NSRect) {
        if let style = graphic { paint(style) } else { super.draw(dirtyRect) }
    }
    var callback: () -> Void = {}
    var highlightedRow = false
    private var usesAccent = false
    override var isEnabled: Bool {
        didSet { if usesAccent { alphaValue = isEnabled ? 1 : 0.62 } }
    }
    init(_ title: String, _ id: String, symbol: String = "", flat: Bool = false, primary: Bool = false) {
        super.init(frame: .zero)
        self.title = title
        identify(id)
        font = .systemFont(ofSize: 13, weight: primary ? .semibold : .regular)
        bezelStyle = .rounded
        target = self
        action = #selector(pressed)
        if flat {
            isBordered = false
            bezelStyle = .regularSquare
            focusRingType = .exterior
            alignment = .left
            contentTintColor = .labelColor
        }
        if primary {
            // A rounded AppKit bezel becomes grey in an inactive window
            // even with a custom bezelColor. Keep white labels readable.
            usesAccent = true
            isBordered = false
            bezelStyle = .regularSquare
            fill(onAccent, radius: 9)
            contentTintColor = .white
            emphasize(title)
        }
        if !symbol.isEmpty {
            image = NSImage(systemSymbolName: symbol, accessibilityDescription: nil)
            imagePosition = title.isEmpty ? .imageOnly : .imageLeading
            imageScaling = .scaleProportionallyDown
        }
        if !title.isEmpty { setAccessibilityLabel(title) }
        cell?.lineBreakMode = .byTruncatingTail
    }
    required init?(coder: NSCoder) { fatalError() }
    @objc func pressed() { callback() }
    func emphasize(_ value: String) {
        attributedTitle = NSAttributedString(string: value, attributes: [
            .font: NSFont.systemFont(ofSize: 13, weight: .semibold),
            .foregroundColor: NSColor.white])
        setAccessibilityLabel(value)
    }
    func bind(_ action: @escaping () -> Void) { callback = action }
}
func label(_ title: String, _ size: CGFloat = 13, _ weight: NSFont.Weight = .regular,
           _ color: NSColor = .secondaryLabelColor) -> NSTextField {
    let v = NSTextField(labelWithString: title)
    v.font = .systemFont(ofSize: size, weight: weight)
    v.textColor = color
    v.lineBreakMode = .byTruncatingTail
    return v
}
func wrap(_ title: String, _ size: CGFloat = 13) -> NSTextField {
    let v = NSTextField(wrappingLabelWithString: title)
    v.font = .systemFont(ofSize: size)
    v.textColor = .secondaryLabelColor
    v.isSelectable = true
    return v
}

/// Presents the browser leg of device login. Only the Codex engine confirms sign-in.
final class DeviceLoginView: Surface, ASWebAuthenticationPresentationContextProviding {
    static let address = URL(string: "https://auth.openai.com/codex/device")!
    let link = Click(DeviceLoginView.address.absoluteString, "deviceLoginLink", flat: true)
    let code = NSTextField(labelWithString: "")
    let ordinaryBrowser = Click("Открыть в обычном браузере", "deviceLoginBrowser", flat: true)
    let copyLink = Click("Скопировать ссылку", "copyDeviceLoginLink", flat: true)
    private let alternatives = NSStackView()
    lazy var pasteboard = NSPasteboard.general
    private var browser: ASWebAuthenticationSession?
    var startSession: (ASWebAuthenticationSession) -> Bool = { $0.start() }
    var openInBrowser: (URL) -> Bool = { NSWorkspace.shared.open($0) }

    init() {
        super.init(frame: NSRect(x: 0, y: 0, width: 320, height: 74))
        identify("deviceLogin")
        code.font = .monospacedSystemFont(ofSize: 15, weight: .medium)
        code.isSelectable = true
        link.attributedTitle = NSAttributedString(string: Self.address.absoluteString, attributes: [
            .font: NSFont.systemFont(ofSize: 13), .foregroundColor: NSColor.linkColor,
            .underlineStyle: NSUnderlineStyle.single.rawValue])
        link.setAccessibilityRole(.link)
        link.setAccessibilityLabel("Войти на сайте OpenAI")
        link.toolTip = Self.address.absoluteString
        link.bind { [weak self] in self?.openPage() }
        ordinaryBrowser.toolTip = "Откроется браузер по умолчанию. Проверьте выбранный аккаунт OpenAI."
        ordinaryBrowser.bind { [weak self] in
            guard let self, !self.ordinaryBrowser.isHiddenOrHasHiddenAncestor else { return }
            if !self.openInBrowser(Self.address) { self.ordinaryBrowser.isHidden = true }
        }
        copyLink.toolTip = "Откройте скопированную ссылку в приватном окне браузера."
        copyLink.bind { [weak self] in self?.copyAddress() }
        let menu = NSMenu()
        menu.addItem(withTitle: "Скопировать ссылку", action: #selector(copyAddress), keyEquivalent: "").target = self
        link.menu = menu
        alternatives.orientation = .horizontal
        alternatives.spacing = 12
        alternatives.addArrangedSubview(ordinaryBrowser)
        alternatives.addArrangedSubview(copyLink)
        add(code, link, alternatives)
        clear()
    }
    required init?(coder: NSCoder) { fatalError() }

    deinit { browser?.cancel() }

    override func layout() {
        super.layout()
        code.rect(0, 0, bounds.width, 22)
        link.rect(0, 23, min(bounds.width, link.intrinsicContentSize.width + 6), 23)
        alternatives.rect(0, 47, min(bounds.width, alternatives.fittingSize.width), 23)
    }

    func display(_ packet: Packet) -> Bool {
        clear()
        let value = packet.s("code")
        guard packet.s("event") == "device", packet.s("url") == Self.address.absoluteString,
              value.range(of: #"\A[A-Z0-9-]{6,20}\z"#, options: .regularExpression) != nil else { return false }
        code.stringValue = "Код входа  " + value
        isHidden = false
        link.isEnabled = true
        return true
    }

    func clear() {
        let previous = browser
        browser = nil
        previous?.cancel()
        code.stringValue = ""
        isHidden = true
        link.isEnabled = false
        alternatives.isHidden = true
    }

    @objc private func copyAddress() {
        guard !isHiddenOrHasHiddenAncestor else { return }
        pasteboard.clearContents()
        pasteboard.setString(Self.address.absoluteString, forType: .string)
    }

    private func openPage() {
        guard window != nil, !isHiddenOrHasHiddenAncestor, link.isEnabled, browser == nil else { return }
        weak var attempt: ASWebAuthenticationSession?
        // The signed engine reports device-login completion independently of the browser.
        let session = ASWebAuthenticationSession(url: Self.address, callbackURLScheme: nil) { [weak self] _, _ in
            DispatchQueue.main.async {
                guard let self, let attempt, self.browser === attempt else { return }
                self.browser = nil
                self.link.isEnabled = true
                self.alternatives.isHidden = false
            }
        }
        attempt = session
        session.presentationContextProvider = self
        session.prefersEphemeralWebBrowserSession = true
        browser = session
        ordinaryBrowser.isHidden = false
        alternatives.isHidden = true
        link.isEnabled = false
        if !startSession(session) {
            browser = nil
            link.isEnabled = true
            alternatives.isHidden = false
        }
    }

    func presentationAnchor(for session: ASWebAuthenticationSession) -> ASPresentationAnchor {
        window ?? ASPresentationAnchor()
    }
}

func entry(_ id: String, _ placeholder: String, secure: Bool = false) -> NSTextField {
    let v: NSTextField = secure ? NSSecureTextField() : NSTextField()
    v.identify(id)
    v.placeholderString = placeholder
    v.setAccessibilityLabel(placeholder)
    v.font = .systemFont(ofSize: 14)
    v.bezelStyle = .roundedBezel
    v.isBezeled = true
    v.cell?.isScrollable = true
    return v
}
func popup(_ id: String, _ title: String) -> NSPopUpButton {
    let p = GraphiteSelect(frame: .zero, pullsDown: false)
    p.setAccessibilityIdentifier(id)
    p.setAccessibilityLabel(title)
    p.font = .systemFont(ofSize: 13)
    return p
}
