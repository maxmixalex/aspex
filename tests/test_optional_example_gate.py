"""The optional-example gate follows build receipts and rejects mixed inputs."""

from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from runtime.tools.axf import parse
from tests.test_distribution import executable
from tools.project import optional_example_command


def fixture(folder: Path) -> tuple[Path, Path, Path, Path]:
    source, build, dist = folder / "source", folder / "build", folder / "dist"
    manifest = source / "sdk/examples/optional-libraries/manifest.json"
    manifest.parent.mkdir(parents=True)
    build.mkdir()
    dist.mkdir()
    # A later artifact name must not require another hard-coded quality command.
    artifact = "optional-sdk-future-version"
    manifest.write_text(
        json.dumps({"apps": [{"artifact": artifact, "app_id": 9, "app_version": 0x10000}]})
    )
    axf, elf = dist / f"{artifact}.axf", build / f"{artifact}.elf"
    axf.write_bytes(executable())
    elf.write_bytes(b"matching ELF receipt fixture")
    record = {
        **parse(axf.read_bytes()).metadata,
        "artifact": artifact,
        "sha256": hashlib.sha256(axf.read_bytes()).hexdigest(),
        "elf_sha256": hashlib.sha256(elf.read_bytes()).hexdigest(),
        "elf_bytes": elf.stat().st_size,
        "core_link_inputs": [],
    }
    (build / "build-report.json").write_text(
        json.dumps(
            {
                "applications": [record],
                "core_link_inputs": [],
                "source_sha256": {
                    manifest.relative_to(source).as_posix(): hashlib.sha256(
                        manifest.read_bytes()
                    ).hexdigest()
                },
            }
        )
    )
    return source, build, axf, elf


class OptionalExampleGate(unittest.TestCase):
    def test_version_change_keeps_matching_elf_and_complete_fixture(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aspex-optional-gate-") as temporary:
            folder = Path(temporary)
            source, build, axf, elf = fixture(folder)
            output = folder / "arm-contract"
            command = optional_example_command(build, axf.parent, output, source=source)
            self.assertEqual(Path(command[2]).name, "check_optional_arm.py")
            self.assertEqual(command[1], "-I")
            self.assertEqual(command[command.index("--axf") + 1], str(axf))
            self.assertEqual(command[command.index("--elf") + 1], str(elf))
            self.assertEqual(command[command.index("--out") + 1], str(output))

    def test_mixed_axf_elf_or_source_receipts_are_rejected(self) -> None:
        for changed in ("axf", "elf", "source"):
            with self.subTest(changed=changed):
                with tempfile.TemporaryDirectory(prefix="aspex-optional-gate-") as temporary:
                    folder = Path(temporary)
                    source, build, axf, elf = fixture(folder)
                    path = {
                        "axf": axf,
                        "elf": elf,
                        "source": source / "sdk/examples/optional-libraries/manifest.json",
                    }[changed]
                    path.write_bytes(path.read_bytes() + b" ")
                    with self.assertRaisesRegex(ValueError, "differs from its receipt"):
                        optional_example_command(build, axf.parent, folder / "out", source=source)


if __name__ == "__main__":
    unittest.main()
