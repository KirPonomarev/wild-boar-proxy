# SPDX-FileCopyrightText: 2026 Kirill Ponomarev
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Small, owner-only, replace-on-success records for the desktop client."""
from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile
from typing import Any

from .workflow_companion import CompanionError, _private_directory, _private_file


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
            or ApiTransportAdapter._contains_secret_shaped_value(value)):
        raise CompanionError("WBP_CUSTOM_PRIVATE", "Проверьте длину текста и уберите ключи или другие секреты.")
    return value
