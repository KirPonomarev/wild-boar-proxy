# SPDX-FileCopyrightText: 2026 Kirill Ponomarev
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Build a native Finder entry point with a private controller and the original WBP mark."""
from __future__ import annotations

import os
from pathlib import Path
import subprocess
import tempfile

from .packaging import swift_target

STRATEGY = "native_appkit_private_pipes"
SURFACE = "native_wbp_launcher"
ENTRYPOINT = "Contents/MacOS/WildBoarProxy"
BOOTSTRAP = Path("Contents/Resources/Workflow.sh")
ICON = Path("Contents/Resources/WildBoarProxy.icns")
FILES = {BOOTSTRAP, ICON, Path("Contents/_CodeSignature/CodeResources")}
IDENTIFIER = "com.kirponomarev.wildboarproxy.workflow"


def _icon(mark: Path, target: Path) -> None:
    # Keep one encoded PNG per pixel size. Package standard and Retina
    # representations even on headless builders without an icon compiler.
    def chunk(tag: bytes, data: bytes) -> bytes:
        return tag + (len(data) + 8).to_bytes(4, "big") + data

    tags = {16: (b"icp4",), 32: (b"icp5", b"ic11"), 64: (b"ic12",), 128: (b"ic07",),
            256: (b"ic08", b"ic13"), 512: (b"ic09", b"ic14"), 1024: (b"ic10",)}
    entries = []
    with tempfile.TemporaryDirectory() as temporary:
        for size, names in tags.items():
            dest = Path(temporary) / f"{size}.png"
            subprocess.run(["/usr/bin/sips", "--resampleHeightWidth", str(size), str(size),
                            str(mark), "--out", str(dest)], check=True, stdout=subprocess.DEVNULL, timeout=15)
            data = dest.read_bytes()
            if not data.startswith(b"\x89PNG\r\n\x1a\n") or data[16:24] != size.to_bytes(4, "big") * 2:
                raise OSError("Invalid WBP icon representation")
            entries.extend(chunk(name, data) for name in names)
    target.write_bytes(chunk(b"icns", b"".join(entries)))


def build(artifact: Path) -> None:
    source = artifact / "Contents/Resources/app/wild_boar_proxy"
    target = artifact / ENTRYPOINT
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        _icon(source / "Graphite/Boar.png", artifact / ICON)
        subprocess.run(["/usr/bin/xcrun", "swiftc", "-swift-version", "5", "-parse-as-library", "-O",
                        "-target", swift_target(),
                        str(source / "CustomWidgets.swift"), str(source / "Graphite.swift"),
                        str(source / "MacLauncher/BoarPanel.swift"),
                        str(source / "MacLauncher/PersonalSetup.swift"),
                        str(source / "MacLauncher/DeploymentFolder.swift"), str(source / "MacLauncher/Monitor.swift"),
                        str(source / "MacLauncher/WBPUpdates.swift"),
                        str(source / "MacLauncher/SettingsTransfer.swift"),
                        str(source / "MacLauncher/StartApplication.swift"), "-o", str(target)],
                       check=True, timeout=120)
        # Seal the outer resources after signing the isolated nested client.
        subprocess.run(["/usr/bin/codesign", "--force", "--sign", "-", "--timestamp=none",
                        str(artifact)], check=True, timeout=30)
        verify(artifact)
    except subprocess.SubprocessError as exc:
        raise OSError("Native Wild Boar Proxy packaging failed") from exc


def verify(artifact: Path) -> None:
    if (artifact.resolve(strict=True) != artifact or
            not all((artifact / name).is_file() and (artifact / name).resolve() == artifact / name
                    for name in FILES) or not os.access(artifact / BOOTSTRAP, os.X_OK)):
        raise OSError("Invalid WBP bundle")
    subprocess.run(["/usr/bin/codesign", "--verify", "--strict", "--deep",
                    f'-R=identifier "{IDENTIFIER}"', str(artifact)],
                   check=True, stderr=subprocess.DEVNULL, timeout=30)
