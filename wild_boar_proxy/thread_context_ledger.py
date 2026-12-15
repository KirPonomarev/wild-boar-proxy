# SPDX-FileCopyrightText: 2026 Kirill Ponomarev
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Thread Context Ledger V2 (B04).

The shared visible-context source for external actors. Stores only permitted
visible user messages, visible native answers, proven external actor outputs,
binding/assignment revisions, redacted summaries, and context digests.

Never stores: hidden reasoning, chain-of-thought, credentials, auth/session
payloads, raw Keychain values, cookies, or unrestricted runtime-context dumps.

Properties:

- transactional appends under a real flock
- monotonic revision and generation identifier
- event idempotency and duplicate rejection
- crash recovery and atomic compaction
- per-thread isolation
- TTL and size limits
- file mode 0600
- redaction before persistence
- every dispatch bound to an exact context digest
- explicit degraded/failure status when required hook fields are unavailable
"""

from __future__ import annotations

import dataclasses
import fcntl
import hashlib
import json
import os
import re
import stat
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable

LEDGER_SCHEMA_VERSION = 2
LEDGER_KIND = "thread_context_ledger_v2"
LEDGER_FILE = "ledger.json"
LEDGER_JSONL = "ledger.jsonl"
_STAGED = re.compile(r"\.wbp-ledger-v2-([0-9a-f]{64})-[a-zA-Z0-9_-]+\.tmp")

ENTRY_USER_VISIBLE = "user_message_visible"
ENTRY_NATIVE_ANSWER = "native_answer_visible"
ENTRY_EXTERNAL_OUTPUT = "external_actor_output"
ENTRY_BINDING_REVISION = "binding_revision"
ENTRY_ASSIGNMENT_REVISION = "assignment_revision"
ENTRY_REDACTED_SUMMARY = "redacted_summary"
ENTRY_CONTEXT_DIGEST = "context_digest"
ENTRY_KINDS = (
    ENTRY_USER_VISIBLE,
    ENTRY_NATIVE_ANSWER,
    ENTRY_EXTERNAL_OUTPUT,
    ENTRY_BINDING_REVISION,
    ENTRY_ASSIGNMENT_REVISION,
    ENTRY_REDACTED_SUMMARY,
    ENTRY_CONTEXT_DIGEST,
)

STATUS_OK = "ok"
STATUS_DEGRADED = "degraded"
STATUS_FAILED = "failed"

DEFAULT_MAX_ENTRIES = 500
DEFAULT_MAX_ENTRY_BYTES = 4096
DEFAULT_TTL_SECONDS = 60 * 60 * 24 * 7  # 7 days

# Redaction: secret-shaped content is never persisted.
REDACTION_PATTERNS = (
    re.compile(r"\bsk-[A-Za-z0-9_\-]{8,}\b"),
    re.compile(r"\bBearer\s+[A-Za-z0-9._\-]{12,}\b", re.IGNORECASE),
    re.compile(r"\bAuthorization\s*[:=]\s*[^\s,;]+", re.IGNORECASE),
    re.compile(r"\bapi[_-]?key\s*[:=]\s*[^\s,;]{8,}", re.IGNORECASE),
    re.compile(r"\bpassword\s*[:=]\s*[^\s,;]+", re.IGNORECASE),
    re.compile(r"\btoken\s*[:=]\s*[^\s,;]{8,}", re.IGNORECASE),
    re.compile(r"\bsecret\s*[:=]\s*[^\s,;]{8,}", re.IGNORECASE),
    re.compile(r"\bkeychain\b", re.IGNORECASE),
    re.compile(r"\bcookie\s*[:=]\s*[^\s,;]+", re.IGNORECASE),
)


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def redact_text(text: str) -> str:
    """Redact secret-shaped content before persistence."""
    redacted = str(text)
    for pattern in REDACTION_PATTERNS:
        redacted = pattern.sub("[redacted]", redacted)
    return redacted


def canonical_bytes(obj: Any) -> bytes:
    return (
        json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n"
    ).encode("utf-8")


def valid_delivery(data: Any) -> bool:
    """The optional receipt contains bounded facts only. Never persist raw RPC fields."""
    digests = {"run", "dispatch", "context", "assignment"}
    counters = {"step", "total", "from", "duration_ms", "files", "history"}
    required = digests | counters | {"transport", "provider", "model", "role", "operation", "policy"}
    if not isinstance(data, dict) or set(data) not in (required, required | {"rule", "accepted"}):
        return False
    if not all(isinstance(data[k], str) and re.fullmatch(r"[a-f0-9]{64}", data[k]) for k in digests):
        return False
    if not all(type(data[k]) is int and data[k] >= 0 for k in counters):
        return False
    if "rule" in data and (
        data["operation"] != "sequence" or type(data["accepted"]) is not bool
        or data["rule"] not in ("line", "json", "contains", "carry", "same")
        or (data["rule"] in ("contains", "carry", "same") and (not data["from"] or data["policy"] != "prior"))
    ):
        return False
    transport, provider = data["transport"], data["provider"]
    model = data["model"]
    return bool(
        0 <= data["from"] < data["step"] <= data["total"] <= 8
        and data["files"] <= 16 and data["history"] <= 24 and data["duration_ms"] <= 86_400_000
        and ((transport == "codex" and provider == "chatgpt")
             or (transport == "api" and provider in ("deepseek", "kimi", "glm", "qwen", "openrouter",
                                                      "mistral", "groq", "cerebras", "gemini", "vercel", "compatible"))
             or (transport == "cli" and provider in ("kimi", "qwen")))
        and isinstance(model, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_./:+-]{0,143}", model)
        and redact_text(model) == model and not model.lower().startswith(("sk-", "ghp_", "github_pat_", "eyj"))
        and (data["role"] in ("", "orchestrator", "scanner", "developer", "reviewer", "tester",
                              "reasoner", "researcher", "planner", "custom")
             or (transport == "api" and data["role"] == "free"))
        and data["operation"] in ("direct", "proposal", "sequence", "brief", "handoff", "review")
        and data["policy"] in ("fresh", "continue", "shared", "prior", "brief", "results")
    )


def context_digest(entries: Iterable["LedgerEntry"]) -> str:
    """Order-sensitive digest of the canonical visible content of entries.

    R03: the digest now includes the entry sequence (revision) and preserves
    insertion order — reversing the message order produces a different digest.
    Timestamps and generation are excluded for cross-replica reproducibility,
    but the relative order (revision) is part of the content identity.
    """
    payload = [
        {
            "seq": entry.revision,
            "kind": entry.kind,
            "content": entry.content,
            "actor_id": entry.actor_id,
            "binding_revision": entry.binding_revision,
            "assignment_revision": entry.assignment_revision,
            "context_digest": entry.context_digest,
            "source": entry.source,
        }
        for entry in entries  # preserve caller's list order; do NOT sort
    ]
    return hashlib.sha256(canonical_bytes(payload)).hexdigest()


@dataclasses.dataclass(frozen=True)
class LedgerEntry:
    entry_id: str
    thread_id: str
    kind: str
    content: str
    context_digest: str
    revision: int
    generation: int
    source: str  # native | external_actor_id | hook | system
    observed_at_utc: str
    status: str = STATUS_OK
    actor_id: str = ""
    binding_revision: int | None = None
    assignment_revision: int | None = None
    delivery: dict[str, Any] | None = None

    def as_dict(self) -> dict[str, Any]:
        packet = dataclasses.asdict(self)
        if not valid_delivery(self.delivery):
            packet.pop("delivery", None)
        return packet


class ThreadContextLedger:
    def __init__(
        self,
        root: Path,
        *,
        thread_id: str,
        generation: int = 1,
        max_entries: int = DEFAULT_MAX_ENTRIES,
        max_entry_bytes: int = DEFAULT_MAX_ENTRY_BYTES,
        ttl_seconds: int | None = DEFAULT_TTL_SECONDS,
    ) -> None:
        self.root = Path(root)
        self.thread_id = thread_id
        self.generation = generation
        self.max_entries = max_entries
        self.max_entry_bytes = max_entry_bytes
        self.ttl_seconds = ttl_seconds
        self.ledger_root = (self.root / self.thread_id).resolve()
        self._ensure_owned_root()
        self.ledger_path = self.ledger_root / LEDGER_FILE
        self.jsonl_path = self.ledger_root / LEDGER_JSONL
        self._entries: list[LedgerEntry] = []
        self._revision = 0
        self._status = STATUS_OK
        self._last_error = ""
        self._recovered = False
        fd = self._acquire_lock()
        try:
            self._clean_staged_locked()
            self._load()
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
            os.close(fd)

    def _ensure_owned_root(self) -> None:
        # Per-thread isolation: the thread root must stay under the approved
        # ledger root. Use Path.resolve().relative_to() — not str.startswith()
        # — because "../approved-escape" defeats startswith.
        resolved_root = Path(self.root).resolve()
        try:
            self.ledger_root.relative_to(resolved_root)
        except ValueError:
            raise ValueError("ledger thread root escapes approved root")
        self.ledger_root.mkdir(mode=0o700, parents=True, exist_ok=True)
        os.chmod(self.ledger_root, 0o700)

    # -- persistence ------------------------------------------------------

    @staticmethod
    def _private_file(fd: int) -> bool:
        info = os.fstat(fd)
        return (stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid()
                and info.st_nlink == 1 and not info.st_mode & 0o077)

    def _acquire_lock(self):
        info = self.ledger_root.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise ValueError("Invalid private ledger directory")
        lock_path = self.ledger_root / "ledger.lock"
        fd = os.open(lock_path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
        try:
            if not self._private_file(fd):
                raise ValueError("Invalid private ledger lock")
            fcntl.flock(fd, fcntl.LOCK_EX)
            return fd
        except BaseException:
            os.close(fd)
            raise

    def _clean_staged_locked(self) -> None:
        """Remove at most one expired, verifiable staged write in this thread."""
        if self.ttl_seconds is None:
            return
        cutoff = datetime.now(timezone.utc).timestamp() - self.ttl_seconds
        for path in self.ledger_root.iterdir():
            match = _STAGED.fullmatch(path.name)
            if not match:
                continue
            try:
                meta = path.lstat()
                if not stat.S_ISREG(meta.st_mode) or meta.st_mtime >= cutoff:
                    continue
                fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
                with os.fdopen(fd, "rb") as handle:
                    if not self._private_file(fd) or not os.path.samestat(meta, os.fstat(fd)):
                        continue
                    digest = hashlib.sha256(self.thread_id.encode())
                    for chunk in iter(lambda: handle.read(65536), b""):
                        digest.update(chunk)
                    if digest.hexdigest() != match[1]:
                        continue
                    handle.seek(0)
                    doc = json.load(handle)
                    if (isinstance(doc, dict) and doc.get("kind") == LEDGER_KIND
                            and doc.get("schema_version") == LEDGER_SCHEMA_VERSION
                            and doc.get("thread_id") == self.thread_id and isinstance(doc.get("entries"), list)
                            and os.path.samestat(meta, path.lstat())):
                        path.unlink()
                        return
            except (OSError, ValueError):
                continue

    def _load(self) -> None:
        """Use the same locked validation on startup, append and snapshot."""
        try:
            fd = os.open(self.ledger_path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            with os.fdopen(fd, "rb") as handle:
                if not self._private_file(fd):
                    raise PermissionError
                document = json.load(handle)
        except FileNotFoundError:
            if self._revision:
                self._status, self._last_error = STATUS_FAILED, "ledger_file_missing"
            return
        except (OSError, ValueError):
            self._status, self._last_error = STATUS_FAILED, "ledger_file_unreadable"
            return
        if not isinstance(document, dict):
            self._status, self._last_error = STATUS_FAILED, "ledger_document_not_object"
            return
        rows = document.get("entries")
        revision = document.get("revision")
        generation = document.get("generation")
        if (document.get("thread_id") != self.thread_id or document.get("kind") != LEDGER_KIND
                or document.get("schema_version") != LEDGER_SCHEMA_VERSION
                or type(revision) is not int or revision < self._revision
                or type(generation) is not int or generation < 1 or not isinstance(rows, list)):
            self._status, self._last_error = STATUS_FAILED, "ledger_document_invalid"
            return
        loaded: list[LedgerEntry] = []
        for row in rows:
            try:
                entry = LedgerEntry(**row)
            except TypeError:
                # A torn extra row beyond the committed revision is disposable.
                # Never compact a damaged committed row or overwrite its neighbours.
                if len(loaded) + 1 == len(rows) and loaded and loaded[-1].revision == revision:
                    break
                self._status, self._last_error = STATUS_FAILED, "ledger_entry_invalid"
                return
            if (entry.thread_id != self.thread_id or type(entry.revision) is not int
                    or not isinstance(entry.observed_at_utc, str) or entry.kind not in ENTRY_KINDS):
                self._status, self._last_error = STATUS_FAILED, "ledger_entry_invalid"
                return
            try:
                observed = datetime.fromisoformat(entry.observed_at_utc.replace("Z", "+00:00"))
                if observed.tzinfo is None:
                    raise ValueError
            except ValueError:
                self._status, self._last_error = STATUS_FAILED, "ledger_timestamp_invalid"
                return
            loaded.append(entry)
        # An expiry after a clock correction can leave internal holes. Only
        # accept them when explicitly recorded at compaction, keeping IDs stable.
        sequence = [entry.revision for entry in loaded]
        retained = document.get("retained_revisions")
        if retained is None:
            valid = (generation > 1 or revision == len(loaded)) and revision >= len(loaded) and (
                sequence == list(range(revision - len(loaded) + 1, revision + 1)))
        else:
            valid = (generation > 1 and retained == sequence and sequence == sorted(set(sequence))
                     and bool(sequence) and 1 <= sequence[0] <= sequence[-1] <= revision)
        if not valid:
            self._status, self._last_error = STATUS_FAILED, "ledger_revision_gap"
            return
        self.generation = max(generation, self.generation)
        self._revision, self._entries = revision, loaded
        if len(loaded) < len(rows):
            self._write_locked(loaded, revision, self.generation)
            self._recovered = True

    def _write_locked(self, entries: list[LedgerEntry], revision: int, generation: int) -> None:
        document = {
            "schema_version": LEDGER_SCHEMA_VERSION,
            "kind": LEDGER_KIND,
            "thread_id": self.thread_id,
            "generation": generation,
            "revision": revision,
            "entries": [entry.as_dict() for entry in entries],
            "updated_at_utc": utc_now(),
        }
        if entries and (entries[0].revision != revision - len(entries) + 1 or entries[-1].revision != revision):
            document["retained_revisions"] = [entry.revision for entry in entries]
        payload = canonical_bytes(document)
        digest = hashlib.sha256(self.thread_id.encode())
        digest.update(payload)
        with tempfile.NamedTemporaryFile(dir=self.ledger_root, delete=False,
                                         prefix=f".wbp-ledger-v2-{digest.hexdigest()}-", suffix=".tmp") as f:
            try:
                f.write(payload)
                f.flush()
                os.fsync(f.fileno())
                os.replace(f.name, self.ledger_path)
                # Publish only after replacement. A later directory sync error
                # is uncertain, so a retry must still recognise the event.
                self._entries, self._revision, self.generation = entries, revision, generation
            finally:
                Path(f.name).unlink(missing_ok=True)
        dir_fd = os.open(self.ledger_root, os.O_RDONLY)
        try:
            os.fsync(dir_fd)
        finally:
            os.close(dir_fd)

    def _prune_expired_locked(self) -> int:
        if self.ttl_seconds is None:
            return 0
        now = datetime.now(timezone.utc)
        keep: list[LedgerEntry] = []
        pruned = 0
        for entry in self._entries:
            observed = datetime.fromisoformat(entry.observed_at_utc.replace("Z", "+00:00"))
            if (now - observed).total_seconds() > self.ttl_seconds:
                pruned += 1
            else:
                keep.append(entry)
        if pruned:
            # TTL prune keeps revision continuity: the digest changes, so the
            # generation advances (documented degradation path).
            self._write_locked(keep, self._revision, self.generation + 1)
        return pruned

    # -- public surface ---------------------------------------------------

    @property
    def status(self) -> str:
        return self._status

    @property
    def last_error(self) -> str:
        return self._last_error

    @property
    def revision(self) -> int:
        return self._revision

    @property
    def recovered(self) -> bool:
        return self._recovered

    def append(
        self,
        *,
        entry_id: str,
        kind: str,
        content: str,
        source: str,
        context_digest: str,
        actor_id: str = "",
        binding_revision: int | None = None,
        assignment_revision: int | None = None,
        delivery: dict[str, Any] | None = None,
        expected_revision: int | None = None,
    ) -> dict[str, Any]:
        """Append one entry transactionally. Idempotent on entry_id."""
        if kind not in ENTRY_KINDS:
            return self._packet(STATUS_FAILED, "ledger_entry_kind_unknown")
        if not isinstance(entry_id, str) or not entry_id:
            return self._packet(STATUS_FAILED, "ledger_entry_id_missing")
        if not isinstance(context_digest, str) or not context_digest:
            return self._packet(STATUS_DEGRADED, "ledger_context_digest_missing")
        if delivery is not None and (not valid_delivery(delivery)
                or kind not in (ENTRY_NATIVE_ANSWER, ENTRY_EXTERNAL_OUTPUT)
                or (delivery["transport"] == "codex") != (kind == ENTRY_NATIVE_ANSWER)):
            return self._packet(STATUS_FAILED, "ledger_delivery_invalid")
        redacted = redact_text(content)
        if len(redacted.encode("utf-8")) > self.max_entry_bytes:
            return self._packet(STATUS_DEGRADED, "ledger_entry_too_large")
        fd = self._acquire_lock()
        try:
            if self._status == STATUS_FAILED:
                return self._packet(STATUS_FAILED, self._last_error)
            self._load()
            if self._status == STATUS_FAILED:
                return self._packet(STATUS_FAILED, self._last_error)
            if any(entry.entry_id == entry_id for entry in self._entries):
                return self._packet(STATUS_OK, "ledger_entry_duplicate_rejected", duplicate=True)
            if expected_revision is not None and (type(expected_revision) is not int or expected_revision != self._revision):
                return self._packet(STATUS_DEGRADED, "ledger_revision_mismatch")
            if delivery and any((entry.delivery or {}).get("dispatch") == delivery["dispatch"]
                                for entry in self._entries if valid_delivery(entry.delivery)):
                return self._packet(STATUS_FAILED, "ledger_delivery_duplicate")
            entry = LedgerEntry(
                entry_id=entry_id,
                thread_id=self.thread_id,
                kind=kind,
                content=redacted,
                context_digest=context_digest,
                revision=self._revision + 1,
                generation=self.generation,
                source=source,
                observed_at_utc=utc_now(),
                actor_id=actor_id,
                binding_revision=binding_revision,
                assignment_revision=assignment_revision,
                delivery=dict(delivery) if delivery else None,
            )
            entries = [*self._entries, entry]
            generation = self.generation
            if len(entries) > self.max_entries:
                entries = entries[-self.max_entries:]
                generation += 1
            self._write_locked(entries, entry.revision, generation)
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
            os.close(fd)
        return self._packet(STATUS_OK, "ledger_entry_appended")

    def snapshot(
        self, *, sync_title: Callable[[LedgerEntry | None, LedgerEntry | None], None] | None = None,
    ) -> dict[str, Any]:
        """Keep title maintenance under the same lock as expiry and appends."""
        if self._status == STATUS_FAILED:
            return self._packet(STATUS_FAILED, self._last_error)
        fd = self._acquire_lock()
        try:
            self._load()
            if self._status == STATUS_FAILED:
                return self._packet(STATUS_FAILED, self._last_error)
            previous = self._entries[0] if self._entries else None
            pruned = self._prune_expired_locked() if self._entries else 0
            if sync_title and self._revision:
                sync_title(previous, self._entries[0] if self._entries else None)
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
            os.close(fd)
        visible = [entry.as_dict() for entry in self._entries]
        return {
            "schema_version": LEDGER_SCHEMA_VERSION,
            "kind": LEDGER_KIND,
            "thread_id": self.thread_id,
            "generation": self.generation,
            "revision": self._revision,
            "status": self._status,
            "entry_count": len(visible),
            "entries": visible,
            "context_digest": context_digest(self._entries),
            "pruned_expired": pruned,
            "recovered": self._recovered,
            "last_error": self._last_error,
            "permissions": "0600",
        }

    def _packet(self, status: str, machine_error_code: str, *, duplicate: bool = False) -> dict[str, Any]:
        return {
            "status": status,
            "machine_error_code": machine_error_code,
            "thread_id": self.thread_id,
            "revision": self._revision,
            "generation": self.generation,
            "entry_count": len(self._entries),
            "duplicate_rejected": duplicate,
        }


def default_ledger_root() -> Path:
    return Path(tempfile.gettempdir()) / "wbp-thread-context-ledgers"


__all__ = [
    "LEDGER_SCHEMA_VERSION",
    "LEDGER_KIND",
    "ENTRY_USER_VISIBLE",
    "ENTRY_NATIVE_ANSWER",
    "ENTRY_EXTERNAL_OUTPUT",
    "ENTRY_BINDING_REVISION",
    "ENTRY_ASSIGNMENT_REVISION",
    "ENTRY_REDACTED_SUMMARY",
    "ENTRY_CONTEXT_DIGEST",
    "ENTRY_KINDS",
    "STATUS_OK",
    "STATUS_DEGRADED",
    "STATUS_FAILED",
    "LedgerEntry",
    "ThreadContextLedger",
    "redact_text",
    "context_digest",
    "default_ledger_root",
]
