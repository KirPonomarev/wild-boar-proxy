# SPDX-FileCopyrightText: 2026 Kirill Ponomarev
# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from dataclasses import dataclass
import platform
from typing import Any, Callable, Protocol


WORKFLOW_DESKTOP_RELEASE_VERSION = "0.9.21"
MACOS_DEPLOYMENT_TARGET = "14.0"


def swift_target() -> str:
    # Pin both AppKit binaries independently of the SDK on the build Mac.
    return f"{platform.machine()}-apple-macosx{MACOS_DEPLOYMENT_TARGET}"


class PackagingPaths(Protocol):
    pass


@dataclass(frozen=True)
class PackagingDependencies:
    run_package_experimental_build_impl: Callable[..., dict[str, Any]]
    run_package_experimental_verify_impl: Callable[..., dict[str, Any]]
    run_package_launchable_build_impl: Callable[..., dict[str, Any]]
    run_package_launchable_verify_impl: Callable[..., dict[str, Any]]


def run_package_experimental_build(
    paths: PackagingPaths,
    output_dir_raw: str,
    *,
    dependencies: PackagingDependencies,
) -> dict[str, Any]:
    return dependencies.run_package_experimental_build_impl(paths, output_dir_raw)


def run_package_experimental_verify(
    paths: PackagingPaths,
    manifest_raw: str,
    *,
    dependencies: PackagingDependencies,
) -> dict[str, Any]:
    return dependencies.run_package_experimental_verify_impl(paths, manifest_raw)


def run_package_launchable_build(
    paths: PackagingPaths,
    output_dir_raw: str,
    *,
    runtime_executable_raw: str | None,
    dependencies: PackagingDependencies,
    workflow_release: bool = False,
    bundled_python_archive: str | None = None,
) -> dict[str, Any]:
    return dependencies.run_package_launchable_build_impl(
        paths,
        output_dir_raw,
        runtime_executable_raw=runtime_executable_raw,
        **({"bundled_python_archive": bundled_python_archive} if bundled_python_archive is not None else {}),
        **({"workflow_release": True} if workflow_release else {}),
    )


def run_package_launchable_verify(
    paths: PackagingPaths,
    manifest_raw: str,
    *,
    dependencies: PackagingDependencies,
    workflow_release: bool = False,
) -> dict[str, Any]:
    return dependencies.run_package_launchable_verify_impl(
        paths, manifest_raw, **({"workflow_release": True} if workflow_release else {}),
    )
