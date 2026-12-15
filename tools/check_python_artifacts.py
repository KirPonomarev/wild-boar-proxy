#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kirill Ponomarev
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Validate the wheel and source archive produced by one WBP build."""

import gzip
import re
import sys
import tarfile
import zipfile
import zlib
from pathlib import Path

_WEB = {"wild_boar_proxy/web_design_ui/index.html",
        "wild_boar_proxy/web_design_ui/assets/boar_mark.png"}
_PRIVATE = re.compile(r"backend-registry|supervisor-state|auth-source|\.env|secret|\.(?:pem|key)$", re.I)
# The standard setuptools sdist includes this tracked test, not a credential file.
_TEST = "tests/test_generic_provider_auth_and_secret_admission_r1_probe.py"


def verify(directory: Path) -> None:
    wheels, sources = sorted(directory.glob("*.whl")), sorted(directory.glob("*.tar.gz"))
    if len(wheels) != 1 or len(sources) != 1:
        raise ValueError("expected one wheel and one source archive")
    wheel, source = wheels[0], sources[0]
    with zipfile.ZipFile(wheel) as packed:
        if packed.testzip() is not None:
            raise ValueError("wheel CRC error")
        binary = [item.filename for item in packed.infolist() if not item.is_dir()]
    if not _WEB.issubset(binary):
        raise ValueError("wheel missing web assets")
    with gzip.open(source, "rb") as stream:
        with tarfile.open(fileobj=stream, mode="r:") as tar:
            files = []
            for member in tar:
                if member.isfile():
                    files.append(member.name)
                elif not member.isdir():
                    raise ValueError("unexpected source member")
        # A tar reader can stop at the end marker before gzip validates its trailer.
        while stream.read(1024 * 1024):
            pass
    prefix = source.name.removesuffix(".tar.gz") + "/"
    if not files or any(not name.startswith(prefix) for name in files):
        raise ValueError("invalid source tree")
    tree = [name.removeprefix(prefix) for name in files]
    if "PKG-INFO" not in tree or "pyproject.toml" not in tree:
        raise ValueError("incomplete source tree")
    for names in (binary, tree):
        if len(set(names)) != len(names):
            raise ValueError("duplicate archive member")
        for name in names:
            if "__pycache__" in name or name.endswith(".pyc"):
                raise ValueError("bytecode in package")
            if _PRIVATE.search(name) and not (names is tree and name == _TEST):
                raise ValueError("runtime or private file in package")


if __name__ == "__main__":
    try:
        verify(Path(sys.argv[1]))
    except (OSError, EOFError, ValueError, RuntimeError, tarfile.TarError, zipfile.BadZipFile, zlib.error) as error:
        sys.exit(f"package hygiene failed ({type(error).__name__})")
    print("wheel and source archive verified")
