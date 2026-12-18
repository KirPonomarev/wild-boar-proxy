# SPDX-FileCopyrightText: 2026 Kirill Ponomarev
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Expose the bundled $wbp guide only during an owned desktop launch."""
from __future__ import annotations

from copy import copy
from dataclasses import dataclass
import hashlib
import os
from pathlib import Path
import re
import stat
import tempfile
import tomllib

from . import desktop_profile as profile
from .workflow_companion import _LOGIN_CONFIG, _private_directory, _private_file

_SOURCE = Path(__file__).with_name("desktop_skills") / "wbp/SKILL.md"
_LIMIT = 16384


def _backup_config(base, content: bytes) -> Path:
    backup = Path(tempfile.mkdtemp(prefix="wbp-recovered-", dir=base.root / "runtime"))
    path = backup / "config.toml"
    with path.open("xb") as out:
        os.fchmod(out.fileno(), 0o600)
        out.write(content)
        out.flush()
        os.fsync(out.fileno())
    if _private_file(path, 65536) != content:
        profile.refuse()
    return backup


class SkillLease:
    """Never adopt, edit or remove a pre-existing skill, even one named wbp."""

    def __init__(self, base):
        self.home = base.root / "codex-home"
        self.skills = self.home / "skills"
        self.directory = self.skills / "wbp"
        self.path = self.directory / "SKILL.md"
        self.created: dict[Path, os.stat_result] = {}
        self.data = b""

    def _check(self):
        if self.home.resolve(strict=True) != self.home or not _private_directory(self.home):
            raise ValueError
        for path, info in self.created.items():
            current = path.lstat()
            if not os.path.samestat(info, current) or current.st_uid != os.getuid() or current.st_mode & 0o077:
                raise ValueError
        if os.path.lexists(self.skills):
            info = self.skills.lstat()
            if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o022:
                raise ValueError

    def install(self):
        if self.created or _SOURCE.is_symlink() or not 0 < _SOURCE.stat().st_size <= _LIMIT:
            raise ValueError
        self.data = _SOURCE.read_bytes()
        if not self.data.startswith(b"---\nname: wbp\n"):
            raise ValueError
        try:
            self._check()
            if not os.path.lexists(self.skills):
                self.skills.mkdir(mode=0o700)
                self.created[self.skills] = self.skills.lstat()
            self.directory.mkdir(mode=0o700)
            self.created[self.directory] = self.directory.lstat()
            self._check()
            with os.fdopen(os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                                   0o600), "wb") as file:
                self.created[self.path] = os.fstat(file.fileno())
                file.write(self.data)
                file.flush()
                os.fsync(file.fileno())
            self.verify()
        except BaseException:
            self.restore()
            raise

    def verify(self):
        self._check()
        if self.path not in self.created or _private_file(self.path, _LIMIT) != self.data:
            raise ValueError

    def restore(self):
        if not self.created:
            return
        if self.path in self.created:
            self.verify()
            self.path.unlink()
            self.created.pop(self.path)
        for path in (self.directory, self.skills):
            if path in self.created:
                self._check()
                if not any(path.iterdir()):
                    path.rmdir()
                self.created.pop(path)


@dataclass(frozen=True, repr=False)
class InterruptedTeam:
    """A closed, signed desktop left its exact WBP configuration on this Mac."""

    before: bytes
    after: bytes
    proof: profile.Inspection
    skill: tuple | None

    @staticmethod
    def _guide(lease, *, previous=False):
        if not os.path.lexists(lease.skills):
            return None
        info = lease.skills.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o022:
            profile.refuse()
        if not os.path.lexists(lease.directory):
            return None
        if (not _private_directory(lease.directory) or list(lease.directory.iterdir()) != [lease.path]
                or _SOURCE.is_symlink()):
            profile.refuse()
        # A stopped 0.9.36 launcher can have left its exact bundled guide.
        # Back it up on recovery only. New launches still require the current bytes.
        guide = _private_file(lease.path, _LIMIT)
        if previous:
            if hashlib.sha256(guide).hexdigest() != "7a50b8824d6fe3dcdd9438846dc17fe487da6c8dc74ab814206fc47c7d7c2569":
                profile.refuse()
        elif guide != _SOURCE.read_bytes():
            profile.refuse()
        return tuple((s.st_dev, s.st_ino, s.st_mtime_ns) for s in (lease.directory.stat(), lease.path.lstat()))

    @classmethod
    def inspect(cls, base, actors):
        # A previous controller must have exited. Never connect to the socket
        # or execute a command taken from a configuration file.
        if (base.custom is not True or base._desktop_config is not None
                or base.root.resolve(strict=True) != base.root or not _private_directory(base.root / "codex-home")
                or not profile.check_window(base.root)):
            profile.refuse()
        if base.personal is not None:
            from .personal_install import check
            check(base)
        before = _private_file(base.root / "codex-home/config.toml", 65536)
        text = before.decode()
        config = tomllib.loads(text)
        args = config.get("mcp_servers", {}).get("wbp", {}).get("args")
        if (not isinstance(args, list) or len(args) != 6 or not all(isinstance(a, str) for a in args)
                or not re.fullmatch(r"/private/tmp/wbp-team-[a-z0-9_]{8}/bridge\.sock", args[4])
                or not re.fullmatch(r"[1-9][0-9]{0,9}", args[5]) or not 1 < int(args[5]) < 2**31
                or os.path.lexists(args[4])):
            profile.refuse()
        pid = int(args[5])
        workspace = config.get("forced_chatgpt_workspace_id")
        probe = copy(base)
        previous = config.get("developer_instructions") == profile._GUIDE_036
        layout = profile.Overlay(probe, workspace, Path(args[4]), previous_pid=pid, previous_guide=previous)
        after = layout.plain(text).encode()
        probe._desktop_config = layout.plain
        proof = profile.inspection(probe)
        if (proof.record["version"] != (2 if base.personal else 3) or "workspace" not in proof.record
                or (proof.changed and proof.number <= proof.record["number"])):
            profile.refuse()
        proof.check_workspace(workspace)
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return cls(before, after, proof, cls._guide(SkillLease(base), previous=previous))
        profile.refuse()

    def restore(self, base, actors):
        if self != self.inspect(base, actors) or not profile.check_window(base.root):
            profile.refuse()
        lease = SkillLease(base)
        previous = tomllib.loads(self.before.decode()).get("developer_instructions") == profile._GUIDE_036
        path = lease.home / "config.toml"
        backup = _backup_config(base, self.before)
        if not profile.check_window(base.root) or self._guide(lease, previous=previous) != self.skill:
            profile.refuse()
        profile._swap(path, self.before, self.after)
        try:
            if (profile.inspection(base) != self.proof or not profile.check_window(base.root)
                    or self._guide(lease, previous=previous) != self.skill):
                profile.refuse()
            # Never unlink a directory inherited from another process. Keep
            # the entire matching lease beside the original private config.
            if self.skill is not None:
                lease.directory.rename(backup / "wbp")
        except Exception:
            if profile.check_window(base.root):
                profile._swap(path, self.after, self.before)
            raise


@dataclass(frozen=True, repr=False)
class PersonalLaunchConfig:
    """Rebuild only a verified personal profile's local launch config."""

    before: bytes
    proof: profile.Inspection

    @classmethod
    def inspect(cls, base, _actors):
        from .personal_install import check

        home = base.root / "codex-home"
        if (base.custom is not True or base.personal is None or base._desktop_config is not None
                or home.resolve(strict=True) != home or not _private_directory(home)
                or not profile.check_window(base.root)):
            profile.refuse()
        check(base)
        before = _private_file(home / "config.toml", 65536)
        if before == _LOGIN_CONFIG.encode():
            profile.refuse()
        original = before.decode()

        def verify_baseline(current: str) -> str:
            if current != original:
                profile.refuse()
            return _LOGIN_CONFIG

        # Verify the original pinned login and signed installation with the
        # proposed configuration in memory. Never run the rejected config.
        probe = copy(base)
        probe._desktop_config = verify_baseline
        return cls(before, profile.inspection(probe))

    def restore(self, base, actors):
        from .personal_install import check

        if self != self.inspect(base, actors):
            profile.refuse()
        path = base.root / "codex-home/config.toml"
        after = _LOGIN_CONFIG.encode()
        _backup_config(base, self.before)
        check(base)
        if not profile.check_window(base.root):
            profile.refuse()
        profile._swap(path, self.before, after)
        try:
            check(base)
            if profile.inspection(base) != self.proof or not profile.check_window(base.root):
                profile.refuse()
        except Exception:
            if profile.check_window(base.root):
                profile._swap(path, after, self.before)
            raise
