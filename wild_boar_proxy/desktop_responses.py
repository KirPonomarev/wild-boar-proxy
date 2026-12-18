# SPDX-FileCopyrightText: 2026 Kirill Ponomarev
# SPDX-License-Identifier: AGPL-3.0-or-later
"""One local Responses endpoint for the lifetime of a verified API-only window.

Accept just interactive turns from that launch. Never proxy the original HTTP
request or its metadata. Each provider sees only an addressed task through
the same verified WBP adapter as an explicit MCP ask.
"""
from __future__ import annotations

from collections import Counter, OrderedDict
from dataclasses import dataclass
import fcntl
import hashlib
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
import re
import secrets
from threading import Event, Thread
import time
import uuid

from . import desktop_panel
from .custom_local import check_text, write_record
from .custom_providers import _valid_model
from .desktop_mcp import decode, encode
from .desktop_team import DesktopTeam, _CHANGED, _NATIVE, _fold
from .workflow_companion import CompanionError, _private_directory, _private_file

WINDOW_ENV = "WBP_DIRECT_WINDOW"
WINDOW_HEADER = "X-WBP-Window"
_LIMIT = 4 * 1024 * 1024
_UNAVAILABLE = "WBP остановил запрос. Проверьте окно и модель в Кабане."
_DELIVERY_LOST = "Ответ получен, но окно больше не подтверждено. Повтор может привести к двойному списанию."
_INPUT = "Для запроса через WBP отправьте текст без вложений и закрытых данных."
_DUPLICATE = "WBP уже принял этот ход. Повторный платный вызов остановлен."
_TEXT_ONLY = "В «Только API» доступны обычные сообщения. Служебный или структурированный запрос не отправлен."
_INTERNAL = re.compile(
    r"<(?:environment_context|permissions[ _]|skills_instructions|app-context|user_instructions|"
    r"subagent_notification|turn_aborted|system-reminder|ide_context|sandbox_mode|context_fragment)"
    r"|^# AGENTS\.md instructions for |^# Files mentioned by the user:", re.I | re.M)
# Include decomposed accents and the compatibility forms of '-' and '_'
# before folding, so a pasted fullwidth name cannot bypass the picker check.
_LETTER = r"[\w\u0300-\u036f\ufe33\ufe34\ufe4d-\ufe4f\ufe63\uff0d\uff3f-]"
_WORD = _LETTER + "+"
# End a whole word at punctuation and emoji too. Otherwise a final smiley
# can hide the last word of a name and make a shorter alias win.
_BOUNDARY = r"(?!" + _LETTER + ")"
_ADDRESS = re.compile(r"^([@＠]?[^\S\r\n]*)((?:agent|агент)[^\S\r\n]+\d+|" + _WORD +
                      r"(?:\." + _WORD + r")*)" + _BOUNDARY, re.I)
_NEXT_WORD = re.compile(r"[^\S\r\n]+" + _WORD + _BOUNDARY)
_HORIZONTAL = re.compile(r"^[^\S\r\n]+")
_NAME_SEPARATORS = (":", ",", "：", "，", "—", "–", "\n", "\r", "- ", "-\t")
_SEPARATORS = _NAME_SEPARATORS + ("!", "?", "！", "？", ".", ";", "…")
_JOIN = re.compile(r"^(?:(?:и|или|либо|а\s+также|and|or|as\s+well\s+as)(?=\s|@)|[&+/|])\s*", re.I)
_HELLO = r"[👋\U0001f600-\U0001f64f]"
_PAUSE = r"(?:[\s:,.!?;—–…，：！？)）🏻-🏿\ufe0f]|" + _HELLO + ")"
_PAUSES = re.compile(r"^(?:" + _PAUSE + r"|-(?=\s|$))+")
_GREETING = re.compile(
    r"^(?:" + _HELLO + r"|(?:всем\s+привет|привет(?:ствую|ик)?|здравствуй(?:те)?|добрый\s+(?:день|вечер)"
    r"|доброе\s+утро|доброй\s+ночи"
    r"|доброго\s+(?:дня|утра|вечера|времени\s+суток)|пожалуйста|бро|братан|слушай(?:те)?|эй"
    r"|(?:hi|hello|hey)(?:\s+there)?|good\s+(?:morning|afternoon|evening|night)|please)"
    r"(?=" + _PAUSE + r"))", re.I
)
_LOCAL = {"/team", "/status", "/model", "/roles", "/help"}
_ONCE = {"критиком": "reviewer", "ревьюером": "reviewer", "тестировщиком": "tester",
         "планировщиком": "planner", "разработчиком": "developer", "исследователем": "researcher",
         "аналитиком": "reasoner", "сканером": "scanner", "оркестратором": "orchestrator"}
_SPOKEN = re.compile(r"^на этот раз\s+(выступи|будь)\s+([\w-]+)(?=$|[\s,.:;!?…—–])", re.I)
_USAGE = "Запрос не отправлен. Укажите роль, одного участника и задачу. Пример — /review @Дип, проверь сумму."


def _after_address(rest):
    # A separate dash can introduce a task. Keep negative numbers intact.
    return _PAUSES.sub("", rest, count=1)


def _control(text):
    return text.startswith("/") or text.casefold().startswith("$wbp")


def _custom_step(text):
    """The panel inserts JSON strings. Never split inside an escaped quote."""
    error = CompanionError("WBP_DIRECT_COMMAND", "Пример — /custom @Дип «Ответь кратко» Проверь сумму.")
    if text.startswith('"'):
        try:
            instruction, end = json.JSONDecoder().raw_decode(text)
            instruction.encode("utf-8")
        except (ValueError, UnicodeError):
            raise error from None
    elif text.startswith(("«", "“")):
        end = text.find("»" if text[0] == "«" else "”", 1) + 1
        instruction = text[1:end - 1]
        if not end or text[0] in instruction:
            raise error
    else:
        raise error
    instruction = check_text(instruction.strip(), 4096)
    if _INTERNAL.search(instruction) or not text[end:end + 1].isspace():
        raise error
    return instruction, text[end:].strip()


# An unbound first word followed by punctuation could be a retired name.
# Permit common prose only after checking the actual roster.
_OPENERS = frozenset({
    "привет", "здравствуй", "здравствуйте", "спасибо", "пожалуйста", "скажи",
    "подскажи", "ответь", "проверь", "объясни", "расскажи", "смотри", "слушай",
    "помоги", "помогите", "уточни", "уточните", "оцени", "сравни", "проверьте",
    "можешь", "можете", "подскажите", "объясните", "скажите", "посчитай",
    "да", "нет", "хорошо", "ладно", "например", "модель", "вот", "ок",
    "продолжи", "продолжай", "продолжите", "continue", "resume",
    "hi", "hello", "hey", "thanks", "please", "yes", "no", "ok", "okay",
})
_PROSE = _OPENERS | {
    "покажи", "сделай", "передай", "напиши", "дай", "как", "когда", "сколько", "почему",
    "зачем", "что", "где", "кто", "давай", "разбери", "переведи", "вычисли", "найди",
    "на", "вопрос", "ответ", "у", "мне", "я", "мы", "если", "ты", "можно", "спроси",
    "what", "why", "how", "can", "show", "write", "check", "explain", "tell", "i", "if",
}
_QUESTION_WORDS = frozenset({
    "какой", "какая", "какое", "какие", "какую", "какого", "какому", "каким",
    "каком", "каких", "какими", "какою", "кого", "кому", "кем", "чем",
    "чего", "чему", "чей", "чья", "чьё", "чье", "чьи", "куда", "откуда",
    "which", "who", "whose", "where", "when",
})


def _unknown_compound(label: str, rest: str) -> bool:
    """Check only the opening name-sized phrase, never scan a task for people."""
    if not label or not label[0].isalpha() or label in _PROSE:
        return False
    size = len(label)
    while size < 30 and (word := re.match(_WORD, rest)):
        size += 1 + len(_fold(word[0]))
        if size > 30:
            break
        rest = rest[word.end():]
        space = _HORIZONTAL.match(rest)
        if space:
            rest = rest[space.end():]
        if rest.startswith(_NAME_SEPARATORS):
            # A comma in "какое число больше, 3 или 8?" separates the
            # alternatives. Explicit mentions and real names were checked
            # before this fallback. A colon still marks a possible address.
            if (label in _QUESTION_WORDS and rest.startswith((",", "，"))
                    and rest.rstrip().endswith(("?", "？"))):
                return False
            return True
        if not space:
            break
    return False


def models(team: DesktopTeam) -> dict[str, dict]:
    """Distinct picker entries even when two named actors use one model."""
    if not team.direct or not team.targets:
        raise ValueError
    return picker_entries(team.descriptions)


def picker_entries(descriptions: list[dict]) -> dict[str, dict]:
    counts = Counter(row["model"] for row in descriptions)
    result = {}
    for i, row in enumerate(descriptions, 1):
        model = row["model"]
        if not _valid_model(model):
            raise ValueError
        slug = model if counts[model] == 1 else f"wbp-slot-{i}-{model}"
        if slug in result:
            raise ValueError
        result[slug] = row
    return result


def catalogue(entries: dict) -> dict:
    return {"models": [
        {"slug": slug, "display_name": f'{actor["name"]} · {actor["model"]}',
         "base_instructions": "Respond to the user in the current conversation.",
         "supported_reasoning_levels": [], "shell_type": "shell_command",
         "visibility": "list", "supported_in_api": True, "priority": index,
         "support_verbosity": False, "truncation_policy": {"mode": "tokens", "limit": 10000},
         "experimental_supported_tools": []}
        for index, (slug, actor) in enumerate(entries.items())]}


def _id(value: str) -> str:
    if not isinstance(value, str) or str(uuid.UUID(value)) != value:
        raise ValueError
    return value


def _text(item, role, kind):
    if (not isinstance(item, dict) or item.get("type") != "message" or item.get("role") != role
            or not isinstance(item.get("content"), list) or len(item["content"]) != 1):
        raise ValueError
    block = item["content"][0]
    if not isinstance(block, dict) or block.get("type") != kind or not isinstance(block.get("text"), str):
        raise ValueError
    return block["text"]


def _digest(question, answer):
    return hashlib.sha256(encode({"question": question, "answer": answer})).digest()


def _plain_output(body: dict) -> bool:
    # A title/summary can arrive as a new root turn. This adapter can deliver
    # plain text only. Decide from the envelope, never the words of the prompt.
    if body.get("background", False) is not False or "response_format" in body or "output_schema" in body:
        return False
    text = body.get("text", {})
    return (isinstance(text, dict) and not text.keys() - {"verbosity", "format"}
            and text.get("verbosity") in (None, "low", "medium", "high")
            and text.get("format") in (None, {"type": "text"}))


# Guard short, context-only requests. A self-contained question with a
# supplied extract, expression or code block is still an ordinary task.
_FOLLOWUP = re.compile(
    r"(?:пожалуйста,? )?(?:дальше|дополни (?:свой|предыдущий) ответ"
    r"|продолж(?:и|ай|айте|ите|ить)(?:, пожалуйста,)?"
    r"(?: (?:с (?:того места,? где (?:мы )?остановились|последнего шага)"
    r"|(?:(?:прошл\w*|предыдущ\w*|последн\w*|этот|эту|свой) )?"
    r"(?:расч[её]т|диалог|ответ|задачу|обсуждение|разговор|анализ|текст|пример|код|решение)))?"
    r"(?: без повторов| и покажи результат)?"
    r"|(?:please )?(?:continue|go on|resume)(?: where (?:you|we) left off"
    r"| (?:the )?(?:previous|last) (?:answer|task|calculation))?)"
    r"(?:,? (?:пожалуйста|please))?[.!?…]*", re.I
)


def _claim_turn(path, thread, turn):
    """Reserve before sending. A failed or interrupted delivery remains spent."""
    digest = hashlib.sha256(f"{thread}:{turn}".encode("ascii")).hexdigest()
    try:
        if path.parent.resolve(strict=True) != path.parent or not _private_directory(path.parent):
            raise ValueError
        # Lock the stable directory inode, not the atomically replaced file.
        fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            now = int(time.time())
            try:
                record = decode(_private_file(path, 1_000_000) + b"\n", 1_000_001)
            except FileNotFoundError:
                record = {"version": 1, "turns": {}}
            entries = record.get("turns")
            if (set(record) != {"version", "turns"} or type(record["version"]) is not int
                    or record["version"] != 1 or not isinstance(entries, dict) or len(entries) > 10000
                    or any(not re.fullmatch("[0-9a-f]{64}", key) or type(ts) is not int or ts <= 0
                           for key, ts in entries.items())):
                raise ValueError
            active = {key: ts for key, ts in entries.items() if ts > now - 7 * 86400}
            if digest in active:
                raise CompanionError("WBP_DIRECT_REPLAY", _DUPLICATE)
            if len(active) >= 10000:
                raise ValueError
            active[digest] = now
            write_record(path, {"version": 1, "turns": active})
            os.fsync(fd)
        finally:
            os.close(fd)
    except CompanionError:
        raise
    except (OSError, ValueError, RecursionError):
        raise CompanionError("WBP_DIRECT_JOURNAL", "Не удалось проверить журнал повторов WBP. Запрос не отправлен.") from None


@dataclass(frozen=True)
class _Address:
    marked: bool
    label: str
    rest: str


class DirectTurns:
    def __init__(self, team):
        self.team = team
        self.entries = models(team)
        self.names = set(team.targets) | team.ambiguous_names | _NATIVE
        self.prefixes = {name[:i] for name in self.names for i, char in enumerate(name) if char == " "}
        self.seen = set()
        # Only fingerprints of confirmed exchanges survive between turns.
        self.history = OrderedDict()

    def _address(self, text: str) -> _Address | None:
        """Return the longest declared address with offsets in the original text."""
        first = _ADDRESS.match(text)
        if not first:
            return None
        start, end = first.span(2)
        best = end
        while _fold(text[start:end]) in self.prefixes:
            word = _NEXT_WORD.match(text, end)
            if not word:
                break
            end = word.end()
            if _fold(text[start:end]) in self.names:
                best = end
        # Slice the original text. Unicode folding can change the name length.
        return _Address(bool(first[1]), _fold(text[start:best]), _HORIZONTAL.sub("", text[best:]))

    def _after_greetings(self, text):
        """Look only at an opening salutation, never search inside the task."""
        while greeting := _GREETING.match(text):
            candidate = self._address(text)
            if candidate and candidate.label in self.names:
                break
            text = _after_address(text[greeting.end():])
        return text

    def _recipient_list(self, rest, *, first_known):
        """Only inspect the address prefix. Names inside a task are content."""
        comma = rest.startswith((",", "，"))
        tail = _after_address(rest)
        if first_known:
            tail = self._after_greetings(tail)
        join = _JOIN.match(tail)
        if join:
            tail = tail[join.end():]
        if tail.startswith(("@", "＠")):
            return bool(first_known or comma or join)
        if not (first_known or comma or join):
            return False
        other = self._address(tail)
        if not other:
            return False
        label, after = other.label, other.rest
        if label.isdecimal() and not after.startswith(":"):
            return False
        if first_known and join:
            return True
        member = label in self.team.targets or label in self.team.ambiguous_names
        if member or label in _NATIVE:
            return bool(join) or not after or after.startswith(_SEPARATORS) or (first_known and comma and member)
        # A second name can also be absent, for example "DIP, Kimi, …".
        return (first_known or bool(join)) and label not in _OPENERS and (
            after.startswith(_NAME_SEPARATORS) or _unknown_compound(label, after))

    def _check_address(self, alias, raw):
        """Validate the destination without rewriting the user's own message."""
        original = raw.strip()
        text = self._after_greetings(original)
        if _control(text):
            raise CompanionError("WBP_DIRECT_COMMAND", _USAGE)
        if _INTERNAL.search(text):
            raise ValueError
        match = self._address(text)
        if not match:
            if text.startswith(("@", "＠")):
                raise CompanionError("WBP_DIRECT_UNKNOWN", "После @ укажите имя участника и задание.")
            return
        at, label, rest = match.marked, match.label, match.rest
        # A number in an expression is not an agent number. A model can be
        # the subject of a sentence, e.g. "DeepSeek API работает?".
        if not at and label.isdecimal() and (not rest.startswith((":", ",")) or re.match(r":\d|,\s*\d", rest)):
            return
        explicit = bool(at or not rest or rest.startswith(_SEPARATORS))
        if label in self.team.ambiguous_names:
            raise CompanionError("WBP_DIRECT_AMBIGUOUS", "Имя подходит нескольким участникам. Укажите точное имя.")
        addressed = self.team.targets.get(label)
        if addressed is None:
            if (at or rest.startswith((":", "：")) or (label in _NATIVE and (explicit or text != original))
                    or (rest.startswith(_NAME_SEPARATORS) and label not in _OPENERS)
                    or re.fullmatch(r"(?:agent|агент)[ _]\d+", label)):
                raise CompanionError("WBP_DIRECT_UNKNOWN", "Адресат не подтверждён. Выберите модель и начните "
                                     "с @имени участника. Запрос не отправлен.")
        elif addressed["alias"] != alias:
            if text != original:
                raise CompanionError("WBP_DIRECT_AMBIGUOUS", "Выберите модель адресата в Codex.")
            raise CompanionError("WBP_DIRECT_DIFFERENT", "Сначала выберите модель адресата в Codex.")
        if self._recipient_list(rest, first_known=addressed is not None):
            raise CompanionError("WBP_DIRECT_AMBIGUOUS", "В «Только API» выберите одного адресата. Запрос не отправлен.")
        if addressed is None:
            if _unknown_compound(label, rest):
                raise CompanionError("WBP_DIRECT_UNKNOWN", "Имя не найдено. Начните с @имени из выбранной команды.")
            return
        task = _after_address(rest)
        if not task:
            raise CompanionError("WBP_DIRECT_EMPTY", "После имени добавьте задание.")
        if _control(self._after_greetings(task)):
            raise CompanionError("WBP_DIRECT_COMMAND", _USAGE)
        if _INTERNAL.search(task):
            raise ValueError
        return task

    def _step(self, alias, current):
        """Parse only the leading command. Never persist one-step instructions."""
        text = current.strip()
        if _control(text):
            text = re.sub(r"^\$wbp(?:\s+|$)", "", text, flags=re.I)
            parts = text.split(None, 1)
            commands = {r["command"]: r["value"] for r in desktop_panel.roster([])["roles"]}
            if len(parts) != 2 or parts[0] not in (*commands, "/custom") or not parts[1].startswith(("@", "＠")):
                raise CompanionError("WBP_DIRECT_COMMAND", _USAGE)
            task = self._check_address(alias, parts[1])
            if not task:
                raise CompanionError("WBP_DIRECT_COMMAND", _USAGE)
            if parts[0] == "/custom":
                instruction, task = _custom_step(task)
                fields = {"role": "custom", "instruction": instruction}
            else:
                fields = {"role": commands[parts[0]]}
        else:
            task = self._check_address(alias, text)
            once = _SPOKEN.match(task or text)
            if not once:
                return current, {}
            role = _ONCE.get(once[2].casefold())
            if not role and once[1].casefold() == "будь":
                return current, {}
            if not role:
                raise CompanionError("WBP_DIRECT_COMMAND", _USAGE)
            fields = {"role": role}
            task = (task or text)[once.end():].lstrip(" \t\r\n.,:;!?…—–")
        if not task or _control(task) or _INTERNAL.search(task) or self._check_address(alias, task):
            raise CompanionError("WBP_DIRECT_COMMAND", _USAGE)
        return task, fields

    def _local_info(self, alias, command):
        roster = desktop_panel.roster(self.team.descriptions)
        lines = [f"WBP · Только API · выбран {alias}"]
        for row in roster["participants"]:
            lines.append(" · ".join(row[k] for k in ("name", "provider", "model", "role")))
        if command in ("/roles", "/help"):
            lines += [r["command"] + " · " + r["title"] for r in roster["roles"]]
            lines += ["/custom · Своя инструкция", f"На один шаг — /review @{alias}, проверь расчёт"]
        return "\n".join(lines)

    def _context(self, key, inputs, current) -> tuple[str, tuple[str, ...]]:
        # Codex replays arbitrary native history, project details, skills and tool
        # output. Reuse only a matching suffix of *our own* confirmed text pairs.
        pairs = []
        size = len(current)
        for offset, fingerprint in enumerate(reversed(self.history.get(key, ())), 1):
            if len(inputs) < 2 * offset + 1:
                break
            try:
                question = _text(inputs[-2 * offset - 1], "user", "input_text")
                answer = _text(inputs[-2 * offset], "assistant", "output_text")
            except ValueError:
                break
            if _digest(question, answer) != fingerprint:
                break
            # Use the same context budget in both modes.
            size += len(question) + len(answer) + len("Пользователь: \nОтвет: \n")
            if size > 7800:
                break
            pairs.append((question, answer))
        if not pairs:
            self._require_context(key[1], current)
            return current, ()
        pairs.reverse()
        if self.team.roles[key[1]] == "free":
            # Validate the full text through the normal workflow. Preserve
            # message boundaries separately, never parse them from user text.
            dialogue = tuple(part for q, a in pairs for part in (q.strip(), a)) + (current.strip(),)
            return "\n".join(dialogue), dialogue
        history = "".join(f"Пользователь: {q}\nОтвет: {a}\n" for q, a in pairs)
        return f"Предыдущие реплики с этим участником:\n{history}\nТекущее задание:\n{current}", ()

    def _require_context(self, alias, text):
        text = self._after_greetings(text.strip())
        match = self._address(text)
        if match and self.team.targets.get(match.label, {}).get("alias") == alias:
            text = self._after_greetings(_after_address(match.rest))
        if _FOLLOWUP.fullmatch(" ".join(text.split())):
            raise CompanionError("WBP_DIRECT_CONTEXT", "Контекст не подтверждён. Вставьте цитату или полное задание. Запрос не отправлен.")

    def send(self, body, meta, thread):
        # The active role determines how verified history is represented.
        # Hold the same reservation through context selection and dispatch.
        with self.team.reserve() as request:
            return self._send(body, meta, thread, request)

    def _send(self, body, meta, thread, request):
        model, inputs = body["model"], body["input"]
        turn = _id(meta["turn_id"])
        if (_id(thread) != meta["thread_id"] or meta.get("request_kind") != "turn"
                or meta.get("agent_name") != "/root" or meta.get("model") != model
                or model not in self.entries or body.get("stream") is not True
                or body.get("previous_response_id") or not isinstance(inputs, list) or not inputs):
            raise ValueError
        if not _plain_output(body):
            raise CompanionError("WBP_DIRECT_TEXT_ONLY", _TEXT_ONLY)
        current = check_text(_text(inputs[-1], "user", "input_text"))
        if _INTERNAL.search(current.lstrip()):
            raise ValueError
        alias = self.entries[model]["name"]
        command = re.sub(r"^\$wbp\s+", "", current.strip().casefold())
        local = command in _LOCAL
        if (thread, turn) in self.seen:
            raise CompanionError("WBP_DIRECT_REPLAY", _DUPLICATE)
        if len(self.seen) >= 10000:
            raise ValueError
        # Verify the roster before interpreting names, including on /team.
        # A renamed participant must not be reported as a typo in a stale window.
        try:
            self.team.verify()
        except (ValueError, KeyError, TypeError, CompanionError, OSError):
            raise CompanionError("WBP_DESKTOP_CHANGED", _CHANGED) from None
        if local:
            self.seen.add((thread, turn))
            return self._local_info(alias, command)
        step, fields = self._step(alias, current)
        key = (thread, alias)
        task, dialogue = (step, ()) if fields else self._context(key, inputs, current)
        if fields:
            self._require_context(alias, step)
        _claim_turn(self.team.client.state.adapter.path.with_name("direct-turns.json"), thread, turn)
        self.seen.add((thread, turn))
        result = request({"op": "ask", "recipient": alias, "task": task, **fields},
                         direct_dialogue=dialogue, direct_step=bool(fields))
        if result["status"] != "ok":
            raise CompanionError(result["machine_error_code"], result["human_message"])
        receipt = result["value"]
        actor = self.entries[model]
        if (receipt["recipient"] != alias or receipt["model"] != actor["model"]
                or receipt["provider"] != actor["provider"] or not receipt["receipt"]):
            raise ValueError
        answer = receipt["reply"]
        if fields:
            self.history.pop(key, None)
            return answer
        self.history[key] = (self.history.pop(key, []) + [_digest(current, answer)])[-6:]
        if len(self.history) > 64:
            self.history.popitem(last=False)
        return answer


def _events(model, text):
    # The upstream WBP API adapter validates a complete receipt before display.
    # No partial or unverified provider content can become a successful turn.
    item = {"type": "message", "id": "msg_" + uuid.uuid4().hex, "role": "assistant",
            "status": "in_progress", "content": []}
    response = {"id": "resp_" + uuid.uuid4().hex, "object": "response",
                "model": model, "status": "in_progress", "output": []}
    yield "response.created", {"response": response}
    yield "response.output_item.added", {"output_index": 0, "item": item}
    where = {"output_index": 0, "item_id": item["id"], "content_index": 0}
    part = {"type": "output_text", "text": "", "annotations": []}
    yield "response.content_part.added", {**where, "part": part}
    yield "response.output_text.delta", {**where, "delta": text}
    yield "response.output_text.done", {**where, "text": text}
    part = {**part, "text": text}
    yield "response.content_part.done", {**where, "part": part}
    item = {**item, "content": [part], "status": "completed"}
    yield "response.output_item.done", {"output_index": 0, "item": item}
    yield "response.completed", {"response": {**response, "output": [item], "status": "completed"}}


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def send_error(self, code, message=None, explain=None):
        self._error(code, _UNAVAILABLE)

    def _error(self, status, message):
        data = encode({"error": {"message": message, "type": "invalid_request_error", "code": "wbp_direct"}})
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(data)

    def _one(self, header):
        values = self.headers.get_all(header, [])
        if len(values) != 1:
            raise ValueError
        return values[0]

    def do_POST(self):
        bridge = self.server.bridge
        try:
            if (self.path != "/v1/responses" or self.client_address[0] != "127.0.0.1"
                    or self._one("Host") != bridge.host
                    or any(key in self.headers for key in ("Authorization", "Proxy-Authorization", "Cookie",
                           "ChatGPT-Account-ID", "OpenAI-Account-ID", "X-OpenAI-Subagent", "Origin",
                           "Transfer-Encoding", "Content-Encoding"))
                    or not secrets.compare_digest(self._one(WINDOW_HEADER), bridge.nonce)
                    or self._one("Content-Type").split(";")[0].lower() != "application/json"):
                raise ValueError
            length = int(self._one("Content-Length"))
            if not 0 < length < _LIMIT:
                raise ValueError
            thread = self._one("thread-id")
            meta = decode(self._one("x-codex-turn-metadata").encode() + b"\n")
            data = self.rfile.read(length)
            if len(data) != length:
                raise ValueError
            body = decode(data + b"\n", _LIMIT)
            if not bridge.admit() or bridge.team.stopped.is_set():
                return self._error(403, _UNAVAILABLE)
            bridge.connected.set()
            answer = bridge.turns.send(body, meta, thread)
            if not bridge.admit() or bridge.team.stopped.is_set():
                return self._error(403, _DELIVERY_LOST)
        except CompanionError as exc:
            return self._error(400, str(exc))
        except (ValueError, KeyError, TypeError, RecursionError, UnicodeError):
            return self._error(400, _INPUT)
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        self.end_headers()
        for seq, (event, payload) in enumerate(_events(body["model"], answer)):
            self.wfile.write(b"event: " + event.encode() + b"\ndata: "
                             + encode({"type": event, "sequence_number": seq, **payload}) + b"\n")
            self.wfile.flush()


class _LocalServer(HTTPServer):
    def server_bind(self):
        # Base HTTPServer performs a hostname lookup. Only bind literal loopback.
        from socketserver import TCPServer
        TCPServer.server_bind(self)

    def get_request(self):
        client, address = super().get_request()
        client.settimeout(8)
        return client, address

    def handle_error(self, request, client_address):
        pass  # Never log headers, bodies, partial requests or provider errors.


class DirectBridge:
    def __init__(self, team: DesktopTeam, admit):
        self.team = team
        self.admit = admit
        self.turns = DirectTurns(team)
        self.connected = Event()
        self.nonce = secrets.token_hex(32)
        self.server = _LocalServer(("127.0.0.1", 0), _Handler)
        self.server.bridge = self
        self.server.timeout = 0.2
        self.host = "127.0.0.1:" + str(self.server.server_address[1])
        self.worker = Thread(name="WBP API-only", target=self._serve, daemon=True)
        try:
            self.worker.start()
        except BaseException:
            self.server.server_close()
            raise

    def _serve(self):
        with self.server:
            while not self.team.stopped.is_set():
                self.server.handle_request()

    def close(self):
        self.team.stopped.set()
        self.worker.join(timeout=3)
