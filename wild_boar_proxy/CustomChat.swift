// SPDX-FileCopyrightText: 2026 Kirill Ponomarev
// SPDX-License-Identifier: AGPL-3.0-or-later
import AppKit

private let providerNames = ["deepseek": "DeepSeek", "kimi": "Kimi", "qwen": "Qwen", "glm": "GLM",
                             "openrouter": "OpenRouter", "gemini": "Gemini", "mistral": "Mistral",
                             "groq": "Groq", "cerebras": "Cerebras", "vercel": "Vercel"]

struct NativeModel {
    let id: String
    let title: String
    let efforts: [String]
    let preferred: String
    let names: [String]

    init(_ row: Packet) {
        id = row.s("id")
        title = row.s("title").clean.isEmpty ? (id.isEmpty ? "Codex" : id) : row.s("title").clean
        efforts = [""] + row.strings("efforts").filter { !$0.isEmpty }
        preferred = efforts.contains(row.s("effort")) ? row.s("effort") : ""
        // Only a confirmed model ID can grant a model-specific address.
        let family = String(id.lowercased().split(separator: "-").last ?? "")
        let nicknames = ["luna": ["luna", "луна"], "sol": ["sol", "сол"]]
        names = ["codex", "кодекс", "gpt", "гпт"] + (nicknames[family] ?? [])
    }

    var labels: [String] {
        let labels = ["": "По умолчанию", "minimal": "Минимум", "none": "Без анализа", "low": "Лёгкое",
                      "medium": "Среднее", "high": "Высокое", "xhigh": "Очень высокое", "max": "Максимум"]
        return efforts.map { labels[$0] ?? $0 }
    }
}

// Recovery is scoped to the existing conversation in this window. A fresh
// login always takes its own model catalogue, including its default.
struct ChatRecovery {
    let sameTeam: Bool
    let modelIndex: Int?
    let effortIndex: Int?

    init?(action: String, previous: Packet, thread: String, updated: Packet, model: String, effort: String) {
        guard ["reconnect", "saveSlots", "resetSlots"].contains(action),
              !thread.isEmpty, updated.p("chat").s("thread") == thread else { return nil }
        let revision = previous.s("teamRevision")
        sameTeam = !revision.isEmpty && revision == updated.s("teamRevision")
            && previous.b("delegate") == updated.b("delegate")
        let models = updated.rows("models").map(NativeModel.init)
        if !model.isEmpty, let i = models.firstIndex(where: { $0.id == model }),
           let j = models[i].efforts.firstIndex(of: effort) {
            modelIndex = i
            effortIndex = j
        } else {
            modelIndex = nil
            effortIndex = nil
        }
    }
}

struct ComposerDraft {
    let text: String
    let revision: String
    let tab: Int?

    func selection(revision current: String, count: Int) -> Int? {
        guard !current.isEmpty, current == revision, let tab, (0..<count).contains(tab) else { return nil }
        return tab
    }
}

// Numbered legacy aliases and V1 slot identifiers are distinct. Never
// reconstruct either from the order of tabs (e.g. in an API-only window).
struct ChatAddress {
    static let native = ["луна", "luna", "сол", "sol", "codex", "кодекс", "gpt", "гпт"]
    static let provider: [String: [String]] = [
        "deepseek": ["deep", "дипсик", "дипсика", "дипсику", "дип", "дипа", "дипу"],
        "kimi": ["кими"], "qwen": ["квен", "квена", "квену"], "glm": ["глм"]
    ]
    // Grammatical forms are only enabled for an explicitly assigned name.
    // They never establish a binding of their own.
    static let forms = ["скаут": ["скаута", "скауту"], "ким": ["кима", "киму"]]
    static let reserved = Set(native + ["dip", "primary", "scout", "скаут"] + Array(providerNames.keys))
        .union(provider.values.flatMap { $0 }).union(forms.values.flatMap { $0 })
    static let requests: Set<String> = [
        "ответь", "скажи", "расскажи", "объясни", "подскажи", "подготовь", "сделай",
        "пиши", "напиши", "проверь", "оцени", "сравни", "найди", "покажи", "посмотри",
        "исправь", "помоги", "дай", "реши", "посчитай", "вычисли", "разбери", "составь",
        "предложи", "проанализируй", "рассчитай", "продолжай", "продолжи", "собери",
        "поищи", "придумай", "переведи", "уточни", "добавь", "поправь", "сформулируй",
        "забрифуй", "спроси", "попроси", "передай", "поручи", "делегируй",
        "ты", "привет", "сколько", "можешь", "пожалуйста", "глянь", "погляди", "смотри", "чекни",
        "давай", "погнали", "проведи", "выполни", "сверь", "доделай", "обнови", "сделаем", "помнишь",
        "ask", "brief", "delegate", "please", "review", "write", "check", "explain", "reply", "answer",
        "calculate", "help", "compare", "summarize", "show", "fix", "look"
    ]

    static func protected(_ name: String) -> Bool {
        reserved.contains(name) || name.hasPrefix("gpt-") || name.hasPrefix("agent_") ||
            name.hasPrefix("agent ") || name.hasPrefix("агент ")
    }

    static func names(_ actor: Packet, _ model: NativeModel) -> [String] {
        let key = actor.s("provider")
        let slot = actor.s("slot")
        let primary = actor.b("primary")
        let actual = (actor.strings("aliases") + [actor.s("alias")]).map(ChatName.key)
        var result = actual.filter { alias in
            !native.contains(alias) && !alias.hasPrefix("gpt-") && alias != "primary" &&
            alias.range(of: #"^agent_[0-9]+$"#, options: .regularExpression) == nil &&
            !provider.contains(where: { $0.key != key && $0.value.contains(alias) })
        }
        for alias in actual where alias.range(of: #"^(?:agent|агент)[ \t]+[1-4]$"#, options: .regularExpression) != nil {
            let number = String(alias.suffix(1))
            result += ["agent " + number, "агент " + number, number]
        }
        if primary {
            result += model.names + [model.id.lowercased()]
            if slot == "primary" { result.append(slot) }
        } else {
            result += [key] + (provider[key] ?? [])
            result += actual.flatMap { forms[$0] ?? [] }
            if slot.range(of: #"^agent_[1-9][0-9]*$"#, options: .regularExpression) != nil { result.append(slot) }
        }
        return result.filter { !$0.isEmpty }
    }

    // Both discovery surfaces show precisely the names that select a
    // single participant. A slot stays unique on same-provider teams.
    static func labels(_ actors: [Packet], _ model: NativeModel) -> [[String]] {
        let all = actors.map { names($0, model) }
        return actors.enumerated().map { index, actor in
            let direct = actor.strings("aliases") + [actor.s("alias"), actor.s("slot"), "GPT", "Deep"]
            var seen = Set<String>()
            return (direct + all[index]).filter { name in
                let normalized = ChatName.key(name)
                return all[index].contains(normalized) && seen.insert(normalized).inserted &&
                    all.filter { $0.contains(normalized) }.count == 1
            }
        }
    }

    static func looksAddressed(_ prefix: String) -> Bool {
        prefix.range(of: #"^(?:\p{L}[\w.-]*|(?:agent|агент)\s+\d+|\d+)$"#, options: .regularExpression) != nil
    }

    static func normalized(_ raw: Substring) -> String {
        ChatName.key(String(raw).clean.replacingOccurrences(of: "\t", with: " "))
    }

    // Match whole words in the roster. Always slice the original string:
    // case folding may change the character count (Straße / STRASSE).
    static func registeredHead(_ raw: String, names: Set<String>) -> Range<String.Index>? {
        let start = raw.startIndex
        var cursor = start
        var best: Range<String.Index>?
        while cursor < raw.endIndex {
            // A dotted identifier such as Codex.config is one token.
            guard let word = raw.range(of: #"^[\w_－＿-]+(?:\.[\w_－＿-]+)*"#, options: .regularExpression,
                                       range: cursor..<raw.endIndex) else { break }
            let end = word.upperBound
            let key = normalized(raw[start..<end])
            if names.contains(key) { best = start..<end }
            guard names.contains(where: { $0.hasPrefix(key + " ") }),
                  end < raw.endIndex, raw[end].isWhitespace, !raw[end].isNewline else { break }
            cursor = raw[end...].drop(while: { $0.isWhitespace && !$0.isNewline }).startIndex
        }
        return best
    }

    static func multiple(_ prefix: String, afterName: Bool = false) -> Bool {
        let token = #"[@＠]?(?:(?:agent|агент)\s+\d+|[\w.-]+)"#
        let join = #"(?:\s+(?:и|and|или|or)\s+|\s*(?:[+&/→]|->)\s*)"#
        return prefix.range(of: "^" + (afterName ? "" : token) + join + token + "(?=\\s|[:,：，→]|->|$)",
                            options: [.regularExpression, .caseInsensitive]) != nil
    }

    // Keep numbers in ordinary arithmetic. Only @2, 2: or an actual numbered
    // label can act as an address. Never use a partial name to choose a slot.
    static func leading(_ value: String) -> Range<String.Index>? {
        value.range(of: #"^(?:(?:agent|агент)[ \t]+\d+|\p{L}(?:[\w-]|\.(?=[\w-]))*)(?=\s|[+&/!?！？—–.。→]|->|$)"#,
                    options: [.regularExpression, .caseInsensitive])
    }

    static func spokenRequest(_ task: String) -> Bool {
        let verb = task.prefix { $0.isLetter }.lowercased()
        if requests.contains(verb) { return true }
        // A question like "как мне запустить?" is distinct from a subject
        // like "Кодекс как инструмент". Keep the original question intact.
        let question = #"^(?:(?:а|ну|так)\s+)?(?:как|что|где|почему|зачем|когда|куда|кто|чем|можно|what|how|why|where|when|who)\b"#
        let lower = task.lowercased()
        if let match = lower.range(of: question, options: .regularExpression) {
            let rest = String(lower[match.upperBound...]).clean
            return task.contains("?") || task.contains("？") ||
                rest.range(of: #"^(?:мне|нам|мы|ты|это|у|дела|думаешь|do|does|can|would|is|are)\b"#,
                           options: .regularExpression) != nil
        }
        return lower.range(of: #"^(?:can|could|would) you\b"#, options: .regularExpression) != nil
    }

    // A close spelling can only stop a send. It never picks an actor.
    static func possibleTypo(_ word: String, _ candidates: Set<String>) -> Bool {
        guard (3...32).contains(word.count), looksAddressed(word) else { return false }
        return candidates.contains { candidate in
            guard candidate.count >= 3, abs(word.count - candidate.count) <= 1 else { return false }
            let common = zip(word, candidate).prefix(while: { $0 == $1 }).count
            let a = word.dropFirst(common), b = candidate.dropFirst(common)
            if a.count == b.count {
                return a.dropFirst() == b.dropFirst() ||
                    (a.prefix(2).elementsEqual(b.prefix(2).reversed()) && a.dropFirst(2) == b.dropFirst(2))
            }
            return a.count > b.count ? a.dropFirst() == b : b.dropFirst() == a
        }
    }

    // Only the leading address is routing syntax. A reference later in the
    // message, a quoted line or an answer from a provider never switches tabs.
    static func prefix(_ value: String, names: Set<String>) -> (name: String, task: String, strict: Bool)? {
        let marked = value.hasPrefix("@") || value.hasPrefix("＠")
        let raw = marked ? String(value.dropFirst()).clean : value
        let head = !marked && raw.first?.isNumber == true ? nil : registeredHead(raw, names: names)
        if let match = head {
            let name = normalized(raw[match])
            let rest = raw[match.upperBound...]
            let tail = String(rest).clean
            let separated = tail.first.map { ":,：，".contains($0) } == true
            if marked || separated {
                if !separated && multiple(String(rest), afterName: true) { return ("", "", true) }
                return (name, separated ? String(tail.dropFirst()).clean : tail, true)
            }
        }
        if marked { return ("", "", true) }
        // A spoken address needs a clear request. "GPT дай совет" must not
        // charge another selected participant. "Codex CLI fails" is prose.
        if let match = head ?? leading(value) {
            let first = normalized(value[match])
            let tail = value[match.upperBound...]
            var task = String(tail).clean
            let known = names.contains(first) || protected(first)
            if known && multiple(String(tail), afterName: true) { return ("", "", true) }
            let line = tail.prefix(while: { $0.isWhitespace }).contains(where: { $0.isNewline })
            let call = task.first.map { "!?！？".contains($0) } == true
            if call {
                task = String(task.drop(while: { "!?！？".contains($0) })).clean
            } else if let pause = task.range(of: #"^(?:[—–。]|[.-](?=\s|$))"#, options: .regularExpression) {
                task = String(task[pause.upperBound...]).clean
                if known && (task.hasPrefix("@") || multiple(task)) { return ("", "", true) }
            }
            if (task.isEmpty || call || line || spokenRequest(task)) &&
                (known || possibleTypo(first, names.union(reserved))) {
                return (first, task, true)
            }
            // A second label after a name needs explicit punctuation.
            let verb = task.prefix { $0.isLetter }
            if known && !verb.isEmpty && task.dropFirst(verb.count).first.map({ ":：".contains($0) }) == true {
                return ("", "", true)
            }
        }
        guard let separator = value.firstIndex(where: { ":,：，".contains($0) }) else { return nil }
        let name = normalized(value[..<separator])
        let tail = value[value.index(after: separator)...]
        if !name.isEmpty && name.allSatisfy({ $0.isNumber }) {
            // A decimal comma, ratio or clock time must not select a paid actor.
            if ",，".contains(value[separator]) { return nil }
            if tail.first?.isNumber == true { return ("", "", true) }
        }
        let task = String(tail).clean
        return (name, task, protected(name) || (":：".contains(value[separator]) && looksAddressed(name)))
    }
}

// Resolve the preview and submission with the same roster, selected model and tab.
// A rejected name must never fall back to the currently selected paid participant.
struct ChatRoute {
    var active: Int
    var body: String
    var namedOrder: [String] = []
    var warning = ""
    var possibleMention = ""

    init(_ text: String, selected: Int, actors: [Packet], model: NativeModel, delegate: Bool, orchestrator: Bool) {
        body = text.clean
        active = selected
        let primary = actors.first?.b("primary") == true
        let external = actors.filter { !$0.b("primary") }
        let unavailable = "Этот адресат не выбран. Проверьте профиль и модель."
        let invalid = "Нет однозначного исполнителя. Проверьте имена и порядок участников."
        func names(_ actor: Packet) -> [String] {
            ChatAddress.names(actor, model)
        }
        let roster = actors.map(names)
        let knownNames = Set(roster.flatMap { $0 })
        if let addressed = ChatAddress.prefix(body, names: knownNames) {
            let matches = roster.indices.filter { roster[$0].contains(addressed.name) }
            let multiple = "Указано два адресата. Выберите одного или поручите задачу команде."
            if ChatAddress.multiple(addressed.name) || (body.hasPrefix("@") && ChatAddress.multiple(body)) {
                warning = multiple
                return
            }
            if matches.count == 1 {
                if let second = ChatAddress.prefix(addressed.task, names: knownNames) {
                    // "Дип ответь: ..." has one addressee. A registered
                    // participant named like a verb still wins over this rule.
                    let verb = !addressed.task.hasPrefix("@") && ChatAddress.requests.contains(second.name)
                        && second.name.range(of: #"^\p{Cyrillic}+$"#, options: .regularExpression) != nil
                    if (second.strict && !verb) || ChatAddress.multiple(second.name) || knownNames.contains(second.name) {
                        warning = multiple
                        return
                    }
                }
                active = matches[0]
                body = addressed.task
                if !actors[active].b("primary") { return }
            } else if !matches.isEmpty || addressed.strict ||
                ChatAddress.possibleTypo(addressed.name, Set(roster.flatMap { $0 } + ChatAddress.native + ["dip", "scout", "скаут"])) {
                warning = "Имя в сообщении не совпадает с адресатом. Запрос не отправлен."
                return
            }
        }
        // A product name can be the subject of ordinary prose. Preserve it,
        // but never send it to a different participant without confirmation.
        if body == text.clean, body.first?.isNumber != true,
           let head = ChatAddress.registeredHead(body, names: knownNames) ?? ChatAddress.leading(body) {
            let first = ChatAddress.normalized(body[head])
            if knownNames.contains(first) || ChatAddress.protected(first) {
                let matches = roster.indices.filter { roster[$0].contains(first) }
                if matches != [active] { possibleMention = String(body[head]) }
            }
        }
        let directive = #"^(?:забрифуй|поручи|спроси|попроси|передай|делегируй|ask|brief|delegate)\s+(?:(?:у|задачу)\s+)?"#
        var instruction = body.lowercased()
        if let greeting = instruction.range(of: #"^(?:луна|luna|сол|sol|codex|кодекс|gpt|гпт)(?=[,\s])"#, options: .regularExpression) {
            // A plain mention such as "Codex CLI fails" belongs to the selected tab.
            let rest = String(instruction[greeting.upperBound...]).clean
            guard rest.hasPrefix(",") || rest.range(of: directive, options: .regularExpression) != nil else { return }
            guard primary, model.names.contains(String(instruction[greeting])) else { warning = unavailable; return }
            active = 0
            instruction = rest.hasPrefix(",") ? String(rest.dropFirst()).clean : rest
        }
        let say = instruction.hasPrefix("скажи ")
        guard let match = instruction.range(of: say ? #"^скажи\s+"# : directive, options: .regularExpression) else { return }
        var rest = ChatAddress.normalized(instruction[match.upperBound...])
        func refers(_ alias: String) -> Bool {
            guard rest.hasPrefix(alias) else { return false }
            guard let next = rest.dropFirst(alias.count).first else { return true }
            return !next.isLetter && !next.isNumber && next != "-" && next != "_"
        }
        let both = ["обоих", "обоим", "both"].contains(where: refers)
        let all = both || ["команде", "команду", "всем", "всех", "team"].contains(where: refers)
        // "Скажи сколько будет..." is a direct question, not a workflow.
        if say && !all && !rest.hasPrefix("@") && (rest.first?.isNumber == true ||
            !knownNames.union(ChatAddress.reserved).contains(where: refers)) {
            return
        }
        let permitted = primary && delegate && (active >= actors.count || (active == 0 && orchestrator))
        if all {
            guard permitted, !external.isEmpty, !both || external.count == 2,
                  !external.contains(where: { names($0).contains(where: refers) }) else { warning = invalid; return }
            active = actors.count + (external.count == 1 ? 0 : external.count)
            return
        }
        var order = [Int]()
        while true {
            if rest.hasPrefix("@") {
                rest = String(rest.dropFirst())
            } else if rest.first?.isNumber == true {
                warning = "Для обращения по номеру используйте @2 или «Агент 2»."
                return
            }
            guard let alias = knownNames.filter(refers).max(by: { $0.count < $1.count }) else {
                warning = invalid
                return
            }
            let matches = external.indices.filter { names(external[$0]).contains(alias) }
            guard matches.count == 1, let i = matches.first, !order.contains(i), permitted else {
                warning = invalid
                return
            }
            order.append(i)
            rest = String(rest.dropFirst(alias.count))
            let separator = #"^(?:\s*,\s*(?:(?:и|and)\s+)?|\s+(?:и|and)\s+|\s*[&+]\s*)"#
            guard let join = rest.range(of: separator, options: .regularExpression) else {
                // Never drop a second requested participant or treat a choice
                // as permission to contact more than one paid provider.
                rest = rest.clean
                if rest.hasPrefix("/") || rest.hasPrefix("@") || rest.hasPrefix(";") ||
                    ["или", "or"].contains(where: refers) || knownNames.contains(where: refers) {
                    warning = "Перечислите исполнителей через «и». Перед заданием поставьте двоеточие."
                    return
                }
                break
            }
            let comma = String(rest[join]).clean == ","
            rest = String(rest[join.upperBound...])
            // A plain comma can also introduce a task. Prefer a configured actor
            // over a verb, and reject unclear names instead of dropping a target.
            if comma && !rest.hasPrefix("@") && !external.contains(where: { names($0).contains(where: refers) }) {
                let task = #"^(?:[«"“'\x60…]|\.{3}|(?:чтобы|пусть|как|что|проверь|проверить|напиши|написать|ответь|ответить|сделай|сделать|подготовь|подготовить|найди|найти|объясни|сравни|please|review|check|write|test|explain)\b)"#
                guard rest.range(of: task, options: .regularExpression) != nil else {
                    warning = "Проверьте имя после запятой. Перед текстом задания можно поставить двоеточие."
                    return
                }
                break
            }
        }
        active = actors.count + (order.count == 1 ? order[0] : external.count)
        namedOrder = order.map { external[$0].s("alias") }
    }
}

final class Chat: Surface, NSTextViewDelegate, NSSearchFieldDelegate {
    unowned let app: Application
    let sidebar = Surface(), composer = Surface(), line = NSBox()
    let logo = label("", 17, .semibold, .labelColor)
    let create = Click("Новый чат", "new", symbol: "square.and.pencil", flat: true)
    let folder = Click("Выбрать проект", "chooseProject", symbol: "folder", flat: true)
    let flow = Click("Цепочки", "sequences", symbol: "arrow.triangle.branch", flat: true)
    let commands = Click("Команды", "commands", symbol: "command", flat: true)
    let commandKey = label("⌘K", 12, .medium)
    let details = Click("Детали ответов", "receipts", symbol: "list.bullet.rectangle", flat: true)
    let plain = Click("Исходный текст", "rawText", symbol: "chevron.left.forwardslash.chevron.right", flat: true)
    var receiptsVisible = false
    var rawText = false
    let prefs = Click("Настройки", "settings", symbol: "gearshape", flat: true)
    let profile = label("", 13, .medium, .labelColor)
    let protection = label("Изолированный профиль", 11)
    let search = NSSearchField()
    let recent = label("Недавние", 12, .medium)
    let archived = Click("Архив", "archived", flat: true)
    let threadList = NSScrollView(), threadItems = Surface()
    let noThreads = wrap("Здесь появятся чаты за последние 7 дней.", 12)
    var archiveMode = false
    var drafts: [String: ComposerDraft] = [:]
    private var needsRecipient = false
    let title = label("Новый чат", 19, .semibold, .labelColor)
    let rename = Click("", "rename", symbol: "pencil", flat: true)
    let archive = Click("", "archive", symbol: "archivebox", flat: true)
    let fork = Click("Ветка", "fork", symbol: "arrow.triangle.branch")
    let model = popup("model", "Модель Codex")
    let effort = popup("effort", "Рассуждение")
    let roles = popup("roles", "Роль участника")
    let roleLabel = label("Роль", 12, .medium)
    let custom = entry("instruction", "Напишите роль и ограничения для этого участника")
    let history = NSTextView(), input = Prompt()
    lazy var transcript = textArea(history, false, "transcript")
    lazy var editor = textArea(input, true, "prompt")
    let empty = label("Что будем создавать?", 28, .medium, .labelColor)
    let intro = label("", 14)
    let hint = label("", 12)
    let placeholder = label("Сообщение, @ для выбора адресата или / для команд…", 16)
    let mentions = RecipientMenu()
    let quote = Click("Вставить ответ", "quote", symbol: "text.quote")
    let files = Click("Файлы", "files", symbol: "paperclip")
    let code = NSButton(checkboxWithTitle: "Правки", target: nil, action: nil)
    let policy = popup("context", "Какие сообщения передать")
    let send = Click("Отправить", "send", primary: true)
    let destination = label("", 13, .medium)
    let status = label("", 12)
    let reconnect = Click("Переподключить", "reconnect")
    var tabs: [Click] = []
    private var teamRoles: [Click] = []
    private var roleOrder: [String] = []
    private var editingRole = 0
    var data: Packet
    var project: Packet
    var saved: Packet
    var choices: [String: String]
    var customText: [String: String]
    var selected = 0, active = 0
    var visibleRole = ""
    var historyRecipient = ""
    var namedOrder: [String] = []
    var body = "", lastReply = "", warning = ""
    private var possibleMention = ""
    var activeRows: [NSRange] = []
    private var phases: [String] = []
    private var phase = 0
    private var stopping = false
    private var phaseStart = ProcessInfo.processInfo.systemUptime
    private var progressTimer: Timer?
    var efforts: [String] = []
    var lastModel = ""
    var actors: [Packet] { app.setup.rows("actors") }
    var primary: Bool { actors.first?.b("primary") == true }
    var external: [Packet] { actors.filter { !$0.b("primary") } }
    var options: [Packet] { app.setup.rows("roles") + [["id": "custom", "title": "Своя инструкция"]] }
    var selectedModel: NativeModel {
        let i = model.indexOfSelectedItem
        let rows = app.setup.rows("models")
        return NativeModel(primary && rows.indices.contains(i) ? rows[i] : [:])
    }
    var effortName: String {
        let i = effort.indexOfSelectedItem
        return efforts.indices.contains(i) ? efforts[i] : ""
    }
    var primaryName: String { selectedModel.title }
    var hasModel: Bool { !primary || !selectedModel.id.isEmpty }
    func actorTitle(_ actor: Packet, omitAlias: Bool = false) -> String {
        if actor.b("primary") { return primaryName }
        let alias = actor.s("alias")
        let name = providerNames[actor.s("provider")] ?? alias
        return (omitAlias || name.lowercased() == alias.lowercased() ? name : "\(name) · \(alias)") +
                (actor.s("transport") == "cli" ? " · CLI" : "")
    }
    var groups: [[String]] {
        if !primary || !app.setup.b("delegate") { return [] }
        let names = external.map { $0.s("alias") }
        return names.map { [$0] } + (names.count > 1 ? [names] : [])
    }
    var targets: [String] {
        if !namedOrder.isEmpty { return namedOrder }
        let i = active - actors.count
        return groups.indices.contains(i) ? groups[i] : []
    }
    var current: Packet { actors[active < actors.count ? active : 0] }
    var roleTarget: String {
        roleOrder.indices.contains(editingRole) ? roleOrder[editingRole] : current.s("alias")
    }
    var attached: [String] { project.strings("selected") }

    init(_ host: Application, _ config: Packet) {
        app = host
        data = config.p("chat")
        project = config.p("project")
        saved = config.p("sequences")
        choices = config["selected"] as? [String: String] ?? [:]
        customText = config["custom"] as? [String: String] ?? [:]
        super.init(frame: .zero)
        logo.stringValue = primary ? "Codex Custom" : "API · WBP"
        line.boxType = .separator
        search.placeholderString = "Поиск чатов"
        search.delegate = self
        search.identify("search")
        threadList.documentView = threadItems
        threadList.hasVerticalScroller = true
        threadList.drawsBackground = false
        sidebar.add(logo, create, folder, commands, commandKey, flow, details, plain, prefs, profile, protection,
                    search, recent, archived, threadList, noThreads)
        add(sidebar, title, rename, archive, fork, model, effort, roles, roleLabel, line, transcript, empty, intro, hint,
            composer, destination, status, reconnect, custom)
        // The transparent editor must receive clicks on top of its hint.
        composer.add(placeholder, editor, files, code, policy, quote, send)
        let plan = config.s("plan").clean
        let account = config.s("label").clean
        let namedPlan = account.split(separator: " ").last?.lowercased() == plan.lowercased()
        profile.stringValue = account + (plan.isEmpty || namedPlan ? "" : "  ·  " + plan.capitalized)
        profile.identify("profile")
        profile.toolTip = profile.stringValue
        for v in [empty, intro, hint] { v.alignment = .center }
        intro.stringValue = app.setup.b("delegate") ? "Можно спросить участника напрямую или поручить задачу через Codex." :
            "Укажите роль и напишите задачу. Проект можно подключить отдельно."
        hint.stringValue = "⌘K открывает команды и роли. Shift + Enter добавляет строку."
        destination.identify("destination")
        status.identify("status")
        archived.alignment = .right
        archived.contentTintColor = accent
        fork.toolTip = "Начать ветку от выделенного сообщения или от последнего ответа"
        rename.toolTip = "Переименовать чат"
        rename.setAccessibilityLabel("Переименовать")
        archive.toolTip = "В архив или из архива"
        archive.setAccessibilityLabel("Изменить архивирование")
        let models = config.rows("models")
        model.options(models.map { NativeModel($0).title })
        if !models.isEmpty { model.selectItem(at: models.firstIndex { $0.s("id") == config.s("model") } ?? -1) }
        reconnect.isHidden = true
        model.isHidden = !primary
        effort.isHidden = !primary
        model.target = self
        model.action = #selector(modelChanged)
        policy.options(["Только запрос", "Мой диалог", "Общий тред"])
        policy.target = self
        policy.action = #selector(choosePolicy)
        policy.toolTip = "Без истории, диалог с участником или общая история. До 24 сообщений и 24 000 знаков, с учётом места для запроса и файлов."
        roles.options(options.map { $0.s("title") })
        roles.target = self
        roles.action = #selector(roleChanged)
        custom.delegate = self
        code.identify("code")
        code.target = self
        code.action = #selector(toggleCode)
        code.toolTip = "Получить и проверить предложение по коду до применения"
        input.delegate = self
        input.submit = { [weak self] in
            guard let self, !self.app.busyNow else { return }
            if self.mentions.isHidden { self.submit() } else { self.mentions.accept() }
        }
        send.bind { [weak self] in self?.submit() }
        create.bind { [weak self] in self?.openThread("") }
        folder.bind { [weak self] in self?.chooseFolder() }
        prefs.bind { [weak self] in self?.app.preferences() }
        quote.bind { [weak self] in self?.insertReply() }
        files.bind { [weak self] in self?.openFiles() }
        flow.bind { [weak self] in self?.app.workflows() }
        commands.bind { [weak self] in self?.showCommands() }
        commands.toolTip = "Участники, роли, модели и готовые цепочки (⌘K)"
        details.toolTip = "Показать для каждого ответа модель, роль, шаг, контекст и время обработки"
        details.bind { [weak self] in
            guard let self, !self.app.busyNow else { return }
            self.receiptsVisible.toggle()
            self.restartTranscript()
        }
        plain.toolTip = "Показать ответ дословно, включая разметку"
        plain.bind { [weak self] in
            guard let self, !self.app.busyNow else { return }
            self.rawText.toggle()
            self.restartTranscript()
        }
        fork.bind { [weak self] in self?.branch() }
        archive.bind { [weak self] in self?.toggleArchive() }
        archived.bind { [weak self] in self?.toggleList() }
        rename.bind { [weak self] in self?.renameChat() }
        reconnect.bind { [weak self] in self?.app.request(["action": "reconnect"]) }
        for i in 0..<(actors.count + groups.count) {
            let item = Click("", "tab-\(i)", flat: true)
            item.alignment = .center
            item.bind { [weak self] in self?.choose(i) }
            item.font = .systemFont(ofSize: 13, weight: .medium)
            tabs.append(item)
            addSubview(item)
        }
        if app.setup.b("delegate") {
            for i in actors.indices {
                let item = Click("", "teamRole-\(i)", flat: true)
                item.alignment = .center
                item.font = .systemFont(ofSize: 12, weight: .medium)
                item.bind { [weak self] in
                    guard let self, !self.app.busyNow, self.roleOrder.indices.contains(i) else { return }
                    self.editingRole = i
                    self.refresh()
                    self.window?.makeFirstResponder(self.roles)
                }
                teamRoles.append(item)
                addSubview(item)
            }
        }
        addSubview(mentions)
        mentions.insert = { [weak self] index, name, prefix in
            guard let self, !self.app.busyNow, self.app.page === self,
                  self.input.string == prefix, !self.input.hasMarkedText() else { return }
            let current = ChatAddress.labels(self.actors, self.selectedModel)
            guard current.indices.contains(index), current[index].contains(name) else { return }
            self.input.insertText("@\(name): ", replacementRange: NSRange(location: 0, length: (prefix as NSString).length))
            self.choose(index)
        }
        refresh()
        restartTranscript()
    }

    required init?(coder: NSCoder) { fatalError() }

    func restore(_ previous: Chat, _ recovery: ChatRecovery) {
        drafts = previous.drafts
        input.string = previous.input.string
        if recovery.sameTeam && tabs.indices.contains(previous.selected) {
            selected = previous.selected
            needsRecipient = previous.needsRecipient
            choices = previous.choices
            customText = previous.customText
            visibleRole = ""
        } else {
            // A saved alias can now address a different provider. Keep the
            // draft locally, without reusing a tab or any unsent private role.
            needsRecipient = !input.string.clean.isEmpty
        }
        if primary {
            model.selectItem(at: recovery.modelIndex ?? -1)
            refresh()
            if let index = recovery.effortIndex { effort.selectItem(at: index) }
        }
        // History permission and edit mode are deliberately not restored.
        refresh()
    }

    override func layout() {
        super.layout()
        let w = bounds.width, h = bounds.height
        let sw: CGFloat = w > 1120 ? 232 : 208
        let x = sw + 24, width = max(600, w - x - 24)
        fill(.textBackgroundColor)
        sidebar.rect(0, 0, sw, h)
        sidebar.fill(sidebarColor)
        logo.rect(21, 21, sw - 36, 24)
        create.rect(19, 62, sw - 32, 28)
        folder.rect(19, 97, sw - 32, 28)
        commands.rect(19, 132, sw - 66, 28)
        commandKey.rect(sw - 46, 137, 32, 19)
        flow.rect(19, 167, sw - 32, 28)
        details.rect(19, 202, sw - 32, 28)
        plain.rect(19, 237, sw - 32, 28)
        search.rect(14, 284, sw - 28, 27)
        recent.rect(19, 325, sw - 98, 21)
        archived.rect(sw - 80, 322, 61, 24)
        threadList.rect(8, 350, sw - 16, h - 469)
        noThreads.rect(19, 357, sw - 38, 60)
        layoutThreads()
        profile.rect(19, h - 102, sw - 36, 19)
        protection.rect(19, h - 79, sw - 36, 17)
        prefs.rect(19, h - 49, sw - 32, 27)
        let modelWidth: CGFloat = primary ? 320 : 0
        let labelWidth = (title.stringValue as NSString).size(withAttributes: [.font: title.font!]).width
        let caption = min(width - modelWidth - 153, ceil(labelWidth) + 12)
        title.rect(x, 20, caption, 27)
        rename.rect(x + caption + 9, 21, 24, 24)
        archive.rect(x + caption + 38, 21, 24, 24)
        fork.rect(x + caption + 66, 17, 81, 32)
        model.rect(w - 339, 17, 174, 32)
        effort.rect(w - 162, 17, 143, 32)
        let maxTabs = width - 193
        let gap: CGFloat = tabs.count > 4 ? 3 : 7
        let stacked = tabs.count > 4
        let count = CGFloat(max(1, stacked ? actors.count : tabs.count))
        let tabWidth = min(170, (maxTabs - gap * (count - 1)) / count)
        for (i, tab) in tabs.enumerated() {
            let lower = stacked && i >= actors.count
            tab.rect(x + (tabWidth + gap) * CGFloat(lower ? i - actors.count : i), lower ? 103 : 65, tabWidth, 32)
            tab.fill(i == active ? accent.withAlphaComponent(0.13) : sidebarColor, radius: 8)
            tab.contentTintColor = i == active ? accent : .secondaryLabelColor
        }
        roleLabel.rect(w - 207, 72, 38, 20)
        roles.rect(w - 171, 65, 153, 32)
        let tabShift: CGFloat = stacked ? 38 : 0
        let shift = tabShift + (roleOrder.isEmpty ? 0 : 34)
        let itemWidth = (width + 6) / CGFloat(max(1, roleOrder.count))
        for (i, button) in teamRoles.enumerated() where !button.isHidden {
            button.rect(x + itemWidth * CGFloat(i), 104 + tabShift, itemWidth - 6, 27)
            button.fill(i == editingRole ? accent.withAlphaComponent(0.13) : sidebarColor, radius: 7)
            button.contentTintColor = i == editingRole ? accent : .secondaryLabelColor
        }
        let y: CGFloat = (custom.isHidden ? 113 : 157) + shift
        custom.rect(x, 111 + shift, width, 29)
        line.rect(x, y, width, 1)
        let mid = (h - 221 - y) * 0.46 + y
        transcript.rect(x, y + 8, width, h - y - 215)
        empty.rect(x, mid - 37, width, 43)
        intro.rect(x, mid + 13, width, 26)
        hint.rect(x, mid + 47, width, 22)
        status.rect(x + 5, h - 201, width - (reconnect.isHidden ? 10 : 169), 23)
        reconnect.rect(w - 182, h - 208, 164, 31)
        composer.rect(x, h - 176, width, 124)
        composer.fill(.controlBackgroundColor, radius: 19, stroke: .separatorColor)
        editor.rect(8, 6, width - 16, 68)
        placeholder.rect(21, 14, width - 42, 30)
        files.rect(11, 80, 133, 33)
        code.rect(150, 84, 83, 24)
        policy.rect(234, 80, 146, 33)
        quote.rect(384, 80, 153, 33)
        send.rect(width - 160, 80, 150, 33)
        destination.rect(x + 5, h - 38, width - 10, 23)
        mentions.rect(x, h - 211 - mentions.height, min(width, 628), mentions.height)
    }

    func layoutThreads() {
        let w = max(1, threadList.contentSize.width)
        threadItems.rect(0, 0, w, max(1, CGFloat(threadItems.subviews.count) * 36 + 2))
        for (i, button) in threadItems.subviews.enumerated() {
            button.rect(0, CGFloat(i) * 36, w, 33)
            let current = button.identifier?.rawValue == data.s("thread")
            button.fill(current ? accent.withAlphaComponent(0.11) : .clear, radius: 7)
        }
    }

    func updateThreads() {
        let q = search.stringValue.clean.lowercased()
        let all = data.rows("threads")
        let rows = all.filter { $0.b("archived") == archiveMode && (q.isEmpty || $0.s("title").lowercased().contains(q)) }
        recent.stringValue = archiveMode ? "Архив" : "Недавние"
        archived.title = archiveMode ? "Назад" : "Архив"
        noThreads.isHidden = !rows.isEmpty
        noThreads.stringValue = !q.isEmpty ? "Чаты не найдены." :
            archiveMode ? "В архиве пока пусто." : "Здесь появятся чаты за последние 7 дней."
        threadItems.subviews.forEach { $0.removeFromSuperview() }
        for (index, row) in rows.enumerated() {
            let id = row.s("id")
            let button = Click("  " + row.s("title"), "thread-\(index)", flat: true)
            button.identifier = NSUserInterfaceItemIdentifier(rawValue: id)
            button.toolTip = row.s("title")
            button.bind { [weak self] in self?.openThread(id) }
            threadItems.addSubview(button)
        }
        let current = all.first { $0.s("id") == data.s("thread") }
        title.stringValue = current?.s("title") ?? "Новый чат"
        title.toolTip = title.stringValue
        archive.title = ""
        archive.image = NSImage(systemSymbolName: current?.b("archived") == true ? "tray.and.arrow.up" : "archivebox",
                                accessibilityDescription: nil)
        for v in [archive, rename, fork] { v.isHidden = current == nil }
        layoutThreads()
        needsLayout = true
    }

    func rememberDraft() {
        let key = data.s("thread")
        drafts[key] = input.string.isEmpty ? nil : ComposerDraft(
            text: input.string, revision: app.setup.s("teamRevision"), tab: needsRecipient ? nil : selected)
    }
    func openThread(_ id: String) {
        guard !app.busyNow else { return }
        rememberDraft()
        app.request(["action": "openThread", "id": id])
    }
    func branch() {
        let selection = history.selectedRange()
        let rows = data.rows("messages")
        guard !rows.isEmpty else { return }
        rememberDraft()
        let i = selection.length > 0 ? activeRows.firstIndex(where: { NSLocationInRange(selection.location, $0) }) : nil
        let row = rows[i ?? (rows.count - 1)]
        app.request(["action": "fork", "thread": data.s("thread"), "revision": data.n("revision"), "id": row.s("id")])
    }
    func toggleList() { archiveMode.toggle(); updateThreads() }
    func toggleArchive() {
        guard let row = data.rows("threads").first(where: { $0.s("id") == data.s("thread") }) else { return }
        app.request(["action": "archive", "id": row.s("id"), "archived": !row.b("archived")])
    }
    func renameChat() {
#if CUSTOM_CONTROL_TESTS
        let value = ControlFixture.rename
#else
        let dialog = NSAlert()
        dialog.messageText = "Название чата"
        let field = entry("threadName", "До 76 символов")
        field.rect(0, 0, 345, 27)
        field.stringValue = title.stringValue
        dialog.accessoryView = field
        dialog.window.initialFirstResponder = field
        dialog.addButton(withTitle: "Сохранить")
        dialog.addButton(withTitle: "Отмена")
        guard dialog.runModal() == .alertFirstButtonReturn, !field.stringValue.clean.isEmpty else { return }
        let value = field.stringValue.clean
#endif
        if !value.isEmpty { app.request(["action": "rename", "id": data.s("thread"), "title": value]) }
    }
    func chooseFolder() {
        guard !app.busyNow else { return }
#if CUSTOM_CONTROL_TESTS
        if !ControlFixture.folder.isEmpty { app.request(["action": "project", "path": ControlFixture.folder]) }
#else
        let panel = NSOpenPanel()
        panel.title = primary ? "Проект Codex Custom" : "Проект для участников API"
        panel.message = "Выберите папку. Какие файлы передать модели, вы решите отдельно."
        panel.prompt = "Выбрать проект"
        panel.canChooseDirectories = true
        panel.canChooseFiles = false
        panel.allowsMultipleSelection = false
        panel.canCreateDirectories = false
        panel.resolvesAliases = false
        panel.beginSheetModal(for: app.window) { [weak self] response in
            guard let self, response == .OK, let url = panel.url else { return }
            self.app.request(["action": "project", "path": url.standardizedFileURL.path])
        }
#endif
    }
    func openFiles() {
        if project.isEmpty { chooseFolder() }
        else { app.showFiles(project.s("change").isEmpty ? "" : "diff") }
    }

    @objc func modelChanged() {
        if policy.indexOfSelectedItem == 2 { policy.selectItem(at: 0) }
        refresh()
    }
    @objc func toggleCode() {
        if code.state == .on && project.isEmpty { code.state = .off; chooseFolder() }
        refresh()
    }
    @objc func choosePolicy() {
        historyRecipient = current.s("alias") + "/" + targets.joined(separator: "/")
        if policy.indexOfSelectedItem == 2 && !app.confirm("Передать общую историю?",
            "Только для следующего запроса. Адресат получит до 24 последних сообщений, включая ответы других участников. Лимит истории — до 24 000 знаков.",
            "Разрешить") { policy.selectItem(at: 0) }
        refresh()
    }
    @objc func roleChanged() {
        if options.indices.contains(roles.indexOfSelectedItem) {
            let item = options[roles.indexOfSelectedItem]
            choices[roleTarget] = item.s("id")
            refresh()
            if !custom.isHidden { window?.makeFirstResponder(custom) }
        }
    }
    func textDidChange(_ notification: Notification) {
        if input.string.clean.isEmpty { needsRecipient = false }
        mentions.resume()
        refresh()
    }
    func textView(_ textView: NSTextView, doCommandBy selector: Selector) -> Bool {
        guard textView === input, !input.hasMarkedText(), !app.busyNow, !mentions.isHidden else { return false }
        switch selector {
        case #selector(NSResponder.moveDown(_:)): mentions.move(1)
        case #selector(NSResponder.moveUp(_:)): mentions.move(-1)
        case #selector(NSResponder.insertTab(_:)), #selector(NSResponder.insertNewline(_:)): mentions.accept()
        case #selector(NSResponder.cancelOperation(_:)): mentions.dismiss(); refresh()
        default: return false
        }
        return true
    }
    func controlTextDidChange(_ notification: Notification) {
        if notification.object as? NSTextField === custom {
            customText[visibleRole] = custom.stringValue
            refresh()
        } else { updateThreads() }
    }
    func choose(_ index: Int) {
        guard !app.busyNow, tabs.indices.contains(index) else { return }
        if selected != index && policy.indexOfSelectedItem == 2 { policy.selectItem(at: 0) }
        let route = resolve(selection: index)
        // A tab click acknowledges a restored draft only if the displayed
        // address actually resolves to that tab. Never rewrite the draft.
        needsRecipient = route.active != index || !route.warning.isEmpty
        selected = index
        refresh()
        window?.makeFirstResponder(input)
    }
    private func resolve(selection: Int) -> ChatRoute {
        ChatRoute(input.string, selected: selection, actors: actors, model: selectedModel,
                  delegate: app.setup.b("delegate"), orchestrator: choices[actors.first?.s("alias") ?? ""] == "orchestrator")
    }
    func refresh() {
        guard !actors.isEmpty else { return }
        let selection = selectedModel
        if lastModel != selection.id {
            lastModel = selection.id
            model.toolTip = selection.id
            efforts = selection.efforts
            effort.options(selection.labels)
            effort.selectItem(at: efforts.firstIndex(of: selection.preferred) ?? 0)
        }
        let route = resolve(selection: selected)
        active = route.active
        namedOrder = route.namedOrder
        body = route.body
        possibleMention = route.possibleMention
        warning = hasModel ? route.warning : "Выберите подтверждённую модель для этого профиля."
        if needsRecipient && warning.isEmpty {
            warning = active != selected ? "Обращение и вкладка не совпадают. Выберите вкладку адресата." :
                "Подтвердите адресата черновика. Нажмите на его вкладку."
        }
        let order = targets.isEmpty ? [] : [current.s("alias")] + targets
        if order != roleOrder {
            roleOrder = order
            editingRole = order.count > 1 ? 1 : 0
        }
        for (i, button) in teamRoles.enumerated() {
            button.isHidden = !order.indices.contains(i)
            if button.isHidden { continue }
            let name = order[i]
            let participant = i == 0 ? primaryName : name
            let role = options.first { $0.s("id") == choices[name] }?.s("title") ?? "Без роли"
            button.title = participant + "  ·  " + role
            button.setAccessibilityLabel(button.title)
            button.isEnabled = !app.busyNow
            button.toolTip = button.title
        }
        if policy.indexOfSelectedItem == 2 && historyRecipient != current.s("alias") + "/" + targets.joined(separator: "/") {
            policy.selectItem(at: 0)
        }
        let busy = app.busyNow
        mentions.refresh(self)
        for v in [empty, intro, hint] { v.isHidden = !mentions.isHidden || !activeRows.isEmpty }
        details.isEnabled = !busy && data.rows("messages").contains { !$0.p("delivery").isEmpty }
        plain.isEnabled = !busy && data.rows("messages").contains { !$0.b("user") && !$0.b("notice") }
        placeholder.isHidden = !input.string.isEmpty
        let multi = !targets.isEmpty
        for (i, tab) in tabs.enumerated() {
            let caption: String
            if i < actors.count {
                caption = tabs.count > 4 && !actors[i].b("primary") ? actors[i].s("alias") : actorTitle(actors[i])
            } else {
                let t = groups[i - actors.count]
                caption = t.count == 1 ? "\(primaryName) + \(t[0])" : "Команда"
            }
            tab.title = caption
            tab.toolTip = i < actors.count ? actorTitle(actors[i]) : groups[i - actors.count].joined(separator: " → ")
            tab.setAccessibilityLabel(caption)
            tab.isEnabled = !busy
        }
        let shortName = editingRole == 0 ? primaryName : roleTarget
        roleLabel.stringValue = order.isEmpty || shortName.count > 5 ? "Роль" : shortName
        roleLabel.toolTip = "Роль участника " + roleTarget
        roles.toolTip = "Роль участника " + roleTarget
        let role = choices[roleTarget] ?? ""
        roles.selectItem(at: options.firstIndex { $0.s("id") == role } ?? 0)
        if visibleRole != roleTarget {
            visibleRole = roleTarget
            custom.stringValue = customText[visibleRole] ?? ""
        }
        custom.isHidden = role != "custom"
        if !custom.isHidden && custom.stringValue.clean.isEmpty { warning = "Укажите свою инструкцию для \(visibleRole)." }
        code.isEnabled = !busy && project.s("change").isEmpty
        if !code.isEnabled && !busy { code.state = .off }
        if input.string.unicodeScalars.count > 8000 { warning = "Сократите запрос до 8 000 символов." }
        if !project.s("change").isEmpty { files.title = "Изменения" }
        else { files.title = attached.isEmpty ? "Файлы" : "Файлы · \(attached.count)" }
        folder.title = project.isEmpty ? "Выбрать проект" : project.s("project")
        folder.toolTip = project.isEmpty ? "Открыть папку" : "Сменить проект · " + project.s("project")
        let canStop = ["send", "sequence", "check"].contains(app.busy)
        let command = localCommand
        if let command { warning = command.problem }
        let ready = (!body.isEmpty || command != nil) && warning.isEmpty
        send.isEnabled = busy ? canStop && !stopping : ready
        send.emphasize(busy ? (stopping ? "Останавливаю…" : canStop ? "Остановить" : "Ожидаю…") :
            command != nil ? "Открыть" : multi ? (targets.count == 1 ? "Поручить \(targets[0])" : "Запустить") :
            code.state == .on ? "Предложить" : "Отправить")
        input.isEditable = !busy
        for control in [create, folder, flow, commands, prefs, rename, archive, fork, roles, custom, files, model,
                        effort, quote, policy, reconnect] as [NSControl] { control.isEnabled = !busy }
        quote.isHidden = lastReply.isEmpty
        let target = actorTitle(current)
        if multi {
            let route = [primaryName] + targets.compactMap { name in
                external.first { $0.s("alias") == name }.map { actorTitle($0) }
            } + [primaryName]
            let count = targets.count == 1 ? "1 платный запрос" : "\(targets.count) платных запроса"
            destination.stringValue = count + "   ·   " + route.joined(separator: "  →  ") +
                (attached.isEmpty ? "" : "   ·   файлов \(attached.count)")
        } else {
            let privacy = policy.indexOfSelectedItem == 0 ? "без истории" :
                policy.indexOfSelectedItem == 1 ? "история этого участника" : "общая история"
            destination.stringValue = (current.b("primary") ? "" : "1 платный запрос   ·   ") + target + "   ·   " + privacy +
                (attached.isEmpty ? "" : "   ·   файлов \(attached.count)")
        }
        if let command { destination.stringValue = "Локально   ·   " + command.title }
        destination.toolTip = destination.stringValue
        destination.textColor = multi ? accent : .secondaryLabelColor
        if busy { progressStatus() }
        else if !mentions.isHidden { setStatus("↑ ↓  Выбор      Enter  Подставить имя      Esc  Закрыть") }
        else if !warning.isEmpty { setStatus(warning, error: true) }
        else if !possibleMention.isEmpty { setStatus("«\(possibleMention)» в начале текста. Перед отправкой уточним адресата.") }
        else if !reconnect.isHidden && status.textColor == .systemRed { }
        else if !project.s("change").isEmpty { setStatus("Правки готовы к просмотру. Исходные файлы ещё не изменены.") }
        else if !attached.isEmpty { setStatus("К сообщению будут приложены выбранные файлы.") }
        else { setStatus("") }
        needsLayout = true
    }

    func setStatus(_ text: String, error: Bool = false) {
        status.stringValue = text
        status.toolTip = text
        status.textColor = error ? .systemRed : .secondaryLabelColor
    }
    // The local timer displays time only. Advancement requires a delivered row.
    func beginProgress(_ request: Packet) {
        guard ["send", "sequence"].contains(request.s("action")) else { return }
        endProgress()
        func recipient(_ name: String) -> String {
            actors.first { $0.s("alias") == name }.map { actorTitle($0) } ?? name
        }
        let targets = request.strings("targets")
        if request.s("action") == "sequence" {
            phases = request.rows("steps").map { "Жду ответ от " + recipient($0.s("alias")) }
        } else if targets.isEmpty {
            phases = ["Жду ответ от " + recipient(request.s("alias"))]
        } else {
            for name in targets {
                phases.append("\(primaryName) готовит бриф для \(name)")
                phases.append("Жду ответ от " + recipient(name))
            }
            phases.append(primaryName + (request.b("coding") ? " готовит правки" : " проверяет результат"))
        }
        phaseStart = ProcessInfo.processInfo.systemUptime
        progressTimer = Timer.scheduledTimer(withTimeInterval: 1, repeats: true) { [weak self] _ in self?.progressStatus() }
    }
    func advanceProgress(_ delivery: Packet) {
        guard delivery.n("step") == phase + 1, delivery.n("total") == phases.count else { return }
        phase += 1
        phaseStart = ProcessInfo.processInfo.systemUptime
        progressStatus()
    }
    func stopProgress() {
        guard !phases.isEmpty else { return }
        stopping = true
        refresh()
    }
    func endProgress() {
        progressTimer?.invalidate()
        progressTimer = nil
        stopping = false
        phase = 0
        phases.removeAll()
    }
    private func progressStatus() {
        guard !phases.isEmpty else { setStatus("Выполняю…"); return }
        if stopping {
            setStatus("Останавливаю. Уже отправленный запрос может завершиться. Дальнейшие шаги отменены.")
        } else if !phases.indices.contains(phase) {
            setStatus("Сохраняю результат…")
        } else {
            let seconds = Int(ProcessInfo.processInfo.systemUptime - phaseStart)
            let step = phases.count > 1 ? "Шаг \(phase + 1) из \(phases.count)  ·  " : ""
            setStatus(step + phases[phase] + "  ·  \(seconds) с")
        }
    }
    func restartTranscript() {
        history.textStorage?.setAttributedString(NSAttributedString(string: ""))
        lastReply = ""
        activeRows = []
        let rows = data.rows("messages")
        let show = rows.contains { !$0.p("delivery").isEmpty }
        details.isEnabled = !app.busyNow && show
        details.title = show && receiptsVisible ? "Скрыть детали" : "Детали ответов"
        details.setAccessibilityLabel(details.title)
        details.contentTintColor = receiptsVisible && show ? accent : .labelColor
        plain.title = rawText ? "С форматированием" : "Исходный текст"
        plain.setAccessibilityLabel(plain.title)
        plain.contentTintColor = rawText ? accent : .labelColor
        plain.toolTip = rawText ? "Оформить заголовки и код" : "Показать ответ дословно, включая разметку"
        for v in [empty, intro, hint] { v.isHidden = !mentions.isHidden || !rows.isEmpty }
        for row in rows { append(row, scroll: false) }
        updateThreads()
        history.scrollToEndOfDocument(nil)
        quote.isHidden = lastReply.isEmpty
    }
    func deliveryLine(_ d: Packet) -> String {
        let transport = ["codex": "Codex", "api": "API", "cli": "CLI"][d.s("transport")] ?? ""
        let role = options.first { $0.s("id") == d.s("role") }?.s("title") ?? ""
        let operation = ["brief": "Бриф", "handoff": "Исполнение", "review": "Проверка",
                         "sequence": "Шаг", "proposal": "Предложение правок"][d.s("operation")]
        var fields = [transport, d.s("model") == "CLI" ? "" : d.s("model"), role]
        if let op = operation {
            fields.append(d.n("total") > 1 ? "\(op) \(d.n("step"))/\(d.n("total"))" : op)
        }
        let input: String
        switch d.s("policy") {
        case "prior": input = "ответ шага \(d.n("from"))"
        case "brief": input = "бриф"
        case "results": input = "ответы команды"
        case "shared": input = "общий тред · сообщений \(d.n("history"))"
        case "continue": input = "свой диалог · сообщений \(d.n("history"))"
        default: input = "без истории"
        }
        fields.append(input)
        if !d.s("rule").isEmpty && d.b("accepted") {
            fields.append("✓ " + Step.labelFor(d.s("rule")))
        }
        if d.n("files") > 0 { fields.append("файлов \(d.n("files"))") }
        fields.append(String(format: "%.1f с", Double(d.n("duration_ms")) / 1000))
        fields.append("#" + String(d.s("dispatch").prefix(8)))
        return fields.filter { !$0.isEmpty }.joined(separator: "  ·  ")
    }
    func append(_ row: Packet, scroll: Bool = true) {
        for v in [empty, intro, hint] { v.isHidden = true }
        let text = row.s("text")
        let author = row.s("author")
        let color: NSColor = row.b("notice") ? .systemRed : row.b("user") ? .secondaryLabelColor :
            row.p("delivery").s("transport") == "codex" ? accent : .systemIndigo
        if !row.b("user"), !row.b("notice") { lastReply = text }
        let rangeStart = history.textStorage?.length ?? 0
        let head = NSMutableParagraphStyle()
        head.paragraphSpacing = 5
        let block = NSMutableAttributedString(string: author + "\n", attributes: [
            .font: NSFont.systemFont(ofSize: 13, weight: .semibold), .foregroundColor: color, .paragraphStyle: head])
        block.append(MessageText.render(text, formatted: !rawText && !row.b("user") && !row.b("notice")))
        let delivery = row.p("delivery")
        if !delivery.s("rule").isEmpty && !delivery.b("accepted") {
            let failed = "Цепочка остановлена. Не пройдена проверка «" + Step.labelFor(delivery.s("rule")) + "».\n"
            block.append(NSAttributedString(string: failed, attributes: [
                .font: NSFont.systemFont(ofSize: 13, weight: .medium), .foregroundColor: NSColor.systemRed,
                .paragraphStyle: head]))
        }
        if receiptsVisible && !delivery.isEmpty {
            block.append(NSAttributedString(string: deliveryLine(delivery) + "\n", attributes: [
                .font: NSFont.systemFont(ofSize: 12, weight: .medium), .foregroundColor: NSColor.secondaryLabelColor,
                .paragraphStyle: head]))
        }
        block.append(NSAttributedString(string: "\n", attributes: [.font: NSFont.systemFont(ofSize: 10)]))
        history.textStorage?.append(block)
        activeRows.append(NSRange(location: rangeStart, length: block.length))
        if scroll { history.scrollToEndOfDocument(nil) }
    }
    func insertReply() {
        guard !app.busyNow else { return }
        let selected = history.selectedRange()
        let value = selected.length == 0 ? lastReply : (history.string as NSString).substring(with: selected)
        guard !value.isEmpty else { return }
        let quote = value.components(separatedBy: "\n").map { "> " + $0 }.joined(separator: "\n")
        input.string = input.string + (input.string.isEmpty ? "" : "\n") + quote
        refresh()
        window?.makeFirstResponder(input)
        input.setSelectedRange(NSRange(location: (input.string as NSString).length, length: 0))
    }
    func choice(_ name: String) -> Any {
        if choices[name] == "custom" { return ["custom": customText[name] ?? ""] }
        return choices[name] ?? ""
    }
    func turn() -> Packet {
        ["request": UUID().uuidString.replacingOccurrences(of: "-", with: "").lowercased(),
         "thread": data.s("thread"), "revision": data.n("revision"), "model": selectedModel.id, "effort": effortName]
    }
    func submit() {
        if app.busyNow { app.stop(); return }
        refresh()
        guard send.isEnabled else { NSSound.beep(); return }
        if let command = localCommand {
            guard command.problem.isEmpty else { return }
            input.string = ""
            refresh()
            perform(command)
            return
        }
        var values: Packet = [:]
        for actor in actors {
            let name = actor.s("alias")
            if name != current.s("alias") && !targets.contains(name) && choices[name] == "custom"
                && (customText[name] ?? "").clean.isEmpty {
                values[name] = ""
                continue
            }
            if choices[name] == "custom", (customText[name] ?? "").clean.isEmpty {
                setStatus("Заполните инструкцию для \(name) или выберите готовую роль.", error: true)
                return
            }
            values[name] = choice(name)
        }
        if !possibleMention.isEmpty {
            let heading = targets.isEmpty ? "Отправить участнику \(actorTitle(current))?" : "Отправить задание команде?"
            let explanation = "«\(possibleMention)» останется частью текста. Для обращения к участнику начните с @имя.\n\n"
            guard app.confirm(heading, explanation + destination.stringValue,
                              "Отправить", cancelFirst: true) else { return }
        }
        let receivers = attached.isEmpty ? [] : current.b("primary") ? targets : [current.s("alias")]
        if !receivers.isEmpty {
            let team = !targets.isEmpty
            let heading = team ? "Передать файлы команде?" : "Передать файлы участнику \(actorTitle(current))?"
            let description = team ? destination.stringValue +
                "\nКаждый участник получит текст выбранных файлов. Список действует только для этого запроса." :
                "Провайдер получит текст этих файлов."
            guard app.confirm(heading, description + "\n\n" + attached.joined(separator: "\n"), "Передать") else { return }
        } else if targets.count > 1 && !app.confirm("Поручить задачу участникам команды?", destination.stringValue +
                "\nКаждый следующий бриф будет составлен с учётом предыдущего ответа.",
                "Запустить") { return }
        var packet = turn()
        packet["action"] = "send"
        packet["alias"] = current.s("alias")
        packet["choices"] = values
        packet["targets"] = targets
        packet["text"] = body
        packet["coding"] = code.state == .on
        packet["policy"] = ["fresh", "continue", "shared"][max(policy.indexOfSelectedItem, 0)]
        if policy.indexOfSelectedItem == 2 { policy.selectItem(at: 0) }
        packet["attachments"] = attached
        packet["fileRecipients"] = receivers
        app.request(packet)
    }
    func receive(_ reply: Packet) {
        let action = reply.s("action")
        let success = reply.s("status") == "ok"
        if let latest = reply["chat"] as? Packet {
            if latest.s("thread") != data.s("thread") {
                input.undoManager?.removeAllActions()
                let draft = drafts.removeValue(forKey: latest.s("thread"))
                input.string = draft?.text ?? ""
                policy.selectItem(at: 0)
                let tab = draft?.selection(revision: app.setup.s("teamRevision"), count: tabs.count)
                needsRecipient = draft != nil && tab == nil
                selected = tab ?? 0
                code.state = .off
            }
            data = latest
            restartTranscript()
        }
        if let value = reply["project"] as? Packet { project = value }
        if let list = reply["sequences"] as? Packet { saved = list }
        if action == "send" && success {
            input.string = ""
            drafts[data.s("thread")] = nil
            input.undoManager?.removeAllActions()
            if !project.s("change").isEmpty { code.state = .off }
        }
        let rejected = reply.s("machine_error_code") == "WBP_CUSTOM_OUTPUT_MISMATCH"
        reconnect.isHidden = success || rejected || !["send", "sequence"].contains(action)
        refresh()
        if !success {
            let message = reply.s("human_message")
            setStatus(message, error: true)
            if !rejected && ["send", "sequence"].contains(action) {
                append(["author": "Ошибка", "text": message, "notice": true])
            }
            return
        }
        if action == "project" && app.files == nil { app.showFiles() }
        if action == "send" && !project.s("change").isEmpty { app.showFiles("diff") }
        if action == "fork" { policy.selectItem(at: 1); refresh() }
        if action == "send" && app.page === self { window?.makeFirstResponder(input) }
    }
}
