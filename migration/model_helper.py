"""Capture, gate and verify the standalone migration AXF in a running model.

The user starts the helper normally and leaves it at CONNECT HOST BACKUP TOOL.
This driver uses read-only RSP observation plus ordinary QMP key events. It never
writes guest memory/registers, replaces a guest result, or claims physical proof.
"""

from __future__ import annotations

import hashlib
import os
import struct
import time
import zlib
from pathlib import Path

from migration.archive import read_archive, write_archive
from migration.plan import StockProfile, make_plan
from migration.receipt import verify_transformed_inventory
from migration.snapshot import FileRecord, decode_snapshot, encode_snapshot
from migration.uninstall import write_json_new
from tools.json_data import int_value, list_value, load_object, object_value, str_value
from tools.model_identity import check_model
from tools.model_install import LoggedRSP
from tools.model_protocol import QMP

DIRECTORY = 0x3B0D58
APPROVAL_XOR = 0x4158554E


class ReadOnlyRSP(LoggedRSP):
    def send(self, body: str) -> None:
        if body.startswith(("M", "X", "P", "G")):
            raise RuntimeError("Migration observation cannot write guest memory or registers")
        super().send(body)

    def read(self, address: int, count: int) -> bytes:
        result = bytearray()
        for offset in range(0, count, 512):
            length = min(512, count - offset)
            value = self.command(f"m{address + offset:x},{length:x}")
            if len(value) != length * 2:
                raise RuntimeError("Short original-model memory observation")
            result.extend(bytes.fromhex(value))
        return bytes(result)


class ModelProcess:
    def __init__(self, pid: int, binary: Path) -> None:
        self.pid = pid
        if pid <= 1 or Path(f"/proc/{pid}/exe").resolve() != binary.resolve():
            raise ValueError("The selected PID is not the explicitly verified model binary")

    def poll(self) -> int | None:
        try:
            state = Path(f"/proc/{self.pid}/stat").read_text().split(")", 1)[1].split()[0]
            return 0 if state == "Z" else None
        except FileNotFoundError:
            return 0


def bindings(path: Path | None) -> list[dict[str, object]]:
    if path is None:
        return []
    document = load_object(path)
    if document.get("schema") != "aspex.original-name-binding.v1":
        raise ValueError("Unsupported original-name binding evidence")
    snapshot = Path(str_value(document["source_inventory"]))
    if hashlib.sha256(snapshot.read_bytes()).hexdigest() != document["source_inventory_sha256"]:
        raise ValueError("Original name-binding inventory hash differs")
    originals = {item.name_utf16.hex(): item for item in decode_snapshot(snapshot.read_bytes())}
    result = [object_value(item) for item in list_value(document["bindings"])]
    prefixes: set[str] = set()
    for row in result:
        original = originals[str_value(row["exact_name_utf16_hex"])]
        sector = Path(str_value(row["directory_sector"])).read_bytes()
        offset = int_value(row["entry_offset"])
        entry = sector[offset : offset + 32]
        short = entry[:8].rstrip(b" ") + b"." + entry[8:11].rstrip(b" ")
        alias = b"".join(bytes((value, 0)) for value in short)
        prefix = str_value(row["reported_name_utf16_hex"])
        if (
            len(entry) != 32
            or hashlib.sha256(sector).hexdigest() != row["sector_sha256"]
            or entry.hex() != row["short_entry_hex"]
            or alias.hex() != row["alias_utf16_hex"]
            or original.sha256 != row["sha256"]
            or len(original.data) != row["bytes"]
            or original.attributes != row["attributes"]
            or prefix in prefixes
        ):
            raise ValueError("Original directory/name/content binding is incomplete or ambiguous")
        prefixes.add(prefix)
    return result


class Capture:
    def __init__(
        self,
        rsp: ReadOnlyRSP,
        qmp: QMP,
        profile: StockProfile,
        mode: str,
        name_map: list[dict[str, object]],
    ) -> None:
        self.rsp, self.qmp, self.profile, self.mode = rsp, qmp, profile, mode
        self.names = name_map
        self.callback = 0
        self.sequence = 0
        self.flush: dict[str, object] | None = None

    def key(self, name: str, breakpoint: int = 0) -> bool:
        """Release every physical key even if a filesystem breakpoint interrupts it."""
        stopped = False
        for down in (True, False):
            if down or not stopped:
                self.rsp.send("c")
            self.qmp.command(
                "input-send-event",
                events=[
                    {"type": "key", "data": {"down": down, "key": {"type": "qcode", "data": name}}}
                ],
            )
            if down or not stopped:
                self.rsp.wait_running(0.25)
                stopped = bool(breakpoint and self.rsp.reg(15) == breakpoint)
        return stopped

    def advance(self) -> None:
        self.rsp.command(f"z1,{self.callback:x},2")
        self.rsp.command("s")
        self.rsp.command(f"Z1,{self.callback:x},2")

    def files(
        self, expected: dict[str, FileRecord] | None = None
    ) -> tuple[tuple[FileRecord, ...], int]:
        files: list[FileRecord] = []
        partial = bytearray()
        active: tuple[bytes, int, int] | None = None
        aliases: dict[int, bytes] = {}
        used: set[str] = set()
        digest = 0
        deadline = time.monotonic() + 3600
        while True:
            if time.monotonic() > deadline:
                raise TimeoutError("Original filesystem export did not finish")
            if self.rsp.reg(15) != self.callback:
                self.rsp.run(1)
                continue
            address = self.rsp.reg(0)
            fields = struct.unpack("<10I", self.rsp.read(address, 40))
            magic, kind, index, total, offset, count, attr, name_bytes, status, sequence = fields
            if magic != 0x31434D41 or sequence != self.sequence or status:
                raise ValueError(f"Failed or out-of-sequence migration frame: {fields}")
            self.sequence += 1
            if name_bytes > 518 or name_bytes % 2 or count > 4096:
                raise ValueError("Invalid migration frame bounds")
            name = self.rsp.read(address + 40, name_bytes)
            data = self.rsp.read(address + 560, count)
            if kind in (1, 4):
                digest = zlib.crc32(struct.pack("<7I", *fields[1:8]), digest)
                digest = zlib.crc32(name, digest)
                digest = zlib.crc32(data, digest)
            if kind == 6:
                if data != self.profile.function_template or attr != int(self.mode == "legacy"):
                    raise ValueError(
                        "Helper mode or original Function template differs from the verified profile"
                    )
            elif kind == 4:
                if count > 30 or count % 2:
                    raise ValueError("Invalid original short-alias observation")
                aliases[index] = data
            elif kind == 3:
                if index or total:
                    raise ValueError("Original cache or media flush failed")
                self.flush = {"cache_flush_status": index, "media_flush_status": total}
            elif kind == 2:
                if index != len(files) or partial or active is not None:
                    raise ValueError("Incomplete original filesystem directory export")
                if used != {str_value(row["exact_name_utf16_hex"]) for row in self.names}:
                    raise ValueError("Not every raw-name binding was observed exactly once")
                return tuple(files), digest
            elif kind == 1:
                if index != len(files) or offset != len(partial) or count > total - offset:
                    raise ValueError("Original file chunk order/extent differs")
                if active is None:
                    active = name, total, attr
                if active != (name, total, attr):
                    raise ValueError("Original file identity changed during export")
                partial.extend(data)
                if len(partial) == total:
                    exact = name
                    matching = [
                        row for row in self.names if row["reported_name_utf16_hex"] == name.hex()
                    ]
                    if matching:
                        row = matching[0]
                        key = str_value(row["exact_name_utf16_hex"])
                        desired = expected[key] if expected else None
                        length = len(desired.data) if desired else row["bytes"]
                        checksum = desired.sha256 if desired else row["sha256"]
                        if (
                            len(matching) != 1
                            or aliases.get(index, b"").hex() != row["alias_utf16_hex"]
                            or key in used
                            or total != length
                            or attr != row["attributes"]
                            or hashlib.sha256(partial).hexdigest() != checksum
                        ):
                            raise ValueError(
                                "Current original alias/length/content binding differs"
                            )
                        exact = bytes.fromhex(key)
                        used.add(key)
                    elif index in aliases:
                        raise ValueError(
                            "A truncated/aliased original name lacks reviewed raw-directory binding"
                        )
                    files.append(
                        FileRecord(exact.decode("utf-16le", "surrogatepass"), bytes(partial), attr)
                    )
                    partial.clear()
                    active = None
            else:
                raise ValueError("Unknown migration frame type")
            self.advance()
            self.rsp.run(0.01)


def run_model_helper(
    *,
    gdb_port: int,
    qmp_port: int,
    model_pid: int,
    binary: Path,
    binary_receipt: Path,
    helper_elf: Path,
    helper_build: Path,
    stock_image: Path,
    output: Path,
    name_bindings: Path | None = None,
) -> dict[str, object]:
    identity = check_model(binary, binary_receipt)
    process = ModelProcess(model_pid, binary)
    build = load_object(helper_build)
    if build.get("schema") != "aspex.native-migration-helper.v1":
        raise ValueError("Expected a built standalone native migration helper")
    if hashlib.sha256(helper_elf.read_bytes()).hexdigest() != build["elf_sha256"]:
        raise ValueError("Helper ELF differs from its build receipt")
    mode = str_value(build["mode"])
    profile = StockProfile.from_image(stock_image.read_bytes())
    offsets = object_value(build["offsets"])
    output.mkdir(parents=True, exist_ok=False)
    report: dict[str, object] = {
        "schema": "aspex.native-migration-model.v1",
        "mode": mode,
        "model_identity": identity,
        "physical_device_acceptance": False,
        "guest_memory_register_writes": False,
    }
    rsp = ReadOnlyRSP(gdb_port, output)
    qmp = QMP(qmp_port, process)
    capture = Capture(rsp, qmp, profile, mode, bindings(name_bindings))
    approved = False
    try:
        rsp.s.sendall(b"\x03")
        rsp.receive(5)
        rsp.command(f"Z1,{DIRECTORY:x},2")
        capture.key("f2", DIRECTORY)
        deadline = time.monotonic() + 90
        while rsp.reg(15) != DIRECTORY:
            if time.monotonic() > deadline:
                raise TimeoutError(
                    "Start the standalone helper at CONNECT HOST BACKUP TOOL before attaching"
                )
            rsp.run(0.5)
        base = (rsp.reg(14) & ~1) - int_value(offsets["ax_uninstall_directory_return"])
        capture.callback = base + int_value(offsets["ax_uninstall_chunk"])
        if base <= 0 or base & 3:
            raise ValueError("Invalid observed helper image base")
        rsp.command(f"z1,{DIRECTORY:x},2")
        rsp.command(f"Z1,{capture.callback:x},2")
        before, checksum = capture.files()
        snapshot = encode_snapshot(before)
        with (output / "before.bin").open("xb") as stream:
            stream.write(snapshot)
            stream.flush()
            os.fsync(stream.fileno())
        plan = make_plan(before, profile, mode)
        receipt = {
            "files": len(before),
            "bytes": len(snapshot),
            "status": 0,
            "sha256": hashlib.sha256(snapshot).hexdigest(),
            "stream_crc": checksum,
            "scope": "complete original directory with exact reads and clean termination",
        }
        write_archive(output / "recovery.axm", plan, receipt)
        recovered, _ = read_archive(output / "recovery.axm")
        if not recovered.transformable or tuple(row.original for row in recovered.files) != before:
            raise ValueError(f"Backup/classification did not validate: {recovered.blockers}")
        # The preflight remains native and runs before writes; this host check
        # explains its fixed source-buffer boundary before approval is entered.
        for row in recovered.files:
            typed = row.classification in (
                "stock-program",
                "stock-settings",
                "stock-value",
                "native-app-to-function",
            )
            if typed and len(row.original.data) > 12288:
                raise ValueError(
                    f"Native typed preflight input exceeds 12288 bytes: {row.original.name}"
                )
        report["archive_verified_before_approval"] = hashlib.sha256(
            (output / "recovery.axm").read_bytes()
        ).hexdigest()
        report["approval_wire_sequence"] = rsp.seq
        write_json_new(output / "before-receipt.json", receipt)
        capture.advance()
        rsp.command(f"z1,{capture.callback:x},2")
        rsp.run(1)
        for digit in str(checksum ^ APPROVAL_XOR):
            capture.key(digit)
        rsp.command(f"Z1,{capture.callback:x},2")
        approved = True
        capture.key("f1", capture.callback)
        expected = {
            row.original.name_utf16.hex(): FileRecord(
                row.original.name, row.replacement, row.original.attributes
            )
            for row in recovered.files
        }
        after, _ = capture.files(expected)
        with (output / "after.bin").open("xb") as stream:
            stream.write(encode_snapshot(after))
            stream.flush()
            os.fsync(stream.fileno())
        report["verified_transformations"] = verify_transformed_inventory(recovered, after)
        if capture.flush is None:
            raise ValueError("No original cache/media flush observation")
        qmp.command("quit")
        deadline = time.monotonic() + 30
        while process.poll() is None:
            if time.monotonic() > deadline:
                raise TimeoutError("The model did not stop after verified migration")
            time.sleep(0.05)
        observations = {
            "schema": "aspex.uninstall-observations.v1",
            **capture.flush,
            "model_stopped": True,
            "normal_save_after_migration": False,
        }
        write_json_new(output / "observations.json", observations)
        report["success"] = True
        report["model_stopped_without_save"] = True
        return report
    finally:
        if approved and process.poll() is None:
            # A partial typed rewrite must never fall through to ordinary SAVE.
            qmp.command("quit")
            report["stopped_after_approval_failure"] = True
        rsp.close()
        qmp.file.close()
        qmp.socket.close()
        write_json_new(output / "run.json", report)
