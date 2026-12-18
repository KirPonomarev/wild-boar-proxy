# SPDX-FileCopyrightText: 2026 Kirill Ponomarev
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Profile-local service bindings, independent of the three active participants."""
from __future__ import annotations

import hashlib
from copy import deepcopy
import json
import os
import re
import secrets
from urllib.parse import urlsplit

from .custom_local import check_text, read_record, write_record
from .custom_profiles import Profiles
from .mac_credentials import MacKeychain, credential
from .workflow_companion import CompanionError


def _digest(*parts):
    return hashlib.sha256(json.dumps(parts, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def _token():
    return secrets.token_hex(16)


def _missing():
    return CompanionError("WBP_CUSTOM_KEY", "Подключите сервис по ключу для выбранного адреса и региона.")


def _changed():
    return CompanionError("WBP_CUSTOM_REVISION", "Настройки подключения изменились. Обновите список и подтвердите адрес.")


def _compatible_url(base, presets):
    """Canonical HTTPS base only. Never accept request fields or credentials in a URL."""
    invalid = CompanionError("WBP_SERVICE_URL", "Укажите HTTPS Base URL из документации без ключа и /chat/completions.")
    if not isinstance(base, str) or not 1 <= len(base) <= 256:
        raise invalid
    try:
        url = urlsplit(base)
        host = url.hostname or ""
    except ValueError:
        raise invalid from None
    if (base != "https://" + host + url.path
            or not re.fullmatch(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}", host)
            or host.endswith((".local", ".lan", ".internal", ".localhost", ".localdomain", ".home.arpa"))
            or not re.fullmatch(r"(?:/[a-zA-Z0-9_~-][a-zA-Z0-9_~.-]*)*", url.path)
            or url.path.lower().endswith(("/chat/completions", "/models", "/responses"))
            or ".." in url.path):
        raise invalid
    if (any(host == urlsplit(address).hostname for spec in presets.values() for address in spec.regions.values())
            or host.endswith(".maas.aliyuncs.com")):
        raise CompanionError("WBP_SERVICE_PRESET", "Для этого адреса выберите готовый сервис из списка.")
    return check_text(base, 256)


def address_for(provider, region, workspace, service=None):
    from .custom_providers import PROVIDERS, _base
    named = {}
    if service is not None:
        if not isinstance(service, dict) or set(service) != {"name", "base"}:
            raise ValueError("Invalid service descriptor")
        name = check_text(service["name"], 36)
        if (not re.fullmatch(r"[^\W_][\w .-]{0,35}", name) or name.strip() != name
                or name.casefold() in {p.label.casefold() for p in PROVIDERS.values()}):
            raise CompanionError("WBP_SERVICE_NAME", "Укажите отдельное название подключения, до 36 символов.")
        named["name"] = name
    if provider == "compatible":
        if not named or region != "Global" or workspace:
            raise _changed()
        base = _compatible_url(service["base"], PROVIDERS)
    else:
        base = _base(provider, region, workspace)
    if named and service["base"] != base:
        raise _changed()
    return dict(provider=provider, region=region, workspace=workspace, base=base, **named)


def _binding(row):
    service = {"name":row["name"], "base":row["base"]} if "name" in row else None
    return address_for(row["provider"], row["region"], row["workspace"], service)


class Connections:
    def __init__(self, base, store=None):
        self.profiles = Profiles(base)
        self.store = MacKeychain() if store is None else store

    def _scope(self):
        base = self.profiles.base
        if base.personal is not None:
            from .personal_install import check
            check(base)
        identity, _ = self.profiles.capture()
        return _digest(str(base.root.parent), identity.profile, identity.account,
                       base.personal.workspace if base.personal else "")

    def _state(self):
        scope = self._scope()
        path = self.profiles.base.root.parent / "custom-desktop" / f"services-{scope}.json"
        data = {"version": 1, "revision": "", "items": []}
        if os.path.lexists(path):
            data = read_record(path, 1_000_000)
            if (set(data) != {"version", "revision", "items"} or type(data["version"]) is not int
                    or data["version"] != 1 or not isinstance(data["items"], list)
                    or not isinstance(data["revision"], str) or not re.fullmatch("[a-f0-9]{32}", data["revision"])):
                raise ValueError("Invalid service settings")
        used = set()
        for row in data["items"]:
            if (not isinstance(row, dict) or set(row) - {"name", "generation"} !=
                    {"provider", "region", "workspace", "base", "item", "enabled"}
                    or ("generation" in row and (not isinstance(row["generation"], str)
                                                  or not re.fullmatch("[a-f0-9]{32}", row["generation"])))
                    or not isinstance(row["item"], str) or type(row["enabled"]) is not bool
                    or (not re.fullmatch("[a-f0-9]{32}", row["item"])
                        and not ("name" in row and not row["enabled"] and row["item"] == ""))):
                raise ValueError("Invalid service binding")
            expected = _binding(row)
            if row["base"] != expected["base"]:
                raise _changed()
            identity = ("named", row["name"].casefold()) if "name" in row else ("default", row["base"])
            if identity in used or (row["item"] and row["item"] in used):
                raise ValueError("Duplicate connection")
            used.update([identity, row["item"]])
        return scope, path, data

    @staticmethod
    def _matches(row, address):
        return row.get("name") == address.get("name") and all(row.get(k) == v for k, v in address.items())

    @staticmethod
    def _affected(row, team):
        return [s["alias"] for s in team if s["transport"] == "api"
                and all(row[k] == s[k] for k in ("provider", "region", "workspace"))
                and row.get("name") == s.get("service", {}).get("name")]

    @staticmethod
    def _account(scope, row):
        return _digest(scope, {k: v for k, v in row.items() if k not in ("enabled", "generation")})

    def selection(self, team):
        scope, _, data = self._state()
        return _digest(scope, [r for r in data["items"] if self._affected(r, team)])

    def summary(self, team):
        scope, _, data = self._state()
        bindings = []
        for row in data["items"]:
            visible = {k: v for k, v in row.items() if k not in ("item", "generation")}
            visible["affected"] = self._affected(row, team)
            visible["hasItem"] = bool(row["item"])
            bindings.append(visible)
        return {"keyRevision": _digest(scope, data, team), "keyBindings": bindings}

    def configured(self, provider, base=None, name=None):
        _, _, data = self._state()
        return any(row["provider"] == provider and row["enabled"] and row.get("name") == name
                   and (base is None or row["base"] == base)
                   for row in data["items"])

    def _access(self, scope, operation, row, *args):
        if scope != self._scope():
            raise _changed()
        try:
            account = self._account(scope, row)
            if operation == "read":
                result = credential(self.store.read(account))
                if scope != self._scope():
                    raise _changed()
                return result
            if operation == "add":
                self.store.add(account, credential(args[0]))
            elif operation == "replace":
                value = credential(args[0])
                try:
                    self.store.replace(account, value)
                except CompanionError as error:
                    if error.code != "WBP_KEY_MISSING" or scope != self._scope():
                        raise
                    # The verified replacement can recreate its exact missing
                    # item. Access denial and other failures are never retried.
                    self.store.add(account, value)
            elif operation == "delete":
                self.store.delete(account)
            else:
                raise ValueError("Unknown credential operation")
        except CompanionError:
            raise
        except Exception:
            raise CompanionError("WBP_KEY_ACCESS", "Проверьте доступ к Связке ключей на этом Mac.") from None

    def headers(self, provider, base, name=None):
        scope, _, data = self._state()
        if self.profiles.base.personal and not self.profiles.base.personal.external:
            raise _missing()
        row = next((r for r in data["items"] if r["provider"] == provider and r["base"] == base
                    and r.get("name") == name and r["enabled"]), None)
        if not row:
            raise _missing()
        token = self._access(scope, "read", row)
        if self._state()[2] != data:
            raise _changed()
        return {"Authorization": "Bearer " + token}

    def change(self, request, value, team):
        scope, path, data = self._state()
        address = _binding(request)
        if request["base"] != address["base"] or request["revision"] != _digest(scope, data, team):
            raise _changed()
        op = request["operation"]
        rows = data["items"]
        row = next((r for r in rows if self._matches(r, address)), None)
        named = "name" in address
        if (op in ("add", "replace")) != bool(value):
            raise _changed()
        if value:
            credential(value)
        previous = deepcopy(data)

        def save():
            data["revision"] = _token()
            if len(json.dumps(data).encode()) > 1_000_000 or scope != self._scope():
                raise _changed()
            write_record(path, data)

        if op == "register" and named:
            if any(r.get("name", "").casefold() == address["name"].casefold() for r in rows):
                raise CompanionError("WBP_SERVICE_NAME", "Название уже занято. Выберите другое.")
            rows.append({**address, "enabled":False, "item":""})
            save()
            return "Адрес сохранён. Теперь добавьте ключ сервиса."
        if op == "add" and ((not named and row is None) or (named and row and not row["item"])):
            if not named:
                row = dict(address)
                rows.append(row)
            row.update(enabled=True, item=_token())
            self._access(scope, op, row, value)
            try:
                save()
            except Exception:
                # Only this newly created WBP item belongs to the failed save.
                self.store.delete(self._account(scope, row))
                raise
            return "Ключ сохранён в Связке ключей. Модель ещё не проверена."
        if not row:
            raise _changed()
        if not row["item"]:
            if op != "delete" or self._affected(row, team):
                raise CompanionError("WBP_SERVICE_ACTIVE", "Сначала отключите участников этого подключения.")
            rows.remove(row)
            save()
            return "Подключение удалено."
        if op == "check":
            self._access(scope, "read", row)
            return "Ключ доступен на Mac. Запрос к сервису не отправлялся."
        if op in ("disable", "enable"):
            if row["enabled"] == (op == "enable"):
                raise _changed()
            row["enabled"] = op == "enable"
            save()
            return "Подключение включено." if row["enabled"] else "Подключение отключено. Ключ сохранён на Mac."
        if op in ("replace", "delete"):
            # Invalidate other confirmations before changing the item. On
            # denial restore only our own revision, never another writer's.
            if op == "delete":
                row["enabled"] = False
            else:
                row["generation"] = _token()
            save()
            try:
                self._access(scope, op, row, value)
            except Exception:
                if self._state() == (scope, path, data):
                    write_record(path, previous)
                raise
            if op == "replace":
                return "Ключ заменён. Доступ к модели ещё не проверен."
            # An interrupted removal keeps a disabled record. A retry can
            # safely retire that record even when the item is already gone.
            if named and self._affected(row, team):
                row["item"] = ""
            else:
                rows.remove(row)
            save()
            return "Ключ удалён из Связки ключей. Настройки участников сохранены."
        raise ValueError("Unknown connection operation")
