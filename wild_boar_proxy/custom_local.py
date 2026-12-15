# SPDX-FileCopyrightText: 2026 Kirill Ponomarev
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Small, owner-only, replace-on-success records for the desktop client."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import tempfile
from typing import Any

from .workflow_companion import CompanionError, _private_directory, _private_file

# JSON, shell assignments and common credentials missed by plain key=value
# checks. Drop the whole reply on a match, including multiline key material.
PRIVATE_CONTENT = re.compile(
    r"\b(?:gsk_|vck_|AIza)[A-Za-z0-9_-]{20,}|"
    r"-----BEGIN [\w ]*PRIVATE KEY|(?:gh[pousr]_|github_pat_)[a-zA-Z0-9_]{15,}|"
    r"\bAKIA[A-Z0-9]{16}\b|eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.|"
    r"(?i:[\"']?(?:access[_-]?token|refresh[_-]?token|id[_-]?token|client[_-]?secret|api[_-]?key|"
    r"password|private[_-]?key|session[_-]?id|authorization|cookie)[\"']?\s*[:=]\s*"
    r"(?:[\"'][^\"'\s]{4,}|[A-Za-z0-9.+_~/-]{12,}))"
)


def public_text(text: str) -> str:
    from .thread_context_ledger import redact_text
    return "[Скрыто. Обнаружены закрытые данные.]" if PRIVATE_CONTENT.search(text) else redact_text(text)


def directory(parent: Path, name: str) -> Path:
    if (parent.resolve(strict=True) != parent or not _private_directory(parent)
            or not name or Path(name).name != name or name in (".", "..")):
        raise ValueError("Invalid private root")
    path = parent / name
    path.mkdir(mode=0o700, exist_ok=True)
    if not _private_directory(path):
        raise ValueError("Invalid private directory")
    return path


def read_record(path: Path, limit: int = 65_536) -> dict[str, Any]:
    if path.parent.resolve(strict=True) != path.parent or not _private_directory(path.parent):
        raise ValueError("Invalid private record")
    value = json.loads(_private_file(path, limit))
    if not isinstance(value, dict):
        raise ValueError("Invalid record")
    return value


def write_record(path: Path, record: dict[str, Any]) -> None:
    if path.parent.resolve(strict=True) != path.parent or not _private_directory(path.parent):
        raise ValueError("Invalid private record")
    if os.path.lexists(path):
        _private_file(path, 2_000_000)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as out:
        try:
            out.write(json.dumps(record, ensure_ascii=False, allow_nan=False).encode())
            out.flush()
            os.fsync(out.fileno())
            os.replace(out.name, path)
        finally:
            Path(out.name).unlink(missing_ok=True)


def check_text(value: Any, limit: int = 8000, *, empty: bool = False) -> str:
    from .api_transport_adapter import ApiTransportAdapter
    if (not isinstance(value, str) or len(value) > limit or "\0" in value or (not value.strip() and not empty)
            or PRIVATE_CONTENT.search(value) or ApiTransportAdapter._contains_secret_shaped_value(value)):
        raise CompanionError("WBP_CUSTOM_PRIVATE", "Проверьте длину текста и уберите ключи или другие секреты.")
    return value


def addressed_task(alias: str, task: str) -> str:
    """Include just the resolved public name after validating the active roster."""
    name = check_text(alias, 80)
    if any(char in name for char in "\r\n«»"):
        raise CompanionError("WBP_CUSTOM_ALIAS", "Проверьте имя участника.")
    return f"Ваше имя в этом чате — «{name}». Сохраните запрошенный формат ответа без лишней подписи.\n\n{task}"
