# SPDX-FileCopyrightText: 2026 Kirill Ponomarev
# SPDX-License-Identifier: AGPL-3.0-or-later
"""One native transcript per WBP panel. No browser chat or externally addressable RPC."""
from __future__ import annotations

import hashlib
import hmac
import json
import os
from pathlib import Path
import plistlib
import secrets
import select
import shutil
import subprocess
import tempfile
from threading import Lock, Thread
from typing import Any

from .packaging import swift_target
from .workflow_companion import CompanionError, WorkflowCompanion, _blocked

HELPER = Path("Contents/Helpers/Codex Custom.app")
CLIENT = Path("Contents/MacOS/CodexCustom")
CLIENT_ID = "com.kirponomarev.wildboarproxy.custom"
_GRANTS = {"com.apple.security.app-sandbox": True, "com.apple.security.files.user-selected.read-only": True}
PANEL_RESOURCES = ("Boar.png", "Extended.ttf", "ExtendedMedium.ttf", "OFL.md")
HELPER_FILES = {HELPER / CLIENT, HELPER / "Contents/Info.plist", HELPER / "Contents/_CodeSignature/CodeResources"}

HELPER_FILES.update(HELPER / "Contents/Resources/Graphite" / name for name in PANEL_RESOURCES)

# Also used by the standalone workflow editor. Parity is enforced in test_web_workflow_ui.
ROLES = {
    "orchestrator": ("Оркестратор",
        "Уточни цель, разбей задачу на этапы и составь задание исполнителю. Если получен его ответ, независимо проверь его и дай итог. Передачу выполняет пользователь."),
    "scanner": ("Сканер",
        "Быстро просмотри предоставленный материал и выдели важные места, пробелы и риски. Укажи, что стоит проверить подробнее."),
    "reasoner": ("Глубокий анализ",
        "Сравни возможные решения по единым критериям. Проверь допущения и пограничные случаи. Дай обоснованный вывод."),
    "researcher": ("Исследователь",
        "Собери факты из доступного материала, отдели их от предположений и укажи, каких данных не хватает."),
    "planner": ("Планировщик",
        "Разбей задачу на выполнимые шаги. Укажи зависимости, риски и критерий готовности."),
    "developer": ("Разработчик",
        "Предложи минимальное рабочее решение. Укажи, что нужно изменить и как это проверить. Не выдавай предложенные действия за выполненные."),
    "reviewer": ("Ревьюер",
        "Проверь решение из контекста. Сначала перечисли конкретные ошибки и риски с указанием места, затем дай краткий вывод."),
    "tester": ("Тестировщик",
        "Подбери проверки для основного сценария, пограничных случаев и ошибок. Для каждой укажи ожидаемый результат."),
    "": ("Без роли", ""),
}
# An API-only delivery choice. Its display name must never become prompt text.
API_ROLES = {**ROLES, "free": ("Свободная", "")}


def build_helper(artifact: Path, version: str) -> None:
    bundle = artifact / HELPER
    target = bundle / CLIENT
    target.parent.mkdir(parents=True, exist_ok=True)
    (bundle / "Contents/Info.plist").write_bytes(plistlib.dumps({
        "CFBundleIdentifier": CLIENT_ID, "CFBundleExecutable": target.name,
        "CFBundleName": "WBP", "CFBundleDisplayName": "WBP · Настройки и API", "CFBundlePackageType": "APPL",
        "CFBundleVersion": version, "CFBundleShortVersionString": version,
        "NSHighResolutionCapable": True, "NSPrincipalClass": "NSApplication",
        "NSQuitAlwaysKeepsWindows": False,
    }))
    source = artifact / "Contents/Resources/app/wild_boar_proxy"
    resources = bundle / "Contents/Resources/Graphite"
    resources.mkdir(parents=True, exist_ok=True)
    for name in PANEL_RESOURCES:
        shutil.copyfile(source / "Graphite" / name, resources / name)
    files = [source / name for name in (
        "Graphite.swift", "SettingsPanel.swift", "CustomWidgets.swift", "CodexCustom.swift",
        "CustomSettings.swift", "CustomFiles.swift", "CustomSequences.swift", "CustomChat.swift",
        "CustomText.swift", "CustomCommands.swift",
    )]
    try:
        subprocess.run(["/usr/bin/xcrun", "swiftc", "-swift-version", "5", "-parse-as-library", "-O",
                        "-target", swift_target(), *map(str, files), "-o", str(target)],
                       check=True, timeout=120)
        with tempfile.TemporaryDirectory() as tmp:
            grants = Path(tmp) / "grants.plist"
            grants.write_bytes(plistlib.dumps(_GRANTS))
            subprocess.run(["/usr/bin/codesign", "--force", "--sign", "-", "--timestamp=none",
                            "--entitlements", str(grants), str(bundle)], check=True, timeout=20)
        verify_helper(bundle)
    except subprocess.SubprocessError as exc:
        raise OSError("Codex Custom build failed") from exc


def verify_helper(bundle: Path) -> None:
    if bundle.resolve(strict=True) != bundle or (bundle / CLIENT).resolve(strict=True) != bundle / CLIENT:
        raise OSError("Invalid client path")
    subprocess.run(["/usr/bin/codesign", "--verify", "--strict", f'-R=identifier "{CLIENT_ID}"', str(bundle)],
                   check=True, stderr=subprocess.DEVNULL, timeout=10)

    grants = subprocess.check_output(
        ["/usr/bin/codesign", "--display", "--xml", "--entitlements", "-", str(bundle)],
        stderr=subprocess.DEVNULL, timeout=10,
    )
    if plistlib.loads(grants) != _GRANTS:
        raise OSError("Invalid client sandbox")


def _send(child: subprocess.Popen, packet: dict) -> None:
    child.stdin.write((json.dumps(packet, ensure_ascii=False) + "\n").encode())
    child.stdin.flush()


def _stop(child: subprocess.Popen) -> None:
    with child:
        child.stdin.close()
        try:
            child.wait(timeout=2)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait()


def _options(actors: list, choices: dict, *, allow_free: bool = False) -> dict:
    from .api_transport_adapter import ApiTransportAdapter
    from .custom_local import PRIVATE_CONTENT

    if not isinstance(choices, dict) or set(choices) != {a["alias"] for a in actors}:
        raise ValueError
    for actor in actors:
        choice = choices[actor["alias"]]
        if not isinstance(choice, str):
            if (not isinstance(choice, dict) or set(choice) != {"custom"} or not isinstance(choice["custom"], str)
                    or not choice["custom"].strip() or len(choice["custom"]) > 4096
                    or PRIVATE_CONTENT.search(choice["custom"])
                    or ApiTransportAdapter._contains_secret_shaped_value(choice["custom"])):
                raise ValueError
        elif choice == "free":
            if not allow_free or actor.get("primary") is not False or actor.get("transport", "api") != "api":
                raise ValueError
        elif choice not in ROLES:
            raise ValueError
    return {k: v if isinstance(v, str) else "custom" for k, v in choices.items()}


def _packaged_helper() -> Path:
    source = Path(__file__).resolve()
    app = source.parents[4]
    if app.suffix != ".app" or source != app / "Contents/Resources/app/wild_boar_proxy/custom_client.py":
        raise OSError("Codex Custom requires a packaged desktop launch")
    bundle = app / HELPER
    verify_helper(bundle)
    return bundle


class NativeClient:
    """The panel owns the bound session, command sequence and provider registry."""

    def __init__(self, companion: WorkflowCompanion, state: Any):
        self.companion = companion
        self.state = state
        self.lock = Lock()
        self.process = None
        self.configuration = None
        self.window = None
        self.output_lock = Lock()
        self.workspace = None
        self.workspace_thread = None
        self.settings_pane = "team"
        self.graph_options = None
        self._revision_key = secrets.token_bytes(32)

        self._metrics_lock = Lock()
        self._metrics_scope = ""
        self._metrics_enabled = False
        self.codex_only = False

    def bind_metrics(self, binding) -> str:
        """Only verified launcher/activation results can select a history.

        Chart refresh itself cannot load account data or select a profile.
        The scope and the binding never cross either UI pipe.
        """
        from .custom_providers import DesktopProviders

        with self._metrics_lock:
            self._metrics_scope = ""
            try:
                adapter = self.state.adapter
                if not isinstance(adapter, DesktopProviders):
                    return ""
                scope = ""
                if binding is not None:
                    material = json.dumps(["wbp-chart-v1", binding.profile, binding.account]).encode()
                    scope = hashlib.sha256(material).hexdigest()
                adapter.metrics.select(scope)
                self._metrics_scope = scope
                self._metrics_enabled = True
            except Exception:
                # The optional statistics store never grants or denies a launch.
                return ""
            return self._metrics_scope

    def read_metrics(self, hours: int, *, scope: str | None = None) -> dict:
        with self._metrics_lock:
            empty = {"hours": hours, "available": False}
            if not self._metrics_scope or (scope is not None and scope != self._metrics_scope):
                return empty
            try:
                snapshot = self.state.adapter.metrics.snapshot(hours)
                return {**snapshot, "directCodex": self.codex_only}
            except Exception:
                # Preserve the last known chart only for an unchanged scope.
                return {**empty, "stale": True}

    def _launch_snapshot(self):
        snapshot, _ = self._launch_with_selection()
        return snapshot

    def _launch_with_selection(self):
        """Return the snapshot and the active binding digest used in its revision."""
        from .custom_profiles import Profiles
        from .custom_providers import DesktopProviders
        binding, _ = Profiles(self.companion).capture()
        registry = self.state.registry_document()
        connections = self.state.adapter.public_connections()
        # A page may outlive an account switch or a change behind a reused alias.
        # Bind the displayed selection to this panel without publishing local ids.
        personal = getattr(self.companion, "personal", None)
        consent = [personal.receipt, personal.external] if personal is not None else []
        adapter = self.state.adapter
        selection = None
        if connections and isinstance(adapter, DesktopProviders) and adapter.keys is not None:
            # A replacement may leave every public field (including "ready")
            # unchanged. Bind the private launch revision to active items only.
            selection = adapter.keys.selection(adapter.snapshot()[2])
            consent.append(selection)
        data = json.dumps([binding, registry, connections, consent], sort_keys=True).encode()
        revision = hmac.new(self._revision_key, data, "sha256").hexdigest()
        return (binding, registry, connections, revision), selection

    def desktop_metadata(self) -> dict:
        from .web_workflow_control import chat_actors

        try:
            binding, registry, connections, revision = self._launch_snapshot()
            return {"label": binding.label, "actors": chat_actors(registry), "connections": connections,
                    "desktop_settings": True, "launch_revision": revision}
        except (ValueError, KeyError, TypeError, OSError, CompanionError):
            return {"label": "Проверьте профиль", "actors": [], "connections": [],
                    "desktop_settings": True, "launch_revision": ""}

    def label(self) -> str:
        if self.companion.custom is True:
            from .custom_profiles import Profiles
            try:
                return Profiles(self.companion).active().label
            except Exception:
                return "Проверьте профиль"
        return self.companion.label

    def _emit(self, child, data):
        with self.output_lock:
            _send(child, data)

    def focus(self) -> dict:
        """Return to this controller's workspace without replaying old role choices."""
        with self.lock:
            if self.process is None or self.process.poll() is not None or not self.workspace:
                return _blocked("WBP_CUSTOM_CLOSED", "Окно уже закрыто. Обновите статус.")
            if self.workspace.mode != "settings":
                self.workspace.require_profile()
            self._emit(self.process, {"event": "focus"})
            return {**self.window, "reused": True}

    def launch(self, mode: str, choices: dict, *, launch_revision: str = "",
               inspect_only: bool = False) -> dict:
        if getattr(self.companion, "personal", None) and not self.companion.personal.external:
            return _blocked("WBP_SETUP_CONSENT", "Разрешите внешние API в настройках профиля.")
        if inspect_only and (mode != "settings" or self.companion.custom is not True):
            return _blocked("WBP_CUSTOM_BUSY", "Проверьте окно настроек.")
        if not self.lock.acquire(blocking=False):
            return _blocked("WBP_CUSTOM_BUSY", "Дождитесь открытия Codex Custom.")
        try:
            expected = None
            if self.companion.custom is True and mode != "settings":
                binding, registry, _, revision = self._launch_snapshot()
                if (not isinstance(launch_revision, str) or not launch_revision.isascii()
                        or not secrets.compare_digest(launch_revision, revision)):
                    return _blocked("WBP_CUSTOM_LAUNCH_CHANGED",
                                    "Профиль или участники изменились. Проверьте роли и нажмите «Открыть» ещё раз.")
                expected = binding, registry
            if self.process is not None:
                active = self.configuration
                if self.workspace is not None and self.workspace.mode != "settings":
                    selected, _ = self.workspace.require_profile()
                    if expected and selected != expected[0]:
                        return _blocked("WBP_CUSTOM_PROFILE_CHANGED", "Проверьте выбранный профиль и откройте окно заново.")
                    if expected and self.workspace.registry != expected[1]:
                        return _blocked("WBP_CUSTOM_OPEN", "Состав команды изменился. Закройте Custom и откройте заново.")
                    # The operator may have applied a new roster in this window.
                    active = (self.workspace.mode, self.workspace.choices)
                if mode == "settings" and self.workspace and self.process.poll() is None:
                    if inspect_only and (self.workspace.mode != "settings" or not self.workspace.inspect_only):
                        return _blocked("WBP_CUSTOM_BUSY", "Закройте редактор настроек и попробуйте снова.")
                    event = {"event": "settings"}
                    if self.workspace.mode == "settings":
                        event["pane"] = self.settings_pane
                    self._emit(self.process, event)
                    return {**self.window, "reused": True}
                if self.process.poll() is not None or active != (mode, choices):
                    return _blocked("WBP_CUSTOM_OPEN", "Закройте текущее окно Codex Custom перед сменой настроек.")
                self._emit(self.process, {"event": "focus"})
                return {**self.window, "reused": True}
            bundle = _packaged_helper()
            if self.companion.custom is True:
                return self._start_workspace(bundle, mode, choices, expected, inspect_only=inspect_only)
            opened = self.companion.open_chat(self.state, mode)
            if opened["status"] != "ok":
                return _blocked(opened["machine_error_code"], opened["human_message"])
            child = None
            try:
                selected = _options(opened["actors"], choices)
                if mode != "api_only" and (opened.get("profile_bound") is not True or opened.get("model") != "gpt-6-luna"):
                    return _blocked("WBP_CUSTOM_ACCOUNT", "Не удалось подтвердить Free и Luna. Запуск остановлен.")
                child = subprocess.Popen(
                    [str(bundle / CLIENT)], cwd="/", env={"PATH": "/usr/bin:/bin"},
                    stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, start_new_session=True,
                )
                _send(child, {
                    "event": "start", "label": opened.get("label", "Только API"),
                    "actors": opened["actors"], "selected": selected, "delegate": bool(opened.get("delegate_sequence")),
                    "roles": [{"id": key, "title": value[0]} for key, value in ROLES.items()],
                })
                if not select.select([child.stdout], [], [], 12)[0]:
                    raise TimeoutError
                ready = json.loads(child.stdout.readline(1024))
                if (not isinstance(ready, dict) or ready.get("event") != "ready"
                        or type(ready.get("window")) is not int or ready["window"] < 1):
                    raise ValueError
                self.window = {"status": "ok", "machine_error_code": "OK", "pid": child.pid, "window": ready["window"]}
                self.configuration = (mode, choices)
                Thread(target=self._serve, args=(child, opened, choices), daemon=True).start()
                self.process = child
                return dict(self.window)
            finally:
                if self.process is None:
                    if child is not None:
                        _stop(child)
                    self.companion.close(opened["session"])
        except CompanionError as exc:
            return _blocked(exc.code, str(exc))
        except (ValueError, KeyError, TypeError, OSError, subprocess.SubprocessError):
            return _blocked("WBP_CUSTOM_LAUNCH", "Окно Codex Custom не подтвердило запуск. Проверьте сборку и роли.")
        finally:
            self.lock.release()

    def _start_workspace(self, bundle: Path, mode: str, choices: dict, expected, *, inspect_only=False) -> dict:
        from .custom_workspace import Workspace

        workspace = Workspace(self.companion, self.state, mode, choices)
        workspace.inspect_only = inspect_only
        if self._metrics_enabled:
            workspace.profile_activated = self.bind_metrics
        child = None
        try:
            start = workspace.open(expected=expected)
            if mode == "settings":
                start.update(pane=self.settings_pane, graph=self.graph_options)
            # A concurrent settings viewer has no credential input channel.
            writers = ()
            if not inspect_only:
                workspace.secure_fd, key_writer = os.pipe()
                writers = (key_writer,)
            try:
                child = subprocess.Popen(
                    [str(bundle / CLIENT), *map(str, writers)], cwd="/", env={"PATH": "/usr/bin:/bin"},
                    pass_fds=writers, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL, start_new_session=True,
                )
            finally:
                for fd in writers:
                    os.close(fd)
            self._emit(child, start)
            if not select.select([child.stdout], [], [], 12)[0]:
                raise TimeoutError
            ready = json.loads(child.stdout.readline(1024))
            if (not isinstance(ready, dict) or ready.get("event") != "ready"
                    or type(ready.get("window")) is not int or ready["window"] < 1):
                raise ValueError
            self.window = {"status": "ok", "machine_error_code": "OK", "pid": child.pid, "window": ready["window"]}
            self.configuration = (mode, choices)
            self.workspace = workspace
            worker = Thread(target=self._serve_workspace, args=(child, workspace), daemon=True)
            worker.start()
            self.workspace_thread = worker
            self.process = child
            return dict(self.window)
        finally:
            if self.process is None:
                if child:
                    _stop(child)
                workspace.close()
                if workspace.secure_fd >= 0:
                    os.close(workspace.secure_fd)

    def _serve_workspace(self, child, workspace):
        # A separate reader keeps Stop and window close responsive during network and test calls.
        working = Lock()
        worker = None

        def emit(packet):
            self._emit(child, packet)

        def perform(request):
            try:
                result = workspace.handle(request, emit)
            finally:
                working.release()
            try:
                emit(result)
            except OSError:
                pass

        try:
            while line := child.stdout.readline(256_000):
                if not line.endswith(b"\n"):
                    break
                data = json.loads(line)
                # Settings uses its own private pipe. Chart reads do not enter
                # the workspace worker, consume its stop flag or start a turn.
                if (workspace.mode == "settings" and isinstance(data, dict) and set(data) == {"metrics"}
                        and type(data["metrics"]) is int and data["metrics"] in (6, 12, 24, 48)):
                    emit({"event": "metrics", "data": self.read_metrics(data["metrics"])})
                    continue
                # Presentation only. Never pass chart changes to a workflow action.
                if (workspace.mode == "settings" and isinstance(data, dict) and set(data) == {"graph"}
                        and type(data["graph"]) is int and 0 <= data["graph"] < 32):
                    self.graph_options = data["graph"]
                    continue
                if data == {"action": "stop"}:
                    workspace.cancel.set()
                    continue
                if not working.acquire(blocking=False):
                    emit({"event": "busy"})
                    continue
                workspace.cancel.clear()
                worker = Thread(target=perform, args=(data,), daemon=True)
                worker.start()
        except (OSError, ValueError, RecursionError):
            pass
        finally:
            workspace.cancel.set()
            if worker:
                worker.join()
            workspace.close()
            if workspace.secure_fd >= 0:
                os.close(workspace.secure_fd)
            with self.lock:
                _stop(child)
                self.process = self.configuration = self.window = self.workspace = None

    def _dispatch(self, opened: dict, choices: dict, request: dict) -> dict:
        if (not isinstance(request, dict) or set(request) != {"action", "alias", "text", "role"}
                or not all(isinstance(v, str) for v in request.values())):
            raise ValueError
        alias, role, text = request["alias"], request["role"], request["text"]
        delegate = request["action"] == "delegate"
        target = "DIP" if delegate else alias
        if target not in choices or alias not in choices:
            raise ValueError
        if role == "custom" and isinstance(choices[target], dict):
            instruction = choices[target]["custom"]
        else:
            instruction = ". ".join(ROLES[role]) if role else ""
        if delegate and opened.get("delegate_sequence"):
            packet = self.companion.delegate(self.state, opened["session"], alias, text,
                                             instruction, opened["delegate_sequence"])
            if packet.get("delegate_sequence"):
                opened["delegate_sequence"] = packet["delegate_sequence"]
        elif request["action"] == "message":
            packet = self.companion.message(self.state, opened["session"], alias, text, instruction)
        else:
            raise ValueError
        result = {key: packet[key] for key in ("status", "machine_error_code", "human_message", "output_text")
                  if key in packet}
        if receipt := packet.get("delegation"):
            result.update(task=receipt["task"], dip=receipt["output_text"])
        return {"event": "reply", **result}

    def _serve(self, child: subprocess.Popen, opened: dict, choices: dict) -> None:
        try:
            while line := child.stdout.readline(65536):
                if not line.endswith(b"\n"):
                    break
                _send(child, self._dispatch(opened, choices, json.loads(line)))
        except (ValueError, KeyError, TypeError, OSError, RecursionError):
            pass
        finally:
            self.companion.close(opened["session"])
            with self.lock:
                _stop(child)
                self.process = self.configuration = self.window = None
