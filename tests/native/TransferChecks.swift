// SPDX-FileCopyrightText: 2026 Kirill Ponomarev
// SPDX-License-Identifier: AGPL-3.0-or-later
import AppKit

@main
struct TransferChecks {
    static func main() throws {
        NSApplication.shared.setActivationPolicy(.prohibited)
        let input = try JSONSerialization.jsonObject(with: Data(readLine()!.utf8)) as! Packet
        let host = StartApplication(URL(fileURLWithPath: "/unused"))
        let view = host.area, w = host.window
        w.contentView = view
        var sent = [Packet]()
        view.deliver = { sent.append($0) }
        func wait(_ done: () -> Bool) {
            let end = Date().addingTimeInterval(4)
            while !done() && Date() < end { RunLoop.main.run(until: Date().addingTimeInterval(0.03)) }
            precondition(done())
        }
        func nodes(_ v: NSView) -> [NSView] { [v] + v.subviews.flatMap(nodes) }
        func click(_ title: String) {
            wait { w.attachedSheet != nil }
            let buttons = nodes(w.attachedSheet!.contentView!).compactMap { $0 as? NSButton }
            buttons.first { $0.title == title }!.performClick(nil)
            wait { w.attachedSheet == nil }
        }
        let base = URL(fileURLWithPath: CommandLine.arguments[1], isDirectory: true)
        let file = base.appendingPathComponent("settings.json")
        let raw = input.s("data")
        try SettingsTransfer.write(raw, to: file)
        let read = try SettingsTransfer.read(file)
        precondition(read == raw)
        var stat1 = stat()
        precondition(lstat(file.path, &stat1) == 0 && stat1.st_mode & 0o777 == 0o600)
        do {
            try SettingsTransfer.write("changed", to: file)
            preconditionFailure("overwrote backup")
        } catch { }
        let link = base.appendingPathComponent("alias.json")
        try FileManager.default.createSymbolicLink(at: link, withDestinationURL: file)
        precondition((try? SettingsTransfer.read(link)) == nil)
        let big = base.appendingPathComponent("large.json")
        try Data(repeating: 97, count: SettingsTransfer.limit + 1).write(to: big)
        precondition((try? SettingsTransfer.read(big)) == nil)

        view.check()
        precondition(sent.removeFirst().s("action") == "status")
        view.receive(input.p("initial"))
        precondition(view.rows.count == 2 && !view.opened)
        let prior = view.rows[1]
        prior.roleMenu.selectItem(at: prior.ids.count)
        prior.select()
        prior.instruction.stringValue = "Расчёт"
        for include in [false, true] {
            host.saveTeam()
            click(include ? "Включить и проверить" : "Без текста")
            let request = sent.removeFirst()
            precondition(request.s("action") == "settings_export")
            precondition(request.p("roles").p(prior.alias).s("custom") == (include ? "Расчёт" : ""))
            if !include { precondition(request.p("roles")[prior.alias] as? String == "") }
            view.receive(input.p("export"))
            click("Отмена")
            precondition(sent.isEmpty)
        }
        let preview = input.p("preview")
        for accept in [false, true] {
            view.send(["action":"settings_preview", "revision":view.snapshot.s("revision"),"contents":read])
            precondition(sent.removeFirst().s("contents") == raw)
            view.receive(preview)
            click(accept ? "Применить" : "Отмена")
            if !accept {
                precondition(sent.removeFirst().s("action") == "settings_cancel")
                view.receive(["status": "ok", "machine_error_code":"OK"])
                precondition(sent.isEmpty && view.rows.count == 2)
            }
        }
        let apply = sent.removeFirst()
        precondition(apply.s("action") == "settings_apply" && apply.s("confirm") == preview.s("confirm"))
        view.receive(input.p("result"))
        precondition(view.rows.count == 3 && view.rows[1].alias == "Шерлок")
        precondition(view.rows[1].custom && view.rows[1].instruction.stringValue == "Расчёт")
        precondition(view.rows[2].alias == "Шерлок-2" && view.rows[2].choice as? String == "free")
        precondition(view.monitor.plot.options.bits == 19)
        precondition(!view.opened && sent.isEmpty && !w.isKeyWindow)
        print("PASS 0600, duplicate, symlink, size, consent, cancel, import, current draft, graph, no launch")
    }
}
