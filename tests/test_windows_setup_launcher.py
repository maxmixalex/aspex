"""Windows process-level checks for the one-entry reviewed setup launcher."""

from __future__ import annotations

import hashlib
import os
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "hardware/updater/csharp-fixed/StartReviewedSetup.ps1"
FIXED_LOADER = "0e26da2da9984261544870e77469b9f4680cea9e1d1eca98e6c4ac9c0e15170b"
PROBE = r"""
using System;
using System.IO;
using System.Text;
class Probe {
    static int Main(string[] args) {
        Console.OutputEncoding = new UTF8Encoding(false);
        string root = Environment.GetEnvironmentVariable("ASPEX_LAUNCH_TEST_ROOT");
        if (args.Length != 0) {
            File.WriteAllLines(Path.Combine(root, "manager-args.txt"), args, new UTF8Encoding(false));
            return 0;
        }
        File.WriteAllText(Path.Combine(root, "loader-started.txt"), "started");
        Console.Write("Type LOAD FIXED UPDATER to continue: ");
        if (Console.ReadLine() != "LOAD FIXED UPDATER") return 7;
        string directory = Path.Combine(root, "\u5f53\u524d \u8fde\u63a5");
        Directory.CreateDirectory(directory);
        string receipt = Path.Combine(directory, "load-receipt.json");
        File.WriteAllText(receipt, "{}", new UTF8Encoding(false));
        File.WriteAllText(Path.Combine(directory, "run.jsonl"), "{}\n", new UTF8Encoding(false));
        Console.WriteLine();
        Console.WriteLine(receipt);
        return 0;
    }
}
"""


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


@unittest.skipUnless(sys.platform == "win32", "Requires Windows PowerShell and .NET Framework")
class SetupLauncherTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name) / "Aspex space \u6d4b\u8bd5"
        self.root.mkdir()
        compiler = Path(os.environ["SYSTEMROOT"]) / ("Microsoft.NET/Framework64/v4.0.30319/csc.exe")
        if not compiler.is_file():
            self.skipTest("The Windows .NET Framework compiler is unavailable")
        source = self.root / "Probe.cs"
        source.write_text(PROBE, encoding="ascii")
        executable = self.root / "Probe.exe"
        subprocess.run(
            [str(compiler), "/nologo", f"/out:{executable}", str(source)],
            check=True,
            capture_output=True,
        )
        for destination in (
            "files/Manager/AspexManager.exe",
            "files/Loader/Aspex.FixedUpdater.Candidate.exe",
        ):
            path = self.root / destination
            path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(executable, path)
        self.manager = self.root / "files/Manager/AspexManager.exe"
        self.admission = self.root / "files/admission/prepare.json"
        self.admission.parent.mkdir()
        self.admission.write_text("{}", encoding="ascii")
        (self.root / "files/deployment.json").write_text("{}", encoding="ascii")
        (self.root / "files/backup").mkdir()
        # Replace only the compiled asset identity in this isolated fixture.
        # The production launcher has no option to select a different Loader.
        script = SCRIPT.read_text(encoding="utf-8-sig")
        self.assertEqual(script.count(FIXED_LOADER), 1)
        self.script = self.root / "Launcher.ps1"
        self.script.write_text(
            script.replace(FIXED_LOADER, digest(executable)), encoding="utf-8-sig"
        )
        self.environment = {**os.environ, "ASPEX_LAUNCH_TEST_ROOT": str(self.root)}

    def command(self, *, manager_sha: str | None = None) -> list[str]:
        return [
            "powershell.exe",
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(self.script),
            "-PackageRoot",
            str(self.root),
            "-ManagerSha256",
            manager_sha or digest(self.manager),
            "-AdmissionSha256",
            digest(self.admission),
        ]

    def test_prompt_is_visible_before_input_and_exact_unicode_result_is_forwarded(self) -> None:
        process = subprocess.Popen(
            self.command(),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            env=self.environment,
        )
        self.addCleanup(lambda: process.kill() if process.poll() is None else None)
        assert process.stdout is not None and process.stdin is not None
        output: queue.Queue[bytes | None] = queue.Queue()

        def read_output() -> None:
            assert process.stdout is not None
            while piece := process.stdout.read(1):
                output.put(piece)
            output.put(None)

        reader = threading.Thread(target=read_output, daemon=True)
        reader.start()
        prefix = bytearray()
        deadline = time.monotonic() + 15
        try:
            while b"LOAD FIXED UPDATER" not in prefix:
                piece = output.get(timeout=max(0.01, deadline - time.monotonic()))
                self.assertIsNotNone(piece, bytes(prefix).decode("utf-8", errors="replace"))
                assert piece is not None
                prefix.extend(piece)
                self.assertLess(time.monotonic(), deadline, "Interactive prompt was not forwarded")
            process.stdin.write(b"LOAD FIXED UPDATER\n")
            process.stdin.flush()
            process.stdin.close()
            self.assertEqual(process.wait(timeout=20), 0)
            reader.join(timeout=2)
            arguments = (self.root / "manager-args.txt").read_text(encoding="utf-8").splitlines()
            self.assertEqual(
                arguments[-2:], ["--loader-results", str(self.root / "\u5f53\u524d \u8fde\u63a5")]
            )
            self.assertEqual(
                arguments[0:2], ["--deployment-config", str(self.root / "files/deployment.json")]
            )
        finally:
            if not process.stdin.closed:
                process.stdin.close()
            if process.poll() is None:
                process.kill()
                process.wait(timeout=10)
            reader.join(timeout=2)
            process.stdout.close()

    def test_loader_failure_never_starts_manager(self) -> None:
        result = subprocess.run(
            self.command(),
            input=b"NO\n",
            capture_output=True,
            check=False,
            env=self.environment,
            timeout=30,
        )
        self.assertEqual(result.returncode, 7, result.stdout + result.stderr)
        self.assertFalse((self.root / "manager-args.txt").exists())

    def test_changed_package_is_rejected_before_loading(self) -> None:
        result = subprocess.run(
            self.command(manager_sha="1" * 64),
            capture_output=True,
            check=False,
            env=self.environment,
            timeout=20,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((self.root / "loader-started.txt").exists())
        self.assertFalse((self.root / "manager-args.txt").exists())
