# SPDX-FileCopyrightText: 2026 Kirill Ponomarev
# SPDX-License-Identifier: AGPL-3.0-or-later

import io
import tarfile
import tempfile
import unittest
import zipfile
from pathlib import Path

from tools.check_python_artifacts import verify


class ArtifactTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dist = Path(tmp.name)
        self.wheel = self.dist / "app-1-py3-none-any.whl"
        self.sdist = self.dist / "app-1.tar.gz"
        self.pack_wheel()
        self.pack_source()

    def pack_wheel(self, *extra):
        with zipfile.ZipFile(self.wheel, "w") as archive:
            for name in ("wild_boar_proxy/web_design_ui/index.html",
                         "wild_boar_proxy/web_design_ui/assets/boar_mark.png", *extra):
                archive.writestr(name, b"example payload")

    def pack_source(self, *extra):
        with tarfile.open(self.sdist, "w:gz") as archive:
            for name in ("PKG-INFO", "pyproject.toml", *extra):
                entry = tarfile.TarInfo("app-1/" + name)
                entry.size = 3
                archive.addfile(entry, io.BytesIO(b"wbp"))

    def test_pair_and_required_assets(self):
        verify(self.dist)
        with zipfile.ZipFile(self.wheel, "w") as archive:
            archive.writestr("asset", b"sample")
        with self.assertRaisesRegex(ValueError, "missing web assets"):
            verify(self.dist)
        self.wheel.unlink()
        with self.assertRaisesRegex(ValueError, "expected one"):
            verify(self.dist)

    def test_invalid_tar_or_missing_gzip_trailer(self):
        valid = self.sdist.read_bytes()
        for value in (b"not an archive", self.wheel.read_bytes(), valid[:-4]):
            with self.subTest(length=len(value)), self.assertRaises((OSError, EOFError, tarfile.TarError)):
                self.sdist.write_bytes(value)
                verify(self.dist)

    def test_zip_crc_checked_even_with_readable_inventory(self):
        self.wheel.write_bytes(self.wheel.read_bytes().replace(b"example payload", b"changed payload"))
        with self.assertRaisesRegex(ValueError, "CRC"):
            verify(self.dist)

    def test_runtime_files_in_either_artifact_block_delivery(self):
        for pack in (self.pack_source, self.pack_wheel):
            for bad in (".env.local", "app/supervisor-state.json", "auth-source", "cache/file.pyc",
                        "backend-registry", "paths/private.key", "meta.pem", "secret.json"):
                with self.subTest(archive=pack.__name__, member=bad), self.assertRaises(ValueError):
                    pack(bad)
                    verify(self.dist)
                pack()

    def test_both_workflows_share_the_check_and_r5_captures_failure_before_tee(self):
        workflows = Path(__file__).resolve().parents[1] / ".github/workflows"
        command = "python3 tools/check_python_artifacts.py dist"
        release = (workflows / "release-ci.yml").read_text()
        r5 = (workflows / "r5-assurance-ci.yml").read_text()
        self.assertIn(command, release)
        self.assertNotIn("unzip -l", release)
        self.assertIn(command + ' 2>&1 | tee -a "$summary"\n            hygiene_code=${PIPESTATUS[0]}', r5)
        self.assertIn('if [ "$hygiene_code" -ne 0 ]; then failed=1; fi', r5)
