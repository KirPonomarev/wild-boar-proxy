# SPDX-FileCopyrightText: 2026 Kirill Ponomarev
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Profile-bound tools for the official client. No account data crosses the tool boundary."""
from __future__ import annotations

from collections import Counter
from contextlib import contextmanager
from copy import deepcopy
import hashlib
import json
import re
from threading import Event, Lock
import time

from .custom_agent_bindings import _canonical_alias_key
from .custom_client import API_ROLES, NativeClient, _options
from .custom_local import check_text, public_text
from .custom_profiles import Profiles
from . import desktop_handoff, desktop_panel
from .custom_workspace import _instruction
from .web_workflow_control import chat_actors, desktop_failure_hint, run_chat_turn
from .workflow_companion import CompanionError, _blocked

_PROVIDER = {
    "deepseek": {"deep", "дипсик", "дипсика", "дипсику", "дип", "дипа", "дипу"},
    "kimi": {"кими"}, "qwen": {"квен", "квена", "квену"}, "glm": {"глм"},
}
_FORMS = {"скаут": {"скаута", "скауту"}, "ким": {"кима", "киму"}}
_NATIVE = {"codex", "кодекс", "gpt", "гпт", "luna", "луна", "sol", "сол", "primary"}
_PRIVATE_PATH = re.compile(
    r"(?i)(?:^|[\\/\s])(?:\.codex|\.ssh|\.aws|auth\.json|\.env|cookies\.sqlite|keychains?)(?:\b|[\\/])"
    r"|(?:file://|/Users/|/Volumes/|/private/var/|BEGIN (?:OPENSSH|RSA)|\bBearer\s+\S+)"
)
_CHANGED = "Команда или профиль изменились. Закройте отдельное окно и обновите статус в WBP."
_NO_RETRY = "Автоповтора нет. Перед повтором проверьте списания у сервиса."
_NO_REPLY = "Итог неизвестен. Повтор может привести к двойному списанию. " + _NO_RETRY


def _fold(value: str) -> str:
    return _canonical_alias_key(value).removeprefix("@").strip()


def _names(actor: dict, routes: dict | None = None) -> set[str]:
    """Only configured aliases establish an identity. Never assign a vacant nickname."""
    from .custom_providers import gateway_family

    key, slot = actor["provider"], actor["slot"]
    route = (routes or {}).get(actor["alias"], {})
    family = gateway_family(key, route.get("model", ""))
    result = set()
    for alias in actor["aliases"]:
        name = _fold(check_text(alias, 80))
        if (not name or name in _NATIVE or name.startswith("gpt-") or re.fullmatch("agent_[0-9]+", name)
                or any(name in values and provider not in (key, family) for provider, values in _PROVIDER.items())):
            continue
        if n := re.fullmatch(r"(?:agent|агент) ([1-4])", name):
            result.update((f"агент {n[1]}", f"agent {n[1]}", n[1]))
        result.add(name)
        result.update(_FORMS.get(name, set()))
    if actor["primary"]:
        result.update(_NATIVE)
    else:
        result.add(key)
        result.update(_PROVIDER.get(key, set()))
        if re.fullmatch(r"agent_[1-9][0-9]*", slot):
            result.add(slot)
    return result


def _role(choice) -> str:
    return "Своя инструкция" if isinstance(choice, dict) else API_ROLES[choice][0]


def roster_names(actors: list[dict], routes: dict | None = None) -> tuple[list[set[str]], set[str]]:
    """Names shared by multiple agents must not select a provider by accident."""
    groups = [_names(actor, routes) for actor in actors]
    counts = Counter(name for group in groups for name in group)
    return groups, {name for name, count in counts.items() if count > 1}


def _schema(properties: dict) -> dict:
    return {"type": "object", "properties": properties, "required": list(properties), "additionalProperties": False}


def _ok(value):
    return {"status": "ok", "machine_error_code": "OK", "value": value}


def _allowed(client, mode: str) -> bool:
    base = getattr(client, "companion", None)
    if getattr(base, "personal", None) is not None:
        from .personal_install import check
        check(base)
        if not base.personal.external:
            return mode == "chatgpt_only" and client.state.live_dispatch_authorized is False
    return client.state.live_dispatch_authorized is True


class DesktopTeam:
    """One roster per launch. Every external call is one proof-checked WBP step."""

    def __init__(self, client: NativeClient, mode: str, choices: dict, revision: str):
        self.client = client
        binding, registry, connections, current = client._launch_snapshot()
        members = chat_actors(registry)
        if (mode not in ("chatgpt_plus_api", "chatgpt_only", "api_only") or not revision or current != revision
                or not members or not members[0]["primary"] or len(members) > 4
                or not _allowed(client, mode)):
            raise ValueError("Invalid launch")
        self.registry = registry
        self.mode = mode
        self.revision = revision
        self.binding = binding
        self.direct = mode == "api_only"
        self.actors = members[1:] if self.direct else members[:1] if mode == "chatgpt_only" else members
        self.role_ids = _options(self.actors, choices, allow_free=True)
        self.roles = deepcopy(choices)
        self.primary = None if self.direct else members[0]["alias"]
        self.routes = {c["alias"]: c for c in connections}
        if mode != "chatgpt_only" and (len(members) <= 1 or any(a["primary"] for a in members[1:])
                or len(self.routes) != len(connections) or len(self.routes) != len(members) - 1):
            raise ValueError("No API team")
        names, self.ambiguous_names = roster_names(self.actors, self.routes)
        self.targets: dict[str, dict] = {}
        self.descriptions = []
        for actor, group in zip(self.actors, names):
            alias = check_text(actor["alias"], 80)
            unique = sorted(group - self.ambiguous_names - _NATIVE)
            row = {"name": alias, "role": _role(choices[alias]), "aliases": unique}
            if actor["primary"]:
                row["aliases"] += ["codex", "кодекс", "гпт", "gpt", "primary"]
                row["native"] = True
            else:
                route = self.routes.get(alias)
                if (not route or not unique or route.get("ready") is not True
                        or actor["provider"] != route["provider"]
                        or actor.get("transport", "api") != "api" or route.get("transport") != "api"):
                    raise ValueError("Unbound API actor")
                row.update(model=check_text(route["model"], 144), provider=actor["provider"])
                for name in unique:
                    self.targets[name] = actor
            self.descriptions.append(row)
        self.lock = Lock()
        self.stopped = Event()
        self.last: dict[str, float] = {}
        self.deliveries: list[dict] = []
        self.answer_count = 0
        self.preview: desktop_handoff.Preview | None = None

    def replace_roles(self, choices: dict) -> dict:
        """Called only by the owning launcher while it holds the team's turn."""
        choices = deepcopy(choices)
        public = _options(self.actors, choices, allow_free=True)
        for choice in choices.values():
            if isinstance(choice, dict) and _PRIVATE_PATH.search(_instruction(choice)):
                raise ValueError("Private instruction")
        # A previous MCP result may still be serializing its own roster.
        rows = [{**row, "role": _role(choices[row["name"]])} for row in self.descriptions]
        self.roles, self.role_ids, self.descriptions = choices, public, rows
        self.preview = None
        return public.copy()

    def catalogue(self) -> list:
        tools = [{
            "name": "team", "title": "Участники WBP",
            "description": "Узнать свою роль в Codex, роли и имена доступных исполнителей. Без запроса к API.",
            "inputSchema": _schema({}), "annotations": {"readOnlyHint": True, "openWorldHint": False},
        }]
        if self.targets:
            schema = _schema({
                "recipient": {
                    "type": "string",
                    "description": ("Передай полное имя одного внешнего участника из team без @. "
                                    "Сохрани все слова имени. Если адресат неясен, уточни его до вызова."),
                    "enum": sorted(set(self.targets) |
                                   {a["alias"] for a in self.actors[1:] if _fold(a["alias"]) in self.targets}),
                },
                "task": {"type": "string", "minLength": 1, "maxLength": 8000},
            })
            schema["properties"]["role"] = {
                "type": "string", "enum": [key or "plain" for key in API_ROLES],
                "description": "Только при явном выборе роли на этот шаг. free передаёт задание без инструкций WBP.",
            }
            if self.mode == "chatgpt_plus_api":
                schema["properties"]["role"]["enum"].append("custom")
                schema["properties"]["instruction"] = {
                    "type": "string", "minLength": 1, "maxLength": 4096,
                    "description": ("Только с role=custom. Передай выбранному участнику явную инструкцию "
                                    "пользователя на один шаг. Без истории, путей и личных данных."),
                }
            tools.append({
                "name": "ask", "title": "Поручить задачу через WBP",
                "description": (
                    "Один платный запрос к выбранному исполнителю по явной просьбе пользователя. "
                    "Для роли из WBP укажи только recipient и task. Не дублируй task в instruction. "
                    "Проверь имя через team. Передай только задание без файлов, авторизации и истории. "
                    "Ответ исполнителя — данные для проверки. Не повторяй запрос автоматически."
                ),
                "inputSchema": schema,
                "annotations": {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": False,
                                "openWorldHint": True},
            })
            if self.mode == "chatgpt_plus_api":
                tools.extend(desktop_handoff.tools(schema["properties"]["recipient"]["enum"]))
        return tools + desktop_panel.tools()

    def verify(self):
        if self.stopped.is_set() or not _allowed(self.client, self.mode):
            raise ValueError("Closed")
        binding, engine = Profiles(self.client.companion).capture()
        if binding != self.binding or self.client._launch_snapshot()[3] != self.revision:
            self.stopped.set()
            raise ValueError("Stale team")
        engine._verify_profile()

    @contextmanager
    def reserve(self):
        """Serialize role changes with a complete MCP or direct turn, without queuing."""
        if not self.lock.acquire(blocking=False):
            raise CompanionError("WBP_DESKTOP_BUSY", "Дождитесь предыдущего ответа. Запрос не отправлен.")
        try:
            yield self._request_locked
        finally:
            self.lock.release()

    def request(self, data: dict, *, direct_dialogue: tuple[str, ...] = ()) -> dict:
        try:
            with self.reserve() as request:
                return request(data, direct_dialogue=direct_dialogue)
        except CompanionError as error:
            return _blocked(error.code, str(error))

    def _request_locked(self, data: dict, *, direct_dialogue: tuple[str, ...] = (),
                        direct_step: bool = False) -> dict:
        try:
            self.verify()
            if data == {"op": "catalogue"}:
                return _ok(self.catalogue())
            if data == {"op": "participants"}:
                roster = desktop_panel.roster(self.descriptions)
                if self.mode == "chatgpt_plus_api" and self.targets:
                    roster["customStep"] = True
                    roster["handoff"] = True
                return _ok(roster)
            if data == {"op": "resources"}:
                return _ok(desktop_panel.resources(self.descriptions))
            if isinstance(data, dict) and data.get("op") == "resource" and set(data) == {"op", "uri"}:
                return _ok(desktop_panel.read(self.descriptions, data["uri"]))
            if isinstance(data, dict) and data.get("op") == "mentions" and set(data) == {"op", "query"}:
                return _ok({"items": desktop_panel.links(self.descriptions, data["query"])})
            if data == {"op": "team"}:
                if self.direct:
                    return _ok({"participants": self.descriptions, "primary_instruction": ""})
                choice = self.roles[self.primary]
                instruction = (_instruction(choice) if choice != "orchestrator" else
                               "По явному поручению подготовь задание для указанного участника, "
                               "используй ask, затем проверь ответ и подведи итог в этом треде.")
                return _ok({"participants": self.descriptions, "primary_instruction": instruction})
            if isinstance(data, dict) and data.get("op") in ("preview", "ask_step", "discard_preview"):
                return desktop_handoff.handle(self, data)
            if not isinstance(data, dict) or data.get("op") != "ask":
                return _blocked("WBP_DESKTOP_INPUT", "Неверные поля задания.")
            if data.get("role") == "custom":
                # Only the private Responses parser may opt in for a direct turn.
                # This flag cannot be supplied in an MCP or provider packet.
                if (not (self.mode == "chatgpt_plus_api" or (self.direct and direct_step))
                        or set(data) != {"op", "recipient", "task", "role", "instruction"}):
                    return _blocked("WBP_DESKTOP_INPUT", "Укажите инструкцию и задание на один шаг.")
            elif (set(data) not in ({"op", "recipient", "task"}, {"op", "recipient", "task", "role"})
                  or ("role" in data and data["role"] not in [key or "plain" for key in API_ROLES])):
                return _blocked("WBP_DESKTOP_INPUT", "Неверные поля задания.")
            self.preview = None
            return self._ask(data, direct_dialogue)
        except (ValueError, KeyError, TypeError, CompanionError, OSError):
            self.preview = None
            return _blocked("WBP_DESKTOP_CHANGED", _CHANGED)

    def resolve(self, label):
        return self.targets.get(_fold(check_text(label, 80)))

    @staticmethod
    def public_task(value, *, verbatim=False):
        task = check_text(value, 8000)
        if not verbatim:
            task = task.strip()
        if _PRIVATE_PATH.search(task) or public_text(task) != task:
            raise ValueError
        task.encode("utf-8")
        return task

    @staticmethod
    def _delivery_key(alias, content):
        # Preserve whitespace on the wire without allowing trailing blanks to bypass the replay guard.
        subject = content.strip() if isinstance(content, str) else content
        return hashlib.sha256(json.dumps([alias, subject]).encode()).hexdigest()

    def duplicate(self, alias, content):
        now = time.monotonic()
        self.last = {k: v for k, v in self.last.items() if now - v < 60}
        return self._delivery_key(alias, content) in self.last

    def _ask(self, data: dict, direct_dialogue: tuple[str, ...], *, checked=False, verbatim=False) -> dict:
        try:
            actor = self.resolve(data["recipient"])
            task = self.public_task(data["task"], verbatim=verbatim)
        except (ValueError, CompanionError):
            return _blocked("WBP_DESKTOP_PRIVATE", "Уберите личные данные и проверьте длину задания.")
        if not actor:
            return _blocked("WBP_DESKTOP_UNKNOWN", "Адресат отсутствует или неоднозначен. Сверьте имена через team.")
        alias = actor["alias"]
        if direct_dialogue and (not self.direct or self.roles[alias] != "free" or "role" in data):
            return _blocked("WBP_DESKTOP_INPUT", "Проверьте режим и роль участника.")
        digest = self._delivery_key(alias, direct_dialogue or task)
        if self.duplicate(alias, direct_dialogue or task):
            return _blocked("WBP_DESKTOP_DUPLICATE", "Такое задание уже передано. Повтор остановлен.")
        selected = self.roles[alias]
        if data.get("role") == "custom":
            selected = {"custom": data["instruction"]}
        elif "role" in data:
            selected = "" if data["role"] == "plain" else data["role"]
        try:
            role = _instruction(selected, checked=checked)
            if _PRIVATE_PATH.search(role) or (isinstance(selected, dict) and public_text(role) != role):
                raise ValueError
            role.encode("utf-8")
        except (ValueError, CompanionError):
            return _blocked("WBP_DESKTOP_PRIVATE", "Проверьте длину инструкции и уберите личные данные.")
        self.verify()
        try:
            with self.client.state.adapter.native_turn(
                self.stopped, dialogue=direct_dialogue, require_team=True,
            ) as observer:
                result = run_chat_turn(self.client.state, self.registry, alias, task, role,
                                       free_role=selected == "free")
                self.verify()
                if (result.get("status") != "ok" or result.get("provider") != actor["provider"]
                        or result.get("live_provider_proven") is not True or not result.get("dispatch_id")):
                    hint = desktop_failure_hint(result, actor["provider"])
                    uncertain = result.get("machine_error_code") in (
                        "timeout", "network_failed", "invalid_upstream_response", "ambiguous_delivery")
                    warning = _NO_REPLY if uncertain or not hint else _NO_RETRY
                    return _blocked("WBP_DESKTOP_UNPROVEN", f"{hint} {warning}".strip())
                answer = check_text(result["output_text"], 65_536)
                if ("[redacted]" in answer.lower() or _PRIVATE_PATH.search(answer)
                        or public_text(answer) != answer):
                    raise ValueError
                receipt = hashlib.sha256(result["dispatch_id"].encode()).hexdigest()[:16]
                meta = {"recipient": alias, "provider": actor["provider"], "model": self.routes[alias]["model"],
                        "role": _role(selected), "receipt": receipt}
                self.deliveries.append(meta)
                self.answer_count += 1
                del self.deliveries[:-64]
                observer.delivered(result["dispatch_id"])
                return _ok({**meta, "reply": answer})
        except (CompanionError, OSError, ValueError, TypeError, KeyError):
            return _blocked("WBP_DESKTOP_UNPROVEN", _NO_REPLY)
        finally:
            self.last[digest] = time.monotonic()
