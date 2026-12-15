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

from .custom_local import read_record, write_record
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


def _address(provider, region, workspace):
    from .custom_providers import _base
    return dict(provider=provider, region=region, workspace=workspace, base=_base(provider, region, workspace))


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
            if (not isinstance(row, dict) or set(row) != {"provider", "region", "workspace", "base", "item", "enabled"}
                    or not isinstance(row["item"], str) or not re.fullmatch("[a-f0-9]{32}", row["item"])
                    or type(row["enabled"]) is not bool or not isinstance(row["base"], str)
                    or row["base"] in used or row["item"] in used):
                raise ValueError("Invalid service binding")
            expected = _address(row["provider"], row["region"], row["workspace"])
            if row["base"] != expected["base"]:
                raise _changed()
            used.update([row["base"], row["item"]])
        return scope, path, data

    @staticmethod
    def _matches(row, address):
        return all(row[k] == v for k, v in address.items())

    @staticmethod
    def _account(scope, row):
        return _digest(scope, {k: v for k, v in row.items() if k != "enabled"})

    def summary(self, team):
        scope, _, data = self._state()
        bindings = []
        for row in data["items"]:
            visible = {k: v for k, v in row.items() if k != "item"}
            visible["affected"] = [s["alias"] for s in team if s["transport"] == "api"
                                   and all(row[k] == s[k] for k in ("provider", "region", "workspace"))]
            bindings.append(visible)
        return {"keyRevision": _digest(scope, data, team), "keyBindings": bindings}

    def configured(self, provider, base=None):
        _, _, data = self._state()
        return any(row["provider"] == provider and row["enabled"] and (base is None or row["base"] == base)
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
                self.store.replace(account, credential(args[0]))
            elif operation == "delete":
                self.store.delete(account)
            else:
                raise ValueError("Unknown credential operation")
        except CompanionError:
            raise
        except Exception:
            raise CompanionError("WBP_KEY_ACCESS", "Проверьте доступ к Связке ключей на этом Mac.") from None

    def headers(self, provider, base):
        scope, _, data = self._state()
        if self.profiles.base.personal and not self.profiles.base.personal.external:
            raise _missing()
        row = next((r for r in data["items"] if r["provider"] == provider and r["base"] == base and r["enabled"]), None)
        if not row:
            raise _missing()
        token = self._access(scope, "read", row)
        if self._state()[2] != data:
            raise _changed()
        return {"Authorization": "Bearer " + token}

    def change(self, request, value, team):
        scope, path, data = self._state()
        address = _address(request["provider"], request["region"], request["workspace"])
        if request["base"] != address["base"] or request["revision"] != _digest(scope, data, team):
            raise _changed()
        op = request["operation"]
        rows = data["items"]
        row = next((r for r in rows if self._matches(r, address)), None)
        if (op in ("add", "replace")) != bool(value) or (op == "add") != (row is None):
            raise _changed()
        if value:
            credential(value)
        previous = deepcopy(data)

        def save():
            data["revision"] = _token()
            if len(json.dumps(data).encode()) > 1_000_000 or scope != self._scope():
                raise _changed()
            write_record(path, data)

        if op == "add":
            row = {**address, "enabled": True, "item": _token()}
            self._access(scope, op, row, value)
            rows.append(row)
            try:
                save()
            except Exception:
                # Only this newly created WBP item belongs to the failed save.
                self.store.delete(self._account(scope, row))
                raise
            return "Ключ сохранён в Связке ключей. Модель ещё не проверена."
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
            rows.remove(row)
            save()
            return "Ключ удалён из Связки ключей. Настройки участников сохранены."
        raise ValueError("Unknown connection operation")
