"""Reader host kit must run outside the checkout with no hidden imports."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

from hardware.reader.package import HERE, ROOT, package
from tests.test_reader_host import image_fixture
from tools.json_data import object_value


class ReaderKit(unittest.TestCase):
    def test_standalone_imports_image_and_software_contracts(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            payload = directory / "payload"
            payload.mkdir()
            raw, record = image_fixture()
            record["source_sha256"] = {
                "hardware/reader/protocol.c": hashlib.sha256(
                    (HERE / "protocol.c").read_bytes()
                ).hexdigest()
            }
            record["elf_sha256"] = hashlib.sha256(b"ELF fixture").hexdigest()
            for name, data in {
                "build.json": json.dumps(record).encode(),
                "aspex-nand-reader.sb": raw,
                "aspex-nand-reader.bin": bytes(range(128)),
                "aspex-nand-reader.elf": b"ELF fixture",
                "aspex-nand-reader.map": b"map fixture",
            }.items():
                (payload / name).write_bytes(data)
            archive = directory / "kit.zip"
            receipt = package(payload / "build.json", archive)
            self.assertFalse(receipt["physical_device_acceptance"])
            extracted = directory / "extracted"
            with zipfile.ZipFile(archive) as kit:
                kit.extractall(extracted)
            host = extracted / "aspex-reader-dev"
            self.assertFalse(host.is_relative_to(ROOT))
            for relative, digest in object_value(receipt["sha256"]).items():
                self.assertEqual(hashlib.sha256((host / relative).read_bytes()).hexdigest(), digest)
            reader = host / "hardware/reader"
            self.assertTrue((reader / "v2/check.py").is_file())
            # Resolve the real MSBuild source closure in the extracted kit.
            project = ET.parse(reader / "csharp-reader-v2/ReaderV2.csproj")
            for item in project.findall(
                ".//{http://schemas.microsoft.com/developer/msbuild/2003}Compile"
            ):
                name = (
                    item.attrib["Include"]
                    .replace("$(MetadataRoot)", "../csharp-metadata-v2")
                    .replace("\\", "/")
                )
                matches = list((reader / "csharp-reader-v2").glob(name))
                self.assertTrue(matches, name)
                self.assertTrue(
                    all(path.is_file() and path.resolve().is_relative_to(host) for path in matches)
                )
            self.assertFalse(list((reader / "csharp-reader-v2").glob("*.exe")))
            environment = dict(os.environ)
            environment.pop("PYTHONPATH", None)
            for arguments in (
                ["-m", "hardware.reader", "verify", "--manifest", "payload/build.json"],
                ["-m", "unittest", "discover", "-s", "tests", "-p", "test_reader_host.py"],
                ["hardware/reader/v2/check.py", "--help"],
            ):
                result = subprocess.run(
                    [sys.executable, *arguments],
                    cwd=host,
                    env=environment,
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            record["protocol_version"] = 2
            (payload / "build.json").write_text(json.dumps(record))
            with self.assertRaisesRegex(ValueError, "default v1 payload"):
                package(payload / "build.json", directory / "wrong-profile.zip")
            self.assertFalse((directory / "wrong-profile.zip").exists())
            record.pop("protocol_version")
            record["source_sha256"] = {"hardware/reader/protocol.c": "not-the-source-hash"}
            (payload / "build.json").write_text(json.dumps(record))
            with self.assertRaisesRegex(ValueError, "source differs"):
                package(payload / "build.json", directory / "bad.zip")
            self.assertFalse((directory / "bad.zip").exists())


if __name__ == "__main__":
    unittest.main()
