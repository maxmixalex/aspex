"""The portable script uses production imports and bounded real pipe children."""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tools import windows_offline_selftest as smoke

ROOT = Path(__file__).resolve().parents[1]


class OfflineTests(unittest.TestCase):
    def test_package_hash_rejects_changed_bytes_and_parent_paths(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            data = b"exact production bytes"
            (root / "source.py").write_bytes(data)
            manifest = {
                "schema": "aspex.windows.offline-package.v1",
                "files": {"source.py": hashlib.sha256(data).hexdigest()},
            }
            (root / "package.json").write_text(json.dumps(manifest))
            self.assertEqual(smoke.verify_package(root)["files"], 1)
            (root / "source.py").write_bytes(data + b"x")
            with self.assertRaisesRegex(AssertionError, "hash differs"):
                smoke.verify_package(root)
            manifest["files"] = {"../source.py": hashlib.sha256(data).hexdigest()}
            (root / "package.json").write_text(json.dumps(manifest))
            with self.assertRaisesRegex(AssertionError, "Unsafe"):
                smoke.verify_package(root)

    def test_complete_production_imports_need_no_firmware_build_dependencies(self) -> None:
        code = (
            "import sys,importlib.abc;"
            f"sys.path.insert(0,{str(ROOT)!r});"
            "\nclass Reject(importlib.abc.MetaPathFinder):\n"
            " def find_spec(self, fullname, path=None, target=None):\n"
            "  if fullname.split('.')[0] in ('elftools','cryptography'):\n"
            "   raise AssertionError('Unnecessary build dependency: '+fullname)\n"
            "sys.meta_path.insert(0,Reject())\n"
            "from tools.windows_transaction_directory import Native,WindowsDirectory\n"
            "from finalizer.windows_output import _Job\n"
            "from tools.model_deploy_journal import Journal\n"
            "from firmware.delta_image import ranges\n"
            "assert ranges([1,2,4]) == [{'start':1,'count':2},{'start':4,'count':1}]\n"
            "assert 'elftools' not in sys.modules and 'cryptography' not in sys.modules\n"
        )
        subprocess.run([sys.executable, "-I", "-c", code], check=True, timeout=20)

    def test_real_pipe_gate_normal_and_killed_child_with_fake_job_boundary(self) -> None:
        # Linux exercises the portable harness only. Actual Job/NTFS success
        # still requires the production API on Windows.
        original_popen = subprocess.Popen
        events: list[str] = []
        children: dict[int, subprocess.Popen[bytes]] = {}

        class JobBoundary:
            def __init__(self) -> None:
                self.pid: int | None = None

            def assign(self, pid: int) -> None:
                self.pid = pid
                events.append("assigned")

            def close(self) -> None:
                events.append("closed")
                if self.pid is not None:
                    process = children[self.pid]
                    if process.poll() is None:
                        process.terminate()
                    self.pid = None

        def child(*args: object, **kwargs: object) -> subprocess.Popen[bytes]:
            self.assertEqual(len(args), 1)
            argv = args[0]
            self.assertIsInstance(argv, list)
            assert isinstance(argv, list)
            process = original_popen(
                [sys.executable, str(ROOT / "tools/windows_offline_selftest.py"), *argv[-2:]],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            children[process.pid] = process
            return process

        with (
            patch("finalizer.windows_output._Job", JobBoundary),
            patch("tools.windows_offline_selftest.subprocess.Popen", side_effect=child),
        ):
            normal = smoke.job_check("normal")
            killed = smoke.job_check("kill")
        self.assertEqual(normal["exit_code"], 0)
        self.assertNotEqual(killed["exit_code"], 0)
        self.assertTrue(normal["exit_confirmed"])
        self.assertTrue(killed["exit_confirmed"])
        self.assertEqual(events, ["assigned", "closed", "assigned", "closed"])


if __name__ == "__main__":
    unittest.main()
