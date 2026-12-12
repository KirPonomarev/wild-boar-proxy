# SPDX-FileCopyrightText: 2026 Kirill Ponomarev
# SPDX-License-Identifier: AGPL-3.0-or-later
"""One private socket per WBP-managed desktop process, never a network listener."""
from __future__ import annotations

import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
from threading import Event, Thread
from typing import Callable

from .desktop_mcp import FRAME, RESPONSE, decode, encode
from .desktop_team import DesktopTeam
from .workflow_companion import EXECUTABLE, _private_directory

_SYSTEM = {"PATH": "/usr/bin:/bin", "LANG": "C"}


def process(pid: int) -> tuple[int, str]:
    """Only ask for the connecting process's executable and parent, never argv/env."""
    if type(pid) is not int or pid < 2:
        raise ValueError
    info = subprocess.check_output(
        ["/bin/ps", "-ww", "-p", str(pid), "-o", "ppid=,comm="], env=_SYSTEM, cwd="/",
        timeout=2, text=True, stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    parent, program = info.strip().split(maxsplit=1)
    if not program.startswith("/") or "\n" in program:
        raise ValueError
    return int(parent), program


def owns_peer(peer: int, desktop: subprocess.Popen, signed_helper: str | None = None) -> bool:
    """Only this instance's MCP child of its own signed local Codex engine."""
    if sys.platform != "darwin" or desktop.poll() is not None:
        return False
    parent, binary = process(peer)
    # Homebrew's Python launcher execs the framework's Python binary.
    if binary != process(os.getpid())[1] or parent <= 1:
        return False
    grandparent, engine = process(parent)
    if engine != str(EXECUTABLE):
        return False
    # Older builds spawned the CLI directly. The unified client uses exactly
    # one verified in-bundle utility process. Never walk arbitrary ancestors.
    if grandparent != desktop.pid and (
        not signed_helper or grandparent <= 1 or process(grandparent) != (desktop.pid, signed_helper)
    ):
        return False
    return (process(peer) == (parent, binary) and process(parent) == (grandparent, engine)
            and desktop.poll() is None)


class Bridge:
    def __init__(self, team: DesktopTeam, admit: Callable[[int], bool]):
        if sys.platform != "darwin":
            raise ValueError("This desktop requires macOS peer identification.")
        self.team = team
        self.admit = admit
        self.connected = Event()
        self._tmp = tempfile.TemporaryDirectory(prefix="wbp-team-", dir="/private/tmp")
        self.endpoint = Path(self._tmp.name) / "bridge.sock"
        self._channel = socket.socket(socket.AF_UNIX)
        self.worker = Thread(name="WBP desktop team", target=self._serve, daemon=True)
        try:
            if not _private_directory(self.endpoint.parent) or self.endpoint.parent.resolve() != self.endpoint.parent:
                raise ValueError("Untrusted bridge path")
            self._channel.bind(str(self.endpoint))
            self.endpoint.chmod(0o600)
            self._channel.listen(4)
            self._channel.settimeout(0.25)
            self.worker.start()
        except BaseException:
            self._channel.close()
            self._tmp.cleanup()
            raise

    def close(self):
        self.team.stopped.set()
        self._channel.close()
        self.worker.join(timeout=4)
        self._tmp.cleanup()

    def _serve(self) -> None:
        while not self.team.stopped.is_set():
            try:
                channel, _ = self._channel.accept()
            except TimeoutError:
                continue
            except OSError:
                break
            with channel:
                try:
                    channel.settimeout(3)
                    # SOL_LOCAL / LOCAL_PEERPID from Darwin sys/un.h.
                    peer = channel.getsockopt(0, 2)
                    if peer <= 1 or not self.admit(peer):
                        continue
                    with channel.makefile("rb") as reader:
                        data = decode(reader.readline(FRAME + 1))
                    if not self.admit(peer):
                        continue
                    result = self.team.request(data)
                    frame = encode(result)
                    if (len(frame) > RESPONSE or self.team.stopped.is_set() or not self.admit(peer)):
                        continue
                    channel.sendall(frame)
                    if result.get("status") == "ok" and data.get("op") in ("catalogue", "team"):
                        self.connected.set()
                except (OSError, ValueError, TypeError, RecursionError, subprocess.SubprocessError):
                    # An interrupted external request might already have been delivered.
                    # Close this request without retry or diagnostics on the wire.
                    continue
