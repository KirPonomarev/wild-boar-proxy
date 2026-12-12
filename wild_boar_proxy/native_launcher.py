# SPDX-FileCopyrightText: 2026 Kirill Ponomarev
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Local macOS start window. Only role selection and window actions cross this pipe."""
from __future__ import annotations

from contextlib import contextmanager
import json
import os
from pathlib import Path
import stat
from typing import BinaryIO

from .actor_registry import desktop_registry
from .custom_client import NativeClient, ROLES, _options
from .custom_profiles import Profiles
from .custom_providers import DesktopProviders
from .web_design_live_server import build_workflow_health_snapshot, owner_authorization_phrase_present
from .web_workflow_control import WorkflowControlState, chat_actors
from .workflow_companion import CompanionError, _blocked

# Four instructions of up to 4096 characters plus JSON escaping and metadata.
MAX_FRAME = 128 * 1024
_MODES = ("chatgpt_plus_api", "chatgpt_only", "api_only")
_CHANGED = "Обновите статус. Профиль или команда изменились. Проверьте роли перед запуском."


@contextmanager
def controller_lease(root: Path):
    """The native and explicit web controllers must never own the same deployment."""
    import fcntl

    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield
    finally:
        os.close(fd)


def _invalid() -> dict:
    return _blocked("WBP_LAUNCHER_REQUEST", "Проверьте режим, роли и текст инструкции.")


class Launcher:
    def __init__(self, client: NativeClient):
        self.client = client
        self.presented = ""

    def _snapshot(self) -> dict:
        binding, registry, connections, revision = self.client._launch_snapshot()
        selected, engine = Profiles(self.client.companion).capture()
        if binding != selected:
            raise CompanionError("WBP_CUSTOM_LAUNCH_CHANGED", _CHANGED)
        engine._verify_profile()
        actors = chat_actors(registry)
        routes = {route["alias"]: route for route in connections}
        external = [a for a in actors if not a["primary"]]
        coherent = (
            len(external) == len(routes) == len(connections)
            and all(a["alias"] in routes and routes[a["alias"]]["provider"] == a["provider"]
                    and routes[a["alias"]]["transport"] == a.get("transport", "api") for a in external)
        )
        health = build_workflow_health_snapshot(self.client.state, None)
        api_ready = bool(external) and coherent and all(c["ready"] is True for c in connections)
        api_ready = (api_ready and health.get("status") == "ok" and
                     health.get("workflow_health", {}).get("live_configuration_ready") is True)
        team = []
        for actor in actors:
            item = {key: actor[key] for key in ("alias", "primary", "provider")}
            if not actor["primary"] and coherent:
                route = routes[actor["alias"]]
                item.update(model=route["model"], transport=route["transport"], ready=route["ready"] is True)
            team.append(item)
        return {
            "status": "ok", "machine_error_code": "OK", "revision": revision,
            "profile": binding.label, "plan": binding.plan, "actors": team,
            "opened": self.client.process is not None, "apiReady": api_ready,
            "primaryReady": sum(a["primary"] for a in actors) == 1,
            "roles": [{"id": role, "title": titles[0]} for role, titles in ROLES.items()],
        }

    def handle(self, request: object) -> dict:
        if self.client.state.live_dispatch_authorized is not True:
            return _blocked("WBP_LAUNCHER_DISABLED", "Локальный запуск не настроен.")
        try:
            if request == {"action": "status"}:
                self.presented = ""
                snapshot = self._snapshot()
                self.presented = snapshot["revision"]
                return snapshot
            if request == {"action": "settings"}:
                result = self.client.launch("settings", {})
            elif request == {"action": "focus"}:
                result = self.client.focus()
            elif (isinstance(request, dict) and request.keys() == {"action", "mode", "revision", "roles"}
                  and request["action"] == "open" and request["mode"] in _MODES):
                if self.client.process is not None:
                    return _blocked("WBP_CUSTOM_OPEN", "Перейдите в уже открытое окно Codex Custom.")
                if not self.presented or request["revision"] != self.presented:
                    return _blocked("WBP_CUSTOM_LAUNCH_CHANGED", _CHANGED)
                current = self._snapshot()
                if current["revision"] != self.presented:
                    self.presented = ""
                    return _blocked("WBP_CUSTOM_LAUNCH_CHANGED", _CHANGED)
                mode = request["mode"]
                if ((mode != "chatgpt_only" and not current["apiReady"]) or
                        (mode != "api_only" and not current["primaryReady"])):
                    return _blocked("WBP_CHAT_MODE_UNAVAILABLE", "Проверьте участников или выберите другой режим.")
                addresses = [a for a in current["actors"] if
                             mode != ("api_only" if a["primary"] else "chatgpt_only")]
                try:
                    _options(addresses, request["roles"])
                except ValueError:
                    return _invalid()
                result = self.client.launch(mode, request["roles"], launch_revision=self.presented)
            else:
                return _invalid()
            if result.get("status") == "ok" and type(result.get("window")) is int and result["window"] > 0:
                return {"status": "ok", "machine_error_code": "OK", "opened": True}
            code = result.get("machine_error_code")
            if code == "WBP_CUSTOM_LAUNCH_CHANGED":
                self.presented = ""
            if result.get("status") == "blocked" and code:
                return _blocked(code, result["human_message"])
            return _blocked("WBP_CUSTOM_LAUNCH", "Окно Codex Custom не подтвердило запуск.")
        except (ValueError, KeyError, TypeError, OSError, CompanionError):
            self.presented = ""
            return _blocked("WBP_LAUNCHER_PROFILE", "Проверьте отдельный профиль и настройки участников.")


def serve(launcher: Launcher, source: BinaryIO, sink: BinaryIO) -> None:
    while line := source.readline(MAX_FRAME + 1):
        if len(line) > MAX_FRAME or not line.endswith(b"\n"):
            return
        try:
            response = launcher.handle(json.loads(line))
        except (ValueError, RecursionError):
            response = _invalid()
        sink.write(json.dumps(response, ensure_ascii=False).encode() + b"\n")
        sink.flush()


def run(root: Path, companion, authorization: str, source: BinaryIO, sink: BinaryIO) -> int:
    if (companion is None or companion.custom is not True or companion.root.parent != root
            or not owner_authorization_phrase_present(authorization)
            or not all(stat.S_ISFIFO(os.fstat(stream.fileno()).st_mode) for stream in (source, sink))):
        return 2
    managed = root / "managed"
    providers = DesktopProviders(root, lambda: desktop_registry(managed))
    state = WorkflowControlState(
        registry_loader=providers.registry, adapter=providers,
        lease_root=managed / "workflow-leases", live_dispatch_authorized=True,
    )
    client = NativeClient(companion, state)
    try:
        serve(Launcher(client), source, sink)
    finally:
        # A launcher crash must neither kill a draft nor allow a second controller
        # to take over an existing workspace. Retain the lease until Custom exits.
        if client.workspace_thread is not None:
            client.workspace_thread.join()
    return 0
