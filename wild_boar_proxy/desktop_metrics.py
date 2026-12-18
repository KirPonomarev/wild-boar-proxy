# SPDX-FileCopyrightText: 2026 Kirill Ponomarev
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Native-only completion counters. No payloads, routes or identities on disk."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
from threading import Event, Lock
from time import monotonic, time

from .custom_local import directory, read_record, write_record

_STEPS = {6: 2, 12: 5, 24: 10, 48: 15}
_MINUTES = 48 * 60
# Each UTC minute stores these counts, followed by the sum of full OK latencies.
_OUTCOMES = ("ok", "transport", "timeout", "http", "unverified", "cancel")
_LIMIT = 1_000_000


def _load(path: Path) -> tuple[dict[int, list[int]], int, str]:
    if not os.path.lexists(path):
        return {}, 0, ""
    record = read_record(path, _LIMIT)
    if set(record) != {"minutes", "lastAt", "lastState"}:
        raise ValueError("Invalid history")
    rows, at, state = record["minutes"], record["lastAt"], record["lastState"]
    if (not isinstance(rows, list) or len(rows) > _MINUTES or type(at) is not int
            or at < 0 or state not in ("", "ok", "error", "cancel")):
        raise ValueError("Invalid history")
    if not rows and at == 0 and state == "":
        return {}, 0, ""
    minutes = {}
    for row in rows:
        if (not isinstance(row, list) or len(row) != len(_OUTCOMES) + 2
                or any(type(n) is not int or not 0 <= n < 10**12 for n in row)
                or row[0] % 60 or row[0] in minutes or not any(row[1:-1])
                or (row[1] == 0 and row[-1] != 0)):
            raise ValueError("Invalid minute")
        minutes[row[0]] = row[1:]
    if not minutes or at // 60 * 60 != max(minutes):
        raise ValueError("Invalid last result")
    final = minutes[max(minutes)]
    if not {"ok": final[0], "error": sum(final[1:-2]), "cancel": final[-2]}.get(state):
        raise ValueError("Invalid last result")
    return minutes, at, state


class DesktopMetrics:
    """One native controller owns the store. Polls only read bounded memory."""

    def __init__(self, root: Path):
        self._root = root
        self._lock = Lock()
        self._writer = Lock()
        self._path: Path | None = None
        self._epoch = self._revision = 0
        self._active: set[NativeObservation] = set()
        self._minutes: dict[int, list[int]] = {}
        self._last_at, self._last_state = 0, ""
        self._writable = self._persistent = False

    def select(self, scope: str) -> None:
        path = None
        if scope:
            key = hashlib.sha256(scope.encode()).hexdigest()
            path = self._root / "custom-desktop" / "metrics" / f"{key}.json"
        with self._writer:
            with self._lock:
                if self._path == path:
                    return
                self._epoch += 1
                self._revision += 1
                self._path = path
                self._active.clear()
                self._minutes = {}
                self._last_at, self._last_state = 0, ""
                self._writable = self._persistent = False
                if path is None:
                    return
                try:
                    now = int(time())
                    minutes, at, state = _load(path)
                    if at > now:
                        # Do not destroy a newer history after a clock rollback.
                        return
                    self._minutes, self._last_at, self._last_state = minutes, at, state
                    prior = len(self._minutes)
                    self._prune(now)
                    self._writable = self._persistent = True
                except Exception:
                    # Do not replace an unreadable or malformed owner record.
                    # New requests can still be counted in memory.
                    return
            if prior != len(self._minutes):
                self._save()

    def _prune(self, now: int) -> None:
        minute = now // 60 * 60
        self._minutes = {at: row for at, row in self._minutes.items()
                         if minute - _MINUTES * 60 < at <= minute}
        if self._last_at > now or self._last_at // 60 * 60 not in self._minutes:
            self._last_at, self._last_state = 0, ""

    def turn(self, cancel: Event, *, require_team: bool = False) -> NativeObservation:
        with self._lock:
            return NativeObservation(self, self._epoch, cancel, require_team)

    def _start(self, call: NativeObservation) -> None:
        with self._lock:
            if self._path is not None and call.epoch == self._epoch:
                self._active.add(call)
                self._revision += 1

    def _finish(self, call: NativeObservation, outcome: str) -> None:
        # Keep fsync off the snapshot lock. Serializing profile switches with
        # writes prevents an older completion from replacing newer history.
        with self._writer:
            with self._lock:
                if call not in self._active:
                    return
                self._active.remove(call)
                now = int(time())
                self._prune(now)
                counts = self._minutes.setdefault(now // 60 * 60, [0] * (len(_OUTCOMES) + 1))
                counts[_OUTCOMES.index(outcome)] += 1
                if outcome == "ok":
                    counts[-1] += call.latency
                self._last_state = outcome if outcome in ("ok", "cancel") else "error"
                self._last_at = now
                self._revision += 1
            self._save()

    def _discard(self, call: NativeObservation) -> None:
        # Even an unexpected recorder failure must leave no ghost request.
        with self._lock:
            self._active.discard(call)
            self._revision += 1

    def _save(self) -> None:
        if not self._writable or self._path is None:
            return
        try:
            directory(directory(self._root, "custom-desktop"), "metrics")
            write_record(self._path, {"minutes": [[at, *row] for at, row in self._minutes.items()],
                                      "lastAt": self._last_at, "lastState": self._last_state})
            saved = True
        except Exception:
            # A subsequent successful save includes the missed minutes.
            # Never alter a reply or retry a provider because of telemetry.
            saved = False
        with self._lock:
            if self._persistent != saved:
                self._persistent = saved
                self._revision += 1

    def snapshot(self, hours: int) -> dict:
        if type(hours) is not int or hours not in _STEPS:
            raise ValueError("Invalid metrics interval")
        step = _STEPS[hours]
        width, count = 60 * step, 60 * hours // step
        with self._lock:
            now = int(time())
            start = now // width * width - (count - 1) * width
            bins = [[start + i * width, 0, 0, 0, 0] for i in range(count)]
            for at, row in self._minutes.items():
                if start <= at <= now:
                    bucket = bins[(at - start) // width]
                    bucket[1] += row[0]
                    bucket[2] += sum(row[1:-2])
                    bucket[3] += row[-2]
                    bucket[4] += row[-1]
            latest = (now // 60 - _MINUTES + 1) * 60 <= self._last_at <= now
            waiting = 0
            if self._active:
                waiting = max(0, int((monotonic() - min(c.started for c in self._active)) * 1000))
            return {"hours": hours, "step": step, "asOf": now, "revision": self._revision,
                    "active": len(self._active), "waitingMs": waiting, "available": self._path is not None,
                    "persistent": self._persistent, "bins": bins, "lastAt": self._last_at if latest else 0,
                    "lastState": self._last_state if latest else ""}


class NativeObservation:
    """A native turn may run several sequential, independently verified calls."""

    def __init__(self, metrics: DesktopMetrics, epoch: int, cancel: Event, require_team: bool):
        self.metrics, self.epoch = metrics, epoch
        self.cancel, self.require_team = cancel, require_team
        self.dispatch = ""
        self.proven = False
        self.started = 0.0
        self.latency = 0

    def begin(self, dispatch: str) -> None:
        self.close()
        if not dispatch:
            return
        self.dispatch = dispatch
        self.proven = False
        self.started = monotonic()
        self.latency = 0
        self.metrics._start(self)

    def response(self, status: int, latency: int | None) -> None:
        if self.cancel.is_set():
            self.close("cancel")
        elif not 200 <= status < 300:
            self.close("timeout" if status == 408 else "http")
        elif type(latency) is int and 0 <= latency < 10**12:
            self.latency = latency
        else:
            self.latency = self._elapsed_ms()

    def _elapsed_ms(self) -> int:
        return max(0, int((monotonic() - self.started) * 1000))

    def failed(self, *, timeout: bool, interrupted: bool) -> None:
        self.latency = self._elapsed_ms()
        if interrupted or self.cancel.is_set():
            self.close("cancel")
        else:
            self.close("timeout" if timeout else "transport")

    def verified(self, dispatch: str) -> None:
        self.proven = bool(dispatch and dispatch == self.dispatch)
        if not self.require_team:
            self.delivered(dispatch)

    def delivered(self, dispatch: str) -> None:
        if self.proven and dispatch == self.dispatch:
            self.close("ok")

    def close(self, outcome: str = "unverified") -> None:
        if self.dispatch:
            self.dispatch = ""
            try:
                self.metrics._finish(self, outcome)
            except Exception:
                # A verification or delivery decision belongs to the caller.
                self.metrics._discard(self)
