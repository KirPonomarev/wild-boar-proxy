# SPDX-FileCopyrightText: 2026 Kirill Ponomarev
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Native personal installations only. No desktop, providers or implicit sign-in here."""
from __future__ import annotations

from contextlib import contextmanager, nullcontext
from dataclasses import replace
import hashlib
import json
import os
from pathlib import Path
import secrets
import shutil
import stat
import tempfile

from . import custom_profiles as accounts, desktop_profile as desktop, personal_install as store
from .custom_local import read_record, write_record
from .packaging import WORKFLOW_DESKTOP_RELEASE_VERSION
from .workflow_companion import CompanionError, _blocked, _private_file

ACTIONS = ("profile_logout", "profile_renew", "profile_remove")
_JOURNAL = "login-transition.json"


def _site_id(root: Path) -> str:
    store._owned(root)
    parent = root.parent.stat()
    info = root.lstat()
    if parent.st_dev != info.st_dev or not accounts._ACCOUNT.fullmatch(root.name):
        desktop.refuse()
    return store._hash(f"{root}:{parent.st_dev}:{parent.st_ino}:{info.st_ino}")


def _stamp(path: Path) -> dict | None:
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_nlink != 1
            or info.st_mode & 0o077 or not 1 <= info.st_size <= 1_000_000):
        desktop.refuse()
    return {key: getattr(info, key) for key in accounts._STAMP}


def mode(parent: Path, roster: store.Selection) -> str:
    """No server calls on a status check, including after a lost login."""
    if roster.current == -1:
        return "select"
    entry = roster.entries[roster.current]
    if "state" in entry:
        return entry["state"]
    base = roster.profile(parent, roster.current)
    store._owned(base.root / "codex-home")
    return "" if _stamp(base.root / "codex-home" / "auth.json") == base.pin else "expired"


def _site(base) -> dict:
    """Admission for local account maintenance only, even without a login."""
    if not base.personal or not base.enrolled or not desktop.check_window(base.root):
        desktop.refuse()
    base._verify_site()
    desktop.vendor_settings(base)
    binding = accounts.ProfileBinding.of(accounts._FIRST, base)
    key = desktop._site_location(base, binding, None)
    proof = read_record(base.root.parent / desktop.APPROVAL, 2048)
    if (proof.get("version") != 2 or proof.get("workspace") != base.personal.workspace
            or proof.get("profile") != key.key or proof.get("framework") != key.framework
            or set(proof) != {"version", "profile", "build", "digest", "framework", "number", "workspace"}):
        desktop.refuse()
    return proof


def _signed(base) -> None:
    record = _site(base)
    if (desktop.signature() != (record["digest"], record["build"], record["framework"])
            or desktop.build_number() != record["number"]):
        desktop.refuse()


def verify_offline(parent: Path, roster: store.Selection, pos: int) -> None:
    item = roster.entries[pos]
    if item.get("state") == "removing":
        desktop.refuse()
    base = roster.profile(parent, pos)
    if "state" in item and item["site"] != _site_id(base.root.parent):
        desktop.refuse()
    _site(base)


def inactive_entry(parent: Path, roster: store.Selection, pos: int) -> dict:
    """Keep a discovered expiry locked across a switch or addition, including on rollback."""
    verify_offline(parent, roster, pos)
    entry = roster.entries[pos]
    if "state" in entry:
        return entry
    if mode(parent, roster._replace(current=pos)) != "expired":
        desktop.refuse()
    return dict(entry, state="locked", external=False, site=_site_id(parent / entry["id"]))


def _transition(parent: Path, roster: store.Selection, state: str) -> store.Selection:
    entries, i = roster.entries.copy(), roster.current
    if i < 0:
        desktop.refuse()
    entry = entries[i]
    site = _site_id(parent / entry["id"])
    if entry.get("site", site) != site:
        desktop.refuse()
    entries[i] = dict(entry, state=state, external=False, site=site)
    store._save(parent, roster, entries, i)
    return store._selection(parent)


@contextmanager
def _server(base, operation=""):
    """No copies of saved logins. The official process manages its own file store."""
    _signed(base)
    accounts.verify_executable()
    folder = base.root / "codex-home"
    _stamp(folder / "auth.json")
    with tempfile.TemporaryDirectory(dir=base.root / "runtime", prefix="wbp-account-") as work:
        rpc = accounts._Channel(folder, Path(work), personal=True, account_action=operation)
        try:
            rpc.plan = ""
            rpc.request("initialize", clientInfo={"name": "wbp", "version": WORKFLOW_DESKTOP_RELEASE_VERSION},
                        capabilities={"experimentalApi": True})
            rpc.send({"method": "initialized", "params": {}})
            yield rpc
        finally:
            rpc.close()


def _same_account(base, result: dict) -> tuple[str, str]:
    user, plan = accounts._identity(result)
    workspace = (result.get("workspaceRouting") or {}).get("chatgptAccountId")
    if (user != base.account_sha256 or not isinstance(workspace, str)
            or store._hash(workspace) != base.personal.workspace or plan not in store._PLANS):
        raise CompanionError("WBP_SETUP_MISMATCH", "Нужны прежний аккаунт и рабочая область.")
    return workspace, plan


def _read_account(rpc) -> dict:
    result = rpc.request("account/read", refreshToken=False)
    if (not isinstance(result, dict) or "account" not in result
            or (result["account"] is None and result.get("userId") is not None)):
        desktop.refuse()
    return result


def _end(rpc) -> None:
    if rpc.request("account/logout") != {} or _read_account(rpc)["account"] is not None:
        desktop.refuse()


def _confirm_out(base) -> None:
    # Require a second, read-only server to see the same result on disk.
    with _server(base) as rpc:
        if _read_account(rpc)["account"] is not None:
            desktop.refuse()


def _logout(parent: Path, roster: store.Selection, base) -> None:
    _signed(base)
    locked = _transition(parent, roster, "locked")
    with _server(base, "logout") as rpc:
        current = _read_account(rpc)
        if current["account"] is not None:
            _same_account(base, current)
            _signed(base)
            if store._selection(parent) != locked:
                desktop.refuse()
            _end(rpc)
    _confirm_out(base)
    _transition(parent, locked, "out")


def _save_login(parent, locked, base, candidate, external):
    """Update WBP metadata only. Interrupted writes cannot activate the profile."""
    root = base.root.parent
    previous = _signed_receipts(root, base)
    proof = previous[desktop.APPROVAL]
    updated = dict(previous[store._RECEIPT], plan=candidate.plan, pin=candidate.pin)
    document = json.dumps(updated, ensure_ascii=False, allow_nan=False).encode()
    receipt = hashlib.sha256(document).hexdigest()
    new_key = desktop.identity(candidate)[0]
    journal = root / _JOURNAL
    if not store._absent(journal):
        desktop.refuse()
    write_record(journal, previous)
    try:
        write_record(root / store._RECEIPT, updated)
        if store._FIRST in previous:
            write_record(root / store._FIRST, {"receipt": receipt})
        write_record(root / desktop.APPROVAL, dict(proof, profile=new_key))
        confirmed = store._read(root, receipt, external)
        store._idle(confirmed)
        if (desktop.identity(confirmed)[0] != new_key
                or store._hash(desktop.confirm(confirmed)) != base.personal.workspace):
            desktop.refuse()
        store._idle(confirmed)
        rows = locked.entries.copy()
        rows[locked.current] = {"id": root.name, "receipt": receipt, "external": external}
        store._save(parent, locked, rows, locked.current)
    except Exception:
        if store._selection(parent) == locked:
            _restore_metadata(root, locked.entries[locked.current])
        raise
    else:
        # Cleanup failure does not undo a successful selector commit.
        try:
            journal.unlink()
        except OSError:
            pass


def _signed_receipts(root, base):
    stored = {store._RECEIPT: read_record(root / store._RECEIPT, 2048), desktop.APPROVAL: _site(base)}
    if not store._absent(root / store._FIRST):
        stored[store._FIRST] = read_record(root / store._FIRST, 256)
    return stored


def _restore_metadata(root, entry):
    # The journal has only sandbox-independent WBP metadata. No credential,
    # user configuration or chat is ever restored from it.
    if entry.get("state") != "locked" or _site_id(root) != entry["site"]:
        desktop.refuse()
    journal = root / _JOURNAL
    old = read_record(journal, 8192)
    raw = json.dumps(old[store._RECEIPT], ensure_ascii=False, allow_nan=False).encode()
    if (hashlib.sha256(raw).hexdigest() != entry["receipt"] or old[store._RECEIPT]["id"] != entry["id"]
            or not desktop.check_window(root / "window")
            or set(old) != {store._RECEIPT, desktop.APPROVAL} | (
                {store._FIRST} if not store._absent(root / store._FIRST) else set())
            or (store._FIRST in old and old[store._FIRST] != {"receipt": entry["receipt"]})):
        desktop.refuse()
    for name in (store._RECEIPT, store._FIRST, desktop.APPROVAL):
        if name in old:
            write_record(root / name, old[name])
    _site(store._read(root, entry["receipt"], False))
    journal.unlink()


def _renew(parent: Path, roster: store.Selection, base, channel) -> None:
    _confirm_out(base)
    locked = _transition(parent, roster, "locked")
    login = False
    try:
        with _server(base, "renew") as rpc:
            if _read_account(rpc)["account"] is not None:
                desktop.refuse()
            rpc.cancel = channel
            result = accounts._device_login(rpc, channel.emit)
            login = True
        workspace, plan = _same_account(base, result)
        pin = _stamp(base.root / "codex-home" / "auth.json")
        if pin is None:
            desktop.refuse()
        candidate = replace(base, pin=pin, plan=plan)
        _signed(base)
        if desktop.confirm(candidate) != workspace:
            desktop.refuse()
        count = desktop.catalogue_check(candidate)
        if not count or channel.is_set():
            desktop.refuse()
        review = store._preview(result, candidate, workspace, count)
        channel.emit(review)
        answer = channel.request(300)
        if (set(answer) != {"action", "nonce", "external"} or answer["action"] != "confirm"
                or answer["nonce"] != review["nonce"] or type(answer["external"]) is not bool
                or channel.is_set()):
            raise CompanionError("WBP_CUSTOM_CANCELLED", "Вход отменён.")
        if store._selection(parent) != locked or desktop.confirm(candidate) != workspace:
            desktop.refuse()
        _signed(base)
        _save_login(parent, locked, base, candidate, answer["external"])
    except Exception:
        if store._selection(parent) == locked and store._absent(base.root.parent / _JOURNAL):
            # The owner agreed to abandon an unconfirmed new device login.
            # Only sign out the exact identity returned by this one attempt.
            if login:
                with _server(base, "logout") as rpc:
                    if _read_account(rpc) != result:
                        desktop.refuse()
                    _end(rpc)
            _confirm_out(base)
            _transition(parent, locked, "out")
        raise


def _check_tree(root):
    """No mount crossings, and no recursion through a symbolic link."""
    device = root.lstat().st_dev
    def fail(error):
        raise error
    for folder, subdirs, _ in os.walk(root, onerror=fail, followlinks=False):
        for name in subdirs:
            child = Path(folder) / name
            info = child.lstat()
            if stat.S_ISDIR(info.st_mode) and (info.st_dev != device or info.st_uid != os.getuid()):
                desktop.refuse()


def _remove(parent, roster):
    entry = roster.entries[roster.current]
    root = parent / entry["id"]
    if not shutil.rmtree.avoids_symlink_attacks:
        desktop.refuse()
    if entry["state"] == "out":
        verify_offline(parent, roster, roster.current)
        _confirm_out(roster.profile(parent, roster.current))
        _check_tree(root)
        roster = _transition(parent, roster, "removing")
    if roster.entries[roster.current]["state"] != "removing":
        desktop.refuse()
    # A failed erase keeps the exact inode and terminal state. A subsequent
    # confirmation may only finish that erase; it cannot start a login.
    if not store._absent(root):
        if _site_id(root) != entry["site"]:
            desktop.refuse()
        _check_tree(root)
        for folder in (root / "window", root / "window" / "electron-user-data"):
            if not store._absent(folder):
                store._owned(folder)
        if (not desktop.check_window(root / "window") or store._selection(parent) != roster
                or _site_id(root) != entry["site"]):
            desktop.refuse()
        shutil.rmtree(root)
    if not store._absent(root) or store._selection(parent) != roster:
        desktop.refuse()
    remaining = roster.entries.copy()
    remaining.pop(roster.current)
    if remaining:
        store._save(parent, roster, remaining, -1)
    else:
        (parent / store.SELECTOR).unlink()


def _actions(state):
    return {"": ("profile_logout",), "select": (), "expired": ("profile_logout",),
            "locked": ("profile_logout",), "out": ("profile_renew", "profile_remove"),
            "removing": ("profile_remove",)}[state]


def _pending(parent, entry):
    return entry.get("state") == "locked" and not store._absent(parent / entry["id"] / _JOURNAL)


def manage(parent: Path, revision: str, action: str, channel) -> None:
    """One exact selection, two private leases, then a fresh UI confirmation."""
    from .native_launcher import controller_lease
    store._check_parent(parent)
    with controller_lease(parent):
        old = store._selection(parent)
        if old.current < 0 or old.revision != revision or action not in _actions(mode(parent, old)):
            desktop.refuse()
        entry = old.entries[old.current]
        root = parent / entry["id"]
        removing = entry.get("state") == "removing"
        missing = removing and store._absent(root)
        if not missing and "site" in entry and _site_id(root) != entry["site"]:
            desktop.refuse()
        with (nullcontext() if missing else controller_lease(root)):
            pending = _pending(parent, entry)
            if not removing and not pending:
                verify_offline(parent, old, old.current)
                base = old.profile(parent, old.current)
                label = base.label
            else:
                label = "Незавершённое удаление" if removing else "Незавершённый вход"
            nonce = secrets.token_hex(16)
            channel.emit({"event": "accountAction", "operation": action, "nonce": nonce,
                          "label": label, "number": old.current + 1})
            if (channel.request(120) != {"action": "approve", "operation": action, "nonce": nonce}
                    or channel.is_set()):
                raise CompanionError("WBP_CUSTOM_CANCELLED", "Действие отменено.")
            if store._selection(parent) != old or action not in _actions(mode(parent, old)):
                desktop.refuse()
            if action == "profile_remove":
                _remove(parent, old)
                return
            if pending:
                _restore_metadata(root, entry)
                base = old.profile(parent, old.current)
            verify_offline(parent, old, old.current)
            if action == "profile_logout":
                _logout(parent, old, base)
            elif action == "profile_renew":
                _renew(parent, old, base, channel)
            else:
                desktop.refuse()


class Offline:
    """After logout, never instantiate the provider store, metrics or a GUI client."""

    def __init__(self, parent, roster, *, leased_root=None):
        self.parent, self.roster = parent, roster
        self.leased_root = leased_root
        self.presented = ""

    def handle(self, request):
        parent, old = self.parent, self.roster
        try:
            if store._selection(parent) != old:
                desktop.refuse()
            state = mode(parent, old)
            if not state:
                desktop.refuse()
            interrupted = state == "removing" or (
                old.current >= 0 and _pending(parent, old.entries[old.current]))
            if request == {"action": "status"}:
                self.presented = secrets.token_hex(32)
                if interrupted:
                    labels = {"selection": old.revision, "personalIndex": old.current,
                              "personalChoices": [], "canAddPersonal": False}
                else:
                    labels = store._labels(parent, old)
                return {"status": "ok", "machine_error_code": "OK", "revision": self.presented,
                        "accountState": state, "opened": False, "apiReady": False, "primaryReady": False,
                        "official": True, **labels}
            action = request.get("action") if isinstance(request, dict) else None
            expected = {"action", "revision", "selection"}
            if action == "profile_switch":
                expected.add("position")
            if (not isinstance(request, dict) or set(request) != expected or not self.presented
                    or request["revision"] != self.presented or request["selection"] != old.revision):
                desktop.refuse()
            self.presented = ""
            if action in _actions(state):
                pass
            elif action == "profile_switch" and not interrupted:
                target = request["position"]
                if type(target) is not int or target == old.current or not 0 <= target < len(old.entries):
                    desktop.refuse()
                from .native_launcher import controller_lease
                root = parent / old.entries[old.current]["id"] if old.current >= 0 else None
                if self.leased_root is not None and self.leased_root != root:
                    desktop.refuse()
                with (controller_lease(root) if root and not self.leased_root else nullcontext()):
                    store._switch(parent, old, target, None)
            elif action == "profile_add" and not interrupted and len(old.entries) < store._MAX_PROFILES:
                if old.current >= 0:
                    verify_offline(parent, old, old.current)
            else:
                desktop.refuse()
            return {"status": "ok", "machine_error_code": "OK", "changeProfile": action}
        except (ValueError, KeyError, TypeError, OSError, CompanionError, RuntimeError):
            return _blocked("WBP_PERSONAL_OFFLINE", "Проверьте выбранный профиль. Запуск закрыт.")
