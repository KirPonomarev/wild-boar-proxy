# SPDX-FileCopyrightText: 2026 Kirill Ponomarev
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Expose the bundled $wbp guide only during an owned desktop launch."""
from __future__ import annotations

import os
from pathlib import Path
import stat

from .workflow_companion import _private_directory, _private_file

_SOURCE = Path(__file__).with_name("desktop_skills") / "wbp/SKILL.md"
_LIMIT = 16384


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
