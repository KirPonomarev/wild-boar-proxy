# SPDX-FileCopyrightText: 2026 Kirill Ponomarev
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Versioned team preferences on the launcher's private pipe. No paths or dispatch."""
from __future__ import annotations

from contextlib import contextmanager, nullcontext
from dataclasses import dataclass
import hashlib
import json
import re
import uuid

from .actor_registry import utc_now
from .custom_client import API_ROLES, _options
from .custom_local import check_text, read_record, write_record
from .custom_providers import _configuration
from .desktop_team import roster_names
from .web_workflow_control import chat_actors
from .workflow_companion import CompanionError, MAX_EXTERNAL_ACTORS, _blocked

_PRODUCT = "WBP.settings"
_FIELDS = ("provider", "alias", "region", "model")
# The portable format is deliberately narrower than the editor.
_PRIVATE = re.compile(r"(?i)(?:[/\\](?:users|volumes|private|home|var|etc|tmp|opt)[/\\]|"
                      r"~/|://|[\w.+-]+@[\w.-]+\.|[\u0000-\u0008\u000b-\u001f\u007f\u202a-\u202e\u2066-\u2069])")
_LIMIT = 48 * 1024


def _check(condition: bool) -> None:
    if not condition:
        raise ValueError("Invalid portable settings")


def _unique(items):
    result = dict(items)
    _check(len(items) == len(result))
    return result


def _readable(slot):
    return (slot["transport"] == "api" and not slot.get("workspace")
            and not slot.get("gatewayOnly"))


def _portable(slot):
    return {**{k: slot[k] for k in _FIELDS}, "nicknames": slot.get("nicknames", []),
            **({"service": slot["service"]} if "service" in slot else {})}


def _reference(service):
    return {"name": service["name"], "base_sha256": hashlib.sha256(service["base"].encode()).hexdigest()}


def _roster_destinations(slots):
    """Public export view. Copy only what is needed to validate a round trip, including disabled slots."""
    by_name = {}
    for slot in slots:
        if "service" in slot:
            service = slot["service"]
            by_name[service["name"]] = dict(service, provider=slot["provider"], region=slot["region"])
    return list(by_name.values())


def _local_destinations(people, bindings):
    """Resolve hints against a local allowlist. Never accept a URL from a file."""
    for row in people:
        _check(type(row) is dict and "service" not in row)
        if "connection" not in row:
            continue
        hint = row.pop("connection")
        _check(type(hint) is dict and hint.keys() == {"name", "base_sha256"}
               and isinstance(hint["name"], str) and isinstance(hint["base_sha256"], str)
               and re.fullmatch("[a-f0-9]{64}", hint["base_sha256"]))
        name = check_text(hint["name"], 36)
        _check(re.fullmatch(r"[^\W_][\w .-]{0,35}", name) and name == hint["name"])
        matches = [b for b in bindings if b["provider"] == row["provider"]
                   and b["region"] == row["region"] and _reference(b) == hint]
        if len(matches) != 1:
            raise CompanionError("WBP_TRANSFER_CONNECTION", f"Сначала подключите «{name}» в разделе «Провайдеры» "
                                 "на этом Mac. Сверьте название, адрес и регион с исходным Mac.")
        row["service"] = {k: matches[0][k] for k in ("name", "base")}


def _slot(actor):
    _check(type(actor) is dict and actor.keys() - {"service"} == {*_FIELDS, "nicknames", "role"})
    model = actor["model"]
    _check(isinstance(model, str) and not _PRIVATE.search("/" + model)
           and not any(c in model for c in ("\\", "//", ":/")))
    return {**_portable(actor), "transport": "api", "workspace": "", "thinking": "off"}


def _validate(slots: list) -> list:
    clean = [{k: v for k, v in slot.items() if k != "automaticName"} for slot in slots]
    doc, _ = _configuration(clean, 1, utc_now(), editing=True, named=True)
    actors = chat_actors(doc)
    _check(len(actors) == len(slots) + 1 and actors[0]["primary"])
    _, ambiguous = roster_names(actors)
    _check(not any(name.casefold() in ambiguous for s in slots for name in [s["alias"], *s.get("nicknames", [])]))
    return actors


def decode(raw: str, *, bindings=()) -> dict:
    _check(isinstance(raw, str) and len(raw.encode("utf-8")) <= _LIMIT)
    data = json.loads(raw, object_pairs_hook=_unique)
    _check(isinstance(data, dict) and data.keys() == {"format", "schema", "graph", "codex", "participants"})
    _check(data["format"] == _PRODUCT and type(data["schema"]) is int and data["schema"] in (1, 2)
           and type(data["graph"]) is int and 0 <= data["graph"] < 32)
    people = data["participants"]
    _check(isinstance(people, list) and len(people) <= MAX_EXTERNAL_ACTORS)
    _check(all(type(p) is dict for p in people))
    _check((data["schema"] == 2) == any("connection" in p for p in people))
    _local_destinations(people, bindings)
    team = _validate([_slot(p) for p in people])
    _options(team, dict(zip([a["alias"] for a in team],
                            [data["codex"], *(p["role"] for p in people)], strict=True)), allow_free=True)
    for value in [data["codex"], *(p["role"] for p in people)]:
        if isinstance(value, dict):
            _check(not _PRIVATE.search(value["custom"]))
    # Reject unpaired Unicode escapes, including inside instructions.
    _check(len(json.dumps(data, ensure_ascii=False).encode()) <= _LIMIT)
    return data


def export(slots, roles, graph):
    _check(isinstance(roles, dict) and all(_readable(s) for s in slots))
    _check(roles.keys() == {"Codex", *(s["alias"] for s in slots)})
    payload = {"format": _PRODUCT, "schema": 1, "graph": graph, "codex": roles["Codex"],
               "participants": [{**_portable(s), "role": roles[s["alias"]]} for s in slots]}
    for row in payload["participants"]:
        if "service" in row:
            payload["schema"] = 2
            row["connection"] = _reference(row.pop("service"))
    text = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    decode(text, bindings=_roster_destinations(slots))
    return text


def _merge(existing, people):
    # Preserve the local slot's private options. No replacement or new endpoint on collision.
    slots, changes, applied = list(existing), [], set()
    for person in people:
        candidate = _slot(person)
        for number in range(1, 100):
            tail = "" if number == 1 else f"-{number}"
            alias = person["alias"][:30 - len(tail)] + tail
            match = next((s for s in slots if s["alias"].casefold() == alias.casefold()), None)
            candidate["alias"] = alias
            occupied = {n.casefold() for s in slots if s is not match
                        for n in [s["alias"], *s.get("nicknames", [])]}
            candidate["nicknames"] = []
            occupied.add(alias.casefold())
            for name in person["nicknames"]:
                value = name
                suffix = 1
                while value.casefold() in occupied:
                    suffix += 1
                    end = f"-{suffix}"
                    value = name[:30 - len(end)] + end
                occupied.add(value.casefold())
                candidate["nicknames"].append(value)
            if (match and alias not in applied and _readable(match)
                    and _portable(match) == _portable(candidate)):
                changes.append(({**person, "nicknames": candidate["nicknames"]}, alias, False))
                break
            if match or any(alias.casefold() == n.casefold() for s in slots for n in s.get("nicknames", [])):
                continue
            if len(slots) == MAX_EXTERNAL_ACTORS:
                raise CompanionError("WBP_TRANSFER_FULL", "Недостаточно мест. Существующая команда сохранена.")
            try:
                _validate([*slots, candidate])
            except (ValueError, CompanionError):
                if person["nicknames"]:
                    # Do not silently drop or redirect a short address.
                    raise CompanionError("WBP_TRANSFER_NAME", "Проверьте конфликт коротких имён в обеих командах.") from None
                continue
            slots.append(candidate)
            changes.append(({**person, "nicknames": candidate["nicknames"]}, alias, True))
            break
        else:
            raise CompanionError("WBP_TRANSFER_NAME", "Не удалось подобрать свободное имя.")
        applied.add(alias)
    return slots, changes


def _title(role):
    return "Своя инструкция\n" + role["custom"] if isinstance(role, dict) else API_ROLES[role][0]


def describe(data, changes):
    lines = [f"Codex · {_title(data['codex'])}"]
    for row, name, new in changes:
        change = row["alias"] + " → " if name != row["alias"] else ""
        names = ", ".join([change + name, *row["nicknames"]])
        prefix = "+ " if new else ""
        lines.append(f"{prefix}{names} · {row['provider']} · {row['region']} · {row['model']}\n{_title(row['role'])}")
        if "service" in row:
            lines.append(f"Проверьте подключение «{row['service']['name']}» на этом Mac\n{row['service']['base']}")
    bits = data["graph"]
    enabled = [label for mask, label in ((4, "сетка"), (8, "метки"), (16, "среднее")) if bits & mask]
    lines.append("График · " + ", ".join([f"{(6, 12, 24, 48)[bits & 3]} ч", *enabled]))
    return "\n\n".join(lines)


@dataclass(frozen=True)
class Proposal:
    revision: str
    acknowledgement: str
    data: dict
    summary: str
    key_revision: str | None


def _local_keys(adapter):
    # Include inactive connections here so replacing a key for a new
    # participant between preview and apply invalidates that preview too.
    if adapter.keys is None:
        return [], None
    meta = adapter.keys.summary([])
    return ([b for b in meta["keyBindings"]
             if "name" in b and b["enabled"] and b["hasItem"] and not b["workspace"]], meta["keyRevision"])


def _ready(launcher, revision):
    if (not revision or revision != launcher.presented or launcher.official is None
            or launcher.official.opened or launcher.official.problem or launcher.client.process is not None):
        raise ValueError("Unavailable")
    status = launcher._snapshot()
    if (status.get("revision") != revision or status.get("opened") is not False
            or status.get("desktopState") != "ready"):
        raise ValueError("Stale settings")
    doc, _, slots = launcher.client.state.adapter.snapshot()
    _check([a["alias"] for a in status["actors"]] == ["Codex", *(s["alias"] for s in slots)])
    _check(launcher.client._launch_snapshot()[3] == revision)
    return doc["registry_revision"], slots


@contextmanager
def _import_team(adapter, merged, version):
    """Keep the original overlay private and hold the caller's writer lease throughout."""
    path = adapter.path
    try:
        before = read_record(path)
    except FileNotFoundError:
        before = None
    committed = adapter.save(merged, version)
    try:
        yield
        _check(read_record(path) == committed)
    except Exception:
        # Never undo another edit, including an out-of-band change.
        if read_record(path) != committed:
            raise
        if before is None:
            path.unlink()
            _check(not path.exists())
        else:
            write_record(path, before)
            _check(read_record(path) == before)
        raise CompanionError("WBP_TRANSFER_RECHECK", "Импорт отменён. Прежняя команда восстановлена. Обновите статус.") from None


def handle(launcher, request, pending):
    action = request["action"]
    rev = request.get("revision")
    client = launcher.client
    ok = {"status": "ok", "machine_error_code": "OK"}
    checking = False
    try:
        if action == "settings_cancel":
            _check(request.keys() == {"action", "revision", "confirm"} and pending is not None
                   and pending.revision == rev and request["confirm"] == pending.acknowledgement)
            return ok
        version, slots = _ready(launcher, rev)
        if action == "settings_export":
            _check(request.keys() == {"action", "revision", "roles", "graph"})
            if any(not _readable(s) for s in slots):
                raise CompanionError("WBP_TRANSFER_ENDPOINT", "Для CLI, рабочих пространств и закреплённых шлюзов нужна ручная настройка.")
            raw = export(slots, request["roles"], request["graph"])
            data = decode(raw, bindings=_roster_destinations(slots))
            return {**ok, "contents": raw, "summary": describe(data, [(p, p["alias"], False) for p in data["participants"]])}
        if action == "settings_preview":
            _check(request.keys() == {"action", "revision", "contents"})
            bindings, key_revision = _local_keys(client.state.adapter)
            data = decode(request["contents"], bindings=bindings)
            _, changes = _merge(slots, data["participants"])
            stamp = uuid.uuid4().hex
            preview = describe(data, changes)
            launcher.proposal = Proposal(rev, stamp, data, preview, key_revision)
            return {**ok, "confirm": stamp, "summary": preview}
        _check(action == "settings_apply" and request.keys() == {"action", "revision", "confirm"}
               and pending is not None and pending.revision == rev and request["confirm"] == pending.acknowledgement)
        state = client.state
        data = pending.data
        if data["participants"] and state.live_dispatch_authorized is not True:
            raise CompanionError("WBP_TRANSFER_CONSENT", "Сначала настройте подключения API на этом Mac.")
        grant = state.writer_lock.acquire("custom-settings")
        if grant.get("status") != "ok":
            raise CompanionError("WBP_TRANSFER_BUSY", "Настройки заняты. Повторите просмотр.")
        try:
            _check(_ready(launcher, rev) == (version, slots))
            _check(_local_keys(state.adapter)[1] == pending.key_revision)
            selected = client._launch_snapshot()[0]
            merged, changes = _merge(slots, data["participants"])
            _check(describe(data, changes) == pending.summary)
            roles = {"Codex": data["codex"], **{alias: row["role"] for row, alias, _ in changes}}
            transaction = (_import_team(state.adapter, merged, version)
                           if len(merged) != len(slots) else nullcontext())
            with transaction:
                checking = True
                launcher.presented = ""
                current = launcher._snapshot()
                binding, _, _, revision = client._launch_snapshot()
                _check(binding == selected and current["revision"] == revision
                       and current.get("desktopState") == "ready" and current.get("opened") is False)
                _check(not changes or state.live_dispatch_authorized is True)
                _check(_local_keys(state.adapter)[1] == pending.key_revision)
                _check([a["alias"] for a in current["actors"]] == ["Codex", *(s["alias"] for s in merged)])
                connections = {p["alias"]: p for p in current["actors"] if not p["primary"]}
                for person, alias, _ in changes:
                    actual = connections[alias]
                    _check(actual.get("serviceName") == person.get("service", {}).get("name")
                           and actual.get("ready") is True and actual.get("transport") == "api"
                           and actual.get("provider") == person["provider"] and actual.get("model") == person["model"])
        finally:
            state.writer_lock.release(fencing_token=str(grant["fencing_token"]))
        launcher.presented = current["revision"]
        return {**current, "importedRoles": roles, "importedGraph": data["graph"]}
    except CompanionError as error:
        if error.code.startswith("WBP_TRANSFER_") or (not checking and error.code in ("WBP_CUSTOM_KEY", "WBP_CUSTOM_CLI")):
            return _blocked(error.code, str(error))
    except (ValueError, KeyError, TypeError, RecursionError, OSError, AttributeError):
        pass
    if checking:
        launcher.presented = ""
        return _blocked("WBP_TRANSFER_RECHECK", "Не удалось подтвердить импорт. Обновите статус и проверьте состав команды.")
    return _blocked("WBP_TRANSFER_INVALID", "Проверьте файл настроек, профиль, имена и текст ролей. Обновите статус.")
