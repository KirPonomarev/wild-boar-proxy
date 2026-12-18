#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kirill Ponomarev
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Build a local Apple Silicon candidate. No login, installation or publishing."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import plistlib
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parents[1]
APP = "WildBoarProxy.app"
APPLICATIONS = Path("/Applications")
SOURCE = "https://github.com/KirPonomarev/wild-boar-proxy"
INPUTS = ("wild_boar_proxy", "wbp_codex_auth_command.py", "CANON.md", "README.md",
          "LICENSE", "NETWORK_SOURCE_OFFER.md", "THIRD_PARTY_NOTICES.md", "EXPERIMENT_NOTICE.md")
GUIDE = "Установка.txt"
NOTICES = ("LICENSE", "THIRD_PARTY_NOTICES.md", GUIDE)
LAUNCHER = "Contents/MacOS/WildBoarProxy"
HELPER = "Contents/Helpers/Codex Custom.app/Contents/MacOS/CodexCustom"
PROGRAMS = (
    LAUNCHER, HELPER,
    "Contents/Resources/Workflow.sh",
    "Contents/Resources/Python/bin/python3.14",
    "Contents/Resources/app/wbp_codex_auth_command.py",
)
CHANNELS = {"beta": "Тестовый", "stable": "Стабильный"}
VERSION = r"(?:0|[1-9][0-9]{0,5})"
MAX_DMG = 150 * 1024 * 1024
MIN_MACOS = "14.0"


def require(ok, message):
    if not ok:
        raise ValueError(message)


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def filename(version, channel):
    require(channel in CHANNELS and re.fullmatch(rf"{VERSION}\.{VERSION}\.{VERSION}", version),
            "Invalid version or channel")
    return f"WildBoarProxy-{version}-arm64-{channel}.dmg"


def git(*args):
    return subprocess.check_output(["git", "-C", str(ROOT), *args], text=True, timeout=60).strip()


def check_revision(expected):
    require(re.fullmatch("[0-9a-f]{40}", expected) and git("rev-parse", "HEAD") == expected,
            "Expected the exact source revision")
    require(not git("status", "--porcelain", "--untracked-files=normal"), "Use a clean checkout")


def snapshot(temp, sha):
    # The release never takes local ignored files from the developer's checkout.
    src = temp / "source"
    src.mkdir()
    git("archive", "--format=tar", "--output=" + str(temp / "tree.tar"), sha, "--", *INPUTS)
    with tarfile.open(temp / "tree.tar", "r:") as tree:
        for member in tree:
            require(member.isfile() or member.isdir(), "Unsupported source entry")
            tree.extract(member, src, filter="data")
    return src


def run(cmd, cwd, env, timeout=300):
    return subprocess.check_output(cmd, cwd=cwd, env=env, timeout=timeout, text=True)


def packet(value):
    data = json.loads(value)
    require(data.get("status") == "ok" and data.get("machine_error_code") == "OK"
            and data.get("exit_code", 0) == 0, "WBP check failed")
    return data


def package(src, temp, archive, env):
    command = [sys.executable, "-B", "-s", "-m", "wild_boar_proxy", "package", "launchable"]
    folder = temp / "build"
    packet(run(command + ["build", "--workflow-release", "--bundled-python-archive", str(archive),
                          "--output-dir", str(folder), "--json"], src, env, 600))
    manifest = folder / "launchable-package.manifest.json"
    status = packet(run(command + ["verify", "--workflow-release", "--manifest", str(manifest),
                                   "--json"], src, env))["package_result"]
    validate(status)
    return folder / APP, status


def validate(status):
    flags = ("workflow_release", "native_launcher", "checksum_match", "metadata_checksum_match",
             "standalone_runtime_embedded", "runtime_path_executable")
    require(all(status.get(key) is True for key in flags)
            and status.get("status") == "verified"
            and status.get("boundary_check") == {"status": "passed", "violating_entries": []}
            and status.get("public_bind_allowed") is False
            and status.get("starts_local_server") is False
            and status.get("runtime_dependency_strategy") == "embedded_cpython_arm64"
            and status.get("artifact_sha256_expected") == status.get("artifact_sha256_observed"),
            "Missing native, offline or integrity checks")
    for field in ("artifact_sha256_observed", "runtime_archive_sha256", "runtime_tree_sha256"):
        require(re.fullmatch("[0-9a-f]{64}", status[field]), "Invalid package digest")


def verify_target(executable, src, env):
    require(run(["/usr/bin/lipo", "-archs", str(executable)], src, env).strip() == "arm64", "Wrong chip")
    commands = run(["/usr/bin/otool", "-l", str(executable)], src, env)
    require(commands.count("cmd LC_BUILD_VERSION") == 1
            and re.findall(r"^\s*platform\s+(\S+)", commands, re.M | re.I) in (["1"], ["MACOS"], ["macos"])
            and re.findall(r"^\s*minos\s+(\S+)", commands, re.M) == [MIN_MACOS],
            "Unexpected macOS deployment target")


def verify_app(app, src, status, env):
    # These are files in our own fresh build, never code supplied as an update.
    launcher = app / LAUNCHER
    run(["/usr/bin/codesign", "--verify", "--strict", "--deep", str(app)], src, env)
    verify_target(launcher, src, env)
    verify_target(app / HELPER, src, env)
    info = plistlib.loads((app / "Contents/Info.plist").read_bytes())
    require(info["CFBundleShortVersionString"] == info["CFBundleVersion"] == status["version"]
            and info["CFBundleIdentifier"] == "com.kirponomarev.wildboarproxy.workflow",
            "Wrong app or version")
    require(info.get("LSMinimumSystemVersion") == MIN_MACOS, "Wrong macOS minimum in Info.plist")
    # macOS can attribute dictation in the child to its originating launcher.
    # Check the actual outer bundle as mounted, before accepting the image.
    usage = info.get("NSMicrophoneUsageDescription")
    require(isinstance(usage, str) and usage.strip(), "Missing microphone usage description for Custom")
    code = app / "Contents/Resources/app"
    for item in app.rglob("*"):
        mode = item.lstat().st_mode
        require(stat.S_ISREG(mode) or stat.S_ISDIR(mode), "Unexpected file type")
        if stat.S_ISREG(mode) and item.is_relative_to(code):
            require(digest(src / item.relative_to(code)) == digest(item), "Source mismatch")
    for notice in ("app/wild_boar_proxy/Graphite/OFL.md", "Python/lib/python3.14/LICENSE.txt"):
        require((app / "Contents/Resources" / notice).stat().st_size > 0, "Missing third-party license")
    require(any((app / "Contents/Resources/Python/licenses").glob("*.txt")), "Missing Python notices")
    observed = run([sys.executable, "-B", "-s", "-c",
                    "from pathlib import Path; import sys; from wild_boar_proxy import runtime,mac_python; "
                    "p=Path(sys.argv[1]); mac_python.verify(p); print(runtime.hash_directory_files(p))",
                    str(app)], src, env)
    require(observed.strip() == status["artifact_sha256_observed"], "Mounted app differs from build")
    result = packet(run([str(launcher), "--smoke-web-shell-json"], Path(env["HOME"]), env))
    require(result["server"]["workflow_only"] is True
            and result["first_screen"]["account_reads_blocked"] is True
            and result["server"]["public_bind_allowed"] is False, "Unexpected startup behavior")


def guide(version, channel, sha):
    return f"""Wild Boar Proxy {version} · Apple Silicon · {CHANNELS[channel]} канал

1. Цель сборки WBP — macOS {MIN_MACOS} и новее. Штатный клиент устанавливается
   отдельно и может требовать более новую систему. Сверьте SHA-256 образа
   с суммой от отправителя. Контрольная сумма не подтверждает издателя.
2. Перед обновлением дождитесь завершения запросов, сохраните черновики,
   закройте отдельное окно Custom. Если в меню «Файл» есть пункт
   «Сохранить настройки команды…», проверьте содержимое копии перед записью.
   Закройте WBP. Оставьте прежний образ для возврата.
3. Перетащите WildBoarProxy.app на ярлык Applications в образе
   или в папку «Программы» в Finder. При обновлении замените прежнюю
   копию. Если названия файлов различаются, проверьте версии через ⌘I
   и оставьте в «Программах» одну актуальную копию. Извлеките образ.
   Запустите Кабана из «Программ» и проверьте версию в меню
   «Wild Boar Proxy → О программе» или в «Диагностике».
   Подпись локальная (ad hoc), без проверки издателя Apple. Если macOS
   не может проверить разработчика, прочтите инструкцию Apple для
   доверенных загрузок. https://support.apple.com/ru-ru/102445
   При ошибке целостности или угрозе остановите установку.
   Оставьте защиту macOS включённой.
4. Если WBP предложит «Скачать Codex», нажмите кнопку и установите
   ChatGPT для macOS в папку «Программы». Вернитесь в WBP и нажмите «Обновить».
   Войдите в отдельный профиль. Сверьте имя перед подтверждением.
   Начните с «Только Codex». Для подключения другой модели по желанию
   возьмите ключ у её сервиса и откройте «Настройки → Провайдеры».
   Вызовы внешних моделей могут быть платными.
5. Если обновление не подходит, закройте WBP и Custom и верните прежнюю
   совместимую сборку. Сохраните локальные профили. Перед возвратом
   проверьте совместимость форматов в примечаниях к версии.

WBP — независимый проект. Лицензия AGPL-3.0-or-later в файле LICENSE.
Исходный код этой сборки и примечания
{SOURCE}/tree/{sha}
"""


def media_permissions(media, *, prepare=False):
    """Set modes only in private staging. Check them independently on the mounted image."""
    app = media / APP
    require(stat.S_ISDIR(app.lstat().st_mode), "Unexpected app file type")
    programs = {app / name for name in PROGRAMS}
    notices = {media / name for name in NOTICES}
    modes = {}
    for path in (app, *app.rglob("*"), *notices):
        info = path.lstat()
        if stat.S_ISDIR(info.st_mode):
            require(path not in programs and path not in notices, "Unexpected directory")
            modes[path] = 0o755
        else:
            require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1, "Unexpected media file type")
            modes[path] = 0o755 if path in programs else 0o644
    require(programs.issubset(modes), "Missing packaged program")
    for path, mode in modes.items():
        if prepare and stat.S_IMODE(path.lstat().st_mode) != mode:
            path.chmod(mode)
        require(stat.S_IMODE(path.lstat().st_mode) == mode, "Incorrect media mode")


def disk_image(src, temp, env, app, status, target, instructions):
    media, mount = temp / "media", temp / "mounted"
    installed = temp / "Install Check/Applications"
    media.mkdir()
    media.chmod(0o755)
    mount.mkdir()
    app.rename(media / APP)
    for name in ("LICENSE", "THIRD_PARTY_NOTICES.md"):
        shutil.copyfile(src / name, media / name)
    (media / GUIDE).write_text(instructions, encoding="utf-8")
    (media / APPLICATIONS.name).symlink_to(APPLICATIONS, target_is_directory=True)
    media_permissions(media, prepare=True)
    hdi = "/usr/bin/hdiutil"
    run([hdi, "create", "-quiet", "-volname", "WBP " + status["version"], "-srcfolder", str(media),
         "-format", "UDZO", "-fs", "HFS+", "-o", str(target)], temp, env)
    run([hdi, "verify", "-quiet", str(target)], temp, env)
    run([hdi, "attach", "-quiet", "-readonly", "-nobrowse", "-mountpoint", str(mount), str(target)], temp, env)
    try:
        shortcut = mount / APPLICATIONS.name
        require(shortcut.is_symlink() and os.readlink(shortcut) == str(APPLICATIONS),
                "Unexpected Applications shortcut")
        media_permissions(mount)
        installed.mkdir(parents=True)
        for name in NOTICES:
            require(digest(mount / name) == digest(media / name), "Missing or changed notice")
            shutil.copy2(mount / name, installed / name)
        run(["/usr/bin/ditto", str(mount / APP), str(installed / APP)], temp, env)
    finally:
        run([hdi, "detach", "-quiet", str(mount)], temp, env)
    media_permissions(installed)
    verify_app(installed / APP, src, status, env)


def index(image, status, channel, sha):
    require(image.is_file() and not image.is_symlink() and 0 < image.stat().st_size <= MAX_DMG,
            "Expected one complete disk image")
    require(image.name == filename(status["version"], channel), "Channel or filename mismatch")
    receipt = {
        "schema": 1, "product": "WildBoarProxy", "version": status["version"],
        "platform": "macos", "arch": "arm64", "channel": channel, "source_commit": sha,
        "macos_deployment_target": MIN_MACOS,
        "source_url": f"{SOURCE}/tree/{sha}", "file": image.name, "size": image.stat().st_size,
        "sha256": digest(image), "bundle_sha256": status["artifact_sha256_observed"],
        "python_archive_sha256": status["runtime_archive_sha256"], "signature": "ad-hoc",
        "notarized": False,
    }
    image.with_suffix(".dmg.sha256").write_text(f"{receipt['sha256']}  {image.name}\n", encoding="ascii")
    image.with_suffix(".json").write_text(json.dumps(receipt, sort_keys=True, indent=2) + "\n", encoding="ascii")
    return receipt


def verify_files(folder, receipt):
    image = folder / filename(receipt["version"], receipt["channel"])
    checksum, summary = image.with_suffix(".dmg.sha256"), image.with_suffix(".json")
    require(set(folder.iterdir()) == {image, checksum, summary}, "Unexpected release files")
    require(all(p.is_file() and not p.is_symlink() for p in (image, checksum, summary)),
            "Invalid release file type")
    require(receipt["file"] == image.name and image.stat().st_size == receipt["size"]
            and digest(image) == receipt["sha256"]
            and checksum.read_bytes() == f"{receipt['sha256']}  {image.name}\n".encode("ascii")
            and json.loads(summary.read_bytes()) == receipt, "Release files disagree")


def build(expected, archive, destination, channel):
    require(sys.platform == "darwin" and platform.machine() == "arm64" and sys.version_info >= (3, 14),
            "Use Apple Silicon macOS with Python 3.14+ and zstd support")
    check_revision(expected)
    parent = destination.parent.resolve(strict=True)
    require(not parent.is_relative_to(ROOT) and not destination.exists() and not destination.is_symlink(),
            "Choose a new directory outside the checkout")
    require(not archive.is_symlink(), "Use the pinned archive directly")
    archive = archive.resolve(strict=True)
    with tempfile.TemporaryDirectory(prefix="wbp-dmg-", dir=parent) as work:
        temp = Path(work)
        src = snapshot(temp, expected)
        home = temp / "home"
        home.mkdir(mode=0o700)
        scratch = temp / "tmp"
        scratch.mkdir(mode=0o700)
        env = {"HOME": str(home), "CFFIXED_USER_HOME": str(home),
               "TMPDIR": str(scratch), "PATH": "/usr/bin:/bin:/usr/sbin:/sbin",
               "LANG": "en_US.UTF-8", "PYTHONDONTWRITEBYTECODE": "1"}
        app, status = package(src, temp, archive, env)
        files = temp / "output"
        files.mkdir()
        image = files / filename(status["version"], channel)
        disk_image(src, temp, env, app, status, image, guide(status["version"], channel, expected))
        receipt = index(image, status, channel, expected)
        verify_files(files, receipt)
        check_revision(expected)
        # Keep scratch manifests and machine-specific paths out of the three deliverables.
        destination.mkdir(mode=0o700)
        for part in files.iterdir():
            part.rename(destination / part.name)
        verify_files(destination, receipt)
    return receipt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--expected-commit", required=True)
    parser.add_argument("--archive", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--channel", choices=CHANNELS, default="beta")
    args = parser.parse_args()
    try:
        receipt = build(args.expected_commit, args.archive, args.output, args.channel)
    except (OSError, KeyError, TypeError, ValueError, tarfile.TarError, subprocess.SubprocessError) as exc:
        print(json.dumps({"status": "blocked", "machine_error_code": "WBP_DMG_FAILED",
                          "error": type(exc).__name__}), file=sys.stderr)
        return 1
    print(json.dumps({"status": "ok", "machine_error_code": "OK", "artifact": receipt}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
