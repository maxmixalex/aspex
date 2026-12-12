"""The portable script uses production imports and bounded real pipe children."""

from __future__ import annotations

import hashlib
import json
import os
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

    def job_case(self, mode: str, effect: str) -> dict[str, object]:
        # This runs real pipe children, but replaces the OS Job boundary only.
        # It does not claim native Windows validation on the host platform.
        original_popen = subprocess.Popen
        children: dict[int, subprocess.Popen[bytes]] = {}
        events: list[str] = []

        class JobBoundary:
            def __init__(self) -> None:
                self.pid: int | None = None

            def assign(self, pid: int) -> None:
                self.pid = pid
                events.append("assigned")
                if effect == "membership-failure":
                    raise OSError("Job membership was not confirmed")

            def close(self) -> None:
                events.append("closed")
                if self.pid is not None and effect != "no-effect":
                    process = children[self.pid]
                    if process.poll() is None:
                        process.terminate()
                    self.pid = None

        def child(*args: object, **kwargs: object) -> subprocess.Popen[bytes]:
            self.assertEqual(len(args), 1)
            argv = args[0]
            self.assertIsInstance(argv, list)
            assert isinstance(argv, list)
            command = [sys.executable, str(ROOT / "tools/windows_offline_selftest.py"), *argv[-2:]]
            if effect in ("zero-exit", "premature"):
                code = "import signal,sys\n"
                if effect == "zero-exit":
                    code += "signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))\n"
                code += (
                    "sys.stdout.buffer.write(b'READY\\n');sys.stdout.buffer.flush()\n"
                    "assert sys.stdin.buffer.read(1)==b'G'\n"
                    "sys.stdout.buffer.write(b'ACK\\n');sys.stdout.buffer.flush()\n"
                )
                if effect == "zero-exit":
                    code += "sys.stdin.buffer.read(1)\nraise SystemExit(66)\n"
                command = [sys.executable, "-c", code]
            process = original_popen(
                command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE
            )
            children[process.pid] = process
            return process

        try:
            with (
                patch("finalizer.windows_output._Job", JobBoundary),
                patch("tools.windows_offline_selftest.subprocess.Popen", side_effect=child),
                patch.object(smoke, "WAIT_SECONDS", 2.0),
            ):
                result = smoke.job_check(mode)
            self.assertEqual(events, ["assigned", "closed"])
            return result
        finally:
            self.assertTrue(children)
            self.assertTrue(all(process.poll() is not None for process in children.values()))

    def test_real_pipe_gate_normal_and_killed_child_with_fake_job_boundary(self) -> None:
        normal = self.job_case("normal", "terminate")
        killed = self.job_case("kill", "terminate")
        self.assertEqual(normal["exit_code"], 0)
        for result in (normal, killed):
            self.assertTrue(result["job_membership_confirmed"])
            self.assertTrue(result["alive_before_exit_action"])
            self.assertTrue(result["stdin_open_until_exit"])
            self.assertTrue(result["exit_confirmed"])
        self.assertTrue(normal["finish_command_sent"])
        self.assertFalse(killed["finish_command_sent"])

    @unittest.skipUnless(os.name == "posix", "Portable zero-exit signal fixture")
    def test_close_terminated_real_child_may_report_zero(self) -> None:
        result = self.job_case("kill", "zero-exit")
        self.assertEqual(result["exit_code"], 0)
        self.assertTrue(result["exit_confirmed"])
        self.assertFalse(result["finish_command_sent"])

    def test_already_exited_child_is_not_kill_on_close_success(self) -> None:
        with self.assertRaisesRegex(AssertionError, "remain alive"):
            self.job_case("kill", "premature")

    def test_close_without_termination_fails_even_after_cleanup_kills_child(self) -> None:
        with self.assertRaises(subprocess.TimeoutExpired):
            self.job_case("kill", "no-effect")

    def test_unconfirmed_membership_fails_before_gate(self) -> None:
        with self.assertRaisesRegex(OSError, "membership"):
            self.job_case("kill", "membership-failure")

    def test_job_only_skips_ntfs_and_normal_job_and_reports_exact_scope(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            with (
                patch.object(sys, "platform", "win32"),
                patch(
                    "tools.windows_offline_selftest.platform.platform",
                    return_value="Windows-test-boundary",
                ),
                patch("tools.windows_offline_selftest.platform.version", return_value="test"),
                patch.object(sys, "addaudithook"),
                patch.object(smoke, "verify_package", return_value={"files": 20}),
                patch.object(smoke, "local_checks") as local,
                patch.object(smoke, "job_check", return_value={"exit_confirmed": True}) as job,
            ):
                self.assertEqual(smoke.run(root, job_only=True), 0)
            local.assert_not_called()
            job.assert_called_once_with("kill")
            files = list((root / "results").glob("*/result.json"))
            self.assertEqual(len(files), 1)
            facts = json.loads(files[0].read_text())
            self.assertEqual(facts["scope"], "job-kill-on-close-only")
            self.assertFalse(facts["ntfs_checks_run"])
            self.assertFalse(facts["normal_job_check_run"])
            self.assertFalse(facts["usb_accessed"])
            self.assertEqual(
                [row["check"] for row in facts["results"]],
                ["package_identity", "windows_x64", "job_kill_on_close"],
            )

    def test_job_only_command_line_and_unknown_option(self) -> None:
        with patch.object(smoke, "run", return_value=23) as run:
            with patch.object(sys, "argv", ["selftest", "--job-only"]):
                self.assertEqual(smoke.main(), 23)
            self.assertTrue(run.call_args.kwargs["job_only"])
            run.reset_mock()
            with patch.object(sys, "argv", ["selftest", "--unknown"]):
                self.assertEqual(smoke.main(), 64)
            run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
