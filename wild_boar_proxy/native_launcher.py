# SPDX-FileCopyrightText: 2026 Kirill Ponomarev
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Local macOS start window. Private control pipe with profile-bound API statistics."""
from __future__ import annotations

from contextlib import contextmanager
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import subprocess
from typing import BinaryIO
import uuid

from .custom_client import API_ROLES, NativeClient, ROLES, _options
from .custom_profiles import Profiles
from .custom_providers import DesktopProviders
from .web_design_live_server import build_workflow_health_snapshot, owner_authorization_phrase_present
from .web_workflow_control import WorkflowControlState, chat_actors
from .workflow_companion import CompanionError, SPEED_MESSAGE, SPEED_UNSUPPORTED, _blocked

# Four instructions of up to 4096 characters plus JSON escaping and metadata.
MAX_FRAME = 128 * 1024
_CHECK_ERRORS = (ValueError, KeyError, TypeError, OSError, CompanionError, AttributeError,
                 subprocess.SubprocessError, RuntimeError, EOFError)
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
    def __init__(self, client: NativeClient, official=None, *, draft_window: str = ""):
        self.client = client
        self.official = official
        self._draft_key = None
        if draft_window:
            try:
                marker = uuid.UUID(draft_window)
                if marker.version == 4 and str(marker) == draft_window:
                    self._draft_key = marker.bytes
            except (TypeError, ValueError, AttributeError):
                pass
        self.presented = ""
        self.recovery = None
        self.metric_scope = ""
        self.offline = None
        self.proposal = None

    def _helper(self, result: dict | None = None) -> dict:
        # A status may label an existing window. Only a successful private
        # launch/focus reply for that very child can start exit observation.
        child, workspace = self.client.process, self.client.workspace
        if self.official is None or child is None or workspace is None or workspace.mode not in ("settings", "api_only"):
            return {}
        info = {"helperMode": workspace.mode}
        if workspace.mode == "settings" and getattr(workspace, "inspect_only", False) is True:
            info["inspectSettings"] = True
        if result is not None:
            pid = result.get("pid")
            if type(pid) is int and pid > 1 and pid == child.pid and child.poll() is None:
                info["helperPid"] = pid
        return info

    def _snapshot(self, *, preview=False) -> dict:
        personal = getattr(self.client.companion, "personal", None)
        choices = {}
        if personal is not None:
            from .personal_install import options
            choices = options(self.client.companion)
        selection = None
        if self._draft_key:
            snapshot, selection = self.client._launch_with_selection()
        else:
            snapshot = self.client._launch_snapshot()
        binding, registry, connections, revision = snapshot
        selected, engine = Profiles(self.client.companion).capture()
        if binding != selected:
            raise CompanionError("WBP_CUSTOM_LAUNCH_CHANGED", _CHANGED)
        blocked = False
        try:
            engine._verify_profile()
        except CompanionError as error:
            if (not preview or self.official is None or self.official.opened
                    or error.code != "WBP_COMPANION_PROFILE_UNAVAILABLE"):
                raise
            blocked = True
        actors = chat_actors(registry)
        routes = {route["alias"]: route for route in connections}
        external = [a for a in actors if not a["primary"]]
        coherent = (
            len(external) == len(routes) == len(connections)
            and all(a["alias"] in routes and routes[a["alias"]]["provider"] == a["provider"]
                    and routes[a["alias"]]["transport"] == a.get("transport", "api") for a in external)
        )
        api_ready = (personal is None or personal.external) and bool(external) and coherent and all(
            c["ready"] is True for c in connections)
        if api_ready:
            health = build_workflow_health_snapshot(self.client.state, None)
            api_ready = (health.get("status") == "ok" and
                         health.get("workflow_health", {}).get("live_configuration_ready") is True)
        # A healthy standalone team may include an admitted CLI. The
        # first-party bridge only accepts API participants (DesktopTeam).
        desktop_supported = bool(external) and coherent and all(c["transport"] == "api" for c in connections)
        team = []
        for actor in actors:
            item = {key: actor[key] for key in ("alias", "primary", "provider")}
            if not actor["primary"] and coherent:
                route = routes[actor["alias"]]
                item.update(model=route["model"], transport=route["transport"], ready=route["ready"] is True)
                if (not item["ready"] and route["transport"] == "api"
                        and route.get("state") in ("key_missing", "disabled")):
                    item["connectionHint"] = route["state"]
                if "serviceName" in route:
                    item["serviceName"] = route["serviceName"]
            team.append(item)
        roles = API_ROLES if self.official is not None and desktop_supported else ROLES
        public = {
            "actors": team,
            **({"externalConsent": personal.external, **choices} if personal is not None else {}),
            "opened": self.client.process is not None or bool(self.official and self.official.opened),
            "official": self.official is not None, "apiReady": api_ready,
            "desktopTeamSupported": desktop_supported,
            "primaryReady": sum(a["primary"] for a in actors) == 1,
            "roles": [{"id": role, "title": titles[0]} for role, titles in roles.items()],
            **({"graph": self.client.graph_options} if type(getattr(self.client, "graph_options", None)) is int else {}),
            **self._helper(),
        }
        if blocked:
            self.metric_scope = self.client.bind_metrics(None)
            # Fresh, public, editable selections only. No launch revision, no
            # identity claim and no fallback to another desktop or API window.
            from .desktop_direct import InterruptedDirect
            from .desktop_skill import InterruptedTeam, PersonalLaunchConfig
            recovery_kind = ""
            if (self.client.process is None and engine is self.client.companion
                    and not self.official.problem):
                for kind in (InterruptedDirect, InterruptedTeam, PersonalLaunchConfig):
                    if kind is InterruptedDirect and not desktop_supported:
                        continue
                    try:
                        pending = kind.inspect(engine, team)
                    except _CHECK_ERRORS:
                        continue
                    self.recovery = revision, pending, team
                    public.update(canRestore=True, profile=binding.label)
                    recovery_kind = "local_config" if kind is PersonalLaunchConfig else "session"
                    break
            public.update(primaryReady=False, apiReady=False)
            if recovery_kind:
                public["recoveryKind"] = recovery_kind
            if recovery_kind == "local_config":
                message = "Кабан не может загрузить настройки запуска отдельного профиля. Нажмите «Восстановить профиль»."
            elif recovery_kind == "session":
                message = "Остались временные настройки прошлого сеанса WBP."
            elif self.official.problem:
                message = "Сохраните работу в Custom и перезапустите Кабан, чтобы проверить восстановление."
            else:
                message = "Кабан не подтвердил файлы отдельного профиля. Закройте Custom, если оно открыто, и повторите проверку."
            return {**_blocked("WBP_LAUNCHER_PROFILE", message), "preview": public}
        desktop = {}
        if self.official is not None and (self.client.process is None or self.official.opened):
            desktop = self.official.status()
        # A new controller has a new launch key. Compare only verified native
        # bindings, including the generation of every active destination.
        bound = coherent and (not external or (desktop_supported and isinstance(selection, str)
                                               and re.fullmatch("[0-9a-f]{64}", selection) is not None))
        if (self._draft_key and bound and public["primaryReady"]
                and desktop.get("desktopState") == "ready" and not public["opened"]):
            # A local equality hint for restoring text on this panel only.
            # No serialized binding crosses the pipe. Launches still require
            # the controller's independently keyed and freshly issued revision.
            roster = registry
            if not external and not connections:
                # The unsaved Codex-only team is reconstructed on every
                # controller start. Its creation time is not a team change.
                roster = {k: v for k, v in registry.items() if k != "updated_at_utc"}
                roster["slot_bindings"] = [
                    {k: v for k, v in row.items() if k not in ("created_at", "updated_at")}
                    for row in registry.get("slot_bindings", [])
                ]
            base = [str(engine.root), binding, roster, connections, selection,
                    [personal.receipt, personal.workspace] if personal else None]
            identity = [*base, {k: v for k, v in public.items() if k != "graph"}, desktop.get("desktopVersion")]
            data = json.dumps(identity, sort_keys=True, allow_nan=False).encode()
            public["draftScope"] = hmac.digest(self._draft_key, data, "sha256").hex()
            # Only preset IDs can outlive a window. Pin their order to the
            # verified profile, roster and active credential generations, not
            # to the window nonce, other profiles or a particular app version.
            # This hint is never accepted in lieu of a fresh launch revision.
            presets = ["wbp.presets.v1", *base, team]
            public["presetScope"] = hashlib.sha256(
                json.dumps(presets, sort_keys=True, allow_nan=False).encode()
            ).hexdigest()
        self.client.codex_only = desktop.get("liveMode") == "chatgpt_only"
        self.metric_scope = self.client.bind_metrics(binding)
        return {"status": "ok", "machine_error_code": "OK", "revision": revision,
                "profile": binding.label, "plan": binding.plan, **public, **desktop}

    def handle(self, request: object) -> dict:
        pending = None
        if not isinstance(request, dict) or request.get("action") != "metrics":
            # Never keep an approval across a refusal or a change of workspace.
            pending, self.proposal = self.proposal, None
        personal = getattr(self.client.companion, "personal", None)
        if self.offline is not None:
            return self.offline.handle(request)
        if (personal is not None and self.official is not None and not self.official.opened
                and self.client.process is None and not self.official.problem):
            # A previously healthy login can expire while the panel stays open.
            # Retire all workspace actions until a new controller is selected.
            from .personal_install import _selection
            from .personal_lifecycle import Offline, mode
            try:
                parent = self.client.companion.root.parent.parent
                roster = _selection(parent)
                if mode(parent, roster):
                    self.presented = self.metric_scope = ""
                    self.client.state.live_dispatch_authorized = False
                    self.client.bind_metrics(None)
                    self.offline = Offline(parent, roster, leased_root=self.client.companion.root.parent)
                    return self.offline.handle(request)
            except _CHECK_ERRORS:
                self.presented = self.metric_scope = ""
                return _blocked("WBP_LAUNCHER_PROFILE", _CHANGED)
        if self.client.state.live_dispatch_authorized is not True and not (
                personal is not None and not personal.external and self.official is not None):
            return _blocked("WBP_LAUNCHER_DISABLED", "Локальный запуск не настроен.")
        # A read has no authority to open a window or consume a pending recovery.
        if isinstance(request, dict) and request.get("action") == "metrics":
            if (request.keys() != {"action", "hours", "revision"} or type(request["hours"]) is not int
                    or request["hours"] not in (6, 12, 24, 48)):
                return _invalid()
            if not self.presented or request["revision"] != self.presented or not self.metric_scope:
                return _blocked("WBP_METRICS_UNAVAILABLE", "Обновите статус для этого профиля.")
            return {"status": "ok", "machine_error_code": "OK",
                    "metrics": self.client.read_metrics(request["hours"], scope=self.metric_scope)}
        try:
            recovery, self.recovery = self.recovery, None
            if request == {"action": "restore_profile"}:
                self.presented = ""
                if (recovery is None or self.official is None or self.official.opened
                        or self.official.problem or self.client.process is not None
                        or self.client._launch_snapshot()[3] != recovery[0]):
                    return _blocked("WBP_CUSTOM_LAUNCH_CHANGED", _CHANGED)
                recovery[1].restore(self.client.companion, recovery[2])
                # Consume the single-use offer. Only a separate status check
                # can issue a fresh revision or expose the update action.
                return {"status": "ok", "machine_error_code": "OK", "restored": True}
            if request == {"action": "status"}:
                self.presented = ""
                snapshot = self._snapshot(preview=True)
                self.presented = snapshot.get("revision", "")
                return snapshot
            if personal is not None and isinstance(request, dict):
                from .personal_install import change_consent, check, choose
                check(self.client.companion)
                action = request.get("action")
                if action in ("api_consent", "profile_add", "profile_switch", "profile_logout"):
                    fields = {"api_consent": {"enabled"}, "profile_add": {"selection"},
                              "profile_logout": {"selection"},
                              "profile_switch": {"selection", "position"}}[action]
                    if (set(request) != {"action", "revision"} | fields
                            or action == "api_consent" and type(request["enabled"]) is not bool
                            or action == "profile_switch" and type(request["position"]) is not int
                            or not self.presented or request["revision"] != self.presented
                            or self.client._launch_snapshot()[3] != self.presented
                            or self.official is None or self.official.opened or self.official.problem
                            or self.client.process is not None):
                        return _blocked("WBP_CUSTOM_LAUNCH_CHANGED", _CHANGED)
                    self.presented = ""
                    if action != "api_consent":
                        if action == "profile_logout":
                            from .personal_install import options, _idle
                            if request["selection"] != options(self.client.companion)["selection"]:
                                return _blocked("WBP_CUSTOM_LAUNCH_CHANGED", _CHANGED)
                            _idle(self.client.companion)
                        else:
                            choose(self.client.companion, request["selection"], request.get("position"))
                        self.metric_scope = ""
                        return {"status": "ok", "machine_error_code": "OK", "changeProfile": action}
                    selection = change_consent(self.client, request["enabled"])
                    return {"status": "ok", "machine_error_code": "OK", "consentSaved": True, "selection": selection}
                if not personal.external and (request.get("action") in ("workspace", "settings")
                                              or request.get("mode", "chatgpt_only") != "chatgpt_only"):
                    return _blocked("WBP_SETUP_CONSENT", "Разрешите внешние API в настройках профиля.")
            if isinstance(request, dict) and request.get("action") in (
                    "settings_export", "settings_preview", "settings_apply", "settings_cancel",
                    "settings_select", "settings_backup", "settings_backups", "settings_restore"):
                from .settings_transfer import handle
                return handle(self, request, pending)
            if (isinstance(request, dict) and request.keys() == {"action", "revision", "version"}
                    and request["action"] == "verify_update" and self.official is not None):
                if (not self.presented or request["revision"] != self.presented
                        or self.client._launch_snapshot()[3] != self.presented):
                    self.presented = ""
                    return _blocked("WBP_CUSTOM_LAUNCH_CHANGED", _CHANGED)
                self.presented = ""
                checked = self.official.update(request["version"])
                if checked["status"] != "ok":
                    return checked
                snapshot = self._snapshot()
                self.presented = snapshot["revision"]
                return snapshot
            if (isinstance(request, dict) and request.get("action") == "settings"
                    and request.keys() <= {"action", "graph", "pane"}
                    and request.get("pane", "team") in ("team", "profiles", "providers")
                    and type(request.get("graph", 31)) is int and 0 <= request.get("graph", 31) < 32):
                live = self.official is not None and self.official.opened
                if live and (not self.presented or self.official.status().get("desktopState") != "running"):
                    return _blocked("WBP_DESKTOP_BUSY", "Проверьте состояние отдельного окна.")
                self.client.settings_pane = request.get("pane", "team")
                self.client.graph_options = request.get("graph", 31)
                result = (self.client.launch("settings", {}, inspect_only=True)
                          if live else self.client.launch("settings", {}))
            elif (isinstance(request, dict) and request.keys() == {"action", "mode", "revision", "roles"}
                  and request["action"] == "apply_roles" and request["mode"] in _MODES):
                if (self.official is None or not self.official.opened or not self.presented
                        or request["revision"] != self.presented
                        or self.client._launch_snapshot()[3] != self.presented):
                    self.presented = ""
                    return _blocked("WBP_CUSTOM_LAUNCH_CHANGED", _CHANGED)
                return self.official.change_roles(request["mode"], request["roles"], self.presented)
            elif request == {"action": "focus"}:
                result = (self.official.focus() if self.official is not None and self.official.opened
                          else self.client.focus())
            elif (isinstance(request, dict) and request.keys() == {"action", "mode", "revision", "roles"}
                  and ((request["action"] == "open" and request["mode"] in _MODES)
                       or (request["action"] == "workspace" and request["mode"] == "api_only"))):
                if self.client.process is not None or (self.official is not None and self.official.opened):
                    return _blocked("WBP_CUSTOM_OPEN", "Перейдите в окно, которое WBP уже открыл.")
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
                    _options(addresses, request["roles"],
                             allow_free=current["official"] and current["desktopTeamSupported"])
                except ValueError:
                    return _invalid()
                # The standalone editor is opt-in. The separate CLI-only/mixed
                # roster has its own "Только агенты" label and no native API route.
                standalone = request["action"] == "workspace" or (
                    mode == "api_only" and any(a.get("transport") == "cli" for a in addresses))
                if self.official is not None and not standalone:
                    if current.get("desktopState") != "ready":
                        return _blocked("WBP_DESKTOP_CHECK_REQUIRED",
                                        current.get("desktopMessage") or "Сначала проверьте обновление Codex.")
                    if mode != "chatgpt_only" and not current["desktopTeamSupported"]:
                        return _blocked("WBP_DESKTOP_API_ONLY",
                                        "Для работы в Codex переключите участников с CLI на API в настройках.")
                    result = self.official.launch(mode, request["roles"], self.presented)
                else:
                    result = self.client.launch(mode, request["roles"], launch_revision=self.presented)
            else:
                return _invalid()
            if result.get("status") == "ok" and type(result.get("window")) is int and result["window"] > 0:
                if self.official is not None and self.official.opened and "toolsConnected" in result:
                    self.client.codex_only = result.get("liveMode") == "chatgpt_only"
                    return {"status": "ok", "machine_error_code": "OK", "opened": True,
                            "desktopPid": result["window"], "toolsConnected": result["toolsConnected"],
                            "desktopVersion": result["desktopVersion"], "desktopState": result["desktopState"],
                            "answers": result["answers"], "directModel": result.get("directModel", ""),
                            **{k: result[k] for k in ("liveMode", "liveRoles") if k in result}}
                return {"status": "ok", "machine_error_code": "OK", "opened": True, **self._helper(result)}
            code = result.get("machine_error_code")
            if code == "WBP_CUSTOM_LAUNCH_CHANGED":
                self.presented = ""
            if result.get("status") == "blocked" and code:
                return _blocked(code, result["human_message"])
            return _blocked("WBP_CUSTOM_LAUNCH", "Окно Codex Custom не подтвердило запуск.")
        except _CHECK_ERRORS as error:
            if request == {"action": "status"}:
                self.metric_scope = self.client.bind_metrics(None)
            self.presented = ""
            if isinstance(error, CompanionError) and error.code == SPEED_UNSUPPORTED:
                return _blocked("WBP_LAUNCHER_PROFILE", SPEED_MESSAGE)
            if (request == {"action": "status"} and self.official is not None and self.official.opened
                    and isinstance(error, CompanionError) and error.code == "WBP_DESKTOP_PROFILE"):
                return _blocked("WBP_LAUNCHER_PROFILE",
                                "WBP не подтвердил настройки открытого Codex Custom. "
                                "Сохраните работу, закройте окно Custom и нажмите «Обновить».")
            if isinstance(error, CompanionError) and error.code == "WBP_COMPANION_PROFILE_UNAVAILABLE":
                return _blocked("WBP_LAUNCHER_PROFILE",
                                "Отдельный профиль изменился или недоступен. Запуск остановлен.\n"
                                "Если окно Custom ещё открыто, закройте его и нажмите «Обновить».")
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
        if response.get("changeProfile") in ("profile_add", "profile_switch", "profile_logout",
                                            "profile_renew", "profile_remove"):
            # Only a new controller may own the selected directories, environment and statistics.
            return


def run(root: Path, companion, authorization: str | None, source: BinaryIO, sink: BinaryIO,
        *, draft_window: str = "", keychain=None) -> int:
    from .workflow_desktop_release import _pipes
    if (companion is None or companion.custom is not True or companion.root.parent != root
            or not _pipes(source, sink)):
        return 2
    personal = getattr(companion, "personal", None)
    if personal is not None:
        from .personal_install import check
        if authorization is not None:
            return 2
        check(companion)
    elif authorization is None or not owner_authorization_phrase_present(authorization):
        return 2
    managed = root / "managed"
    providers = DesktopProviders.for_native(root)
    providers.use_keychain(companion, store=keychain)
    state = WorkflowControlState(
        registry_loader=providers.registry, adapter=providers,
        lease_root=managed / "workflow-leases", live_dispatch_authorized=personal is None or personal.external,
    )
    client = NativeClient(companion, state)
    from .official_desktop import OfficialDesktop
    desktop = OfficialDesktop(client)
    try:
        serve(Launcher(client, desktop, draft_window=draft_window), source, sink)
    finally:
        # A launcher crash must neither kill a draft nor allow a second controller
        # to take over an existing workspace. Retain the lease until Custom exits.
        if client.workspace_thread is not None:
            client.workspace_thread.join()
        if desktop.watch is not None:
            desktop.watch.join()
    return 0
