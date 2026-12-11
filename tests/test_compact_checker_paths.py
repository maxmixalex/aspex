"""Compact checkers resolve only the extracted or explicitly selected SDK."""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
COMPACT = ROOT / "companions/eigen-cas/compact"
CHECKERS = (
    "check_eigensym.py",
    "check_eigensym_engine.py",
    "check_eigensym_phase.py",
    "check_decimal.py",
)
DEPENDENCIES = (
    "check_engine.py",
    "check_phase.py",
    "check_capacity.py",
    "check_paged_math.py",
    "native_phase_sampler.py",
    "phase_sampler.c",
)
SDK_FILES = ("tools/axrt.py", "tools/arm_image.py", "sdk/overlay.ld")
PROBE = """
import json
import sys
from pathlib import Path
sys.path[0] = sys.argv[1]
import check_eigensym
import check_engine
import tools.axrt
from check_phase import create_arm_machine
from native_phase_sampler import NativePhaseSampler
from unicorn import UC_ARCH_ARM, UC_MODE_ARM
machine = create_arm_machine(UC_ARCH_ARM, UC_MODE_ARM)
sampler = NativePhaseSampler(machine, 0x1000, 0x100, 1)
sampler.close()
print(json.dumps({
    "project": str(check_engine.PROJECT),
    "leaf_project": str(check_eigensym.PROJECT),
    "axrt": str(Path(tools.axrt.__file__).resolve()),
    "sampler_source": str(Path(sys.argv[1]) / "phase_sampler.c"),
}))
"""


def unpack_sources(root: Path, *, checkout: bool = False) -> tuple[Path, Path]:
    """Archive real dependency files; no stubs or original-checkout search paths."""
    companion = "checkout/companions/eigen-cas" if checkout else "eigen-cas-source"
    project = "checkout" if checkout else companion + "/aspex-sdk-snapshot"
    members = {
        companion + "/compact/" + name: (COMPACT / name).read_bytes()
        for name in (*CHECKERS, *DEPENDENCIES)
    }
    members.update({project + "/" + name: (ROOT / name).read_bytes() for name in SDK_FILES})
    packed = io.BytesIO()
    with tarfile.open(fileobj=packed, mode="w:gz") as archive:
        for name, data in members.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            archive.addfile(info, io.BytesIO(data))
    packed.seek(0)
    with tarfile.open(fileobj=packed, mode="r:gz") as archive:
        archive.extractall(root, filter="data")
    return root / companion / "compact", root / project


class CompactCheckerPathsTests(unittest.TestCase):
    def check_startup(self, root: Path, compact: Path, project: Path, *, override: bool) -> None:
        cwd = root / "unrelated-working-directory"
        cwd.mkdir()
        environment = {
            key: value
            for key, value in os.environ.items()
            if key not in ("ASPEX_SOURCE", "PYTHONPATH")
        }
        environment.update(PYTHONPATH="", PYTHONDONTWRITEBYTECODE="1")
        if override:
            environment["ASPEX_SOURCE"] = str(project)
        for name in CHECKERS:
            with self.subTest(checker=name):
                result = subprocess.run(
                    [sys.executable, str(compact / name), "--help"],
                    cwd=cwd,
                    env=environment,
                    text=True,
                    capture_output=True,
                    check=False,
                    timeout=30,
                )
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertIn("usage:", result.stdout)
        probe = subprocess.run(
            [sys.executable, "-c", PROBE, str(compact)],
            cwd=cwd,
            env=environment,
            text=True,
            capture_output=True,
            check=False,
            timeout=30,
        )
        self.assertEqual(probe.returncode, 0, probe.stdout + probe.stderr)
        self.assertEqual(
            json.loads(probe.stdout),
            {
                "project": str(project.resolve()),
                "leaf_project": str(project.resolve()),
                "axrt": str((project / "tools/axrt.py").resolve()),
                "sampler_source": str(compact / "phase_sampler.c"),
            },
        )

    def test_extracted_snapshot_without_checkout_on_search_path(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aspex-checker-snapshot-") as temporary:
            root = Path(temporary)
            compact, project = unpack_sources(root)
            self.check_startup(root, compact, project, override=False)

    def test_explicit_sdk_override_precedes_snapshot(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aspex-checker-override-") as temporary:
            root = Path(temporary)
            compact, snapshot = unpack_sources(root)
            project = root / "explicit-sdk"
            snapshot.rename(project)
            (snapshot / "tools").mkdir(parents=True)
            (snapshot / "tools/__init__.py").write_text(
                'raise RuntimeError("Ignored explicit ASPEX_SOURCE")\n'
            )
            self.check_startup(root, compact, project, override=True)

    def test_checkout_layout_without_snapshot(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aspex-checker-checkout-") as temporary:
            root = Path(temporary)
            compact, project = unpack_sources(root, checkout=True)
            self.check_startup(root, compact, project, override=False)


if __name__ == "__main__":
    unittest.main()
