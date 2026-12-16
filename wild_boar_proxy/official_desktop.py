# SPDX-FileCopyrightText: 2026 Kirill Ponomarev
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Launch the first-party client from a verified WBP-owned deployment only."""
from __future__ import annotations

import os
import subprocess
from threading import RLock, Thread
import time

from . import desktop_profile as profile
from .desktop_bridge import Bridge, owns_peer, process
from .desktop_direct import DirectOverlay
from .desktop_responses import DirectBridge, WINDOW_ENV
from .desktop_skill import SkillLease
from .desktop_team import DesktopTeam
from .workflow_companion import CompanionError, _blocked

_FAILED = "Штатное окно не подтвердило отдельный профиль. Запуск остановлен."
_BUSY = "Профиль занят. WBP не будет открывать второе окно или переключать аккаунт."
_RESTORE = "Запуск остановлен. Проверьте подключение диска и перезапустите WBP.\nЕсли появится «Восстановить», проверьте профиль."
_UPDATED = "Codex обновился. Вернитесь в WBP для проверки. Перезапущенное системой окно не подключено."
_CHECK = "Проверьте подпись Codex и отдельный профиль. Запуск остановлен."
_DIRECT = "Codex не подтвердил API-модель. Проверьте подключения и обновите статус в WBP."
_UPDATE_FAILURE = {
    "identity": "Не удалось подтвердить версию Codex и профиль.",
    "account": "Codex не подтвердил аккаунт и рабочее пространство.",
    "settings": "Не удалось применить настройки отдельного профиля.",
    "workspace": "Codex не подтвердил настройки рабочего пространства.",
    "models": "Не удалось проверить доступные модели профиля.",
    "approval": "Не удалось сохранить подтверждение версии Codex.",
}
_ERRORS = (CompanionError, OSError, subprocess.SubprocessError, ValueError, TypeError, KeyError, AttributeError,
           EOFError, RuntimeError)


class OfficialDesktop:
    def __init__(self, client):
        self.client = client
        self.lock = RLock()
        self.child = None
        self.bridge = None
        self.overlay = None
        self.skill = None
        self.watch = None
        self.problem = False
        self.presented = None
        self.active = None
        self.stamp = None

    @property
    def opened(self):
        with self.lock:
            return self.child is not None

    def _peer(self, pid):
        # The owner thread may be waiting on us during shutdown. Never acquire
        # its lock here. Re-validate the process tree for every MCP frame.
        child, state = self.child, self.active
        try:
            if (child is None or state is None or not self._owns_window()
                    or not owns_peer(pid, child, str(profile.helper(state.framework)))):
                return False
            self.skill.verify()
            profile.vendor_settings(self.client.companion)
            return self.child is child and child.poll() is None
        except _ERRORS:
            return False

    def _owns_window(self) -> bool:
        child, state = self.child, self.active
        if child is None or child.poll() is not None or state is None:
            return False
        base = self.client.companion
        return (base.root.stat().st_dev == state.device
                and profile.image_stamp(state.framework) == self.stamp
                and profile.read_record(base.root.parent / profile.APPROVAL, 2048) == state.record
                and profile.check_window(base.root, child.pid)
                and process(child.pid) == (os.getpid(), str(profile.BINARY)) and child.poll() is None)

    def _direct_allowed(self):
        # A listener can exist during preflight, but it never accepts turns
        # before the signed GUI owns the approved profile's private lock.
        child, overlay = self.child, self.overlay
        try:
            if not isinstance(overlay, DirectOverlay) or not self._owns_window():
                return False
            overlay.verify()
            profile.vendor_settings(self.client.companion)
            return self.child is child and child.poll() is None
        except _ERRORS:
            return False

    def _live_status(self):
        if not self._owns_window():
            raise ValueError
        self.bridge.team.verify()
        direct = isinstance(self.overlay, DirectOverlay)
        if direct:
            self.overlay.verify()
        else:
            self.skill.verify()
        profile.vendor_settings(self.client.companion)
        deliveries = self.bridge.team.deliveries if direct else []
        return {"desktopState": "running", "desktopVersion": self.active.version,
                "liveMode": self.bridge.team.mode, "liveRoles": self.bridge.team.role_ids.copy(),
                "toolsConnected": self.bridge.connected.is_set(),
                "answers": self.bridge.team.answer_count,
                **({"directModel": deliveries[-1]["model"] if deliveries else self.overlay.default} if direct else {})}

    def status(self) -> dict:
        with self.lock:
            self.presented = None
            if self.problem:
                return {"desktopState": "blocked", "desktopMessage": _RESTORE}
            try:
                if self.child is not None:
                    return self._live_status()
                base = self.client.companion
                state = profile.inspection(base)
                if not profile.check_window(base.root):
                    return {"desktopState": "blocked", "desktopMessage": _BUSY}
                self.presented = state
                return {"desktopState": "update" if state.changed else "ready",
                        "desktopVersion": state.version, "desktopCode": state.code}
            except _ERRORS as error:
                if self.bridge is not None:
                    self.bridge.team.stopped.set()
                if self.child is None and isinstance(error, CompanionError) and error.code in profile.STORAGE_ERRORS:
                    return {"desktopState": "blocked", "desktopCode": error.code,
                            "desktopMessage": profile.STORAGE_ERRORS[error.code]}
                return {"desktopState": "blocked", "desktopMessage": _UPDATED if self.child else _CHECK}

    def update(self, version: str) -> dict:
        with self.lock:
            expected, self.presented = self.presented, None
            if (self.problem or self.child is not None or self.client.process is not None or expected is None
                    or version != expected.version or not expected.changed):
                return _blocked("WBP_DESKTOP_UPDATE_STALE", "Проверьте статус перед проверкой обновления.")
            progress = profile.UpdateProgress()
            try:
                self.presented = profile.reprove(self.client.companion, expected, progress)
                return {"status": "ok", "machine_error_code": "OK", "desktopState": "ready",
                        "desktopVersion": self.presented.version}
            except _ERRORS:
                if progress.step == "restore":
                    self.problem = True
                    message = _RESTORE
                else:
                    message = _UPDATE_FAILURE[progress.step] + "\nНажмите «Проверить статус» перед повтором."
                return {**_blocked("WBP_DESKTOP_UPDATE_BLOCKED", message), "verificationStep": progress.step}

    def focus(self):
        with self.lock:
            try:
                if self.child is None or self.child.poll() is not None:
                    return _blocked("WBP_CUSTOM_CLOSED", "Окно закрыто. Проверьте статус.")
                status = self._live_status()
                return {"status": "ok", "machine_error_code": "OK", "window": self.child.pid, **status}
            except _ERRORS:
                if self.bridge is not None:
                    self.bridge.team.stopped.set()
                return _blocked("WBP_DESKTOP_PROFILE", _FAILED)

    def change_roles(self, mode, choices, revision):
        """Only change the defaults for future turns of this verified window."""
        if not self.lock.acquire(blocking=False):
            return _blocked("WBP_DESKTOP_BUSY", "Дождитесь завершения операции с окном.")
        try:
            if self.problem or self.child is None or self.bridge is None:
                return _blocked("WBP_CUSTOM_CLOSED", "Нет доступного окна Codex Custom. Проверьте статус.")
            if self.client.process is not None:
                viewer = self.client.workspace
                if viewer is None or viewer.mode != "settings" or viewer.inspect_only is not True:
                    return _blocked("WBP_DESKTOP_BUSY", "Закройте редактор настроек и попробуйте снова.")
            team = self.bridge.team
            if (team.client is not self.client or mode != team.mode or revision != team.revision
                    or team.direct != isinstance(self.overlay, DirectOverlay)):
                return _blocked("WBP_CUSTOM_LAUNCH_CHANGED", "Проверьте режим и состав открытого окна.")
            with team.reserve():
                try:
                    status = self._live_status()
                    if self.child.poll() is not None or team.stopped.is_set():
                        raise ValueError
                except _ERRORS:
                    team.stopped.set()
                    return _blocked("WBP_DESKTOP_PROFILE", "Окно или профиль изменились. Проверьте статус.")
                try:
                    status["liveRoles"] = team.replace_roles(choices)
                except _ERRORS:
                    return _blocked("WBP_DESKTOP_INPUT", "Проверьте роли и текст инструкций.")
                return {"status": "ok", "machine_error_code": "OK", "opened": True, **status}
        except CompanionError as error:
            return _blocked(error.code, str(error))
        finally:
            self.lock.release()

    def _cleanup(self):
        try:
            if self.bridge is not None:
                self.bridge.close()
        finally:
            try:
                if self.overlay is not None:
                    self.overlay.restore()
            except _ERRORS:
                self.problem = True
            finally:
                try:
                    if self.skill is not None:
                        self.skill.restore()
                except _ERRORS:
                    self.problem = True
                finally:
                    self.child = self.overlay = self.bridge = self.active = self.stamp = self.skill = None

    def _wait(self):
        self.child.wait()
        with self.lock:
            self._cleanup()

    def launch(self, mode, choices, revision):
        with self.lock:
            checking_direct = False
            if self.problem:
                return _blocked("WBP_DESKTOP_CONFIG_CHANGED", _RESTORE)
            if self.child is not None or self.client.process is not None:
                return _blocked("WBP_DESKTOP_BUSY", _BUSY)
            try:
                state, self.presented = self.presented, None
                if state is None or state.changed:
                    return _blocked("WBP_DESKTOP_CHECK_REQUIRED", _UPDATED if state else _CHECK)
                team = DesktopTeam(self.client, mode, choices, revision)
                base = self.client.companion
                if not base.custom or not profile.check_window(base.root):
                    return _blocked("WBP_DESKTOP_BUSY", _BUSY)
                stamp = profile.image_stamp(state.framework)
                if profile.inspection(base) != state:
                    return _blocked("WBP_DESKTOP_CHECK_REQUIRED", _UPDATED)
                workspace = profile.confirm(base)
                state.check_workspace(workspace)
                direct = mode == "api_only"
                if direct:
                    # Check the dedicated workspace while the signed client can
                    # still identify it. The direct provider must have no login.
                    self.overlay = profile.Overlay(base, workspace, None)
                    self.overlay.install()
                    if profile.confirm(base, workspace) != workspace:
                        profile.refuse()
                    self.overlay.restore()
                    checking_direct = True
                    self.bridge = DirectBridge(team, self._direct_allowed)
                    self.overlay = DirectOverlay(base, workspace, self.bridge)
                else:
                    self.bridge = Bridge(team, self._peer)
                    self.overlay = profile.Overlay(base, workspace, self.bridge.endpoint)
                self.overlay.install()
                if direct:
                    self.overlay.check_route(workspace)
                    checking_direct = False
                elif profile.confirm(base, workspace) != workspace:
                    profile.refuse()
                argv, env = profile.session_environment(base.root)
                if direct:
                    env[WINDOW_ENV] = self.bridge.nonce
                else:
                    self.skill = SkillLease(base)
                    self.skill.install()
                if profile.inspection(base) != state or not profile.check_window(base.root):
                    profile.refuse()
                team.verify()
                if direct:
                    self.overlay.verify()
                else:
                    self.skill.verify()
                if profile.image_stamp(state.framework) != stamp:
                    profile.refuse()
                if getattr(base, "personal", None):
                    from .personal_install import before_launch
                    before_launch(base, state)
                self.stamp, self.active = stamp, state
                # No host environment, LaunchServices, file argument or URL.
                self.child = subprocess.Popen(
                    argv, env=env, cwd=base.root / "runtime", stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True, start_new_session=True,
                )
                self.watch = Thread(target=self._wait, name="WBP signed window")
                self.watch.start()
                end = time.monotonic() + 25
                while self.child.poll() is None and time.monotonic() < end:
                    if self._owns_window():
                        result = self.focus()
                        if result.get("status") == "ok":
                            return result
                        break
                    time.sleep(0.15)
                if self.child.poll() is None:
                    # Only the just-spawned child, never a PID found by name.
                    self.child.terminate()
            except _ERRORS:
                if self.child is None:
                    self._cleanup()
                else:
                    self.bridge.team.stopped.set()
                    # The initial admission failed. Only retire our own new
                    # process, never an application selected by bundle ID.
                    if self.child.poll() is None:
                        try:
                            self.child.terminate()
                        except ProcessLookupError:
                            pass
                    if self.watch is None or self.watch.ident is None:
                        try:
                            self.child.wait(timeout=5)
                        except subprocess.TimeoutExpired:
                            self.problem = True
                        else:
                            self._cleanup()
            if self.problem:
                return _blocked("WBP_DESKTOP_CONFIG_CHANGED", _RESTORE)
            if checking_direct:
                return _blocked("WBP_DESKTOP_DIRECT_UNAVAILABLE", _DIRECT)
            return _blocked("WBP_DESKTOP_PROFILE", _FAILED)
