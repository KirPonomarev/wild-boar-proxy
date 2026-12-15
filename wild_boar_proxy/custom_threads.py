# SPDX-FileCopyrightText: 2026 Kirill Ponomarev
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Profile-scoped transcripts. Only deliberately visible text can enter a prompt."""
from __future__ import annotations

from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import time
from typing import Any

from . import thread_context_ledger as ledger
from .custom_local import check_text, directory, public_text, read_record, write_record
from .sequential_workflow_runner import MAX_CHAT_REPLY_BYTES
from .workflow_companion import CompanionError, _private_directory, _private_file

_THREAD = re.compile("[a-f0-9]{32}")
_TTL = 7 * 86400
_MAX_CONTEXT = 24_000
_ALLOWED = (ledger.ENTRY_USER_VISIBLE, ledger.ENTRY_NATIVE_ANSWER, ledger.ENTRY_EXTERNAL_OUTPUT,
            ledger.ENTRY_REDACTED_SUMMARY)


class Conversations:
    def __init__(self, desktop: Path, namespace: str):
        self.root = directory(directory(desktop, "history"), hashlib.sha256(namespace.encode()).hexdigest())
        self.thread = secrets.token_hex(16)
        self._active: ledger.ThreadContextLedger | None = None

    def _open(self, identity: str, *, create: bool = False) -> ledger.ThreadContextLedger:
        if not isinstance(identity, str) or not _THREAD.fullmatch(identity):
            raise ValueError("Invalid thread")
        home = self.root / identity
        if not create and not _private_directory(home):
            raise ValueError("Invalid thread directory")
        directory(self.root, identity)
        for name in (ledger.LEDGER_FILE, "ledger.lock"):
            if os.path.lexists(home / name):
                _private_file(home / name, 32_000_000)
        return ledger.ThreadContextLedger(self.root, thread_id=identity, max_entries=240,
                                           max_entry_bytes=MAX_CHAT_REPLY_BYTES, ttl_seconds=_TTL)

    def _snapshot(self, identity: str = "") -> dict:
        if not identity and not self._active:
            return {"entries": [], "revision": 0, "context_digest": ledger.context_digest([])}
        target = self._open(identity) if identity else self._active
        return self._read(target)

    def _read(self, target: ledger.ThreadContextLedger, *, title: str | None = None,
              archived: bool | None = None) -> dict:
        path = self.root / target.thread_id / "summary.json"

        def sync(previous: ledger.LedgerEntry | None, first: ledger.LedgerEntry | None) -> None:
            if first is None:
                path.unlink(missing_ok=True)
                return
            # Fork rows have a nonempty pinned prefix. Never publish an
            # interrupted branch, even when it contains only one message.
            if not os.path.lexists(path):
                if first.kind != ledger.ENTRY_USER_VISIBLE or first.context_digest != ledger.context_digest([]):
                    return
                info = {"archived": False}
            else:
                info = read_record(path, 2048)
            changed = dict(info)
            if title is not None:
                changed.update(title=" ".join(check_text(title, 76).split()), title_until=None)
            elif ("title" not in info or info.get("title_until") is not None or (
                    "title_until" not in info and "source_digest" not in info and previous
                    and info["title"] == " ".join(public_text(previous.content).split())[:76])):
                # Older files did not mark generated titles. Only recognise
                # an exact match to the first message before pruning.
                label = public_text(first.content) if first.kind == ledger.ENTRY_USER_VISIBLE else "Чат"
                stamp = datetime.fromisoformat(first.observed_at_utc.replace("Z", "+00:00")).timestamp()
                changed.update(title=" ".join(label.split())[:76], title_until=stamp + _TTL)
            if archived is not None:
                changed["archived"] = archived
            if changed != info:
                write_record(path, changed)

        packet = target.snapshot(sync_title=sync)
        if (packet["status"] != "ok" or any(row["thread_id"] != target.thread_id or row["kind"] not in _ALLOWED
                                              for row in packet["entries"])):
            raise CompanionError("WBP_CUSTOM_HISTORY", "Не удалось проверить сохранённые сообщения.")
        return packet

    @staticmethod
    def _row(row: dict) -> dict:
        kind = row["kind"]
        return {"id": row["entry_id"], "author": row["source"], "text": public_text(row["content"]),
                **({"delivery": row["delivery"]} if ledger.valid_delivery(row.get("delivery")) else {}),
                "user": kind == ledger.ENTRY_USER_VISIBLE, "notice": kind == ledger.ENTRY_REDACTED_SUMMARY}

    def data(self) -> dict:
        snapshot = self._snapshot()
        return {"thread": self.thread, "revision": snapshot["revision"],
                "messages": [self._row(entry) for entry in snapshot["entries"]],
                "threads": self.list_threads()}

    def list_threads(self) -> list:
        rows = []
        for home in self.root.iterdir():
            if not _THREAD.fullmatch(home.name):
                continue
            try:
                if not _private_directory(home):
                    continue
                summary = home / "summary.json"
                try:
                    stamp = (home / ledger.LEDGER_FILE).lstat().st_mtime
                except FileNotFoundError:
                    # Even the very first write may be interrupted before replace.
                    if any(ledger._STAGED.fullmatch(p.name) for p in home.iterdir()):
                        self._open(home.name)
                    continue
                info = read_record(summary, 2048) if os.path.lexists(summary) else {}
                due = info.get("title_until")
                if (not info or stamp + _TTL < time.time() or (due is not None and due < time.time())
                        or ("title_until" not in info and "source_digest" not in info)):
                    if not self._snapshot(home.name)["entries"] or not os.path.lexists(summary):
                        continue
                    info = read_record(summary, 2048)
                rows.append({"id": home.name, "title": public_text(info["title"])[:76], "time": stamp,
                             "archived": info.get("archived") is True})
            except (OSError, KeyError, ValueError, TypeError, CompanionError):
                continue
        return sorted(rows, key=lambda row: row["time"], reverse=True)[:300]

    def _check(self, thread: str, revision: int) -> dict:
        current = self._snapshot()
        if (type(revision) is not int or thread != self.thread or revision != current["revision"]):
            raise CompanionError("WBP_CUSTOM_HISTORY_STALE", "Чат обновился. Откройте его заново.")
        return current

    def select(self, identity: str) -> dict:
        if identity:
            target = self._open(identity)
            self._read(target)
        else:
            target = None
        self.thread, self._active = identity or secrets.token_hex(16), target
        return self.data()

    def update_summary(self, identity: str, *, title: str | None = None, archived: bool | None = None) -> None:
        if archived is not None and type(archived) is not bool:
            raise ValueError("Invalid archive flag")
        self._read(self._open(identity), title=title, archived=archived)

    def _append(self, kind: str, author: str, content: str, binding: str, revision: int, entry_id: str,
                *, delivery: dict | None = None, expected_revision: int | None = None) -> dict:
        if not self._active:
            self._active = self._open(self.thread, create=True)
        if len(content.encode()) > MAX_CHAT_REPLY_BYTES:
            raise CompanionError("WBP_CUSTOM_HISTORY_LIMIT", "Сообщение слишком большое для локальной истории.")
        packet = self._active.append(entry_id=entry_id, kind=kind, source=author, content=content,
                                     context_digest=self._snapshot()["context_digest"], actor_id=binding,
                                     binding_revision=revision, assignment_revision=revision,
                                     delivery=delivery, expected_revision=expected_revision)
        if packet["status"] != "ok" or packet.get("duplicate_rejected"):
            raise CompanionError("WBP_CUSTOM_HISTORY_WRITE", "Запись не подтверждена. Повтор остановлен.")
        last = self._snapshot()["entries"][-1]
        if last["entry_id"] != entry_id:
            raise CompanionError("WBP_CUSTOM_HISTORY_STALE", "Чат обновился. Откройте его заново.")
        return self._row(last)

    def fork(self, thread: str, revision: int, entry: str) -> dict:
        snapshot = self._check(thread, revision)
        rows = snapshot["entries"]
        end = next((i + 1 for i, row in enumerate(rows) if row["entry_id"] == entry), None)
        if not end:
            raise CompanionError("WBP_CUSTOM_FORK", "Выберите сообщение для новой ветки.")
        # One exact, redacted prefix. Source remains unchanged and readable.
        branch = secrets.token_hex(16)
        target = self._open(branch, create=True)
        selected = rows[:end]
        pinned = ledger.context_digest(ledger.LedgerEntry(**row) for row in selected)
        if self._snapshot()["context_digest"] != snapshot["context_digest"]:
            raise CompanionError("WBP_CUSTOM_HISTORY_STALE", "Содержимое чата изменилось.")
        for row in selected:
            receipt = target.append(entry_id=row["entry_id"], kind=row["kind"], source=row["source"],
                                    content=public_text(row["content"]), context_digest=pinned, actor_id=row["actor_id"],
                                    binding_revision=row["binding_revision"], assignment_revision=row["assignment_revision"],
                                    delivery=row.get("delivery"))
            if receipt["status"] != "ok":
                raise CompanionError("WBP_CUSTOM_FORK", "Ветка не создана.")
        title = read_record(self.root / thread / "summary.json", 2048)["title"]
        write_record(self.root / branch / "summary.json", {"title": "Ветка · " + title[:65], "archived": False,
                                                           "source_digest": pinned})
        self.thread, self._active = branch, target
        return self.data()

    def prepare(self, *, thread: str, revision: int, text: str, binding: str, binding_revision: int,
                policy: str, request_id: str, budget: int = _MAX_CONTEXT) -> tuple[str, dict]:
        current = self._check(thread, revision)
        if policy not in ("fresh", "continue", "shared") or not _THREAD.fullmatch(request_id):
            raise ValueError("Invalid context choice")
        if any(row["entry_id"] == request_id for row in current["entries"]):
            raise CompanionError("WBP_CUSTOM_REPEAT", "Это сообщение уже принято.")
        check_text(text)
        rows = []
        if policy != "fresh":
            # A failed/cancelled submission is visible locally but is not a
            # completed exchange. Never silently send it with a later turn.
            answered = False
            completed_team = None
            for row in reversed(current["entries"]):
                if row["kind"] == ledger.ENTRY_REDACTED_SUMMARY:
                    continue
                delivery = row.get("delivery") or {}
                if delivery.get("accepted") is False:
                    # Preserve the visible rejection, but never silently forward it.
                    continue
                if row["kind"] == ledger.ENTRY_USER_VISIBLE:
                    include, answered = answered, False
                    completed_team = None
                    if not include:
                        continue
                else:
                    # Traverse backwards so even a fork cut after the last paid
                    # answer needs the matching final review before sharing it.
                    operation = delivery.get("operation")
                    if operation in ("review", "proposal", "brief", "handoff"):
                        team = (delivery["run"], delivery["total"])
                        if operation in ("review", "proposal"):
                            if delivery["step"] != delivery["total"]:
                                continue
                            completed_team = team
                        elif team != completed_team:
                            continue
                    answered = True
                if policy == "continue" and (row["actor_id"] != binding or row["binding_revision"] != binding_revision):
                    continue
                user_row = row["kind"] == ledger.ENTRY_USER_VISIBLE
                message = {"role": "user" if user_row else "assistant", "from": row["source"],
                           "text": public_text(row["content"])}
                # Choose the latest eligible reply after applying all filters.
                # Never store this transient marker in the ledger or transcript.
                if not rows and not user_row:
                    message["latest_reply"] = True
                item = json.dumps(message, ensure_ascii=False)
                if not rows and len(item) > budget:
                    # The latest matching answer is essential to "continue".
                    # Never bill for an unnoticed switch to a fresh turn.
                    raise CompanionError(
                        "WBP_CUSTOM_CONTEXT_LIMIT",
                        "Последний ответ не помещается в контекст. Выберите «Только запрос», "
                        "выделите нужный фрагмент и нажмите «Вставить ответ».",
                    )
                if len(item) > budget or len(rows) == 24:
                    break
                rows.append(item)
                budget -= len(item) + 1
        context = "\n".join(reversed(rows))
        user = self._append(ledger.ENTRY_USER_VISIBLE, "Вы", text, binding, binding_revision, request_id,
                            expected_revision=revision)
        return context, user

    def record(self, author: str, text: str, *, binding: str, revision: int, native: bool = False,
               notice: bool = False, delivery: dict | None = None, expected_revision: int | None = None) -> dict[str, Any]:
        kind = ledger.ENTRY_NATIVE_ANSWER if native else ledger.ENTRY_EXTERNAL_OUTPUT
        return self._append(ledger.ENTRY_REDACTED_SUMMARY if notice else kind, author, public_text(text),
                            binding, revision, secrets.token_hex(16), delivery=delivery, expected_revision=expected_revision)
