// SPDX-FileCopyrightText: 2026 Kirill Ponomarev
// SPDX-License-Identifier: AGPL-3.0-or-later
import AppKit

// Render a small local subset only. No HTML, URLs, attachments, or link previews.
enum MessageText {
    private static let inline = try? NSRegularExpression(pattern: #"\x60([^\x60\n]+)\x60|\*\*([^*\n]+)\*\*"#)
    private static let code = NSFont.monospacedSystemFont(ofSize: 13, weight: .regular)
    private static let body = NSFont.systemFont(ofSize: 15)
    private static let bold = NSFont.systemFont(ofSize: 15, weight: .semibold)

    static func render(_ text: String, formatted: Bool) -> NSAttributedString {
        let result = NSMutableAttributedString(string: "")
        let paragraph = NSMutableParagraphStyle()
        paragraph.lineSpacing = 3
        paragraph.paragraphSpacing = 5
        let codeBlock = NSMutableParagraphStyle()
        codeBlock.lineSpacing = 3
        codeBlock.firstLineHeadIndent = 9
        codeBlock.headIndent = 9
        let tint = NSColor.secondaryLabelColor.withAlphaComponent(0.10)
        func append(_ value: String, font: NSFont, mono: Bool = false, inBlock: Bool = false) {
            var attrs: [NSAttributedString.Key: Any] = [
                .font: font, .foregroundColor: NSColor.textColor, .paragraphStyle: inBlock ? codeBlock : paragraph]
            if mono { attrs[.backgroundColor] = tint }
            result.append(NSAttributedString(string: value, attributes: attrs))
        }
        // Unusually large or fragmented text stays literal to keep the window responsive.
        guard formatted, text.utf8.count < 64_000, text.utf8.filter({ $0 == 10 }).count < 2_000 else {
            append(text + "\n", font: formatted ? code : body)
            return result
        }
        var fenced = false
        let marker = String(repeating: "\u{60}", count: 3)
        for var line in text.components(separatedBy: "\n") {
            if line.hasPrefix(marker) && (!fenced || line.trimmingCharacters(in: .whitespaces) == marker) {
                fenced.toggle()
                let hint = line.dropFirst(3).trimmingCharacters(in: .whitespaces)
                if fenced && !hint.isEmpty { append(hint + "\n", font: code) }
                if !fenced { append("\n", font: .systemFont(ofSize: 4)) }
                continue
            }
            if fenced {
                append(line + "\n", font: code, mono: true, inBlock: true)
                continue
            }
            var face = body
            let count = line.prefix { $0 == "#" }.count
            if (1...6).contains(count) && line.dropFirst(count).first == " " {
                face = .systemFont(ofSize: CGFloat(max(15, 20 - count)), weight: .semibold)
                line = String(line.dropFirst(count + 1))
            } else if line.hasPrefix("- ") || line.hasPrefix("* ") {
                line = "•  " + line.dropFirst(2)
            }
            let ns = line as NSString
            var start = 0
            let scan = line.contains("*") || line.contains("\u{60}")
            if scan, let inline {
                for match in inline.matches(in: line, range: NSRange(location: 0, length: ns.length)) {
                    if match.range.location > start {
                        append(ns.substring(with: NSRange(location: start, length: match.range.location - start)), font: face)
                    }
                    let mono = match.range(at: 1).location != NSNotFound
                    let part = ns.substring(with: match.range(at: mono ? 1 : 2))
                    append(part, font: mono ? code : bold, mono: mono)
                    start = NSMaxRange(match.range)
                }
            }
            append(ns.substring(from: start) + "\n", font: face)
        }
        return result
    }
}
