# SPDX-FileCopyrightText: 2026 Kirill Ponomarev
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Explicit native device sign-in. No ambient account discovery or import."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import re
import secrets
import shutil
import stat
from threading import Event
import time
from typing import Any, Callable, NamedTuple

from .custom_local import check_text, directory, read_record, write_record
from .packaging import WORKFLOW_DESKTOP_RELEASE_VERSION
from .workflow_companion import (
    CompanionError, WorkflowCompanion, _Channel, _LOGIN_CONFIG, _private_directory, verify_executable,
)

_FIRST = "original-pin"
_ACCOUNT = re.compile(r"p-[a-f0-9]{32}")
_DEVICE_URL = "https://auth.openai.com/codex/device"
_STAMP = ("st_ino", "st_mtime_ns", "st_size")


def _name(value: str) -> str:
    if (not isinstance(value, str) or not re.fullmatch(r"[\w][\w .-]{0,39}", value)
            or value != value.strip()):
        raise CompanionError("WBP_CUSTOM_LABEL", "Укажите короткое имя профиля без специальных символов.")
    return check_text(value, 40)


def _identity(result: dict) -> tuple[str, str]:
    account, uid = result.get("account") or {}, result.get("userId")
    plan = account.get("planType")
    if (account.get("type") != "chatgpt" or not isinstance(uid, str) or not uid
            or not isinstance(plan, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,32}", plan)):
        raise CompanionError("WBP_CUSTOM_SIGN_IN", "Не удалось подтвердить отдельный вход через ChatGPT.")
    return hashlib.sha256(uid.encode()).hexdigest(), plan


class ProfileBinding(NamedTuple):
    """Local only. Compare the complete approved pin, including a reused directory."""

    profile: str
    label: str
    plan: str
    account: str
    stamp: tuple[tuple[str, int], ...]

    @classmethod
    def of(cls, profile: str, candidate: WorkflowCompanion) -> ProfileBinding:
        return cls(profile, candidate.label, candidate.plan, candidate.account_sha256,
                   tuple(sorted(candidate.pin.items())))


class Profiles:
    """One existing immutable pin and zero or more independent native logins."""

    def __init__(self, base: WorkflowCompanion):
        self.base = base
        self.root = directory(base.root.parent, "custom-accounts")
        self.selector = self.root / "active.json"

    def selected(self) -> str:
        # Only a genuinely new installation defaults to the owner's deployment pin.
        if not os.path.lexists(self.selector):
            return _FIRST
        if self.base.personal is not None:
            raise ValueError("Conflicting account selectors")
        selection = read_record(self.selector, 512)
        if set(selection) != {"profile"} or not isinstance(selection["profile"], str):
            raise ValueError("Invalid selected profile")
        return selection["profile"]

    def get(self, profile: str) -> WorkflowCompanion:
        if profile == _FIRST:
            return self.base
        if self.base.personal is not None:
            raise ValueError("Unbound personal account")
        if not isinstance(profile, str) or not _ACCOUNT.fullmatch(profile):
            raise ValueError("Invalid local profile")
        home = self.root / profile
        if not _private_directory(home):
            raise ValueError("Invalid account root")
        entry = read_record(home / "binding.json", 2048)
        if (set(entry) != {"label", "account_sha256", "plan", "sign_in"}
                or not re.fullmatch(r"[a-f0-9]{64}", entry["account_sha256"])
                or not re.fullmatch(r"[a-zA-Z0-9_-]{1,32}", entry["plan"])
                or not isinstance(entry["sign_in"], dict) or set(entry["sign_in"]) != set(_STAMP)
                or any(type(v) is not int or v < 1 for v in entry["sign_in"].values())):
            raise ValueError("Invalid account pin")
        return WorkflowCompanion(home, _name(entry["label"]), entry["account_sha256"],
                                 entry["sign_in"], plan=entry["plan"], enrolled=True)

    def active(self) -> WorkflowCompanion:
        return self.get(self.selected())

    def capture(self) -> tuple[ProfileBinding, WorkflowCompanion]:
        profile = self.selected()
        candidate = self.get(profile)
        return ProfileBinding.of(profile, candidate), candidate

    def bindings(self) -> dict[str, ProfileBinding]:
        bindings = {}
        for profile in [_FIRST, *sorted(p.name for p in self.root.iterdir() if _ACCOUNT.fullmatch(p.name))]:
            try:
                entry = self.get(profile)
            except (OSError, ValueError, TypeError, CompanionError):
                continue
            bindings[profile] = ProfileBinding.of(profile, entry)
        return bindings

    def items(self, bindings: dict[str, ProfileBinding] | None = None) -> list[dict[str, Any]]:
        chosen = self.selected()
        if bindings is None:
            bindings = self.bindings()
        return [{"id": key, "label": binding.label, "plan": binding.plan, "selected": chosen == key}
                for key, binding in bindings.items()]

    def activate(self, profile: str, *, expected: ProfileBinding | None = None) -> ProfileBinding:
        if self.base.personal is not None:
            raise CompanionError("WBP_SETUP_BOUND", "Для этого запуска закреплён отдельный профиль.")
        previous = self.selected()
        candidate = self.get(profile)
        binding = ProfileBinding.of(profile, candidate)
        if expected is not None and binding != expected:
            raise CompanionError("WBP_CUSTOM_PROFILE_CHANGED", "Профиль изменился. Откройте настройки заново.")
        # Verify the same model selection path the workspace will use before
        # replacing the selector. A successful account/read alone is insufficient.
        probe = WorkflowCompanion(candidate.root, candidate.label, candidate.account_sha256,
                                  dict(candidate.pin), candidate.plan, candidate.enrolled)
        probe.custom = True
        try:
            result = probe.open()
            if result.get("status") != "ok" or result.get("profile_bound") is not True:
                raise CompanionError(result.get("machine_error_code", "WBP_COMPANION_ACCOUNT"),
                                     result.get("human_message", "Проверка входа не пройдена."))
            if (not result.get("model") or result.get("plan") != candidate.plan
                    or not any(m.get("id") == result["model"] for m in result.get("models", []))):
                raise CompanionError("WBP_CUSTOM_MODEL", "Модель профиля недоступна. Активный аккаунт сохранён.")
            if self.selected() != previous or ProfileBinding.of(profile, self.get(profile)) != binding:
                raise CompanionError("WBP_CUSTOM_PROFILE_CHANGED", "Профиль изменился во время проверки. Вход не переключён.")
            write_record(self.selector, {"profile": profile})
            return binding
        finally:
            probe.close()

    def enroll(self, label: str, emit: Callable[[dict], None], cancel: Event) -> str:
        if self.base.personal is not None:
            raise CompanionError("WBP_SETUP_BOUND", "Для этого запуска закреплён отдельный профиль.")
        label = _name(label)
        if any(row["label"].casefold() == label.casefold() for row in self.items()):
            raise CompanionError("WBP_CUSTOM_DUPLICATE", "Такое имя уже занято. Введите другое.")
        name = "p-" + secrets.token_hex(16)
        home = self.root / name
        home.mkdir(mode=0o700)
        keep = False
        try:
            candidate, _ = sign_in(home, label, emit, cancel)
            identity, pin, plan = candidate.account_sha256, candidate.pin, candidate.plan
            write_record(home / "binding.json", {"account_sha256": identity, "sign_in": pin,
                                                  "plan": plan, "label": label})
            keep = True
            return name
        finally:
            if not keep:
                # Exclusively the never-activated directory allocated by this invocation.
                shutil.rmtree(home)


def sign_in(home: Path, label: str, emit: Callable[[dict], None], cancel: Event, *,
            require_workspace: bool = False) -> tuple[WorkflowCompanion, dict]:
    """Run one official device flow in a new empty home owned by the caller."""
    label = _name(label)
    if not _private_directory(home) or home.resolve(strict=True) != home or any(home.iterdir()):
        raise ValueError("Invalid new account root")
    verify_executable()
    profile = directory(home, "codex-home")
    directory(home, "runtime")
    with os.fdopen(os.open(profile / "config.toml", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as cfg:
        cfg.write(_LOGIN_CONFIG)
    rpc = _Channel(profile, home, enroll=True)
    try:
        rpc.cancel = cancel
        # Codex marks account/read.workspaceRouting experimental. Confirmations
        # still require its actual value, even if a server accepts this flag.
        options = {"capabilities": {"experimentalApi": True}} if require_workspace else {}
        rpc.request("initialize", clientInfo={"name": "wbp", "version": WORKFLOW_DESKTOP_RELEASE_VERSION},
                    **options)
        rpc.send({"method": "initialized", "params": {}})
        if rpc.request("account/read", refreshToken=False).get("account") is not None:
            raise CompanionError("WBP_CUSTOM_SIGN_IN", "Новый профиль должен быть пустым.")
        result = _device_login(rpc, emit)
        identity, plan = _identity(result)
    finally:
        rpc.close()
    pin = _login_stamp(profile)
    candidate = WorkflowCompanion(home, label, identity, pin, plan, True)
    candidate._verify_profile()
    if cancel.is_set():
        raise CompanionError("WBP_CUSTOM_CANCELLED", "Вход отменён.")
    return candidate, result


def _device_login(rpc: _Channel, emit: Callable[[dict], None]) -> dict:
    start = rpc.request("account/login/start", type="chatgptDeviceCode")
    login = start.get("loginId")
    code = start.get("userCode")
    if (start.get("type") != "chatgptDeviceCode" or start.get("verificationUrl") != _DEVICE_URL
            or not isinstance(code, str) or not re.fullmatch(r"[A-Z0-9-]{6,20}", code)
            or not isinstance(login, str) or not login):
        raise CompanionError("WBP_CUSTOM_DEVICE", "Codex не подтвердил адрес или код входа.")
    # Only the native window sees this short-lived code, never the control panel.
    emit({"event": "device", "url": _DEVICE_URL, "code": code})
    rpc.deadline = time.monotonic() + 900
    while True:
        event = rpc.receive()
        if event.get("method") == "account/login/completed":
            params = event.get("params", {})
            if params.get("loginId") != login or params.get("success") is not True:
                raise CompanionError("WBP_CUSTOM_SIGN_IN", "Этот вход не подтверждён.")
            break
    result = rpc.request("account/read", refreshToken=False)
    return result


def _login_stamp(profile: Path) -> dict[str, int]:
    auth = profile / "auth.json"
    info = auth.lstat()
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_nlink != 1
            or info.st_size < 1 or info.st_size > 1_000_000):
        raise ValueError("Invalid sign-in record")
    auth.chmod(0o600, follow_symlinks=False)
    pin = {key: getattr(info, key) for key in _STAMP}
    for leaf in ("installation_id", "auth.json.lock", "auth.lock"):
        if not os.path.lexists(profile / leaf):
            (profile / leaf).touch(mode=0o600, exist_ok=False)
    return pin
