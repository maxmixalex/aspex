"""Portable local NTFS and Job smoke; no USB, device enumeration or deployment."""

from __future__ import annotations

import ctypes
import hashlib
import json
import logging
import os
import platform
import queue
import subprocess
import sys
import threading
import traceback
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from finalizer.windows_output import _Job

WAIT_SECONDS = 10.0
LOGGER = logging.getLogger(__name__)


def require(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def rejected(action: Callable[[], object], message: str) -> None:
    try:
        action()
    except OSError:
        return
    raise AssertionError(message)


def worker(mode: str) -> int:
    """Only standard pipes; no native libraries or local file access."""
    if mode not in ("normal", "kill"):
        return 64
    sys.stdout.buffer.write(b"READY\n")
    sys.stdout.buffer.flush()
    if sys.stdin.buffer.read(1) != b"G":
        return 65
    sys.stdout.buffer.write(b"ACK\n")
    sys.stdout.buffer.flush()
    command = sys.stdin.buffer.read(1)
    return 0 if mode == "normal" and command == b"X" else 66


def job_check(mode: str) -> dict[str, object]:
    # Import the complete, unchanged production owner, not a test replacement.
    from finalizer.windows_output import _Job

    require(mode in ("normal", "kill"), "Unknown Job check mode")
    process = subprocess.Popen(
        [
            sys.executable,
            "-I",
            "-B",
            "-X",
            "utf8",
            "-m",
            "tools.windows_offline_selftest",
            "--worker",
            mode,
        ],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    owner: _Job | None = None
    rows: queue.Queue[bytes] = queue.Queue()
    assert process.stdout is not None
    assert process.stdin is not None

    def reader() -> None:
        assert process.stdout is not None
        while True:
            line = process.stdout.readline()
            rows.put(line)
            if not line:
                return

    thread = threading.Thread(target=reader, daemon=True)
    thread.start()
    try:
        require(rows.get(timeout=WAIT_SECONDS) == b"READY\n", "Child did not reach its gate")
        owner = _Job()
        # Production assign checks IsProcessInJob on the same process handle.
        owner.assign(process.pid)
        try:
            premature = rows.get(timeout=0.2)
        except queue.Empty:
            premature = None
        require(premature is None and process.poll() is None, "Child ran before its gate")
        process.stdin.write(b"G")
        process.stdin.flush()
        require(rows.get(timeout=WAIT_SECONDS) == b"ACK\n", "Gated child did not acknowledge")
        # The worker is blocked on its second pipe read. Keep stdin open and
        # prove it has not already exited before testing either exit path.
        try:
            premature = rows.get(timeout=0.2)
        except queue.Empty:
            premature = None
        require(
            premature is None and process.poll() is None,
            "Child did not remain alive awaiting its exit action",
        )
        if mode == "normal":
            process.stdin.write(b"X")
            process.stdin.flush()
            code = process.wait(timeout=WAIT_SECONDS)
            require(code == 0, "Normal child did not exit successfully")
            owner.close()
        else:
            owner.close()
            code = process.wait(timeout=WAIT_SECONDS)
            # KILL_ON_JOB_CLOSE promises termination, not a nonzero exit code.
            # No X or stdin EOF was sent. wait() confirms the retained process
            # handle is signaled; timeout is a failure, even if cleanup kills it.
        owner = None
        require(process.poll() is not None, "Worker exit was not confirmed")
        return {
            "mode": mode,
            "exit_code": code,
            "gate_before_work": True,
            "job_membership_confirmed": True,
            "alive_before_exit_action": True,
            "finish_command_sent": mode == "normal",
            "stdin_open_until_exit": True,
            "exit_confirmed": True,
        }
    finally:
        # These children own only standard pipes. No backup, journal or device
        # handle can outlive this test. Even assignment failure must close them.
        try:
            if owner is not None:
                owner.close()
        finally:
            if process.poll() is None:
                process.kill()
                process.wait(timeout=WAIT_SECONDS)
            process.stdin.close()
            process.stdout.close()
            if process.stderr is not None:
                process.stderr.close()
            thread.join(timeout=WAIT_SECONDS)


def local_checks(output: Path, passed: Callable[[str, dict[str, object]], None]) -> None:
    from tools.windows_transaction_directory import Native, WindowsDirectory

    path = output / "ntfs-journal"
    payload = b'{"generation":0,"scope":"local-offline-smoke"}\n'
    with WindowsDirectory(path, create=True) as owner:
        owner.publish("state-00000000.json", payload)
        require(owner.read("state-00000000.json") == payload, "Published bytes differ")
        rejected(lambda: WindowsDirectory(path, create=False), "Second owner acquired the lock")
        rejected(lambda: path.rename(path.with_name("renamed")), "Held directory was renamed")
    with WindowsDirectory(path, create=False) as owner:
        require("state-00000000.json" in owner.names(), "Published generation is missing")
        require(owner.read("state-00000000.json") == payload, "Reopened generation differs")
    passed("ntfs_publish_reopen_lock", {"bytes": len(payload), "same_bytes_after_reopen": True})

    with WindowsDirectory(path, create=False) as owner:
        rejected(
            lambda: owner.publish("state-00000000.json", b"replacement"),
            "Existing immutable generation was replaced",
        )
        rejected(lambda: owner.read("state-00000000.json"), "Failed owner remained usable")
    with WindowsDirectory(path, create=False) as owner:
        require(owner.read("state-00000000.json") == payload, "No-replace changed old bytes")
    passed("ntfs_no_replace_fault", {"old_generation_retained": True})

    with WindowsDirectory(output / "ntfs-chunks", create=True) as owner:
        owner.publish("bytes.bin", b"0123456789")
        api = owner._api
        if not isinstance(api, Native):
            raise TypeError("This is not the production native boundary")
        handle = api.open_file(owner._check(), "bytes.bin", "read")
        try:
            require(api.read_chunk(handle, 4) == b"0123", "First exact chunk differs")
            require(api.read_chunk(handle, 6) == b"456789", "Second exact chunk differs")
            rejected(lambda: api.read_chunk(handle, 1), "Short stream read was accepted")
        finally:
            api.close(handle)
    passed("ntfs_exact_chunk_reads", {"chunks": [4, 6], "short_read_rejected": True})

    linked = output / "ntfs-hardlink"
    with WindowsDirectory(linked, create=True) as owner:
        owner.publish("original.bin", b"link rejection")
        os.link(linked / "original.bin", linked / "second.bin")
        rejected(lambda: owner.read("original.bin"), "Multiply linked file was accepted")
    passed("ntfs_hardlink_rejection", {"link_count_two_rejected": True})


def verify_package(root: Path) -> dict[str, object]:
    manifest = json.loads((root / "package.json").read_text(encoding="utf-8"))
    require(manifest["schema"] == "aspex.windows.offline-package.v1", "Unknown package schema")
    files = manifest["files"]
    require(isinstance(files, dict) and bool(files), "Missing exact package files")
    for name, expected in files.items():
        path = Path(name)
        require(not path.is_absolute() and ".." not in path.parts, "Unsafe package member")
        data = (root / path).read_bytes()
        require(hashlib.sha256(data).hexdigest() == expected, f"Package hash differs: {name}")
    return {
        "files": len(files),
        "package_sha256": hashlib.sha256((root / "package.json").read_bytes()).hexdigest(),
    }


def run(root: Path, *, job_only: bool = False) -> int:
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:8]
    output = root / "results" / stamp
    output.mkdir(parents=True, exist_ok=False)
    rows: list[dict[str, object]] = []
    facts: dict[str, object] = {
        "schema": "aspex.windows.offline-selftest.v1",
        "usb_accessed": False,
        "physical_write_admitted": False,
        "power_loss_durability_proven": False,
        "platform": platform.platform(),
        "python": platform.python_version(),
        "pointer_bits": ctypes.sizeof(ctypes.c_void_p) * 8,
        "results": rows,
        "scope": "job-kill-on-close-only" if job_only else "local-ntfs-and-job",
        "ntfs_checks_run": False,
        "normal_job_check_run": False,
    }

    def passed(name: str, detail: dict[str, object]) -> None:
        rows.append({"check": name, "status": "PASS", **detail})
        print("PASS " + name, flush=True)

    code = 1
    try:
        passed("package_identity", verify_package(root))
        require(
            sys.platform == "win32" and ctypes.sizeof(ctypes.c_void_p) == 8,
            "This package requires Windows x64",
        )
        # Restrict this offline process to its filesystem/process native DLLs.
        # HID, SetupAPI and all other native-library loads fail before access.
        allowed = {"kernel32.dll", "advapi32.dll", "ntdll.dll"}

        def audit(event: str, args: tuple[object, ...]) -> None:
            if event == "ctypes.dlopen":
                name = args[0]
                if not isinstance(name, str) or name.lower() not in allowed:
                    raise OSError("Offline selftest rejects this native library")
            if event in ("socket.__new__", "socket.connect", "socket.bind"):
                raise OSError("Offline selftest does not use the network")

        # ctypes itself is already initialized; module imports do not open devices.
        sys.addaudithook(audit)
        passed("windows_x64", {"version": platform.version()})
        if not job_only:
            local_checks(output, passed)
            facts["ntfs_checks_run"] = True
            passed("job_gated_normal_exit", job_check("normal"))
            facts["normal_job_check_run"] = True
        passed("job_kill_on_close", job_check("kill"))
        code = 0
    except Exception as error:
        LOGGER.exception("Offline local selftest failed")
        facts["error"] = f"{type(error).__name__}: {error}"
        facts["traceback"] = traceback.format_exc()
        print("FAIL " + str(facts["error"]), flush=True)
    facts["exit_code"] = code
    facts["complete"] = code == 0
    with (output / "result.json").open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(facts, stream, ensure_ascii=False, sort_keys=True, indent=2)
        stream.write("\n")
        stream.flush()
        os.fsync(stream.fileno())
    print("Results: " + str(output), flush=True)
    print("This is a local API smoke; no USB access or power-loss test.", flush=True)
    return code


def main() -> int:
    if len(sys.argv) == 3 and sys.argv[1] == "--worker":
        return worker(sys.argv[2])
    if len(sys.argv) == 2 and sys.argv[1] == "--job-only":
        return run(Path(__file__).resolve().parents[2], job_only=True)
    if len(sys.argv) != 1:
        return 64
    return run(Path(__file__).resolve().parents[2])


if __name__ == "__main__":
    raise SystemExit(main())
