# SPDX-FileCopyrightText: 2026 Kirill Ponomarev
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Reproducible, offline CPython payload for internal Apple Silicon builds."""
from __future__ import annotations

import hashlib
import io
import json
import os
from pathlib import Path, PurePosixPath
import platform
import stat
import subprocess
import sys
import tarfile


ROOT = Path("Contents/Resources/Python")
EXECUTABLE = ROOT / "bin/python3.14"
ARCHIVE = "cpython-3.14.11+20261211-aarch64-apple-darwin-pgo+lto-full.tar.zst"
ARCHIVE_SIZE = 55_938_518
ARCHIVE_SHA256 = "c88fd7744ea4bed98844996d84e43656545c247fe708ee040fdc57e93acff07e"
# Pin the installed subset independently of the adjacent package manifest.
TREE_SHA256 = "5470c4b45c01ea0f9f8ed5e388d25d2dd5df36ce976bfe3adee5fe9c6a224558"


def metadata() -> dict[str, object]:
    return {
        "runtime_dependency_strategy": "embedded_cpython_arm64",
        "standalone_runtime_embedded": True,
        "cross_machine_portability_claim": "not_made",
        "runtime_archive": ARCHIVE,
        "runtime_archive_sha256": ARCHIVE_SHA256,
        "runtime_tree_sha256": TREE_SHA256,
    }


def read_archive(path: Path) -> bytes:
    if sys.platform != "darwin" or platform.machine() != "arm64":
        raise ValueError("Embedded Python requires a native Apple Silicon build.")
    try:
        import compression.zstd  # noqa: F401
    except ImportError as exc:
        raise ValueError("Build with Python 3.14+ including zstd.") from exc
    if not stat.S_ISREG(path.lstat().st_mode) or path.stat().st_size != ARCHIVE_SIZE:
        raise ValueError("Expected the pinned CPython release archive.")
    with path.open("rb") as source:
        data = source.read(ARCHIVE_SIZE + 1)
    if hashlib.sha256(data).hexdigest() != ARCHIVE_SHA256:
        raise ValueError("CPython archive checksum mismatch.")
    return data


def _destination(name: str) -> Path | None:
    entry = PurePosixPath(name)
    if ".." in entry.parts or entry.is_absolute():
        raise ValueError("Invalid CPython member path.")
    if entry.parent == PurePosixPath("python/licenses") and entry.suffix == ".txt":
        return Path("licenses", entry.name)
    if not entry.is_relative_to("python/install"):
        return None
    relative = Path(entry.relative_to("python/install"))
    # This interpreter is statically linked. It does not import libpython.dylib.
    if relative.as_posix() in ("bin/python3.14", "lib/python3.14/LICENSE.txt"):
        return relative
    if not relative.is_relative_to("lib/python3.14") or relative.suffix not in {".py", ".so"}:
        return None
    if set(relative.parts).intersection({
        "test", "tests", "site-packages", "idlelib", "ensurepip", "tkinter", "turtledemo",
        "config-3.14-darwin", "venv",
    }) or relative.name.startswith(("_tkinter.", "_test", "_ctypes_test.")):
        return None
    return relative


def _unpack(data: bytes, root: Path) -> None:
    root.mkdir(parents=True, exist_ok=False)
    with tarfile.open(fileobj=io.BytesIO(data), mode="r|zst") as archive:
        for member in archive:
            if not member.isfile():
                continue
            relative = _destination(member.name)
            if relative is None:
                continue
            target = root / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            stream = archive.extractfile(member)
            if stream is None:
                raise ValueError("Missing CPython file.")
            with stream, target.open("xb") as out:
                out.write(stream.read())
            target.chmod(0o755 if relative == EXECUTABLE.relative_to(ROOT) else 0o644)


def _digest(root: Path) -> str:
    records = []
    for path in sorted(root.rglob("*")):
        mode = path.lstat().st_mode
        if stat.S_ISDIR(mode):
            continue
        if not stat.S_ISREG(mode) or path.stat().st_nlink != 1:
            raise ValueError("Unexpected entry in CPython tree.")
        name = path.relative_to(root).as_posix()
        records.append([name, bool(mode & 0o111), hashlib.sha256(path.read_bytes()).hexdigest()])
    return hashlib.sha256(json.dumps(records, separators=(",", ":")).encode()).hexdigest()


def verify(app: Path) -> None:
    root = app / ROOT
    if (root.resolve(strict=True) != root or not root.is_dir()
            or not os.access(app / EXECUTABLE, os.X_OK) or _digest(root) != TREE_SHA256):
        raise ValueError("Embedded CPython payload mismatch.")


def install(app: Path, data: bytes) -> dict[str, object]:
    _unpack(data, app / ROOT)
    verify(app)
    # Never run code from a package being verified. Only probe our own pinned build.
    program = (
        "import sys, pathlib, ssl, hashlib, sqlite3, json, ctypes, zlib, asyncio, tomllib; "
        "base = pathlib.Path(sys.executable).parents[1]; "
        "assert sys.version_info[:3] == (3, 14, 11) and pathlib.Path(sys.prefix) == base; "
        "assert all(pathlib.Path(item).is_relative_to(base) for item in sys.path); "
        "assert ssl.create_default_context().cert_store_stats()['x509_ca'] > 0"
    )
    subprocess.run([str(app / EXECUTABLE), "-I", "-B", "-c", program],
                   env={"PATH": "/usr/bin:/bin"}, check=True, timeout=15)
    return {"status": "probed", "runtime_executable": str(EXECUTABLE), "tkinter_available": False}
