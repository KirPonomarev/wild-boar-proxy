# SPDX-FileCopyrightText: 2026 Kirill Ponomarev
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Finder entry point for the protected workflow desktop release."""

from __future__ import annotations

from contextlib import nullcontext
import json
import os
from pathlib import Path
import pwd
import stat
import subprocess
import sys
import tempfile
from typing import BinaryIO, Callable

from .workflow_companion import CompanionError, load_workflow_companion

DEPLOYMENT_CONFIG = Path("Library/Application Support/Wild Boar Proxy/desktop.json")
_DEPLOYMENT_FIELDS = {"data_root", "port", "owner_authorization_phrase"}


def _pipes(source: BinaryIO, sink: BinaryIO) -> bool:
    try:
        return all(stat.S_ISFIFO(os.fstat(f.fileno()).st_mode) for f in (source, sink))
    except (AttributeError, OSError, ValueError):
        return False


_MISSING_CLIENT = ("CLIENT_MISSING",
                   "Codex входит в ChatGPT для Mac. Установите приложение в «Программы», затем нажмите «Обновить».")


def _client_missing() -> bool:
    from .desktop_profile import APP
    from .personal_install import _absent
    return _absent(APP)


def _new_install() -> tuple[str, str]:
    """Only inspect the installed binary. No user profile or sign-in is opened."""
    from . import desktop_profile

    if _client_missing():
        return _MISSING_CLIENT
    try:
        _, version, _ = desktop_profile.signature()
        desktop_profile._parts(version)
        return "PROFILE_REQUIRED", f"Codex {version} найден. Для запуска нужен отдельный профиль WBP."
    except (OSError, ValueError, TypeError, KeyError, CompanionError, subprocess.SubprocessError):
        pass
    return "CLIENT_UNVERIFIED", "Не удалось проверить установленный Codex. Проверьте версию и подпись приложения."


def _setup_failure(enabled: bool, code: str, message: str) -> int:
    """One read-only reply, before a controller exists. Never echo file paths."""
    if not enabled:
        return 2
    source, sink = sys.stdin.buffer, sys.stdout.buffer
    if not _pipes(source, sink):
        return 2
    try:
        line = source.readline(1025)
        if len(line) > 1024 or not line.endswith(b"\n") or json.loads(line) != {"action": "status"}:
            return 2
        packet = {"status": "blocked", "machine_error_code": "WBP_SETUP_" + code, "human_message": message}
        sink.write(json.dumps(packet, ensure_ascii=False).encode() + b"\n")
        sink.flush()
    except (ValueError, RecursionError, OSError):
        pass
    return 2


def boot_progress(enabled: bool, source: BinaryIO, sink: BinaryIO, stage: str) -> None:
    """Optional preamble of fixed stages on the launcher's private pipes only."""
    if not enabled:
        return
    if stage not in ("settings", "storage", "profile", "controller", "checking"):
        raise ValueError("Invalid launch stage")
    if not _pipes(source, sink):
        return
    sink.write(json.dumps({"boot": stage}).encode("ascii") + b"\n")
    sink.flush()


def load_deployment(config: Path, *, progress: Callable[[str], None] | None = None) -> tuple[Path, int, str]:
    with os.fdopen(os.open(config, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)) as handle:
        info = os.fstat(handle.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise ValueError("Desktop deployment configuration must be a private owner file.")
        if info.st_size > 8192:
            raise ValueError("Desktop deployment configuration is too large.")
        deployment = json.load(handle)
    if not isinstance(deployment, dict) or set(deployment) != _DEPLOYMENT_FIELDS:
        raise ValueError("Invalid desktop deployment fields.")
    path = deployment["data_root"]
    port = deployment["port"]
    authorization = deployment["owner_authorization_phrase"]
    if not isinstance(path, str) or not Path(path).is_absolute():
        raise ValueError("Desktop data root must be an absolute path.")
    if type(port) is not int or not 1 <= port <= 65535:
        raise ValueError("Invalid desktop panel port.")
    if not isinstance(authorization, str) or not authorization:
        raise ValueError("Live desktop deployment requires the owner's authorization.")
    if progress:
        progress("storage")
    root = Path(path).resolve(strict=True)
    info = root.stat()
    if not root.is_dir() or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise ValueError("Desktop data root must be an owner-only directory.")
    for name in ("home", "profile", "managed"):
        directory = root / name
        if directory.is_symlink() or not directory.is_dir() or directory.stat().st_uid != os.getuid():
            raise ValueError(f"Invalid local desktop {name} directory.")
    return root, port, authorization


def configure_process(root: Path) -> None:
    home, profile, managed = (root / name for name in ("home", "profile", "managed"))
    inherited = {
        key: os.environ[key]
        for key in ("USER", "LOGNAME", "LANG", "LC_ALL", "LC_CTYPE", "TMPDIR", "TZ")
        if key in os.environ
    }
    os.environ.clear()
    os.environ.update(inherited)
    os.environ.update(
        HOME=str(home),
        CODEX_HOME=str(profile),
        PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin",
        PYTHONPATH=str(Path(__file__).resolve().parents[1]),
        PYTHONSAFEPATH="1",
        PYTHONNOUSERSITE="1",
        PYTHONDONTWRITEBYTECODE="1",
        WBP_PROFILE_DIR=str(profile),
        WBP_OWNER_PROFILE_DIR=str(profile),
        WBP_MANAGED_DIR=str(managed),
        WBP_OWNER_MANAGED_DIR=str(managed),
        WBP_OWNER_HOME=str(home),
        WBP_EXTERNAL_MODELS_DIR=str(managed / "external-models"),
        WBP_STABLE_CONFIG=str(managed / "stable-runtime-config.generated.yaml"),
        WBP_SERVER_OWNED_API_ROUTE_ID="wbp-deepseek-chat",
        WBP_SERVER_OWNED_API_ROUTE_PROVIDER="deepseek",
    )


def main(argv: list[str]) -> int:
    if argv == ["--smoke-web-shell-json"]:
        with tempfile.TemporaryDirectory(prefix="wbp-desktop-release-") as temporary:
            root = Path(temporary)
            for name in ("home", "profile", "managed"):
                (root / name).mkdir()
            configure_process(root)
            from .desktop_web_shell import run_desktop_web_shell_smoke

            packet, code = run_desktop_web_shell_smoke(workflow_only=True)
        print(json.dumps(packet, ensure_ascii=False))
        return code
    native = argv in (["--native-launcher"], ["--native-setup"]) and sys.platform == "darwin"
    if not native and argv not in ([], ["--no-open-browser"]):
        print("Unsupported workflow desktop release argument.", file=sys.stderr)
        return 2
    owner_home = Path(pwd.getpwuid(os.getuid()).pw_dir)
    config = owner_home / DEPLOYMENT_CONFIG
    events = native and os.environ.pop("WBP_BOOT_EVENTS", "") == "1"
    draft_window = os.environ.pop("WBP_DRAFT_WINDOW", "") if native else ""
    if argv == ["--native-setup"]:
        if not events:
            return 2
        from .personal_install import setup
        return setup(config.parent, sys.stdin.buffer, sys.stdout.buffer)

    def report(stage: str) -> None:
        if events:
            boot_progress(True, sys.stdin.buffer, sys.stdout.buffer, stage)

    try:
        report("settings")
        personal = False
        if native:
            from . import personal_install
            personal = not personal_install._absent(config.parent / personal_install.SELECTOR)
            try:
                config.lstat()
            except FileNotFoundError:
                if config.parent.is_symlink():
                    return _setup_failure(events, "CONFIG_INVALID", "Проверьте папку настроек WBP.")
                if not personal:
                    return _setup_failure(events, *_new_install())
            else:
                if personal:
                    return _setup_failure(events, "CONFIG_INVALID", "Обнаружены две привязки WBP. Запуск остановлен.")
        try:
            if personal:
                report("storage")
                from .personal_lifecycle import Offline, mode
                from .native_launcher import controller_lease, serve
                roster = personal_install._selection(config.parent)
                account_state = mode(config.parent, roster)
                if account_state:
                    if account_state in ("out", "select") and _client_missing():
                        return _setup_failure(events, *_MISSING_CLIENT)
                    if not _pipes(sys.stdin.buffer, sys.stdout.buffer):
                        return 2
                    report("profile")
                    with controller_lease(config.parent):
                        report("controller")
                        if personal_install._selection(config.parent) != roster:
                            return 2
                        report("checking")
                        serve(Offline(config.parent, roster), sys.stdin.buffer, sys.stdout.buffer)
                    return 0
                companion = personal_install.load(config.parent)
                root, authorization = companion.root.parent, None
            else:
                root, port, authorization = load_deployment(config, progress=report)
        except PermissionError:
            raise
        except FileNotFoundError:
            if not native:
                raise
            return _setup_failure(events, "STORAGE_MISSING", "Папка WBP недоступна. Подключите диск и обновите статус.")
        except (ValueError, OSError, TypeError, KeyError, CompanionError):
            if not native:
                raise
            return _setup_failure(events, "CONFIG_INVALID", "Проверьте файлы настройки и права доступа WBP.")
        report("profile")
        try:
            if not personal:
                companion = load_workflow_companion(root)
            if companion is not None:
                companion.custom = True
        except PermissionError:
            if native:
                raise
            companion = None
        except (OSError, ValueError):
            if native:
                return _setup_failure(events, "BINDING_INVALID", "Привязка профиля WBP повреждена. Запуск остановлен.")
            print("Workflow companion binding is unavailable. The API workflow panel remains available.", file=sys.stderr)
            companion = None
        if native and companion is None:
            return _setup_failure(events, "BINDING_MISSING", "Отдельный профиль WBP ещё не привязан. Запуск остановлен.")
        if native and _client_missing():
            return _setup_failure(events, *_MISSING_CLIENT)
        report("controller")
        from .mac_credentials import controller_store
        # Resolve the macOS default once before isolating HOME. Keep it alive
        # through run()'s final joins, including when a window outlives WBP.
        with (controller_store() if native else nullcontext()) as store:
            configure_process(root)
            from .desktop_web_shell import FULL_ACTION_PHASE, run_desktop_web_shell
            from .native_launcher import controller_lease, run

            # A profile change must not orphan a live controller on the old directory.
            with (controller_lease(config.parent) if personal else nullcontext()), controller_lease(root):
                if native:
                    report("checking")
                    return run(root, companion, authorization, sys.stdin.buffer, sys.stdout.buffer,
                               draft_window=draft_window if events else "", keychain=store)
                return run_desktop_web_shell(
                    port=port,
                    open_browser=not argv,
                    action_phase=FULL_ACTION_PHASE,
                    workflow_only=companion is None,
                    workflow_companion=companion,
                    owner_authorization_phrase=authorization,
                )
    except BlockingIOError:
        print("Another WBP controller already owns this deployment.", file=sys.stderr)
        return 3
    except PermissionError:
        if native:
            print("The dedicated storage is not accessible to WBP.", file=sys.stderr)
            return 4
        print("Desktop storage unavailable.", file=sys.stderr)
        return 2
    except (OSError, ValueError):
        print("Workflow desktop could not start. Check the local deployment.", file=sys.stderr)
        return 2
