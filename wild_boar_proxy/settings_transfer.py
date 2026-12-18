# SPDX-FileCopyrightText: 2026 Kirill Ponomarev
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Versioned team preferences on the launcher's private pipe. No paths or dispatch."""
from __future__ import annotations

from contextlib import contextmanager, nullcontext
from dataclasses import dataclass
import hashlib
import json
import os
import re
import uuid

from .actor_registry import utc_now
from .custom_client import API_ROLES, _options
from .custom_local import check_text, read_record, write_record
from .custom_providers import _configuration, normalize_chat_name
from .desktop_team import roster_names
from .packaging import WORKFLOW_DESKTOP_RELEASE_VERSION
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


def _name_key(name):
    return normalize_chat_name(name).casefold()


def _identity(slot):
    return {**_portable(slot), "alias": _name_key(slot["alias"]),
            "nicknames": [_name_key(n) for n in slot.get("nicknames", [])]}


def _numbered(name, number):
    if number == 1:
        return name
    suffix = f"-{number}"
    return name[:30 - len(suffix)].rstrip() + suffix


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


def _local_destinations(people, bindings, unavailable):
    """Resolve hints against a local allowlist. Never accept a URL from a file."""
    eligible = []
    for row in people:
        _check(type(row) is dict and "service" not in row)
        if "connection" not in row:
            eligible.append(row)
            continue
        hint = row.pop("connection")
        _check(type(hint) is dict and hint.keys() == {"name", "base_sha256"}
               and isinstance(hint["name"], str) and isinstance(hint["base_sha256"], str)
               and re.fullmatch("[a-f0-9]{64}", hint["base_sha256"]))
        name = check_text(hint["name"], 36)
        _check(re.fullmatch(r"[^\W_][\w .-]{0,35}", name) and name == hint["name"])
        matches = [b for b in bindings if b["provider"] == row["provider"]
                   and b["region"] == row["region"] and _reference(b) == hint]
        if not matches and unavailable is not None:
            _slot(row)
            unavailable.append(name)
            continue
        if len(matches) != 1:
            raise _unavailable(name)
        row["service"] = {k: matches[0][k] for k in ("name", "base")}
        eligible.append(row)
    if not eligible and unavailable:
        raise _unavailable(unavailable[0])
    return eligible


def _unavailable(name):
    return CompanionError("WBP_TRANSFER_CONNECTION", f"Сначала подключите «{name}» в разделе «Провайдеры» "
                          "на этом Mac. Сверьте название, адрес и регион с исходным Mac.")


def _slot(actor):
    extra = {"directRole", "thinking", "automaticName"} if "directRole" in actor else set()
    _check(type(actor) is dict and actor.keys() - {"service"} == {*_FIELDS, "nicknames", "role", *extra})
    model = actor["model"]
    _check(isinstance(model, str) and not _PRIVATE.search("/" + model)
           and not any(c in model for c in ("\\", "//", ":/")))
    slot = {**_portable(actor), "transport": "api", "workspace": "", "thinking": "off"}
    if extra:
        _check(type(actor["automaticName"]) is bool and actor["thinking"] in ("off", "high", "max"))
        slot["thinking"] = actor["thinking"]
        if actor["automaticName"]:
            slot["automaticName"] = True
    return slot


def _validate(slots: list) -> list:
    clean = [{k: v for k, v in slot.items() if k != "automaticName"} for slot in slots]
    doc, _ = _configuration(clean, 1, utc_now(), editing=True, named=True)
    actors = chat_actors(doc)
    _check(len(actors) == len(slots) + 1 and actors[0]["primary"])
    _, ambiguous = roster_names(actors, {s["alias"]: s for s in slots})
    names = [_name_key(n) for row in slots for n in [row["alias"], *row.get("nicknames", [])]]
    _check(len(names) == len(set(names)) and not ambiguous.intersection(names))
    return actors


def decode(raw: str, *, bindings=(), unavailable=None) -> dict:
    _check(isinstance(raw, str) and len(raw.encode("utf-8")) <= _LIMIT)
    data = json.loads(raw, object_pairs_hook=_unique)
    _check(isinstance(data, dict) and data.keys() == {"format", "schema", "graph", "codex", "participants"})
    _check(data["format"] == _PRODUCT and type(data["schema"]) is int and data["schema"] in (1, 2, 3)
           and type(data["graph"]) is int and 0 <= data["graph"] < 32)
    people = data["participants"]
    _check(isinstance(people, list) and len(people) <= MAX_EXTERNAL_ACTORS)
    # Only normalise the decoded view. Local rollback IDs cover the original
    # document, including its spelling and any older Unicode representation.
    for person in people:
        _check(type(person) is dict and type(person.get("nicknames")) is list)
        _check(("directRole" in person) == (data["schema"] == 3))
        person["alias"] = normalize_chat_name(person["alias"])
        person["nicknames"] = [normalize_chat_name(n) for n in person["nicknames"]]
    if data["schema"] != 3:
        _check((data["schema"] == 2) == any("connection" in p for p in people))
    people = data["participants"] = _local_destinations(people, bindings, unavailable)
    team = _validate([_slot(p) for p in people])
    _options(team, dict(zip([a["alias"] for a in team],
                            [data["codex"], *(p["role"] for p in people)], strict=True)), allow_free=True)
    direct = {p["alias"]: p["directRole"] for p in people if "directRole" in p}
    if data["schema"] == 3:
        _options(team[1:], direct, allow_free=True)
    for value in [data["codex"], *(p["role"] for p in people), *direct.values()]:
        if isinstance(value, dict):
            _check(not _PRIVATE.search(value["custom"]))
    # Reject unpaired Unicode escapes, including inside instructions.
    _check(len(json.dumps(data, ensure_ascii=False).encode()) <= _LIMIT)
    return data


def export(slots, roles, graph, direct=None):
    _check(isinstance(roles, dict) and all(_readable(s) for s in slots))
    _check(roles.keys() == {"Codex", *(s["alias"] for s in slots)})
    payload = {"format": _PRODUCT, "schema": 1, "graph": graph, "codex": roles["Codex"],
               "participants": [{**_portable(s), "role": roles[s["alias"]]} for s in slots]}
    if direct is not None:
        _check(isinstance(direct, dict) and direct.keys() == {s["alias"] for s in slots})
    for row, slot in zip(payload["participants"], slots, strict=True):
        if "service" in row:
            payload["schema"] = 2
            row["connection"] = _reference(row.pop("service"))
        if direct is not None:
            payload["schema"] = 3
            row.update(directRole=direct[row["alias"]], thinking=slot["thinking"],
                       automaticName=slot.get("automaticName", False))
    text = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    decode(text, bindings=_roster_destinations(slots))
    return text


def _merge(existing, people):
    # Preserve the local slot's private options. No replacement or new endpoint on collision.
    slots, changes, applied = list(existing), [], set()
    for person in people:
        candidate = _slot(person)
        for number in range(1, 100):
            alias = _numbered(person["alias"], number)
            key = _name_key(alias)
            match = next((s for s in slots if _name_key(s["alias"]) == key), None)
            occupied = {_name_key(n) for s in slots if s is not match
                        for n in [s["alias"], *s.get("nicknames", [])]}
            if key in occupied:
                continue
            candidate["alias"] = alias
            candidate["nicknames"] = []
            occupied.add(key)
            for name in person["nicknames"]:
                value = name
                suffix = 1
                while _name_key(value) in occupied:
                    suffix += 1
                    value = _numbered(name, suffix)
                occupied.add(_name_key(value))
                candidate["nicknames"].append(value)
            if match:
                # Match names canonically but require the same public destination.
                # Preserve the local spelling and never assign two roles to one slot.
                if key not in applied and _readable(match) and _identity(match) == _identity(candidate):
                    if "directRole" in person:
                        person = {**person, "thinking": match["thinking"],
                                  "automaticName": match.get("automaticName", False)}
                    changes.append(({**person, "nicknames": match.get("nicknames", [])}, match["alias"], False))
                    break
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
        applied.add(key)
    return slots, changes


def _title(role):
    return "Своя инструкция\n" + role["custom"] if isinstance(role, dict) else API_ROLES[role][0]


def describe(data, changes):
    lines = [f"Codex · {_title(data['codex'])}"]
    for row, name, new in changes:
        change = row["alias"] + " → " if name != row["alias"] else ""
        names = ", ".join([change + name, *row["nicknames"]])
        prefix = "+ " if new else ""
        role = _title(row["role"])
        if "directRole" in row:
            role = f"Codex + API · {role}\nТолько API · {_title(row['directRole'])}"
            role += f"\nРассуждение · {row['thinking']} · " + ("автоимя" if row["automaticName"] else "имя вручную")
        lines.append(f"{prefix}{names} · {row['provider']} · {row['region']} · {row['model']}\n{role}")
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
    kind: str = "merge"
    keep: tuple[int, ...] | None = None
    backup: dict | None = None
    copy_scope: str | None = None


def _backup_scope(client):
    """Local only. No path, profile ID or credential in a copy or on the pipe."""
    binding = client._launch_snapshot()[0]
    parent = client.state.adapter.path.parent
    _check(binding.account and binding.profile)
    # The OS can assign another device number after reboot.
    scope = [str(parent.resolve(strict=True)), parent.stat().st_ino, binding.account, binding.profile]
    return parent, hashlib.sha256(json.dumps(scope).encode()).hexdigest()


def _backup_id(scope, doc):
    return hashlib.sha256(json.dumps([scope, doc], sort_keys=True, allow_nan=False).encode()).hexdigest()


def _caption(doc):
    _check(doc.keys() == {"version", "created", "settings", "options"}
           and re.fullmatch(r"\d+\.\d+\.\d+", doc["version"])
           and re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?Z", doc["created"]))
    return f"WBP {doc['version']} · {doc['created'][:19].replace('T', ' ')} UTC"


def _copy_path(parent, scope, ident):
    _check(isinstance(ident, str) and re.fullmatch("[0-9a-f]{64}", ident))
    return parent / f"rollback-{scope}-{ident}.json"


def _read_copy(client, ident):
    parent, scope = _backup_scope(client)
    doc = read_record(_copy_path(parent, scope, ident), _LIMIT + 4096)
    _check(ident == _backup_id(scope, doc))
    _caption(doc)
    return doc


def _copies(client):
    parent, scope = _backup_scope(client)
    entries = []
    for path in parent.glob(f"rollback-{scope}-*.json"):
        ident = path.stem.rsplit("-", 1)[-1]
        try:
            doc = read_record(path, _LIMIT + 4096)
            _check(path == _copy_path(parent, scope, ident) and ident == _backup_id(scope, doc))
            entries.append((doc["created"], {"id": ident, "caption": _caption(doc)}))
        except (ValueError, KeyError, TypeError, RecursionError, OSError, CompanionError):
            continue
    return [entry for _, entry in sorted(entries, key=lambda x: x[0], reverse=True)[:50]]


def _indices(numbers, size):
    _check(isinstance(numbers, list) and len(numbers) <= size
           and all(type(n) is int and 0 <= n < size for n in numbers)
           and numbers == sorted(set(numbers)))
    return tuple(numbers)


def _choice(row):
    target = row.get("service", {}).get("name") or row["provider"]
    return f"{row['alias']} · {target} · {row['model'] or row.get('transport', '')}"


def _details(row):
    if row["transport"] != "api":
        return _choice(row)
    naming = "автоимя" if row.get("automaticName") else "имя вручную"
    return f"{_choice(row)} · {row['region']} · рассуждение {row['thinking']} · {naming}"


def _plan(slots, data, keep=None, backup=None):
    people = data["participants"]
    if backup is not None:
        # A local restore preserves order and options, including old copies
        # from before the portable schema supported separate role choices.
        options = backup["options"]
        _check(type(options) is list and len(options) == len(people))
        merged, changes = [], []
        for p, option in zip(people, options):
            _check(type(option) is dict and option.keys() <= {"automaticName", "thinking"}
                   and type(option.get("automaticName", False)) is bool)
            saved = {**_slot(p), **option}
            if not saved["nicknames"]:
                del saved["nicknames"]
            merged.append(saved)
            changes.append((p, p["alias"], False))
        _validate(merged)
    else:
        base = slots if keep is None else [slots[i] for i in keep]
        merged, changes = _merge(base, people)
        if people and any(row["transport"] != "api" for row in merged):
            raise CompanionError("WBP_TRANSFER_CLI", "Для работы в Codex оставьте в команде только участников API.")
    lines = []
    if backup is not None:
        lines.append("Восстановление на этом Mac · " + _caption(backup))
    if backup is not None or keep is not None:
        for i, current in enumerate(slots):
            new = next((j for j, row in enumerate(merged) if row == current), None)
            if new is None:
                lines.append(f"Убрать из команды @{i + 2} · {_details(current)}")
            elif new != i:
                lines.append(f"{current['alias']} · @{i + 2} → @{new + 2} · agent_{i + 1} → agent_{new + 1}")
        lines.append("Итоговый состав\n" + ("\n".join(f"@{i+2} · {_details(row)}"
                                                     for i, row in enumerate(merged)) or "Только Codex"))
    lines.append(describe(data, changes))
    return merged, changes, "\n\n".join(lines)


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
        if action == "settings_backups":
            _check(request.keys() == {"action", "revision"})
            return {**ok, "backups": _copies(client)}
        if action in ("settings_export", "settings_backup"):
            _check(request.keys() - {"directRoles"} == {"action", "revision", "roles", "graph"})
            _check(isinstance(request.get("directRoles", {}), dict))
            if any(not _readable(s) for s in slots):
                raise CompanionError("WBP_TRANSFER_ENDPOINT", "Для CLI, рабочих пространств и закреплённых шлюзов нужна ручная настройка.")
            raw = export(slots, request["roles"], request["graph"], request.get("directRoles"))
            data = decode(raw, bindings=_roster_destinations(slots))
            preview = describe(data, [(p, p["alias"], False) for p in data["participants"]])
            if action == "settings_export":
                return {**ok, "contents": raw, "summary": preview}
            doc = {"version": WORKFLOW_DESKTOP_RELEASE_VERSION, "created": utc_now(), "settings": json.loads(raw),
                   "options": [{k: s[k] for k in ("thinking", "automaticName") if k in s} for s in slots]}
            scope = _backup_scope(client)[1]
            stamp = uuid.uuid4().hex
            preview += "".join("\n\n" + _details(s) for s in slots)
            launcher.proposal = Proposal(rev, stamp, data, preview, None, "backup", backup=doc, copy_scope=scope)
            return {**ok, "confirm": stamp, "summary": _caption(doc) + "\n\n" + preview}
        if action in ("settings_preview", "settings_select", "settings_restore"):
            bindings, key_revision = _local_keys(client.state.adapter)
            keep, backup = None, None
            unavailable = []
            stamp = uuid.uuid4().hex
            if action == "settings_restore":
                _check(request.keys() == {"action", "revision", "backup"})
                backup = _read_copy(client, request["backup"])
                data = decode(json.dumps(backup["settings"], ensure_ascii=False), bindings=bindings)
            elif action == "settings_select":
                _check(request.keys() == {"action", "revision", "confirm", "keep", "take"}
                       and pending is not None and pending.kind == "choose" and pending.revision == rev
                       and request["confirm"] == pending.acknowledgement and key_revision == pending.key_revision)
                keep = _indices(request["keep"], len(slots))
                people = pending.data["participants"]
                take = _indices(request["take"], len(people))
                _check(take and len(keep) + len(take) <= MAX_EXTERNAL_ACTORS)
                data = {**pending.data, "participants": [people[i] for i in take]}
            else:
                _check(request.keys() - {"interactive"} == {"action", "revision", "contents"}
                       and type(request.get("interactive", False)) is bool)
                data = decode(request["contents"], bindings=bindings,
                              unavailable=unavailable if request.get("interactive") else None)
            choose = bool(unavailable)
            try:
                if not choose:
                    _, _, preview = _plan(slots, data, keep, backup)
            except CompanionError as error:
                if error.code not in ("WBP_TRANSFER_FULL", "WBP_TRANSFER_CLI") or not request.get("interactive"):
                    raise
                choose = True
            if choose:
                launcher.proposal = Proposal(rev, stamp, data, "", key_revision, "choose")
                return {**ok, "confirm": stamp, "unavailable": unavailable, "localChoices": [_choice(s) for s in slots],
                        "importChoices": [_choice(p) for p in data["participants"]]}
            launcher.proposal = Proposal(rev, stamp, data, preview, key_revision,
                                         "restore" if backup else "merge", keep, backup)
            return {**ok, "confirm": stamp, "summary": preview}
        _check(action == "settings_apply" and request.keys() == {"action", "revision", "confirm"}
               and pending is not None and pending.kind in ("backup", "restore", "merge")
               and pending.revision == rev and request["confirm"] == pending.acknowledgement)
        state = client.state
        data = pending.data
        if pending.kind != "backup" and data["participants"] and state.live_dispatch_authorized is not True:
            raise CompanionError("WBP_TRANSFER_CONSENT", "Сначала настройте подключения API на этом Mac.")
        grant = state.writer_lock.acquire("custom-settings")
        if grant.get("status") != "ok":
            raise CompanionError("WBP_TRANSFER_BUSY", "Настройки заняты. Повторите просмотр.")
        try:
            _check(_ready(launcher, rev) == (version, slots))
            if pending.kind == "backup":
                doc = pending.backup
                parent, scope = _backup_scope(client)
                _check(pending.copy_scope == scope)
                ident = _backup_id(scope, doc)
                path = _copy_path(parent, scope, ident)
                _check(not os.path.lexists(path))
                write_record(path, doc)
                _check(_read_copy(client, ident) == doc)
                return {**ok, "backupSaved": True, "caption": _caption(doc)}
            if pending.kind == "restore":
                ident = _backup_id(_backup_scope(client)[1], pending.backup)
                _check(_read_copy(client, ident) == pending.backup)
            _check(_local_keys(state.adapter)[1] == pending.key_revision)
            selected = client._launch_snapshot()[0]
            merged, changes, summary = _plan(slots, data, pending.keep, pending.backup)
            _check(summary == pending.summary)
            roles = {"Codex": data["codex"], **{alias: row["role"] for row, alias, _ in changes}}
            direct = {alias: row["directRole"] for row, alias, _ in changes if "directRole" in row}
            transaction = (_import_team(state.adapter, merged, version)
                           if merged != slots else nullcontext())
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
                available = {r["id"] for r in current["roles"]}
                _check(all(isinstance(value, dict) or value in available for value in [*roles.values(), *direct.values()]))
                _check(not changes or current["desktopTeamSupported"] is True)
                connections = {p["alias"]: p for p in current["actors"] if not p["primary"]}
                for person, alias, _ in changes:
                    actual = connections[alias]
                    _check(actual.get("serviceName") == person.get("service", {}).get("name")
                           and actual.get("ready") is True and actual.get("transport") == "api"
                           and actual.get("provider") == person["provider"] and actual.get("model") == person["model"])
        finally:
            state.writer_lock.release(fencing_token=str(grant["fencing_token"]))
        launcher.presented = current["revision"]
        return {**current, "importedRoles": roles, "importedGraph": data["graph"],
                **({"importedDirectRoles": direct} if data["schema"] == 3 else {})}
    except CompanionError as error:
        if error.code.startswith("WBP_TRANSFER_") or (not checking and error.code in ("WBP_CUSTOM_KEY", "WBP_CUSTOM_CLI")):
            return _blocked(error.code, str(error))
    except (ValueError, KeyError, TypeError, RecursionError, OSError, AttributeError):
        pass
    if checking:
        launcher.presented = ""
        return _blocked("WBP_TRANSFER_RECHECK", "Не удалось подтвердить импорт. Обновите статус и проверьте состав команды.")
    return _blocked("WBP_TRANSFER_INVALID", "Проверьте файл настроек, профиль, имена и текст ролей. Обновите статус.")
