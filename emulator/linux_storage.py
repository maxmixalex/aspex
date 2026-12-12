"""Drive stock Linux USB storage drivers against an already-running ARM device.

Pass the exclusively owned model Host plus its actual descriptors;
this helper never interprets SCSI/FAT or modifies calculator state directly.
"""

from __future__ import annotations

import hashlib
import http.server
import json
import logging
import os
import queue
import re
import shlex
import socket
import subprocess
import threading
import time
import traceback
from collections.abc import Callable
from contextlib import suppress
from pathlib import Path
from urllib.parse import quote, unquote

from emulator.prepare_linux_host import LOCK, digest
from emulator.usbip import Server
from tools.json_data import int_value, load_object, object_value, str_value
from tools.usb_updater import Host

LOGGER = logging.getLogger(__name__)


class Linux:
    def __init__(self, out: Path, host_root: Path) -> None:
        self.out = out
        receipt_path = host_root / "input-receipt.json"
        receipt = load_object(receipt_path)
        if receipt.get("lock_sha256") != digest(LOCK):
            raise ValueError("Linux host was not built from the current pinned input lock")
        verified: dict[str, str] = {}
        for name, value in object_value(receipt["runtime_files"]).items():
            path = host_root / name
            if not path.is_relative_to(host_root) or ".." in Path(name).parts:
                raise ValueError("Linux host receipt path escapes its root")
            record = object_value(value)
            if path.stat().st_size != int_value(record["bytes"]) or digest(path) != str_value(
                record["sha256"]
            ):
                raise ValueError("Linux host input differs from its verified receipt: " + name)
            verified[name] = str_value(record["sha256"])
        self.inputs: dict[str, object] = {
            "input_receipt_sha256": digest(receipt_path),
            "lock_sha256": digest(LOCK),
            "runtime_sha256": verified,
        }
        (out / "linux-inputs.json").write_text(json.dumps(self.inputs, indent=2) + "\n")
        self.lines: queue.Queue[bytes] = queue.Queue()
        root = host_root / "sysroot"
        env = dict(os.environ)
        env["LD_LIBRARY_PATH"] = str(root / "usr/lib/x86_64-linux-gnu")
        self.argv = [
            str(root / "usr/bin/qemu-system-x86_64"),
            "-L",
            str(root / "usr/share/qemu"),
            "-bios",
            str(root / "usr/share/seabios/bios-256k.bin"),
            "-machine",
            "q35",
            "-accel",
            "tcg,tb-size=64",
            "-m",
            "192M",
            "-kernel",
            str(root / "boot/vmlinuz-6.12.117+deb13-amd64"),
            "-initrd",
            str(host_root / "host-initramfs.cpio.gz"),
            "-append",
            "console=ttyS0 quiet panic=-1",
            "-display",
            "none",
            "-vga",
            "none",
            "-serial",
            "stdio",
            "-monitor",
            "none",
            "-no-reboot",
            "-netdev",
            "user,id=net0",
            "-device",
            "e1000,netdev=net0,romfile=",
        ]
        loader = root / "usr/lib/x86_64-linux-gnu/ld-linux-x86-64.so.2"
        if loader.is_file():
            self.argv = [str(loader), "--library-path", env["LD_LIBRARY_PATH"], *self.argv]
        self.process = subprocess.Popen(
            self.argv,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            env=env,
        )
        self.reader = threading.Thread(target=self._read, daemon=True)
        self.reader.start()
        self.index = 0
        self.wait(b"ASPEX_LINUX_HOST_READY", 90)
        # Avoid terminal echo being mistaken for completion of a shell command.
        self.command("stty -echo", 10)

    def _read(self) -> None:
        assert self.process.stdout is not None
        with (self.out / "linux-console.log").open("wb") as log:
            while line := self.process.stdout.readline():
                log.write(line)
                log.flush()
                self.lines.put(line)
        self.lines.put(b"ASPEX_GUEST_PROCESS_EXITED\n")

    def wait(self, needle: bytes, timeout: float) -> bytes:
        deadline = time.monotonic() + timeout
        collected = bytearray()
        while True:
            if (self.out / "abort.flag").exists():
                raise RuntimeError("Host test stopped: " + (self.out / "abort.flag").read_text())
            remain = deadline - time.monotonic()
            if remain <= 0:
                raise TimeoutError(f"Linux console did not report {needle!r}")
            try:
                line = self.lines.get(timeout=min(remain, 0.5))
            except queue.Empty:
                continue
            collected.extend(line)
            if needle in line:
                return bytes(collected)
            if b"ASPEX_GUEST_PROCESS_EXITED" in line:
                raise RuntimeError(bytes(collected).decode(errors="replace"))

    def command(self, command: str, timeout: float = 120) -> str:
        self.index += 1
        marker = f"ASPEX_DONE_{self.index:04d}"
        # The marker is absent as a whole in the echoed input line.
        script = (
            command
            + f"; aspex_status=$?; printf '\\nASPEX_DONE_%04d:%d\\n' {self.index} \"$aspex_status\"\n"
        )
        record: dict[str, object] = {
            "index": self.index,
            "command": command,
            "started_unix_ns": time.time_ns(),
            "completed": False,
        }
        started = time.monotonic()
        try:
            assert self.process.stdin is not None
            self.process.stdin.write(script.encode())
            self.process.stdin.flush()
            result = self.wait(marker.encode() + b":", timeout).decode(errors="replace")
            trailer = result.rsplit(marker + ":", 1)[1].strip().split()[0]
            record.update(
                completed=True,
                exit_status=trailer,
                output=result,
                output_sha256=hashlib.sha256(result.encode()).hexdigest(),
            )
            if trailer != "0":
                raise RuntimeError(f"Guest command failed: {command}\n{result}")
            return result
        finally:
            record["elapsed_seconds"] = time.monotonic() - started
            with (self.out / "linux-commands.jsonl").open("a", encoding="utf-8") as log:
                log.write(json.dumps(record, ensure_ascii=False) + "\n")

    def close(self) -> None:
        before = self.process.poll()
        termination_requested = before is None
        forced_kill = False
        if termination_requested:
            self.process.terminate()
            try:
                self.process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                forced_kill = True
                self.process.kill()
                self.process.wait(timeout=10)
        self.reader.join(timeout=10)
        self.exit_status = {
            "returncode_before_cleanup": before,
            "termination_requested_by_cleanup": termination_requested,
            "kill_requested_by_cleanup": forced_kill,
            "returncode_after_cleanup": self.process.returncode,
        }


def accept(
    host: Host,
    device: bytes,
    config: bytes,
    out: Path,
    payloads: dict[str, Path],
    host_root: Path,
    timeout: float = 900,
    disconnect_during_write: Callable[[], None] | None = None,
    disconnect_after_eject: Callable[[], None] | None = None,
    exercise: bool = True,
    repair: bool = False,
) -> dict[str, object]:
    """Return only after stock Linux copied/read/hashed files and sent safe eject.

    The caller must not touch its GDB/model Host until this returns. Payload
    basenames are downloaded into guest RAM, then copied through the USB disk.
    Repair mode instead checks the existing payloads without overwriting them.
    """
    out.mkdir(parents=True, exist_ok=False)
    payloads = dict(payloads)
    if repair and (exercise or disconnect_during_write is not None):
        raise ValueError("Repair must be a separate session from stress/interruption")
    for size in (0, 513, 65537) if exercise else ():
        name = f"boundary-{size}.bin"
        path = out / name
        path.write_bytes(bytes((index * 37 + 11) & 255 for index in range(size)))
        payloads[name] = path
    for name in payloads:
        if Path(name).name != name or not name or "\n" in name:
            raise ValueError("Payload names must be safe basenames")
    expected = {
        name: hashlib.sha256(path.read_bytes()).hexdigest() for name, path in payloads.items()
    }
    server = Server(host, device, config, out / "usbip-transfers.jsonl")
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    listener.bind(("127.0.0.1", 3240))
    listener.listen(2)
    listener.settimeout(0.5)
    stop = threading.Event()
    active: list[socket.socket] = []
    failures: list[str] = []

    def forward() -> None:
        while not stop.is_set():
            try:
                peer, _ = listener.accept()
            except TimeoutError:
                continue
            except OSError:
                return
            active.append(peer)
            try:
                with peer:
                    server.connection(peer)
            except Exception:
                if not stop.is_set():
                    LOGGER.exception("USB/IP forwarding failed")
                    failures.append(traceback.format_exc())
            finally:
                active.remove(peer)

    class Payloads(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            name = unquote(self.path.removeprefix("/"))
            if name not in payloads:
                self.send_error(404)
                return
            data = payloads[name].read_bytes()
            self.send_response(200)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, _format: str, *args: object) -> None:
            pass

    payload_server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Payloads)
    thread = threading.Thread(target=forward, daemon=True)
    http_thread = threading.Thread(target=payload_server.serve_forever, daemon=True)
    thread.start()
    http_thread.start()
    guest: Linux | None = None
    report: dict[str, object] = {
        "schema": "aspex.linux-usb-storage-acceptance.v1",
        "physical_device": False,
        "kernel": "6.12.117+deb13-amd64",
        "driver": "Linux usb-storage / vfat",
        "expected_sha256": expected,
        "status": "in-progress",
    }
    (out / "report.json").write_text(json.dumps(report, indent=2) + "\n")
    try:
        guest = Linux(out, host_root)
        report["verified_inputs"] = guest.inputs
        report["qemu_command"] = guest.argv
        report["driver_modules"] = guest.command("cat /proc/modules")
        guest.command("mkdir -p /var/run/vhci_hcd", timeout)
        report["usbip_devices"] = guest.command("usbip list -r 10.0.2.2")
        report["attach"] = guest.command("usbip attach -r 10.0.2.2 -b 1-1", timeout)
        guest.command(
            'i=0; while [ ! -b /dev/sda ] && [ "$i" -lt 120 ]; do sleep 1; i=$((i+1)); done; test -b /dev/sda',
            timeout,
        )
        report["device"] = guest.command(
            "cat /sys/block/sda/device/vendor /sys/block/sda/device/model /sys/block/sda/size"
        )
        bpb_output = guest.command(
            "printf 'ASPEX_BPB='; hexdump -v -n 512 -e '1/1 \"%02x\"' /dev/sda; echo", timeout
        )
        match = re.search(r"ASPEX_BPB=([0-9a-f]{1024})", bpb_output)
        if not match:
            raise RuntimeError("Missing Linux block-driver BPB readback")
        bpb = bytes.fromhex(match[1])

        def u16(offset: int) -> int:
            return int.from_bytes(bpb[offset : offset + 2], "little")

        def u32(offset: int) -> int:
            return int.from_bytes(bpb[offset : offset + 4], "little")

        sector_bytes, cluster_sectors = u16(11), bpb[13]
        total_sectors, fat_sectors = u16(19) or u32(32), u16(22) or u32(36)
        root_sectors = (u16(17) * 32 + sector_bytes - 1) // sector_bytes
        data_sectors = total_sectors - u16(14) - bpb[16] * fat_sectors - root_sectors
        clusters = data_sectors // cluster_sectors
        report["bpb"] = {
            "read_path": "Linux /dev/sda through actual USB/IP and usb-storage",
            "hex": bpb.hex(),
            "sha256": hashlib.sha256(bpb).hexdigest(),
            "sector_bytes": sector_bytes,
            "cluster_sectors": cluster_sectors,
            "cluster_bytes": sector_bytes * cluster_sectors,
            "total_sectors": total_sectors,
            "reserved_sectors": u16(14),
            "fat_count": bpb[16],
            "fat_sectors": fat_sectors,
            "root_entries": u16(17),
            "data_clusters": clusters,
            "fat_type": "FAT12" if clusters < 4085 else "FAT16" if clusters < 65525 else "FAT32",
        }
        if repair:
            report["repair"] = guest.command(
                "fsck.fat -a -v /dev/sda; repair_status=$?; "
                'printf "ASPEX_FSCK_REPAIR_STATUS=%d\\n" "$repair_status"; '
                'test "$repair_status" -le 1',
                timeout,
            )
            report["check_after_repair"] = guest.command("fsck.fat -n -v /dev/sda", timeout)
        guest.command("mkdir -p /mnt/aspex; mount -t vfat -o utf8 /dev/sda /mnt/aspex", timeout)
        report["capacity"] = guest.command("df -k /mnt/aspex; mount")
        report["filesystem_blocks"] = guest.command(
            "stat -f -c 'block_bytes=%S total_blocks=%b free_blocks=%f available_blocks=%a' /mnt/aspex"
        )
        report["phase"] = "mounted"
        (out / "report.json").write_text(json.dumps(report, indent=2) + "\n")
        if disconnect_during_write is not None:
            interrupted: dict[str, object] = {}

            def cut_after_dma(endpoint: int, data: bytes) -> None:
                if not interrupted and len(data) >= 4096:
                    interrupted.update(
                        endpoint=endpoint,
                        completed_out_packet_bytes=len(data),
                        completed_out_packet_sha256=hashlib.sha256(data).hexdigest(),
                        event="physical PHY/VBUS disconnect after real OUT DMA completion",
                    )
                    assert disconnect_during_write is not None
                    disconnect_during_write()
                    (out / "abort.flag").write_text("Expected physical unplug during USB write")
                    # The cable is now absent: no later URB segment or
                    # control retry can cross this physical boundary. The
                    # caller resumes the same device CPU after relay teardown.
                    stop.set()
                    for peer in tuple(active):
                        with suppress(OSError):
                            peer.shutdown(socket.SHUT_RDWR)
                    raise ConnectionError("Physical USB cable disconnected after OUT DMA")

            server.after_out = cut_after_dma
            try:
                guest.command(
                    "dd if=/dev/zero of=/mnt/aspex/Interrupted.bin bs=4096 count=256; sync", timeout
                )
            except RuntimeError as error:
                if not interrupted:
                    raise
                report["host_stop_reason"] = str(error)
            finally:
                server.after_out = None
            if not interrupted:
                raise RuntimeError("No eligible physical OUT DMA was interrupted")
            report["interrupted_write"] = interrupted
            report["status"] = "physical-disconnect-during-usb-write"
            return report
        guest.command("mkdir -p /mnt/aspex/Inbox", timeout)
        copied = {}
        for name, expected_digest in expected.items():
            source = shlex.quote("/tmp/" + name)
            target = shlex.quote("/mnt/aspex/Inbox/" + name)
            url = shlex.quote(f"http://10.0.2.2:{payload_server.server_address[1]}/{quote(name)}")
            elapsed = None
            if not repair:
                guest.command(f"wget -q -O {source} {url}", timeout)
                started = time.monotonic()
                guest.command(f"cp {source} {target} && sync", timeout)
                elapsed = time.monotonic() - started
            result = guest.command(f"sha256sum {target}", timeout)
            if expected_digest not in result:
                raise RuntimeError(f"Linux USB readback checksum differs: {name}: {result}")
            copied[name] = {
                "readback": result,
                "bytes": payloads[name].stat().st_size,
                "copy_sync_seconds_model": elapsed,
                "existing_file_not_overwritten": repair,
            }
        report["preserved" if repair else "copied"] = copied
        report["phase"] = "payload-hashes-verified"
        (out / "report.json").write_text(json.dumps(report, indent=2) + "\n")
        report["listing"] = guest.command("ls -la /mnt/aspex/Inbox", timeout)
        if exercise:
            report["crud"] = guest.command(
                "mkdir -p '/mnt/aspex/Resources/Unicode 测试/subdir' && printf 'created\\n' > '/mnt/aspex/Resources/Unicode 测试/subdir/file one.txt' && mv '/mnt/aspex/Resources/Unicode 测试/subdir/file one.txt' '/mnt/aspex/Resources/Unicode 测试/subdir/renamed.txt' && printf 'appended\\n' >> '/mnt/aspex/Resources/Unicode 测试/subdir/renamed.txt' && sync && test $(wc -c < '/mnt/aspex/Resources/Unicode 测试/subdir/renamed.txt') -eq 17 && rm '/mnt/aspex/Resources/Unicode 测试/subdir/renamed.txt' && rmdir '/mnt/aspex/Resources/Unicode 测试/subdir' && rmdir '/mnt/aspex/Resources/Unicode 测试'",
                timeout,
            )
            fill_started = time.monotonic()
            report["full_volume"] = guest.command(
                'dd if=/dev/zero of=/mnt/aspex/Full.bin bs=4096 count=2048 2>/tmp/full-error; full_status=$?; sync; cat /tmp/full-error; test "$full_status" -ne 0 && grep -q "No space left on device" /tmp/full-error && test -s /mnt/aspex/Full.bin && wc -c /mnt/aspex/Full.bin && sha256sum /mnt/aspex/Full.bin && df -k /mnt/aspex',
                timeout,
            )
            report["enospc_fill_sync_hash_seconds_model"] = time.monotonic() - fill_started
            report["phase"] = "enospc-verified"
            (out / "report.json").write_text(json.dumps(report, indent=2) + "\n")
            guest.command("rm /mnt/aspex/Full.bin && sync", timeout)
        guest.command("sync; umount /mnt/aspex; mount -t vfat -o utf8 /dev/sda /mnt/aspex", timeout)
        remounted: dict[str, str] = {}
        report["remounted_checksums"] = remounted
        for name, expected_digest in expected.items():
            result = guest.command("sha256sum " + shlex.quote("/mnt/aspex/Inbox/" + name), timeout)
            if expected_digest not in result:
                raise RuntimeError("Remounted kernel FAT checksum differs: " + name)
            remounted[name] = result
        guest.command("sync; umount /mnt/aspex", timeout)
        report["eject"] = guest.command("eject -s /dev/sda", timeout)
        if disconnect_after_eject is not None:
            # The calculator may already have restored HID after safe eject.
            # Model the user's physical unplug and the USB/IP transport loss;
            # do not forward new requests under the obsolete MSC identity.
            disconnect_after_eject()
            stop.set()
            for peer in tuple(active):
                with suppress(OSError):
                    peer.shutdown(socket.SHUT_RDWR)
            thread.join(timeout=25)
            if thread.is_alive():
                raise RuntimeError("USB/IP relay did not release its device after physical unplug")
            report["detach"] = guest.command(
                "i=0; while [ -e /sys/class/block/sda ] && [ $i -lt 100 ]; do sleep 0.1; i=$((i+1)); done; "
                "test ! -e /sys/class/block/sda && printf 'LINUX_BLOCK_DEVICE_REMOVED\\n' && "
                "cat /sys/devices/platform/vhci_hcd.0/status",
                timeout,
            )
        else:
            report["detach"] = guest.command("usbip detach -p 0", timeout)
        report["kernel_log"] = guest.command("dmesg", timeout)
        if failures:
            raise RuntimeError("\n".join(failures))
        report["status"] = (
            "checked-repaired-and-safe-ejected" if repair else "copied-read-back-and-safe-ejected"
        )
        report["transfers"] = server.transfers
        return report
    except BaseException:
        report["status"] = "failed"
        report["error"] = traceback.format_exc()
        report["forwarder_errors"] = failures
        raise
    finally:
        stop.set()
        for peer in tuple(active):
            with suppress(OSError):
                peer.shutdown(socket.SHUT_RDWR)
        listener.close()
        if guest:
            guest.close()
            report["linux_process"] = guest.exit_status
        payload_server.shutdown()
        thread.join(timeout=25)
        http_thread.join(timeout=10)
        report["transfers"] = server.transfers
        (out / "report.json").write_text(json.dumps(report, indent=2) + "\n")
