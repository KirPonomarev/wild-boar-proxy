// SPDX-FileCopyrightText: 2026 Kirill Ponomarev
// SPDX-License-Identifier: AGPL-3.0-or-later
import AppKit

@main
struct UpdateChecks {
    typealias Image = WBPUpdates.Image
    static let name = "WildBoarProxy-1.10.0-arm64-beta.dmg"
    static let sha = "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"

    static func main() throws {
        NSApplication.shared.setActivationPolicy(.prohibited)
        let root = URL(fileURLWithPath: CommandLine.arguments[1], isDirectory: true)
        let sample = root.appendingPathComponent(name)
        try Data("abc".utf8).write(to: sample, options: .withoutOverwriting)
        let image = Image(sample, channel: .beta)!
        precondition(image.matches(sha) && !image.matches(String(repeating: "1", count: 64)))
        precondition(image.caption(current: "1.9.9").contains("Обновление"))
        precondition(image.caption(current: "1.10.0").contains("уже"))
        precondition(image.caption(current: "1.11.0").contains("Возврат"))
        precondition(image.checksum(sha.uppercased()) == sha && image.checksum("\(sha)  \(name)\n") == sha)
        for text in ["", "  ", String(sha.dropLast()), sha + "f", sha + "  other.dmg",
                     sha + "\n" + sha, sha + String(repeating: " ", count: 300)] {
            precondition(image.checksum(text) == nil)
        }
        precondition(Image(sample, channel: .stable) == nil)
        let valid = root.appendingPathComponent("WildBoarProxy-0.1.0-arm64-stable.dmg")
        precondition(Image(valid, channel: .stable) != nil)
        for filename in ["WBP.dmg", name + ".app", name.replacingOccurrences(of: "arm64", with: "x86_64"),
                         name.replacingOccurrences(of: "1.10", with: "1.00"), name.replacingOccurrences(of: "1.10", with: "1")] {
            precondition(Image(root.appendingPathComponent(filename), channel: .beta) == nil)
        }
        try FileManager.default.createSymbolicLink(at: valid, withDestinationURL: sample)
        precondition(!Image(valid, channel: .stable)!.matches(sha))
        precondition(Image(URL(string: "https://example.invalid/" + name)!, channel: .beta) == nil)

        if CommandLine.arguments.count == 3 {
            let url = URL(fileURLWithPath: CommandLine.arguments[2])
            let real = Image(url, channel: .beta)!
            let text = try String(contentsOf: url.appendingPathExtension("sha256"), encoding: .ascii)
            precondition(real.matches(real.checksum(text)!))
            print("Matched beta DMG \(real.version)")
        }
        verifySheets(image)
        print("PASS channels, version, checksum, link, cancel, current, previous, verified and mismatched images")
    }

    static func verifySheets(_ image: Image) {
        let w = NSWindow(contentRect: NSRect(x:0,y:0,width:700,height:560), styleMask:[.titled], backing:.buffered, defer:false)
        func wait(_ done: () -> Bool) {
            let end = Date().addingTimeInterval(4)
            while !done() && Date() < end { RunLoop.main.run(until: Date().addingTimeInterval(0.03)) }
            precondition(done())
        }
        func controls(_ view: NSView) -> [NSView] { [view] + view.subviews.flatMap(controls) }
        func contents() -> [NSView] {
            wait { w.attachedSheet != nil }
            return controls(w.attachedSheet!.contentView!)
        }
        func click(_ title: String) {
            contents().compactMap { $0 as? NSButton }.first { $0.title == title }!.performClick(nil)
        }
        func hasTitle(_ text: String) -> Bool {
            guard let view = w.attachedSheet?.contentView else { return false }
            return controls(view).compactMap { $0 as? NSTextField }.contains(where: { $0.stringValue == text })
        }
        var urls = [URL](), selected = [WBPUpdates.Channel]()
        func begin() {
            WBPUpdates.show(in: w, open: { urls.append($0); return true },
                            select: { selected.append($1); WBPUpdates.requestChecksum(in: $0, image: image) })
        }
        begin()
        click("Отмена")
        wait { w.attachedSheet == nil }
        precondition(urls.isEmpty && selected.isEmpty)
        for i in [0,1] {
            begin()
            contents().compactMap { $0 as? NSSegmentedControl }.first!.selectedSegment = i
            click("Открыть GitHub")
            wait { urls.count == i + 1 && w.attachedSheet == nil }
        }
        let base = "https://github.com/KirPonomarev/wild-boar-proxy/releases"
        precondition(urls.map(\.absoluteString) == [base + "/latest", base])
        for (input, message) in [(sha, "SHA-256 совпадает"), (String(repeating:"0",count:64), "Проверка не пройдена")] {
            begin()
            contents().compactMap { $0 as? NSSegmentedControl }.first!.selectedSegment = 1
            click("Сверить DMG…")
            wait { hasTitle("Сверить SHA-256") }
            click("Сверить")
            wait { hasTitle("Проверьте формат SHA-256") }
            contents().compactMap { $0 as? NSTextField }.first { $0.isEditable }!.stringValue = input
            click("Сверить")
            wait { hasTitle(message) }
            click("Закрыть")
            wait { w.attachedSheet == nil }
        }
        precondition(selected == [.beta,.beta] && urls.count == 2 && !w.isKeyWindow)
    }
}
