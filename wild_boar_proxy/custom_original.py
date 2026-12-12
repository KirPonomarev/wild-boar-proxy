# SPDX-FileCopyrightText: 2026 Kirill Ponomarev
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Rehearse a temporary Original route. Only private, synthetic files can be targets."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import re
import stat
import tempfile
import tomllib

from . import native_filesystem_probe as probe
from .native_launch_contract import build_native_original_preflight_packet

_MODE = "ORIGINAL_CODEX_VIA_WBP"
_ENDPOINT = "http://127.0.0.1:8318/v1"
_EXPLICIT_OPENAI = re.compile(
    r'''^([ \t]*(?:model_provider|"model_provider"|'model_provider')[ \t]*=[ \t]*)(?:"openai"|'openai')'''
    r"(?=[ \t]*(?:#.*)?\r?$)", re.MULTILINE,
)


def _state(data: bytes | None) -> dict:
    return {"state": "absent"} if data is None else {"sha256": hashlib.sha256(data).hexdigest()}


def _candidate(before: bytes | None, inert: Path) -> bytes:
    """Preserve unrelated tables and policies. Refuse ambiguous edits or provider takeover."""
    source = (before or b"").decode("utf-8")
    expected = tomllib.loads(source)
    providers = expected.setdefault("model_providers", {})
    if not isinstance(providers, dict) or "wbp" in providers:
        raise ValueError("provider conflict")
    if "model_provider" in expected:
        source, count = _EXPLICIT_OPENAI.subn(r'\1"wbp"', source)
        if expected["model_provider"] != "openai" or count != 1:
            raise ValueError("explicit custom provider or ambiguous edit")
    else:
        # Appending a scalar after a [table] silently changes its scope.
        source = 'model_provider = "wbp"\n' + source
    generated = probe.build_provider_config(
        endpoint=_ENDPOINT, model="fixture", auth_command_path=inert, sandbox_mode="read-only")
    section = "[model_providers.wbp]"
    _, marker, tail = generated.partition(section)
    expected["model_provider"] = "wbp"
    providers["wbp"] = {
        "name": "Wild Boar Proxy", "base_url": _ENDPOINT, "wire_api": "responses",
        "requires_openai_auth": False, "auth": {"command": str(inert)},
    }
    candidate = source + "\n" + marker + tail
    if not marker or tomllib.loads(candidate) != expected:
        raise ValueError("unexpected route changes")
    return candidate.encode("utf-8")


def _exercise(before: bytes | None, *, reject=False, drift="") -> bool:
    with tempfile.TemporaryDirectory(prefix="wbp-route-fixture-") as tmp:
        parent = Path(tmp).resolve() / ".codex"
        parent.mkdir(mode=0o700)
        target, inert = parent / "config.toml", parent / "not-installed"
        if before is not None:
            target.write_bytes(before)
            target.chmod(0o640)
        baseline = _state(before)
        strategy = probe.build_original_temporary_route_strategy_packet(
            profile_inventory_packet={"config_toml": baseline}, config_path=target)
        plan = probe.build_original_rollback_feasibility_packet(temporary_route_strategy_packet=strategy)
        if (plan["status"] != "ok" or strategy["status"] != "ok" or not strategy["owner_authorization_required"]
                or plan["exact_target_path"] != str(target) or plan["before_state"] != baseline):
            return False
        try:
            proposed = _candidate(before, inert)
        except ValueError:
            return reject and before is not None and target.read_bytes() == before
        if reject or os.path.lexists(inert):
            return False

        def replace(data: bytes, mode: int):
            with tempfile.NamedTemporaryFile(dir=parent, delete=False) as staged:
                staged.write(data)
                staged.flush()
                os.fchmod(staged.fileno(), mode)
                os.fsync(staged.fileno())
            os.replace(staged.name, target)

        replace(proposed, 0o600)
        installed = target.lstat()
        if target.read_bytes() != proposed or stat.S_IMODE(installed.st_mode) != 0o600:
            return False
        if drift == "edit":
            target.write_bytes(b"# changed by a different editor\n")
        elif drift == "link":
            target.unlink()
            target.symlink_to(parent / "absent")
        elif drift == "replacement":
            replace(proposed, 0o600)

        # A concurrent editor owns its changes, even when it rewrote identical bytes.
        current = target.lstat()
        if (not stat.S_ISREG(current.st_mode) or current.st_nlink != 1
                or not os.path.samestat(installed, current) or current.st_mode != installed.st_mode
                or target.read_bytes() != proposed):
            return bool(drift)
        if drift:
            return False
        if before is None:
            target.unlink()
        else:
            replace(before, 0o640)
        after = target.read_bytes() if os.path.lexists(target) else None
        mode_ok = after is None or stat.S_IMODE(target.stat().st_mode) == 0o640
        restored = probe.build_original_live_restore_verification_packet(
            rollback_execution_attempted=True, restore_verified=before == after and mode_ok,
            before_state=baseline, after_state=_state(after))
        return restored["status"] == "ok" and restored["restore_matches_before"] is True


def rehearse() -> dict:
    checks = {}
    try:
        regular = b'approval_policy = "on-request"\n'
        checks = {
            "missing": _exercise(None),
            "existing": _exercise(regular),
            "tables": _exercise(b'# header\r\n[features]\r\nflag = false\r\n[profiles.work]\r\nmodel = "local"'),
            "explicit": _exercise(b'"model_provider" = "openai" # keep comment\n' + regular),
            "existing_route_blocked": _exercise(b"[model_providers.wbp]\n", reject=True),
            "invalid_toml_blocked": _exercise(b"[incomplete\n", reject=True),
            "other_provider_blocked": _exercise(b'model_provider = "other"\n', reject=True),
            "edit_preserved": _exercise(regular, drift="edit"),
            "link_blocked": _exercise(regular, drift="link"),
            "replacement_preserved": _exercise(None, drift="replacement"),
        }
        restored = all(checks.values())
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
            "launch_mode": _MODE, "simulation_only": True, "fixture_restored": verified, "checks": checks,
            "live_admitted": False, "original_launched": False, "original_profile_accessed": False,
            "human_message": (f"Пройдено {len(checks)} проверок на временных файлах. Откат сохраняет исходные данные "
                              "и не затирает чужие правки. Запуск основного Codex отключён."
                              if verified else "Проверка отката не пройдена. Запуск основного приложения заблокирован.")}
