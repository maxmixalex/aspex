"""Three fixed original-updater reads; no write, return or arbitrary CDB interface."""

from __future__ import annotations

import ctypes
import struct
from collections.abc import Callable
from dataclasses import asdict

from aspex_manager.windows import U32, integer
from finalizer.windows_output import _Pipe
from tools.json_data import decode_object, int_value, str_value
from tools.model_deploy_journal import canonical, command, geometry, read_extent, sha
from tools.usb_journal import EventJournal
from tools.windows_deploy import Host
from tools.windows_transaction_directory import WindowsDirectory
from tools.windows_updater import (
    SCSI_ADDRESS,
    SPT,
    Endpoint,
    StorageApi,
    logical_table,
    packet,
    response_fields,
)
from tools.windows_updater_worker import WindowsReadWorker, _worker

DRIVES = (0x70, 0x60, 0x50)
READ_BYTES = 4 * 2048


def request_cdb(drive: int) -> bytes:
    if type(drive) is not int or drive not in DRIVES:
        raise ValueError("Only the three system first blocks are diagnostic inputs")
    return b"\xc0\x13" + bytes((drive,)) + struct.pack(">QI", 0, 4) + b"\0"


def native_report(api: StorageApi, handle: int, drive: int) -> dict[str, object]:
    """Preserve returned bytes even on failure; never invent unreturned sense/data."""
    cdb = request_cdb(drive)
    address = api.query(handle, SCSI_ADDRESS, b"", 8)
    buffer = packet(cdb, READ_BYTES, address, 7)
    request, returned = buffer.raw, U32()
    ok = bool(
        api.control(
            handle, SPT, buffer, len(buffer), buffer, len(buffer), ctypes.byref(returned), None
        )
    )
    error = 0 if ok else integer(api.error_code())
    count = returned.value
    report: dict[str, object] = {
        "schema": "aspex.windows.system-read-diagnostic-response.v1",
        "drive": drive,
        "start_sector": 0,
        "sector_count": 4,
        "cdb_hex": cdb.hex(),
        "request_native_hex": request.hex(),
        "ioctl_succeeded": ok,
        "win32_error": error,
        "returned_bytes": count,
        "native_hex": buffer.raw[:count].hex() if 0 <= count <= len(buffer) else "",
        "successful_read": False,
        "fatal": True,
    }
    if not ok:
        report["error"] = "Native read failed; no retry or following diagnostic read"
        return report
    try:
        fields = response_fields(buffer, request, count)
    except (OSError, ValueError) as failure:
        report["error"] = str(failure)
        return report
    report.update(fields)
    status = int_value(fields["scsi_status"])
    complete = (
        status == 0
        and int_value(fields["transfer_bytes"]) == READ_BYTES
        and not any(bytes.fromhex(str_value(fields["sense_hex"])))
    )
    report["successful_read"] = complete
    # A bounded CHECK CONDITION is evidence, never a successful data read.
    report["fatal"] = not (complete or status == 2)
    if report["fatal"]:
        report["error"] = "Unexpected SCSI result; no following diagnostic read"
    return report


class WindowsDiagnosticWorker(WindowsReadWorker):
    """The existing owner/JobObject with only its fixed diagnostic mode enabled."""

    def _process_spec(self, child: _Pipe) -> tuple[Callable[..., None], tuple[object, ...]]:
        return _worker, (child, self._endpoint, None, False, True)

    def first_block(self, handle: int, drive: int) -> dict[str, object]:
        self._require(handle)
        request_cdb(drive)
        report = decode_object(self._exchange(b"D", None))
        if (
            report.get("schema") != "aspex.windows.system-read-diagnostic-response.v1"
            or report.get("drive") != drive
            or report.get("start_sector") != 0
            or report.get("sector_count") != 4
            or report.get("cdb_hex") != request_cdb(drive).hex()
            or type(report.get("fatal")) is not bool
            or type(report.get("successful_read")) is not bool
        ):
            self.abort()
            raise OSError("Diagnostic worker report differs from its fixed request")
        return report


def capture(
    endpoint: Endpoint,
    storage_sha256: str,
    output: WindowsDirectory,
    trace: EventJournal,
    owner_check: Callable[[], None],
) -> dict[str, object]:
    """Close the one worker before returning any completed diagnostic result."""
    owner_check()
    worker = WindowsDiagnosticWorker(endpoint, trace)
    records: list[dict[str, object]] = []
    try:
        if worker.endpoints() != (endpoint,):
            raise OSError("Diagnostic endpoint changed before open")
        handle = worker.open(endpoint)

        def check() -> None:
            owner_check()
            if worker.endpoints() != (endpoint,) or sha(worker.identity(handle)) != storage_sha256:
                raise OSError("Diagnostic port, instance or storage identity changed")

        check()
        for drive in DRIVES:
            check()
            issued = {
                "drive": drive,
                "cdb_hex": request_cdb(drive).hex(),
                "attempt": 1,
                "no_retry": True,
            }
            output.publish(f"issued-{drive:02x}.json", canonical(issued))
            trace.append("transactions", [{"kind": "system-diagnostic-issued", **issued}])
            report = worker.first_block(handle, drive)
            output.publish(f"response-{drive:02x}.json", canonical(report))
            output.publish(
                f"response-{drive:02x}.bin", bytes.fromhex(str_value(report["native_hex"]))
            )
            if report.get("successful_read") is True:
                data = bytes.fromhex(str_value(report["data_hex"]))
                if len(data) != READ_BYTES:
                    raise OSError("Diagnostic successful data length differs")
                output.publish(f"system-{drive:02x}-first.bin", data)
            records.append(report)
            if report["fatal"] is True:
                raise OSError(str_value(report.get("error", "Diagnostic transport failed")))
            check()
        worker.close(handle)
    except BaseException:
        # This only terminates/joins the host child. It sends no reset or CDB.
        worker.abort()
        raise
    owner_check()
    return {
        "schema": "aspex.windows.system-read-diagnostic.v1",
        "endpoint": asdict(endpoint),
        "storage_identity_sha256": storage_sha256,
        "diagnostic_reads_attempted": len(records),
        "successful_reads": sum(r["successful_read"] is True for r in records),
        "reports": [f"response-{drive:02x}.json" for drive in DRIVES],
        "worker_closed_successfully": True,
        "actual_device_writes": False,
        "return_command_sent": False,
        "safe_to_disconnect_established": False,
        "journal_state_changed": False,
    }


HEALTHY_DRIVES = (0x50, 0x60)
HEALTHY_SPAN = 6545408
HEALTHY_CAPACITY = 7471104


def _capacity_scope(frozen_table: bytes) -> None:
    systems = {drive.tag: drive for drive in logical_table(frozen_table)}
    if any(
        systems[tag].number != tag or systems[tag].capacity != HEALTHY_CAPACITY
        for tag in HEALTHY_DRIVES
    ):
        raise ValueError("The reviewed healthy capacities differ from the frozen drive table")


def _healthy_metadata(host: Host, frozen_table: bytes) -> None:
    count = int.from_bytes(command(host, b"\xc0\x05" + bytes(14), 2), "big")
    if not 0 < count <= 8:
        raise ValueError("Invalid complete logical-drive count")
    table = command(host, bytes((0xC0, 5, count)) + bytes(13), 2 + 11 * count)
    if table != frozen_table:
        raise ValueError("Current complete logical-drive table differs from the frozen job")
    drives = geometry(table, HEALTHY_SPAN)
    for tag in HEALTHY_DRIVES:
        if drives[tag] != tag:
            raise ValueError("This fixed healthy-drive scope requires the reviewed drive numbers")
        sector = command(host, bytes((0xC0, 0x12, tag)) + bytes(13), 4)
        if int.from_bytes(sector, "big") != 2048:
            raise ValueError("Healthy system-sector geometry changed")


def capture_healthy(
    endpoint: Endpoint,
    storage_sha256: str,
    frozen_table: bytes,
    preimages: dict[int, bytes],
    output: WindowsDirectory,
    trace: EventJournal,
    owner_check: Callable[[], None],
    *,
    complete_capacity: bool = False,
) -> dict[str, object]:
    """Verify the frozen prefixes; a separately permitted capacity read saves new tails."""
    if set(preimages) != set(HEALTHY_DRIVES) or any(
        len(data) != HEALTHY_SPAN for data in preimages.values()
    ):
        raise ValueError("The two complete frozen healthy preimages are required")
    if complete_capacity:
        _capacity_scope(frozen_table)
    read_bytes = HEALTHY_CAPACITY if complete_capacity else HEALTHY_SPAN
    owner_check()
    worker = WindowsReadWorker(endpoint, trace)
    records: list[dict[str, object]] = []
    try:
        host = Host(
            endpoint, worker, {"storage_identity_sha256": storage_sha256}, owner_check, trace
        )
        _healthy_metadata(host, frozen_table)
        output.publish(
            "metadata-before.json",
            canonical({"logical_table_hex": frozen_table.hex(), "sector_bytes": 2048}),
        )
        for tag in HEALTHY_DRIVES:
            expected = preimages[tag]
            issued = {"tag": tag, "start_sector": 0, "sector_count": read_bytes // 2048}
            output.publish(f"issued-{tag:02x}-full.json", canonical(issued))
            data = bytearray()
            for start in range(0, read_bytes // 2048, 4):
                take = min(4, read_bytes // 2048 - start)
                block = read_extent(host, tag, start, take)
                prefix_bytes = max(0, min(len(block), HEALTHY_SPAN - start * 2048))
                matches = (
                    block[:prefix_bytes] == expected[start * 2048 : start * 2048 + prefix_bytes]
                    if prefix_bytes
                    else None
                )
                trace.append(
                    "transactions",
                    [
                        {
                            "kind": "healthy-system-preimage-block",
                            "tag": tag,
                            "start_sector": start,
                            "sector_count": take,
                            "response_sha256": sha(block),
                            "matches_frozen_preimage": matches,
                            "prefix_verified_bytes": prefix_bytes,
                            "new_tail_bytes": len(block) - prefix_bytes,
                        }
                    ],
                )
                if matches is False:
                    raise OSError(f"Healthy tag {tag:02x} differs at sector {start}; no retry")
                data.extend(block)
            observed = bytes(data)
            if len(observed) != read_bytes or observed[:HEALTHY_SPAN] != expected:
                raise OSError("Healthy capacity length or frozen prefix differs")
            filename = f"system-{tag:02x}-{'capacity' if complete_capacity else 'full'}.bin"
            output.publish(filename, observed)
            if output.read(filename) != observed:
                raise OSError("Saved healthy preimage failed independent local readback")
            if complete_capacity:
                tail = observed[HEALTHY_SPAN:]
                tail_file = f"system-{tag:02x}-tail.bin"
                output.publish(tail_file, tail)
                if output.read(tail_file) != tail:
                    raise OSError("Saved new healthy tail failed independent local readback")
                records.append(
                    {
                        "tag": tag,
                        "capacity_bytes": read_bytes,
                        "prefix_verified_bytes": HEALTHY_SPAN,
                        "expected_prefix_sha256": sha(expected),
                        "observed_prefix_sha256": sha(observed[:HEALTHY_SPAN]),
                        "tail_bytes": len(tail),
                        "tail_sha256": sha(tail),
                        "tail_has_prior_baseline": False,
                        "capacity_sha256": sha(observed),
                        "capacity_file": filename,
                        "tail_file": tail_file,
                    }
                )
            else:
                records.append(
                    {
                        "tag": tag,
                        "bytes": len(observed),
                        "expected_sha256": sha(expected),
                        "observed_sha256": sha(observed),
                        "matches_frozen_preimage": True,
                        "file": filename,
                    }
                )
        _healthy_metadata(host, frozen_table)
        host.finish()
        output.publish(
            "metadata-after.json",
            canonical({"logical_table_hex": frozen_table.hex(), "sector_bytes": 2048}),
        )
        host.close()
    except BaseException:
        # Host child termination only: no retry, reset, return or media command.
        worker.abort()
        raise
    owner_check()
    result: dict[str, object] = {
        "schema": "aspex.windows.healthy-system-preimage-verification.v1",
        "success": True,
        "healthy_preimages_verified": True,
        "endpoint": asdict(endpoint),
        "storage_identity_sha256": storage_sha256,
        "logical_table_sha256": sha(frozen_table),
        "span_bytes": HEALTHY_SPAN,
        "replicas": records,
        "worker_closed_successfully": True,
        "actual_device_writes": False,
        "return_command_sent": False,
        "drive70_read": False,
        "journal_state_changed": False,
        "safe_to_disconnect_established": False,
    }
    if complete_capacity:
        result.update(
            schema="aspex.windows.healthy-system-capacity-capture.v1",
            complete_capacities_captured=True,
            healthy_prefixes_verified=True,
            prefix_verified_bytes=HEALTHY_SPAN,
            capacity_bytes=HEALTHY_CAPACITY,
            tail_has_prior_baseline=False,
        )
        del result["span_bytes"]
        del result["healthy_preimages_verified"]
    return result
