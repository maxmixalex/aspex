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
from collections.abc import Mapping
from pathlib import Path

from migration.archive import read_archive, write_archive
from migration.names import directory_bytes, lfn_name
from migration.plan import MigrationPlan, StockProfile, make_plan
from migration.receipt import verify_transformed_inventory
from migration.snapshot import (
    HEADER,
    MAGIC,
    RECORD,
    FileRecord,
    decode_snapshot,
    validate_inventory,
)
from migration.typed import PLATFORM_APP_NAME, is_platform_entry
from migration.uninstall import write_json_new
from tools.arm_image import read_arm_image
from tools.json_data import int_value, list_value, load_object, object_value, str_value
from tools.model_identity import check_model
from tools.model_install import LoggedRSP
from tools.model_protocol import QMP

DIRECTORY = 0x3B0D58
APPROVAL_XOR = 0x4158554E
ARCHIVE_APP_ID = 0x41584447


def startup_diagnostic(data: bytes) -> dict[str, object]:
    """Decode borrowed provenance without treating it as a save/cold-boot grant."""
    if len(data) != 96:
        raise ValueError("Invalid startup diagnostic size")
    fields = struct.unpack_from("<10I", data)
    phase, reserved = struct.unpack_from("<2I", data, 88)
    if (
        fields[:5] != (0x314D4341, 96, 1, 1, 1)
        or not fields[6]
        or fields[7] > 1
        or not 128 <= fields[8] <= 0x7FFFFFFF
        or not 0x30000 <= fields[9] <= 0x7FFFFFFF
        or not any(data[40:56])
        or not any(data[56:88])
        or phase != 3
        or reserved
    ):
        raise ValueError("Invalid read-only startup diagnostic identity")
    return {
        "origin": "original-primary-restore",
        "mode": "archive-only",
        "restore_reason": fields[5],
        "sequence": fields[6],
        "helper_bank": fields[7],
        "helper_bytes": fields[8],
        "helper_version": fields[9],
        "nonce_hex": data[40:56].hex(),
        "helper_sha256": data[56:88].hex(),
        "intent_phase": phase,
        "raw_context_hex": data.hex(),
        "hardware_cold_reset_proven": False,
        "live_state_preservation_verified": False,
    }


def verify_startup_helper(build: dict[str, object], diagnostic: dict[str, object]) -> None:
    package = object_value(build["package"])
    if (
        build.get("mode") != "archive"
        or package["app_id"] != ARCHIVE_APP_ID
        or diagnostic["helper_sha256"] != build["artifact_sha256"]
        or diagnostic["helper_bytes"] != package["file_bytes"]
        or diagnostic["helper_version"] != package["app_version"]
    ):
        raise ValueError("Startup intent does not identify this exact archive helper")


def write_snapshot(path: Path, files: tuple[FileRecord, ...]) -> tuple[int, str]:
    """Persist the capture without a second in-memory copy of entire containers."""
    validate_inventory(files)
    total = HEADER.size + sum(RECORD.size + len(row.name_utf16) + len(row.data) for row in files)
    digest = hashlib.sha256()
    with path.open("xb") as stream:

        def write(data: bytes | memoryview) -> None:
            stream.write(data)
            digest.update(data)

        write(HEADER.pack(MAGIC, len(files), total))
        for row in files:
            write(RECORD.pack(len(row.name_utf16), len(row.data), row.attributes, 0))
            write(row.name_utf16)
            data = memoryview(row.data)
            for offset in range(0, len(data), 65536):
                write(data[offset : offset + 65536])
        stream.flush()
        os.fsync(stream.fileno())
    return total, digest.hexdigest()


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
    def __init__(self, pid: int, binary: Path, gdb_port: int, qmp_port: int) -> None:
        self.pid = pid
        if pid <= 1 or Path(f"/proc/{pid}/exe").resolve() != binary.resolve():
            raise ValueError("The selected PID is not the explicitly verified model binary")
        arguments = Path(f"/proc/{pid}/cmdline").read_bytes().split(b"\0")
        for option, port in ((b"-gdb", gdb_port), (b"-qmp", qmp_port)):
            if not 0 < port < 65536 or option not in arguments:
                raise ValueError("The selected model PID does not own the requested transport")
            endpoint = arguments[arguments.index(option) + 1].split(b",", 1)[0]
            if (
                not endpoint.startswith(b"tcp:")
                or endpoint.rsplit(b":", 1)[-1] != str(port).encode()
            ):
                raise ValueError("Requested transport port differs from the selected model PID")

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
        sector = directory_bytes(row)
        offset = int_value(row["entry_offset"])
        entry = sector[offset : offset + 32]
        short = entry[:8].rstrip(b" ") + b"." + entry[8:11].rstrip(b" ")
        alias = b"".join(bytes((value, 0)) for value in short)
        prefix = str_value(row["reported_name_utf16_hex"])
        if (
            len(entry) != 32
            or lfn_name(sector, offset) != original.name_utf16
            or entry.hex() != row["short_entry_hex"]
            or alias.hex() != row["alias_utf16_hex"]
            or original.sha256 != row["sha256"]
            or len(original.data) != row["bytes"]
            or original.attributes != row["attributes"]
            or entry[11] != original.attributes
            or struct.unpack_from("<I", entry, 28)[0] != len(original.data)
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
        self.archive_only = mode == "archive"
        self.startup_diagnostic: dict[str, object] | None = None
        self.pending_releases: list[str] = []

    def hold(self, breakpoint: int) -> bool:
        start = int.from_bytes(self.rsp.read(0x8001C0C0, 4), "little")
        deadline = time.monotonic() + 30
        while (
            int.from_bytes(self.rsp.read(0x8001C0C0, 4), "little") - start
        ) & 0xFFFFFFFF < 200000:
            if breakpoint and self.rsp.reg(15) == breakpoint:
                return True
            if time.monotonic() > deadline:
                raise TimeoutError("Ordinary model key hold did not advance virtual time")
            self.rsp.run(0.025)
        return False

    def release_keys(self) -> None:
        if not self.pending_releases:
            return
        self.rsp.send("c")
        for name in self.pending_releases:
            self.qmp.command(
                "input-send-event",
                events=[
                    {"type": "key", "data": {"down": False, "key": {"type": "qcode", "data": name}}}
                ],
            )
        self.pending_releases.clear()
        self.rsp.wait_running(0.001)

    def key(self, name: str, breakpoint: int = 0) -> bool:
        """Release every physical key even if a filesystem breakpoint interrupts it."""
        for down in (True, False):
            self.rsp.send("c")
            self.qmp.command(
                "input-send-event",
                events=[
                    {"type": "key", "data": {"down": down, "key": {"type": "qcode", "data": name}}}
                ],
            )
            if down:
                self.pending_releases.append(name)
            else:
                self.pending_releases.remove(name)
            self.rsp.wait_running(0.001)
            if self.hold(breakpoint):
                return True
        return False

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
        template_seen = False
        diagnostic_seen = False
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
                if (
                    template_seen
                    or files
                    or partial
                    or name_bytes
                    or offset
                    or index
                    or data != self.profile.function_template
                    or attr
                    not in ({2} if self.mode == "archive" else {int(self.mode == "legacy"), 2})
                ):
                    raise ValueError(
                        "Helper mode or original Function template differs from the verified profile"
                    )
                template_seen = True
                if attr == 2:
                    self.archive_only = True
            elif kind == 7:
                if (
                    not template_seen
                    or not self.archive_only
                    or diagnostic_seen
                    or files
                    or partial
                    or name_bytes
                    or offset
                    or index
                    or total != 96
                    or attr != 1
                ):
                    raise ValueError("Startup diagnostics must precede a read-only file export")
                diagnostic = startup_diagnostic(data)
                if self.startup_diagnostic is not None and self.startup_diagnostic != diagnostic:
                    raise ValueError("Startup diagnostic changed during the same invocation")
                self.startup_diagnostic = diagnostic
                diagnostic_seen = True
            elif kind == 4:
                if count > 30 or count % 2:
                    raise ValueError("Invalid original short-alias observation")
                aliases[index] = data
            elif kind == 3:
                if index or total:
                    raise ValueError("Original cache or media flush failed")
                self.flush = {"cache_flush_status": index, "media_flush_status": total}
            elif kind == 2:
                if not template_seen or index != len(files) or partial or active is not None:
                    raise ValueError("Incomplete original filesystem directory export")
                required = {
                    str_value(row["exact_name_utf16_hex"])
                    for row in self.names
                    if expected is None or str_value(row["exact_name_utf16_hex"]) in expected
                }
                if used != required:
                    raise ValueError("Not every raw-name binding was observed exactly once")
                return tuple(files), digest
            elif kind == 1:
                if (
                    not template_seen
                    or not name_bytes
                    or (not count and total)
                    or index != len(files)
                    or offset != len(partial)
                    or count > total - offset
                ):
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


def review_cleanup_selection(
    before: tuple[FileRecord, ...],
    profile: StockProfile,
    mode: str,
    build: Mapping[str, object],
    selection: dict[str, object] | None,
) -> tuple[MigrationPlan, set[bytes]]:
    """Bind explicit cleanup to the current full capture before any approval input."""
    selected: set[bytes] = set()
    if selection is not None:
        if mode != "uninstall" or selection.get("schema") != "aspex.uninstall-selection.v1":
            raise ValueError("An explicit full-uninstall cleanup selection is required")
        names = [
            bytes.fromhex(str_value(name)) for name in list_value(selection["names_utf16_hex"])
        ]
        if len(names) > 64 or len(set(names)) != len(names):
            raise ValueError("Cleanup accepts at most64 distinct exact filenames")
        selected = set(names)
    remove_platform = PLATFORM_APP_NAME.encode("utf-16le") in selected
    if remove_platform and "canonical-platform-removal-v1" not in list_value(
        build.get("features", [])
    ):
        raise ValueError("Rebuild the helper with canonical platform-removal support")
    plan = make_plan(before, profile, mode, remove_platform=remove_platform)
    if selection is not None:
        eligible = {
            row.original.name_utf16
            for row in plan.files
            if not row.original.attributes & 0x1D
            and (
                row.classification == "resource-file"
                or (
                    plan.remove_platform
                    and row.classification == "platform-entry-removal"
                    and is_platform_entry(row.original.name, row.original.data)
                )
            )
        }
        if not selected <= eligible:
            raise ValueError(
                "Cleanup requires archived resources or the exact canonical platform entry"
            )
        if "files" in selection:
            records = list_value(selection["files"])
            selected_records = {
                str_value(row["name_utf16_hex"]): row
                for value in records
                for row in (object_value(value),)
            }
            if len(selected_records) != len(records) or set(selected_records) != {
                name.hex() for name in selected
            }:
                raise ValueError("Cleanup review records do not match its exact selected names")
            for original in before:
                reviewed = selected_records.get(original.name_utf16.hex())
                if reviewed is not None and (
                    reviewed["sha256"] != original.sha256
                    or reviewed["bytes"] != len(original.data)
                    or reviewed["attributes"] != original.attributes
                ):
                    raise ValueError("Selected original file changed since cleanup review")
    return plan, selected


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
    purge_selection: Path | None = None,
    capture_only: bool = False,
) -> dict[str, object]:
    identity = check_model(binary, binary_receipt)
    process = ModelProcess(model_pid, binary, gdb_port, qmp_port)
    build = load_object(helper_build)
    if build.get("schema") != "aspex.native-migration-helper.v1":
        raise ValueError("Expected a built standalone native migration helper")
    if hashlib.sha256(helper_elf.read_bytes()).hexdigest() != build["elf_sha256"]:
        raise ValueError("Helper ELF differs from its build receipt")
    mode = str_value(build["mode"])
    if mode not in ("legacy", "uninstall", "archive"):
        raise ValueError("Unknown native migration helper mode")
    if mode == "archive" and "archive-only-v1" not in list_value(build.get("features", [])):
        raise ValueError("Expected a build with compiled archive-only enforcement")
    profile = StockProfile.from_image(stock_image.read_bytes())
    offsets = object_value(build["offsets"])
    output.mkdir(parents=True, exist_ok=False)
    parent = os.open(output.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(parent)
    finally:
        os.close(parent)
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
        arm = read_arm_image(helper_elf)
        expected_image = bytearray(arm["payload"])
        for relocation in arm["relocations"]:
            value = struct.unpack_from("<I", expected_image, relocation)[0]
            struct.pack_into("<I", expected_image, relocation, (value + base) & 0xFFFFFFFF)
        if rsp.read(base, len(expected_image)) != expected_image:
            raise ValueError("Live helper image differs from its verified ELF after relocation")
        rsp.command(f"z1,{DIRECTORY:x},2")
        rsp.command(f"Z1,{capture.callback:x},2")
        before, checksum = capture.files()
        if capture.archive_only:
            if purge_selection:
                raise ValueError("An archive-only invocation cannot accept cleanup selections")
            capture_only = True
            report["archive_only"] = True
            report["conversion_authorized"] = False
        if capture.startup_diagnostic is not None:
            verify_startup_helper(build, capture.startup_diagnostic)
            report["startup_diagnostic"] = capture.startup_diagnostic
        snapshot_bytes, snapshot_sha = write_snapshot(output / "before.bin", before)
        selection = load_object(purge_selection) if purge_selection else None
        plan_mode = "uninstall" if capture.archive_only else mode
        plan, selected = review_cleanup_selection(before, profile, plan_mode, build, selection)
        indices = [index for index, row in enumerate(before) if row.name_utf16 in selected]
        receipt = {
            "files": len(before),
            "bytes": snapshot_bytes,
            "status": 0,
            "sha256": snapshot_sha,
            "stream_crc": checksum,
            "scope": "complete original directory with exact reads and clean termination",
        }
        if selected:
            receipt["purge_names_utf16_hex"] = [before[index].name_utf16.hex() for index in indices]
        if capture.archive_only:
            receipt["archive_only"] = True
            receipt["live_state_preservation_verified"] = False
        if capture.startup_diagnostic is not None:
            receipt["startup_diagnostic"] = capture.startup_diagnostic
        write_archive(output / "recovery.axm", plan, receipt)
        recovered, _ = read_archive(output / "recovery.axm")
        if tuple(row.original for row in recovered.files) != before:
            raise ValueError(f"Backup/classification did not validate: {recovered.blockers}")
        if not recovered.transformable and not capture_only:
            raise ValueError(f"Typed classification blocks migration: {recovered.blockers}")
        if (
            not capture_only
            and mode == "uninstall"
            and not recovered.remove_platform
            and any(
                is_platform_entry(row.original.name, row.original.data) for row in recovered.files
            )
        ):
            raise ValueError("Select the archived canonical Aspex entry before full removal")
        report["classification"] = recovered.summary()
        before = tuple(row.original for row in recovered.files)
        del plan
        # The preflight remains native and runs before writes; this host check
        # explains its fixed source-buffer boundary before approval is entered.
        for row in recovered.files:
            typed = row.classification in (
                "stock-program",
                "stock-settings",
                "stock-value",
            )
            if not capture_only and typed and len(row.original.data) > 12288:
                raise ValueError(
                    f"Native typed preflight input exceeds 12288 bytes: {row.original.name}"
                )
        report["archive_verified_before_approval"] = hashlib.sha256(
            (output / "recovery.axm").read_bytes()
        ).hexdigest()
        if capture_only:
            qmp.command("quit")
            deadline = time.monotonic() + 30
            while process.poll() is None:
                if time.monotonic() > deadline:
                    raise TimeoutError("The captured model did not stop")
                time.sleep(0.05)
            report["capture_only"] = True
            report["success"] = True
            report["model_stopped_without_save"] = True
            write_json_new(output / "before-receipt.json", receipt)
            return report
        report["approval_wire_sequence"] = rsp.seq
        write_json_new(output / "before-receipt.json", receipt)
        capture.advance()
        rsp.command(f"z1,{capture.callback:x},2")
        capture.release_keys()
        rsp.run(1)
        for index in indices:
            for digit in str(index):
                capture.key(digit)
            capture.key("f3")
            checksum = zlib.crc32(struct.pack("<I", index), checksum)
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
            if row.original.name_utf16 not in selected
        }
        after, _ = capture.files(expected)
        write_snapshot(output / "after.bin", after)
        report["verified_transformations"] = verify_transformed_inventory(
            recovered, after, tuple(selected)
        )
        report["purged_names_utf16_hex"] = [before[index].name_utf16.hex() for index in indices]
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
    except Exception as error:
        report["error"] = str(error)
        raise
    finally:
        if approved and process.poll() is None:
            # A partial typed rewrite must never fall through to ordinary SAVE.
            qmp.command("quit")
            report["stopped_after_approval_failure"] = True
        rsp.s.close()
        rsp.close()
        qmp.file.close()
        qmp.socket.close()
        write_json_new(output / "run.json", report)
