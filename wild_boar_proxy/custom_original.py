# SPDX-FileCopyrightText: 2026 Kirill Ponomarev
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Offline Original-via-WBP compatibility exercise. No live target parameter."""
from __future__ import annotations

import hashlib
from pathlib import Path
import tempfile
import tomllib

from . import native_filesystem_probe as probe
from .native_launch_contract import build_native_original_preflight_packet

_MODE = "ORIGINAL_CODEX_VIA_WBP"
_ROUTE = b"""
model_provider = "wbp"
[model_providers.wbp]
name = "Wild Boar Proxy"
base_url = "http://127.0.0.1:8318/v1"
wire_api = "responses"
requires_openai_auth = false
"""


def _state(data: bytes | None) -> dict:
    return {"state": "absent"} if data is None else {"sha256": hashlib.sha256(data).hexdigest()}


def _exercise(before: bytes | None) -> bool:
    with tempfile.TemporaryDirectory(prefix="wbp-route-fixture-") as tmp:
        parent = Path(tmp).resolve() / ".codex"
        parent.mkdir(mode=0o700)
        target = parent / "config.toml"
        if before is not None:
            target.write_bytes(before)
        baseline = _state(before)
        strategy = probe.build_original_temporary_route_strategy_packet(
            profile_inventory_packet={"config_toml": baseline}, config_path=target)
        plan = probe.build_original_rollback_feasibility_packet(temporary_route_strategy_packet=strategy)
        if plan["status"] != "ok" or strategy["status"] != "ok" or not strategy["owner_authorization_required"]:
            return False
        proposed = (before or b"") + _ROUTE
        target.write_bytes(proposed)
        data = tomllib.loads(target.read_text())
        model = data["model_providers"]["wbp"]
        if (data["model_provider"] != "wbp" or model["wire_api"] != "responses"
                or model["requires_openai_auth"] is not False or target.read_bytes() != proposed):
            return False
        if before is None:
            target.unlink()
        else:
            target.write_bytes(before)
        after = target.read_bytes() if target.exists() else None
        restored = probe.build_original_live_restore_verification_packet(
            rollback_execution_attempted=True, restore_verified=before == after,
            before_state=baseline, after_state=_state(after))
        return restored["status"] == "ok" and restored["restore_matches_before"] is True


def rehearse() -> dict:
    try:
        restored = _exercise(b'approval_policy = "on-request"\n') and _exercise(None)
        admission = build_native_original_preflight_packet({
            "schema_version": 1, "command_id": "original_offline_preflight", "launch_mode": _MODE,
        }, {"temporary_wbp_route_config_plan": restored, "permanent_user_config_mutation_blocked": True,
            "custom_home_blocked": True, "custom_codex_home_blocked": True,
            "before_profile_config_hash_plan": True, "cleanup_command_plan": restored,
            "rollback_expectation_declared": restored})
        verified = restored and admission["status"] == "blocked" and admission["admitted"] is False
    except (OSError, KeyError, TypeError, ValueError):
        verified = False
    return {"status": "ok" if verified else "blocked",
            "machine_error_code": "OK" if verified else "WBP_ORIGINAL_REHEARSAL_FAILED",
            "launch_mode": _MODE, "simulation_only": True, "fixture_restored": verified,
            "live_admitted": False, "original_launched": False, "original_profile_accessed": False,
            "human_message": ("Откат проверен на двух временных конфигурациях, с файлом и без него. "
                              "Основной Codex закрыт для запуска через WBP. Его профиль не использовался."
                              if verified else "Проверка отката не пройдена. Запуск основного приложения заблокирован.")}
