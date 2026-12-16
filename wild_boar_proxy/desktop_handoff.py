# SPDX-FileCopyrightText: 2026 Kirill Ponomarev
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Manual, ordered desktop requests. Only fingerprints survive the preview call."""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import time
import uuid

from .custom_local import check_text
from .custom_workspace import _accepted
from .workflow_companion import CompanionError, _blocked

_RULES = ("none", "line", "json", "contains", "carry", "same")
_CHANGED = "Предпросмотр недействителен. Сверьте исполнителей и текст заново. Не повторяйте отправленные шаги."


def tools(names):
    recipient = {"type": "string", "enum": names}
    fields = {
        "first": {**recipient, "description": "Первый адресат."},
        "second": {**recipient, "description": "Только по явному поручению двум разным участникам."},
        "task": {"type": "string", "minLength": 1, "maxLength": 8000},
        "quote": {"type": "string", "minLength": 1, "maxLength": 8000,
                  "description": "Только выделенный пользователем фрагмент. Не добавляй другую историю."},
        "rule": {"type": "string", "enum": list(_RULES),
                 "description": "Условие проверки ответа. contains, carry и same требуют quote."},
    }
    ticket = {"preview_id": {"type": "string", "pattern": "^[0-9a-f]{32}$"}}

    def tool(name, title, description, properties, required, paid=False):
        return {"name": name, "title": title, "description": description,
                "inputSchema": {"type": "object", "properties": properties, "required": required,
                                "additionalProperties": False},
                "annotations": {"readOnlyHint": False, "openWorldHint": paid,
                                "destructiveHint": False, "idempotentHint": False}}

    return [
        tool("preview", "Проверить поручение",
             "Локальный предпросмотр без оплаты. Для двух адресатов или передачи цитаты сначала покажи "
             "пользователю порядок, текст и число запросов. Дождись подтверждения до ask_step.",
             fields, ["first", "task"]),
        tool("ask_step", "Один платный запрос по подтверждённому поручению",
             "Только один шаг после согласования preview. Повтори поля inputs без изменений. "
             "Не передавай ответ первого второму. При ошибке или отказе остановись без повторов.",
             {**fields, **ticket, "step": {"type": "integer", "enum": [1, 2]}},
             ["preview_id", "step", "first", "task"], True),
        tool("discard_preview", "Отменить оставшиеся шаги",
             "Забыть предпросмотр без отправки и без повторов.", ticket, ["preview_id"]),
    ]


@dataclass(frozen=True)
class Preview:
    ticket: str
    fingerprint: str
    deadline: float
    step: int = 1


def handle(team, data):
    """Called under DesktopTeam.reserve. A continuation always needs a new tool call."""
    pending, team.preview = team.preview, None
    op = data["op"]
    if team.mode != "chatgpt_plus_api" or not team.targets:
        return _blocked("WBP_DESKTOP_INPUT", "Выберите совместный режим.")
    if op == "discard_preview":
        if pending and data == {"op": op, "preview_id": pending.ticket}:
            return {"status": "ok", "machine_error_code": "OK", "value": {"cancelled": True}}
        return _blocked("WBP_PREVIEW_CHANGED", _CHANGED)

    allowed = {"op", "first", "second", "task", "quote", "rule"}
    if op == "ask_step":
        allowed.update(("preview_id", "step"))
    try:
        if set(data) - allowed:
            raise ValueError
        rule = data.get("rule", "none")
        task = team.public_task(data["task"])
        quote = team.public_task(data["quote"], verbatim=True) if "quote" in data else ""
        if (rule not in _RULES or (rule in ("same", "contains", "carry") and not quote)
                or (rule == "carry" and (len(quote.splitlines()) != 1 or "\n" in quote or "\r" in quote))):
            raise ValueError
        text = team.public_task(task + ("\n\n" + quote if quote else ""), verbatim=True)
        inputs = {"task": task}
        if quote:
            inputs["quote"] = quote
        if "rule" in data:
            inputs["rule"] = rule
        names, steps = [], []
        for field in (["first", "second"] if "second" in data else ["first"]):
            actor = team.resolve(data[field])
            if not actor or actor["alias"] in names:
                return _blocked("WBP_PREVIEW_RECIPIENT", "Укажите разные точные имена из команды.")
            name = actor["alias"]
            if op == "ask_step" and name != data[field]:
                return _blocked("WBP_PREVIEW_CHANGED", _CHANGED)
            names.append(name)
            inputs[field] = name
            row = next(row for row in team.descriptions if row["name"] == name)
            steps.append({key: row[key] for key in ("name", "role", "model", "provider")})
    except (ValueError, KeyError, TypeError, CompanionError):
        return _blocked("WBP_PREVIEW_INPUT", "Проверьте адресатов, текст, цитату и условие проверки.")
    fingerprint = hashlib.sha256(json.dumps(inputs, sort_keys=True).encode()).hexdigest()
    now = time.monotonic()
    if op == "preview":
        if any(team.duplicate(name, text) for name in names):
            return _blocked("WBP_DESKTOP_DUPLICATE", "Такое задание уже передано. Сверьте ответы.")
        team.preview = Preview(uuid.uuid4().hex, fingerprint, now + 600)
        return {"status": "ok", "machine_error_code": "OK", "value": {
            "preview_id": team.preview.ticket, "inputs": inputs, "steps": steps, "text": text,
            "planned_calls": len(steps), "price": None, "sent": 0,
        }}
    if (not pending or pending.ticket != data.get("preview_id") or pending.deadline <= now
            or pending.fingerprint != fingerprint or type(data.get("step")) is not int
            or data["step"] != pending.step or pending.step > len(names)):
        return _blocked("WBP_PREVIEW_CHANGED", _CHANGED)
    if any(team.duplicate(name, text) for name in names[pending.step - 1:]):
        return _blocked("WBP_DESKTOP_DUPLICATE", "Такое задание уже передано. Сверьте ответы.")
    name = names[pending.step - 1]
    result = team._ask({"recipient": name, "task": text}, (), checked=rule != "none", verbatim=True)
    if result["status"] == "ok":
        value = result["value"]
        if rule == "same":
            passed = value["reply"] == quote
        else:
            passed = rule == "none" or _accepted(rule, value["reply"], quote)
        more = passed and pending.step < len(names)
        if more:
            team.preview = Preview(pending.ticket, fingerprint, pending.deadline, pending.step + 1)
        value.update(step=pending.step, format_ok=passed, remaining=int(more))
        if not passed:
            value["notice"] = "Ответ получен, формат не совпал. Продолжение остановлено. Не повторять."
    return result
