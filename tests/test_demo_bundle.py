"""Private demo packaging keeps owner inputs isolated and paths relocatable."""

from __future__ import annotations

import gzip
import io
import json
import shutil
import tarfile
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from aspex_manager.model import ModelConfig
from tools.bundle_demo import (
    ARCHIVE_ROOT,
    PRIVATE_MARKER,
    ROOT,
    build,
    copy_seed,
    launcher,
    model_config,
    source_companion,
    verify_archive,
)
from tools.bundle_platform import json_bytes, sha256


def demo_fixture(path: Path, *, private: bool = True, relative: bool = True) -> None:
    config = model_config()
    if not relative:
        config["seed"] = "/old-workspace/nand.bin"
    entries = {
        "PRIVATE-OWNER-ONLY.txt": (PRIVATE_MARKER if private else "Public demo").encode(),
        "demo/session.json": json_bytes(config),
        "Start-Aspex.sh": launcher(),
        "Manager/bin/AspexManager": b"non-executed manager fixture",
        "EmuGII/qemu-system-arm": b"non-executed emulator fixture",
    }
    entries["SHA256SUMS"] = "".join(
        f"{sha256(data)}  {name}\n" for name, data in sorted(entries.items())
    ).encode()
    with zipfile.ZipFile(path, "w") as archive:
        for name, data in entries.items():
            info = zipfile.ZipInfo(ARCHIVE_ROOT + "/" + name)
            info.external_attr = 0o100755 << 16
            archive.writestr(info, data)


class OwnerDemoDistribution(unittest.TestCase):
    def test_private_output_is_rejected_inside_the_formal_checkout(self) -> None:
        unused = Path("must-not-be-read")
        with self.assertRaisesRegex(ValueError, "outside the source checkout"):
            build(
                manager=unused,
                binary=unused,
                binary_receipt=unused,
                build_dir=unused,
                firmware=unused,
                seed=unused,
                companion=unused,
                output=ROOT / "dist/private-demo-must-not-be-created",
            )

    def test_archives_reject_missing_private_designation_or_absolute_config(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            archive = Path(temporary) / "demo.zip"
            demo_fixture(archive)
            self.assertEqual(verify_archive(archive)["members"], 6)
            demo_fixture(archive, private=False)
            with self.assertRaisesRegex(ValueError, "private-firmware designation"):
                verify_archive(archive)
            demo_fixture(archive, relative=False)
            with self.assertRaisesRegex(ValueError, "relative paths"):
                verify_archive(archive)

    def test_real_model_config_remains_relocatable_after_first_save(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            original = base / "first-copy"
            config_path = original / "demo/session.json"
            config_path.parent.mkdir(parents=True)
            config_path.write_bytes(json_bytes(model_config()))
            with patch("aspex_manager.model.check_model", return_value={}):
                config = ModelConfig.load(config_path)
                config.seed = original / "demo/sessions/first-session/nand.bin"
                config.save()
                record = json.loads(config_path.read_text())
                self.assertEqual(record["seed"], "sessions/first-session/nand.bin")
                for key, value in record.items():
                    if key != "schema":
                        self.assertFalse(Path(value).is_absolute(), key)
                relocated = base / "moved copy"
                shutil.move(original, relocated)
                loaded = ModelConfig.load(relocated / "demo/session.json")
                self.assertEqual(loaded.seed, relocated / "demo/sessions/first-session/nand.bin")
                self.assertEqual(loaded.binary, relocated / "EmuGII/qemu-system-arm")

    def test_seed_copy_checks_geometry_and_retains_the_original(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            source = base / "closed-seed.bin.gz"
            data = bytes(range(32))
            source.write_bytes(gzip.compress(data, mtime=0))
            before = source.read_bytes()
            with patch("tools.model_checkpoint.NAND_BYTES", len(data)):
                result = copy_seed(source, base / "demo")
                self.assertEqual(result["nand_sha256"], sha256(data))
                self.assertEqual(source.read_bytes(), before)
                output = base / "demo/demo/private/nand-seed.bin.gz"
                self.assertEqual(gzip.decompress(output.read_bytes()), data)
                source.write_bytes(gzip.compress(data[:-1], mtime=0))
                with self.assertRaisesRegex(ValueError, "Expected"):
                    copy_seed(source, base / "truncated")

    def test_source_companion_must_match_model_source_and_build_receipt(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            (base / "emulator").mkdir()
            model_source = b"exact model source fixture"
            binary = b"exact emulator binary fixture"
            lock = json_bytes(
                {"critical_model_files": [{"path": "hw/model.c", "sha256": sha256(model_source)}]}
            )
            (base / "emulator/sources.lock.json").write_bytes(lock)
            receipt = base / "build-receipt.json"
            receipt.write_bytes(b"retained build receipt fixture")
            metadata = {
                "schema": "aspex.emulator.rtc-gpl-companion.v1",
                "binary_sha256": sha256(binary),
                "source_lock_sha256": sha256(lock),
                "build_receipt_sha256": sha256(receipt.read_bytes()),
                "complete_qemu_source_files": 1,
            }
            entries = {
                "source/qemu/hw/model.c": model_source,
                "bin/qemu-system-arm": binary,
                "source/sources.lock.json": lock,
                "build-receipt.json": receipt.read_bytes(),
                "PACKAGE.json": json_bytes(metadata),
                "LINKS.json": b"{}\n",
            }
            archive = base / "source.tar.gz"

            def write_source() -> None:
                with tarfile.open(archive, "w:gz") as output:
                    for name, data in entries.items():
                        item = tarfile.TarInfo("aspex-emugii/" + name)
                        item.size = len(data)
                        output.addfile(item, io.BytesIO(data))

            write_source()
            with patch("tools.bundle_demo.ROOT", base):
                result = source_companion(archive, sha256(binary), receipt)
                self.assertEqual(result["source_files"], 1)
                entries["source/qemu/hw/model.c"] = b"different model source"
                write_source()
                with self.assertRaisesRegex(ValueError, "model/source mismatch"):
                    source_companion(archive, sha256(binary), receipt)


if __name__ == "__main__":
    unittest.main()
