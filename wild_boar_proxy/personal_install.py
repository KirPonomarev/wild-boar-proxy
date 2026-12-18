# SPDX-FileCopyrightText: 2026 Kirill Ponomarev
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Personal Finder installs. Each profile is reviewed before activation."""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import select
import shutil
import stat
import tempfile
import time
from typing import BinaryIO, NamedTuple
import uuid

from . import custom_profiles as accounts, desktop_profile as desktop
from .custom_local import directory, read_record, write_record
from .workflow_companion import CompanionError, PersonalBinding, WorkflowCompanion, _private_directory, _private_file

SELECTOR = "personal.json"
_FIRST = "first-window.json"
_RECEIPT = "profile.json"
_DIGEST = re.compile("[a-f0-9]{64}")
# GetAccountResponse.PlanType in the Codex app-server v2 schema. No tier
# implies eligibility. Each installation still needs a nonempty model list.
_PLANS = {
    "free", "go", "plus", "pro", "prolite", "promax", "team", "self_serve_business_prolite",
    "self_serve_business_usage_based", "business", "ent26", "hc_consumption", "law", "finserv",
    "enterprise_cbp_automation", "enterprise_cbp_usage_based", "enterprise", "edu", "edu_plus", "edu_pro",
    "sci", "sci_plus",
}
_DIRECTORIES = ("home", "profile", "managed", "window")


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def _owned(folder: Path) -> None:
    if folder.resolve(strict=True) != folder or not _private_directory(folder):
        raise ValueError("Invalid local folder")


def _absent(path: Path) -> bool:
    try:
        path.lstat()
    except FileNotFoundError:
        return True
    return False


def _check_parent(parent: Path, *, empty=False) -> None:
    _owned(parent)
    if not _absent(parent / "desktop.json") or empty and not _absent(parent / SELECTOR):
        raise ValueError("Another deployment exists")


def _read(root: Path, digest: str, external: bool) -> WorkflowCompanion:
    _owned(root)
    if not accounts._ACCOUNT.fullmatch(root.name) or type(external) is not bool:
        raise ValueError("Invalid deployment")
    for name in _DIRECTORIES:
        _owned(root / name)
    raw = _private_file(root / _RECEIPT, 2048)
    if not secrets.compare_digest(hashlib.sha256(raw).hexdigest(), digest):
        raise ValueError("Receipt changed")
    entry = json.loads(raw)
    if (not isinstance(entry, dict)
            or set(entry) != {"id", "account", "label", "plan", "pin", "workspace", "framework"}
            or entry["id"] != root.name or entry["plan"] not in _PLANS
            or not _DIGEST.fullmatch(entry["workspace"]) or not _DIGEST.fullmatch(entry["account"])
            or not isinstance(entry["pin"], dict) or set(entry["pin"]) != set(accounts._STAMP)
            or any(type(v) is not int or v < 1 for v in entry["pin"].values())):
        raise ValueError("Invalid local receipt")
    desktop._parts(entry["framework"])
    personal = PersonalBinding(entry["workspace"], entry["framework"], external, digest)
    return WorkflowCompanion(root / "window", accounts._name(entry["label"]), entry["account"],
                             entry["pin"], entry["plan"], True, personal=personal)


class Selection(NamedTuple):
    entries: list[dict]
    current: int
    revision: str

    def profile(self, parent: Path, position: int) -> WorkflowCompanion:
        if type(position) is not int or not 0 <= position < len(self.entries):
            raise ValueError("No profile selected")
        item = self.entries[position]
        return _read(parent / item["id"], item["receipt"], item["external"])


def _selection(parent: Path) -> Selection:
    """Only listed and committed receipts count. Never discover logins by scanning."""
    _check_parent(parent)
    raw = _private_file(parent / SELECTOR, 16384)
    record = json.loads(raw, object_pairs_hook=_unique)
    if not isinstance(record, dict) or type(record.get("v")) is not int:
        raise ValueError("Invalid local selection")
    version = record.pop("v")
    if version == 1:
        entries, active = [record], record.get("id")
    elif (version in (2, 3) and set(record) == {"profiles", "active", "revision"}
          and isinstance(record["revision"], str) and _DIGEST.fullmatch(record["revision"])):
        entries, active = record["profiles"], record["active"]
    else:
        raise ValueError("Invalid selection version")
    if not isinstance(entries, list) or not 1 <= len(entries) <= _MAX_PROFILES:
        raise ValueError("Invalid profiles")
    ids = []
    for row in entries:
        if not isinstance(row, dict):
            raise ValueError("Invalid profile entry")
        fields = {"id", "receipt", "external"}
        if version == 3 and "state" in row:
            fields.update(("state", "site"))
            if (row["state"] not in ("locked", "out", "removing") or row.get("external") is not False
                    or not isinstance(row.get("site"), str) or not _DIGEST.fullmatch(row["site"])):
                raise ValueError("Invalid offline profile")
        if (set(row) != fields
                or not isinstance(row["id"], str) or not accounts._ACCOUNT.fullmatch(row["id"])
                or not isinstance(row["receipt"], str) or not _DIGEST.fullmatch(row["receipt"])
                or type(row["external"]) is not bool or row["id"] in ids):
            raise ValueError("Invalid profile entry")
        ids.append(row["id"])
    position = -1 if version == 3 and active is None else ids.index(active)
    if any(row.get("state") == "removing" and i != position for i, row in enumerate(entries)):
        raise ValueError("Interrupted removal")
    return Selection(entries, position, hashlib.sha256(raw).hexdigest())


_MAX_PROFILES = 32


def load(parent: Path) -> WorkflowCompanion:
    selected = _selection(parent)
    if selected.current < 0 or "state" in selected.entries[selected.current]:
        raise ValueError("A confirmed personal login is required")
    return selected.profile(parent, selected.current)


def options(base: WorkflowCompanion) -> dict:
    """Only public labels and opaque selection revision cross the launcher pipe."""
    parent = base.root.parent.parent
    roster = _selection(parent)
    check(base)
    return _labels(parent, roster)


def _labels(parent: Path, roster: Selection) -> dict:
    names = []
    for index in range(len(roster.entries)):
        try:
            item = roster.profile(parent, index)
            names.append({"label": item.label, "plan": item.plan,
                          **({"inactive": True} if "state" in roster.entries[index] else {})})
        except (ValueError, KeyError, TypeError, CompanionError, OSError):
            if index == roster.current:
                raise
            names.append({})  # An offline inactive folder cannot lock out the active profile.
    return {"personalChoices": names, "personalIndex": roster.current, "selection": roster.revision,
            "canAddPersonal": len(names) < _MAX_PROFILES}


def _save(parent: Path, old: Selection, entries: list[dict], index: int) -> None:
    # Caller holds the installation lease. A concurrent change is never merged.
    if _selection(parent) != old:
        desktop.refuse()
    if not entries:
        raise ValueError("Empty profile list")
    if index == -1 or any("state" in entry for entry in entries):
        value = {"v": 3, "profiles": entries, "active": None if index == -1 else entries[index]["id"],
                 "revision": secrets.token_hex(32)}
    elif len(entries) == 1:
        value = {"v": 1, **entries[0]}
    else:
        value = {"v": 2, "profiles": entries, "active": entries[index]["id"],
                 "revision": secrets.token_hex(32)}
    write_record(parent / SELECTOR, value)


def _idle(base: WorkflowCompanion) -> None:
    if not desktop.check_window(base.root) or desktop.inspection(base).changed:
        desktop.refuse()


def choose(base: WorkflowCompanion, revision: str, position: int | None) -> None:
    """Validate a saved login, or release the idle controller for a new login."""
    parent = base.root.parent.parent
    old = _selection(parent)
    if old.revision != revision:
        desktop.refuse()
    check(base)
    _idle(base)
    if position is None:
        if len(old.entries) >= _MAX_PROFILES:
            desktop.refuse()
        return
    if type(position) is not int or not 0 <= position < len(old.entries) or position == old.current:
        desktop.refuse()
    _switch(parent, old, position, base)


def _switch(parent: Path, old: Selection, position: int, base: WorkflowCompanion | None) -> None:
    from .native_launcher import controller_lease
    from .personal_lifecycle import inactive_entry, mode
    target = old.profile(parent, position)
    entries = old.entries.copy()
    with controller_lease(target.root.parent):
        if mode(parent, old._replace(current=position)):
            entries[position] = inactive_entry(parent, old, position)
        else:
            _idle(target)
            desktop.confirm(target)
            if not desktop.catalogue_check(target):
                desktop.refuse()
            _idle(target)
        if base:
            _idle(base)
            check(base)
        elif old.current >= 0:
            entries[old.current] = inactive_entry(parent, old, old.current)
        _save(parent, old, entries, position)


def check(base: WorkflowCompanion) -> None:
    current = load(base.root.parent.parent)
    if (not base.enrolled or not base.personal or base.root != current.root or base.personal != current.personal
            or accounts.ProfileBinding.of("", base) != accounts.ProfileBinding.of("", current)):
        raise CompanionError("WBP_SETUP_CHANGED", "Привязка изменилась. Перезапустите WBP.")


def change_consent(client, enabled: bool) -> str:
    """Only on the native controller's serialized pipe, with no working window."""
    base = client.companion
    parent = base.root.parent.parent
    old = _selection(parent)
    check(base)
    if type(enabled) is not bool or not desktop.check_window(base.root) or desktop.inspection(base).changed:
        desktop.refuse()
    entries = old.entries.copy()
    entries[old.current] = dict(entries[old.current], external=enabled)
    _save(parent, old, entries, old.current)
    saved = _selection(parent)
    if saved.entries != entries or saved.current != old.current:
        desktop.refuse()
    base.personal = saved.profile(parent, saved.current).personal
    check(base)
    client.state.live_dispatch_authorized = enabled
    return saved.revision


def before_launch(base: WorkflowCompanion, state: desktop.Inspection) -> None:
    check(base)
    if (desktop.inspection(base) != state or state.changed or not desktop.check_window(base.root)):
        desktop.refuse()
    marker = base.root.parent / _FIRST
    if not _absent(marker):
        if (read_record(marker, 256) != {"receipt": base.personal.receipt}
                or any((base.root / "electron-user-data").iterdir())):
            desktop.refuse()
        # Never grant a second empty launch, including after a crash.
        marker.unlink()


def _preview(result: dict, base: WorkflowCompanion, workspace: str, count: int) -> dict:
    email = result["account"].get("email")
    masked = "Не указан"
    if isinstance(email, str) and re.fullmatch(r"[a-zA-Z0-9._%+-]{1,64}@[a-zA-Z0-9.-]{1,80}", email):
        masked = email[0] + "•••@" + email.partition("@")[2]
    return {"event": "review", "label": base.label, "plan": base.plan, "models": count,
            "account": masked, "workspace": "…" + workspace[-6:], "nonce": secrets.token_hex(16)}


def _publish(parent: Path, selected: dict) -> None:
    # Commit the selection last. A competing writer cannot be overwritten.
    with tempfile.NamedTemporaryFile(dir=parent, delete=False) as out:
        path = Path(out.name)
        try:
            out.write(json.dumps(selected, ensure_ascii=True).encode())
            out.flush()
            os.fsync(out.fileno())
            _check_parent(parent, empty=True)
            os.link(path, parent / SELECTOR, follow_symlinks=False)
        finally:
            path.unlink(missing_ok=True)


def _check_setup_directory(path: Path) -> None:
    info = path.lstat()
    if (path.resolve(strict=True) != path or not stat.S_ISDIR(info.st_mode)
            or info.st_uid != os.getuid() or info.st_mode & 0o022):
        raise ValueError("Invalid local setup directory")


def _create(parent: Path, label: str, channel, *, adding_to: str | None = None) -> None:
    from .native_launcher import controller_lease
    label = accounts._name(label)
    ancestor = parent.parent
    try:
        if adding_to is None and _absent(ancestor):
            library = ancestor.parent
            _check_setup_directory(library.parent)
            library.mkdir(mode=0o700, exist_ok=True)
            _check_setup_directory(library)
            ancestor.mkdir(mode=0o700, exist_ok=True)
        _check_setup_directory(ancestor)
        parent.mkdir(mode=0o700, exist_ok=True)
    except (OSError, ValueError, RuntimeError) as error:
        raise CompanionError("WBP_SETUP_STORAGE_ACCESS",
                             "Не удалось подготовить папку настроек WBP.") from error
    _check_parent(parent, empty=adding_to is None)
    with controller_lease(parent), contextlib.ExitStack() as stack:
        _check_parent(parent, empty=adding_to is None)
        old = None
        current = None
        if adding_to is not None:
            from .personal_lifecycle import inactive_entry, mode, verify_offline
            old = _selection(parent)
            if old.revision != adding_to or len(old.entries) >= _MAX_PROFILES:
                desktop.refuse()
            if old.current >= 0:
                base = old.profile(parent, old.current)
                stack.enter_context(controller_lease(base.root.parent))
                if mode(parent, old):
                    verify_offline(parent, old, old.current)
                else:
                    current = base
                    choose(current, adding_to, None)
        digest, version, framework = desktop.signature()
        number = desktop.build_number()
        desktop._parts(version)
        desktop._parts(framework)
        root = parent / ("p-" + secrets.token_hex(16))
        root.mkdir(mode=0o700)
        original = root.lstat()
        committed = False
        try:
            for name in _DIRECTORIES:
                directory(root, name)
            candidate, result = accounts.sign_in(root / "window", label, channel.emit, channel, require_workspace=True)
            workspace = (result.get("workspaceRouting") or {}).get("chatgptAccountId")
            if (not isinstance(workspace, str) or str(uuid.UUID(workspace)) != workspace
                    or uuid.UUID(workspace).int == 0 or candidate.plan not in _PLANS):
                raise CompanionError("WBP_SETUP_ACCOUNT", "Не удалось подтвердить рабочую область или тариф Codex.")
            if old:
                for position in range(len(old.entries)):
                    existing = old.profile(parent, position)
                    if (existing.account_sha256 == candidate.account_sha256
                            and existing.personal.workspace == _hash(workspace)):
                        raise CompanionError("WBP_SETUP_DUPLICATE", "Профиль уже в списке.")
            directory(candidate.root, "home")
            directory(candidate.root, "electron-user-data")
            write_record(root / _RECEIPT, {
                "id": root.name, "account": candidate.account_sha256, "label": label,
                "plan": candidate.plan, "pin": candidate.pin, "workspace": _hash(workspace), "framework": framework,
            })
            receipt = hashlib.sha256(_private_file(root / _RECEIPT, 2048)).hexdigest()
            base = _read(root, receipt, False)
            write_record(root / _FIRST, {"receipt": receipt})
            profile_key, _ = desktop.identity(base)
            if desktop.confirm(base) != workspace:
                desktop.refuse()
            count = desktop.catalogue_check(base)
            if not count or channel.is_set():
                raise CompanionError("WBP_CUSTOM_CANCELLED", "Вход отменён.")
            review = _preview(result, base, workspace, count)
            channel.emit(review)
            answer = channel.request(300)
            if (set(answer) != {"action", "nonce", "external"} or answer["action"] != "confirm"
                    or answer["nonce"] != review["nonce"] or type(answer["external"]) is not bool):
                raise CompanionError("WBP_CUSTOM_CANCELLED", "Вход отменён.")
            _check_parent(parent, empty=old is None)
            base = _read(root, receipt, answer["external"])
            if (desktop.identity(base)[0] != profile_key or desktop.confirm(base) != workspace
                    or desktop.signature() != (digest, version, framework) or desktop.build_number() != number):
                desktop.refuse()
            write_record(root / desktop.APPROVAL, {
                "version": 2, "profile": profile_key, "build": version, "digest": digest,
                "framework": framework, "number": number, "workspace": _hash(workspace),
            })
            if desktop.inspection(base).changed or not desktop.check_window(base.root) or channel.is_set():
                desktop.refuse()
            item = {"id": root.name, "receipt": receipt, "external": answer["external"]}
            if old is None:
                _publish(parent, {"v": 1, **item})
            else:
                entries = old.entries.copy()
                if current is not None:
                    check(current)
                    _idle(current)
                elif old.current >= 0:
                    entries[old.current] = inactive_entry(parent, old, old.current)
                _save(parent, old, [*entries, item], len(entries))
            committed = True
        finally:
            # Remove only the never-selected tree created by this invocation.
            if not committed and (_absent(parent / SELECTOR) if old is None else _selection(parent) == old):
                _owned(parent)
                if os.path.samestat(original, root.lstat()) and shutil.rmtree.avoids_symlink_attacks:
                    shutil.rmtree(root)


def _unique(items: list) -> dict:
    if len(dict(items)) != len(items):
        raise ValueError("Duplicate key")
    return dict(items)


class _SetupPipe:
    """No secrets in command arguments, telemetry or diagnostics. EOF cancels sign-in."""
    def __init__(self, source: BinaryIO, sink: BinaryIO):
        self.source, self.sink = source.fileno(), sink

    def is_set(self) -> bool:
        return bool(select.select([self.source], [], [], 0)[0])

    def request(self, seconds: int) -> dict:
        until = time.monotonic() + seconds
        raw = bytearray()
        while len(raw) < 1024:
            delay = until - time.monotonic()
            if delay <= 0 or not select.select([self.source], [], [], delay)[0]:
                raise TimeoutError
            chunk = os.read(self.source, 1024 - len(raw))
            if not chunk:
                raise CompanionError("WBP_CUSTOM_CANCELLED", "Вход отменён.")
            raw.extend(chunk)
            if b"\n" in raw:
                if raw.count(b"\n") != 1 or not raw.endswith(b"\n"):
                    break
                msg = json.loads(raw, object_pairs_hook=_unique)
                if msg == {"action": "cancel"}:
                    raise CompanionError("WBP_CUSTOM_CANCELLED", "Вход отменён.")
                if isinstance(msg, dict):
                    return msg
                break
        raise ValueError("Invalid setup request")

    def emit(self, packet: dict) -> None:
        self.sink.write(json.dumps(packet, ensure_ascii=False, allow_nan=False).encode() + b"\n")
        self.sink.flush()


def setup(parent: Path, source: BinaryIO, sink: BinaryIO) -> int:
    from .workflow_desktop_release import _pipes
    from .personal_lifecycle import ACTIONS, manage
    if not _pipes(source, sink):
        return 2
    channel = _SetupPipe(source, sink)
    code = "WBP_SETUP_UNVERIFIED"
    try:
        msg = channel.request(30)
        if set(msg) == {"action", "label"} and msg["action"] == "begin":
            _create(parent, msg["label"], channel)
        elif (set(msg) == {"action", "label", "selection"} and msg["action"] == "add"
              and isinstance(msg["selection"], str) and _DIGEST.fullmatch(msg["selection"])):
            _create(parent, msg["label"], channel, adding_to=msg["selection"])
        elif (set(msg) == {"action", "selection"} and msg["action"] in ACTIONS
              and isinstance(msg["selection"], str) and _DIGEST.fullmatch(msg["selection"])):
            manage(parent, msg["selection"], msg["action"], channel)
            channel.emit({"status": "ok", "machine_error_code": "OK", "completed": msg["action"]})
            return 0
        else:
            raise ValueError("Unexpected setup action")
    except CompanionError as error:
        code = error.code
    except TimeoutError:
        code = "WBP_SETUP_TIMEOUT"
    except BlockingIOError:
        code = "WBP_SETUP_BUSY"
    except Exception:
        # Never pass provider errors, filesystem paths or arbitrary text to the UI.
        pass
    else:
        channel.emit({"status": "ok", "machine_error_code": "OK", "created": True})
        return 0
    messages = {
        "WBP_CUSTOM_CANCELLED": "Действие отменено.",
        "WBP_SETUP_MISMATCH": "Аккаунт или рабочая область не совпали. Войдите в прежний аккаунт.",
        "WBP_CUSTOM_LABEL": "Введите имя профиля от 1 до 40 символов.",
        "WBP_CUSTOM_SIGN_IN": "Codex не подтвердил новый вход.",
        "WBP_CUSTOM_MODELS": "Список моделей недоступен. Проверьте доступ в Codex.",
        "WBP_SETUP_ACCOUNT": "Тариф или рабочая область не подтверждены.",
        "WBP_SETUP_DUPLICATE": "Этот аккаунт с той же рабочей областью уже есть. Выберите его в списке профилей.",
        "WBP_SETUP_TIMEOUT": "Время подтверждения истекло. Начните вход заново.",
        "WBP_SETUP_BUSY": "Вход уже выполняется в другом окне WBP.",
        "WBP_SETUP_STORAGE_ACCESS": (
            "WBP не смог подготовить папку «Library/Application Support» в домашней папке. "
            "Проверьте доступ и начните вход заново."
        ),
    }
    if code not in messages:
        code = "WBP_SETUP_UNVERIFIED"
    try:
        channel.emit({"status": "blocked", "machine_error_code": code,
                      "human_message": messages.get(code, "Действие с профилем не подтверждено. Обновите статус.")})
    except OSError:
        pass
    return 2
