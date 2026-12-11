"""Distribution patches must not silently select or relabel native modules."""

from __future__ import annotations

import re
import tempfile
import unittest
from pathlib import Path

from aspex_manager import VERSION
from tools.versions import module_version, project_versions


class VersionIdentity(unittest.TestCase):
    def test_manager_matches_project_and_native_version_is_explicit(self) -> None:
        versions = project_versions(Path(__file__).resolve().parents[1])
        self.assertEqual(VERSION, versions.distribution)
        self.assertEqual(versions.distribution, "3.1.0")
        self.assertEqual(versions.runtime, "3.1.52")
        self.assertEqual(versions.runtime_module, 0x30134)
        header = (
            Path(__file__).resolve().parents[1] / "bootstrap/include/aspex_boot.h"
        ).read_text()
        display = re.search(r"#define AX_PLATFORM_DISPLAY_VERSION (0x[0-9A-Fa-f]+)u", header)
        self.assertIsNotNone(display)
        assert display is not None
        self.assertEqual(int(display[1], 16), module_version(versions.distribution))

    def test_native_version_fields_never_truncate(self) -> None:
        self.assertEqual(module_version("65535.255.255"), 0xFFFFFFFF)
        for version in ("65536.0.0", "1.256.0", "1.0.256", "0.0.0", "2.01.0", "2.1"):
            with self.subTest(version=version), self.assertRaises(ValueError):
                module_version(version)

    def test_host_version_is_not_limited_by_native_fields(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "pyproject.toml").write_text(
                '[project]\nversion = "65536.0.0"\n[tool.aspex]\nruntime-version = "2.1.0"\n'
            )
            versions = project_versions(root)
            self.assertEqual(versions.distribution, "65536.0.0")
            self.assertEqual(versions.runtime_module, 0x20100)


if __name__ == "__main__":
    unittest.main()
