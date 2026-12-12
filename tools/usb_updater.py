"""Normal virtual-host control/BOT traffic to the unmodified original updater.

Host staging is temporary SRAM while CPU execution is stopped: save all bytes,
exclude all current dQH/dTD/DMA pages, perform synchronous model DMA, restore
every saved byte, verify its hash, then resume. No guest CPU state or executable
byte is patched. The virtual-host interface models whole completed transfers.
"""

from __future__ import annotations

import hashlib
import json
import struct
import time
from collections.abc import Mapping
from pathlib import Path
from typing import NotRequired, TypedDict

from firmware.sb_gate import inspect
from tools.json_data import list_value, load_object, object_value, str_value
from tools.model_protocol import RSPProtocol, RunStop
from tools.run_resources import atomic_json
from tools.usb_journal import EventJournal


class CswStatus(TypedDict):
    signature: str
    tag: int
    residue: int
    status: int


class ScsiEvent(TypedDict):
    kind: str
    cdb_hex: str
    cbw_hex: str
    requested_bytes: int
    direction: str
    before: dict[str, object]
    data_phase_stall: NotRequired[str]
    clear_halt_setup_hex: NotRequired[str]
    response_bytes: NotRequired[int]
    response_sha256: NotRequired[str]
    response_hex: NotRequired[str]
    csw_hex: NotRequired[str]
    csw: NotRequired[CswStatus]
    after: NotRequired[dict[str, object]]


class FirmwareTransfer(TypedDict):
    tag: str
    drive: int
    capacity_bytes: int
    writes: int
    reads: int
    read_only: bool
    sector_size: NotRequired[int]
    original_bytes_sha256: NotRequired[str]
    padded_sha256: NotRequired[str]
    matches_input: NotRequired[bool]


BASE = 0x80080000


class EndpointStallError(RuntimeError):
    pass


# Preserve the import used by existing local observer scripts.
EndpointStall = EndpointStallError


class Host:
    def __init__(self, rsp: RSPProtocol, out: Path, *, incremental: bool = False) -> None:
        self.rsp = rsp
        self.out = out
        self.transactions: list[Mapping[str, object]] = []
        self.staging: list[dict[str, object]] = []
        self.mmio_writes: list[dict[str, str]] = []
        self.log: dict[str, object] = {
            "transactions": self.transactions,
            "staging": self.staging,
            "mmio_writes": self.mmio_writes,
            "guest_code_patch": False,
            "host_capture": True,
            "transfer_granularity": "whole completed transfer, not individual USB packet",
            "staging_policy": "CPU stopped; exclude all current QH/dTD/buffer pages; save, DMA, restore and hash-check before resume",
        }
        self.tag = 0
        self.compact = False
        self.delay = 0.03
        self.last_response = b""
        self.journal = EventJournal(out) if incremental else None
        self._checkpoints = 0

    def save(self, force: bool = False) -> None:
        if self.journal is not None:
            self._save_events(force=force)
            return
        if self.compact and not force:
            return
        (self.out / "usb-session.json").write_text(json.dumps(self.log, indent=2) + "\n")

    def _save_events(self, *, force: bool = False, final: bool = False) -> None:
        assert self.journal is not None
        # A STALL control request can complete inside an unfinished SCSI event.
        # Retain that small pending prefix until its final CSW/after state exists.
        completed = 0
        for event in self.transactions:
            if not final and "after" not in event:
                break
            completed += 1
        self.journal.append("transactions", self.transactions[:completed])
        del self.transactions[:completed]
        self.journal.append("staging", list(self.staging))
        self.staging.clear()
        self.journal.append("mmio_writes", list(self.mmio_writes))
        self.mmio_writes.clear()
        self._checkpoints += 1
        if force or self._checkpoints % 128 == 0:
            self.log["event_log"] = self.journal.receipt()
            atomic_json(self.out / "usb-session.json", self.log)

    def finish_log(self) -> None:
        """Seal all evidence, including an incomplete failing transaction."""
        if self.journal is None:
            self.save(force=True)
            return
        self._save_events(force=True, final=True)
        self.log["event_log"] = self.journal.seal()
        atomic_json(self.out / "usb-session.json", self.log)
        # Publication/readback precede deletion. Interrupted runs retain raw JSONL.
        self.journal.path.unlink()

    def read(self, a: int, n: int) -> bytes:
        if n > 1024:
            return b"".join(self.read(a + off, min(1024, n - off)) for off in range(0, n, 1024))
        d = self.rsp.command(f"m{a:x},{n:x}")
        if len(d) != n * 2:
            raise RuntimeError(f"failed read {a:x}/{n:x}: {d[:80]}")
        return bytes.fromhex(d)

    def word(self, a: int) -> int:
        return int.from_bytes(self.read(a, 4), "little")

    def write(self, o: int, v: int) -> None:
        self.mmio_writes.append({"offset": hex(o), "value": hex(v)})
        self.rsp.write(BASE + o, struct.pack("<I", v))

    def state(self, full: bool = False) -> dict[str, object]:
        if self.compact and not full:
            return {"pc": hex(self.rsp.reg(15)), "endptstat": hex(self.word(BASE + 0x1B8))}
        qh = self.word(BASE + 0x158)
        return {
            "pc": hex(self.rsp.reg(15)),
            "usb": {
                hex(x): hex(self.word(BASE + x))
                for x in (
                    0x140,
                    0x144,
                    0x148,
                    0x154,
                    0x158,
                    0x1AC,
                    0x1B0,
                    0x1B8,
                    0x1BC,
                    0x1C0,
                    0x1C4,
                    0x1C8,
                )
            },
            "qh": self.read(qh, 640).hex(),
            "td": self.read(0x2D280, 320).hex(),
            "heap_table": self.read(0x4091C, 80).hex(),
            "media_record": self.read(0x2F454, 128).hex(),
            "nand_hardware": {
                hex(a): hex(self.word(a))
                for a in [
                    0x80004010,
                    0x80004200,
                    0x80004210,
                    0x80004240,
                    0x80004270,
                    0x80008000,
                    0x80008010,
                    0x80008020,
                    0x8000C000,
                    0x8000C010,
                    0x8000C020,
                    0x8000C030,
                    0x8000C040,
                    0x8000C050,
                    0x8000C060,
                    0x8000C0B0,
                    0x8000C0C0,
                ]
            },
        }

    def run(self, seconds: float | None = None) -> RunStop:
        result = self.rsp.run(self.delay if seconds is None else seconds)
        if not result["timeout"] and self.rsp.reg(15) == 0xCF0C:
            evidence: dict[str, object] = {
                "pc": "0xcf0c",
                "instruction_hex": self.read(0xCF0C, 2).hex(),
                "before": self.rsp.registers(),
                "ctx_expected_bytes": self.word(0x2D468),
                "lun_processed_bytes": self.word(0x2D490),
            }
            self.rsp.command("z0,cf0c,2")
            evidence["actual_step_reply"] = self.rsp.command("s")
            evidence["after"] = self.rsp.registers()
            self.log["allocation_residue_native_subtraction"] = evidence
            result = self.rsp.run(self.delay if seconds is None else seconds)
        return result

    def endpoint_ready(self, ep: int, tx: bool) -> bool:
        """Require the primed dQH overlay to own an active transfer.

        The stock driver can reinitialize its queue heads while ENDPTSTAT
        still contains the previous control-IN bit. That bit alone must
        not authorize DMA from the now inactive overlay.
        """
        bit = 1 << (ep + (16 if tx else 0))
        if not self.word(BASE + 0x1B8) & bit:
            return False
        base = self.word(BASE + 0x158)
        if not base:
            return False
        token = self.word(base + 64 * (2 * ep + int(tx)) + 12)
        if not token & 0x80:
            samples = list_value(self.log.setdefault("inactive_endpoint_observations", []))
            if len(samples) < 16:
                samples.append(
                    {
                        "endpoint": ep,
                        "direction": "IN" if tx else "OUT",
                        "qh_base": base,
                        "token": token,
                    }
                )
        return bool(token & 0x80)

    def wait_ready(self, ep: int, tx: bool, seconds: float = 2) -> None:
        deadline = time.monotonic() + seconds
        while True:
            if self.word(BASE + 0x1C0 + 4 * ep) & (1 << (16 if tx else 0)):
                raise EndpointStallError(f"endpoint {ep} {'IN' if tx else 'OUT'} halted by guest")
            if self.endpoint_ready(ep, tx):
                return
            if time.monotonic() >= deadline:
                raise RuntimeError(
                    f"endpoint {ep} {'IN' if tx else 'OUT'} not ready in {seconds}s; state={self.state()}"
                )
            self.run()

    def descriptor(self, ep: int, tx: bool) -> dict[str, str]:
        qh = self.word(BASE + 0x158) + 64 * (2 * ep + int(tx))
        current = self.word(qh + 4)
        return {
            "qh": hex(qh),
            "original_td": hex(current),
            "original": self.read(current, 32).hex(),
            "overlay": self.read(qh + 8, 32).hex(),
        }

    def staged(self, ep: int, tx: bool, data: bytes | None = None) -> bytes:
        qhbase = self.word(BASE + 0x158)
        ranges = [(qhbase, qhbase + 640, "QH array"), (0x2D280, 0x2D3C0, "stock TD array")]
        # The CPU is stopped and no virtual-host DMA has begun. Read all ten
        # queue heads in one bounded RAM snapshot; retain every exclusion below.
        queue_heads = self.read(qhbase, 640)
        for k in range(10):
            raw = struct.unpack_from("<8I", queue_heads, 64 * k + 8)
            curr = struct.unpack_from("<I", queue_heads, 64 * k + 4)[0]
            if curr:
                ranges.append((curr & ~31, (curr & ~31) + 32, "original TD"))
            for ptr in raw[2:7]:
                if ptr:
                    ranges.append((ptr & ~4095, (ptr & ~4095) + 4096, "DMA buffer page"))
        d = self.descriptor(ep, tx)
        token = int.from_bytes(bytes.fromhex(d["overlay"])[4:8], "little")
        n = (token >> 16) & 0x3FFF
        if not tx and data is None:
            raise ValueError("host OUT transfer requires payload bytes")
        payload = b"" if data is None else data
        actual = n if tx else len(payload)
        if actual > n:
            raise RuntimeError(f"host OUT {actual} exceeds queued {n}")
        preferred = 0x78000 if tx else 0x7C000
        extent = (actual + 4095) // 4096 * 4096
        if extent > 0x8000:
            raise RuntimeError("host staging exceeds SRAM")
        excluded = [(hex(a), hex(b), label) for a, b, label in ranges]
        # An unrelated primed endpoint can legitimately reference either old
        # staging page. Keep the entire live exclusion set and choose another
        # page inside the same physical host window while the CPU is stopped.
        candidates = (preferred, *range(0x78000, 0x80000 - extent + 1, 4096))
        addr = (
            next(
                (
                    address
                    for address in candidates
                    if address + extent <= 0x80000
                    and not any(address < b and address + extent > a for a, b, _ in ranges)
                ),
                None,
            )
            if extent
            else preferred
        )
        if addr is None:
            rejected = list_value(self.log.setdefault("staging_rejections", []))
            if len(rejected) < 16:
                rejected.append(
                    {
                        "endpoint": ep,
                        "direction": "IN" if tx else "OUT",
                        "saved_extent": extent,
                        "excluded_ranges": excluded,
                    }
                )
            raise RuntimeError("no host staging span avoids live DMA metadata/buffer")
        old = self.read(addr, extent) if extent else b""
        evidence: dict[str, object] = {
            "endpoint": ep,
            "direction": "IN" if tx else "OUT",
            "address": hex(addr),
            "preferred_address": hex(preferred),
            "length": actual,
            "saved_extent": extent,
            "excluded_ranges": excluded,
            "before_sha256": hashlib.sha256(old).hexdigest(),
            "td_before": d,
        }
        if self.compact:
            evidence["excluded_ranges_sha256"] = hashlib.sha256(
                json.dumps(excluded).encode()
            ).hexdigest()
            evidence["excluded_ranges_count"] = len(excluded)
            evidence["overlap_check_passed"] = True
            del evidence["excluded_ranges"]
        self.staging.append(evidence)
        try:
            if tx:
                self.write(0x818, addr)
            else:
                if data:
                    self.rsp.write(addr, data)
                self.write(0x80C, addr)
                self.write(0x810, len(payload))
            self.write(0x800, 0x80000000 | ((1 if tx else 2) << 5) | ep)
            if tx:
                status = self.word(BASE + 0x814)
                evidence["vh_status"] = hex(status)
                if status & 0x10000:
                    raise RuntimeError("VH IN DMA error")
                result = self.read(addr, status & 0xFFFF)
            else:
                result = b""
            evidence["td_after"] = self.descriptor(ep, tx)
            moved = result if tx else payload
            evidence["data_sha256"] = hashlib.sha256(moved).hexdigest()
            if not self.compact:
                evidence["data_hex"] = moved.hex()
        finally:
            if extent:
                self.rsp.write(addr, old)
            restored = self.read(addr, extent) if extent else b""
            evidence["after_sha256"] = hashlib.sha256(restored).hexdigest()
            evidence["restored_before_cpu_resume"] = old == restored
            if old != restored:
                raise RuntimeError("host staging restore failed; refusing CPU resume")
        return result

    def control(self, setup: bytes) -> bytes:
        event: dict[str, object] = {"kind": "control", "setup": setup.hex(), "before": self.state()}
        self.transactions.append(event)
        self.write(0x804, int.from_bytes(setup[:4], "little"))
        self.write(0x808, int.from_bytes(setup[4:], "little"))
        self.write(0x800, 0x80000000)
        # A new bus request must reach the original device ISR before a
        # descriptor left primed by the preceding control transfer is used.
        self.run()
        self.wait_ready(0, True)
        response = self.staged(0, True)
        event["response_hex"] = response.hex()
        self.run()
        if setup[0] & 0x80:
            self.wait_ready(0, False)
            self.staged(0, False, b"")
            self.run()
        event["after"] = self.state()
        self.save()
        return response

    def enumerate(self) -> None:
        dev = self.control(bytes.fromhex("8006000100001200"))
        if len(dev) != 18 or dev[:2] != b"\x12\x01":
            raise RuntimeError("invalid real device descriptor")
        self.control(bytes.fromhex("0005010000000000"))
        cfg = self.control(bytes.fromhex("8006000200000900"))
        size = int.from_bytes(cfg[2:4], "little")
        cfg = self.control(struct.pack("<BBHHH", 0x80, 6, 0x200, 0, size))
        self.log["configuration_descriptor_hex"] = cfg.hex()
        endpoints = []
        p = 0
        while p < len(cfg):
            n = cfg[p]
            if n < 2 or p + n > len(cfg):
                raise RuntimeError("malformed guest configuration descriptor")
            if cfg[p + 1] == 5 and cfg[p + 3] & 3 == 2:
                endpoints.append(cfg[p + 2])
            p += n
        self.ep_in = next(x & 15 for x in endpoints if x & 0x80)
        self.ep_out = next(x & 15 for x in endpoints if not x & 0x80)
        self.control(struct.pack("<BBHHH", 0, 9, cfg[5], 0, 0))
        self.log["bulk_endpoints"] = {"in": self.ep_in, "out": self.ep_out}
        self.save()

    def scsi(
        self,
        cdb: bytes,
        length: int = 0,
        data: bytes | None = None,
        timeout: float = 3,
        allow_failure: bool = False,
    ) -> ScsiEvent:
        self.tag += 1
        is_in = data is None
        cbw = struct.pack(
            "<IIIBBB", 0x43425355, self.tag, length, 0x80 if is_in else 0, 0, len(cdb)
        ) + cdb.ljust(16, b"\0")
        event: ScsiEvent = {
            "kind": "BOT/SCSI",
            "cdb_hex": cdb.hex(),
            "cbw_hex": cbw.hex(),
            "requested_bytes": length,
            "direction": "IN" if is_in else "OUT",
            "before": self.state(),
        }
        self.transactions.append(event)
        if cdb[:2] == b"\xc1\x06" and self.rsp.command("Z0,cf0c,2") != "OK":
            raise RuntimeError("native residue observation breakpoint failed")
        self.wait_ready(self.ep_out, False, timeout)
        self.staged(self.ep_out, False, cbw)
        self.run()
        response = b""
        early_csw = None
        if length:
            if is_in:
                while len(response) < length:
                    try:
                        self.wait_ready(self.ep_in, True, timeout)
                    except EndpointStallError as exc:
                        event["data_phase_stall"] = str(exc)
                        event["clear_halt_setup_hex"] = struct.pack(
                            "<BBHHH", 2, 1, 0, 0x80 | self.ep_in, 0
                        ).hex()
                        self.control(bytes.fromhex(event["clear_halt_setup_hex"]))
                        break
                    part = self.staged(self.ep_in, True)
                    self.run()
                    if len(part) == 13 and part[:4] == b"USBS":
                        early_csw = part
                        break
                    response += part
                    if not part:
                        break
            else:
                assert data is not None
                offset = 0
                while offset < len(data):
                    self.wait_ready(self.ep_out, False, timeout)
                    desc = self.descriptor(self.ep_out, False)
                    token = int.from_bytes(bytes.fromhex(desc["overlay"])[4:8], "little")
                    capacity = (token >> 16) & 0x3FFF
                    if not capacity:
                        raise RuntimeError("zero-length bulk OUT while payload remains")
                    chunk = data[offset : offset + capacity]
                    self.staged(self.ep_out, False, chunk)
                    offset += len(chunk)
                    self.run()
        if early_csw is None:
            self.wait_ready(self.ep_in, True, timeout)
            csw = self.staged(self.ep_in, True)
            self.run()
        else:
            csw = early_csw
        self.last_response = response
        event.update(
            {
                "response_bytes": len(response),
                "response_sha256": hashlib.sha256(response).hexdigest(),
                "csw_hex": csw.hex(),
                "after": self.state(),
            }
        )
        if not self.compact:
            event["response_hex"] = response.hex()
        if len(csw) != 13:
            raise RuntimeError(f"CSW unexpected length {len(csw)}")
        signature, tag, residue, status = struct.unpack("<IIIB", csw)
        event["csw"] = {
            "signature": hex(signature),
            "tag": tag,
            "residue": residue,
            "status": status,
        }
        if signature != 0x53425355 or tag != self.tag:
            raise RuntimeError("CSW signature/tag mismatch")
        self.save()
        if status and not allow_failure:
            raise RuntimeError(
                f"original guest returned unsuccessful CSW status {status}: {cdb.hex()}"
            )
        return event


def full_firmware_transfer(
    h: Host, read_only: bool = False, firmware_path: str | Path | None = None
) -> None:
    """Use actual enumerated drive numbers and normal C123/C013, four sectors/CBW."""
    root = Path(__file__).resolve().parents[1]
    if firmware_path is None:
        raise ValueError("a firmware path is required")
    firmware = Path(firmware_path).resolve()
    data = firmware.read_bytes()
    gate: dict[str, object] = {}
    inspect(data, gate)
    digest = hashlib.sha256(data).hexdigest()
    h.log["write_input"] = {
        "path": str(firmware),
        "sha256": digest,
        "bytes": len(data),
        "gate": gate,
    }
    h.scsi(bytes.fromhex("c00500").ljust(16, b"\0"), 2)
    n = int.from_bytes(h.last_response, "big")
    if not 0 < n <= 8:
        raise RuntimeError(f"invalid logical table count {n}")
    h.scsi(bytes([0xC0, 5, n]).ljust(16, b"\0"), 2 + 11 * n)
    table = h.last_response
    h.log["logical_table_hex"] = table.hex()
    entries = [struct.unpack_from(">BBBQ", table, 2 + 11 * k) for k in range(n)]
    metadata_file = root / "firmware/updater_metadata.json"
    metadata = load_object(metadata_file) if not read_only else {}
    h.log["system_metadata_manifest"] = str(metadata_file) if metadata else None
    transfers: list[FirmwareTransfer] = []
    h.log["firmware_transfers"] = transfers
    started = time.monotonic()
    for tag in [0x50, 0x60, 0x70]:
        found = [x for x in entries if x[1] == 1 and x[2] == tag]
        if len(found) != 1:
            raise RuntimeError(f"no unique system drive tag {tag:x}")
        drive, _typ, _, capacity = found[0]
        record: FirmwareTransfer = {
            "tag": hex(tag),
            "drive": drive,
            "capacity_bytes": capacity,
            "writes": 0,
            "reads": 0,
            "read_only": read_only,
        }
        transfers.append(record)
        if metadata:
            for request in list_value(metadata["before_write"], "before_write"):
                req = object_value(request, "updater metadata request")
                request_cdb = bytearray.fromhex(str_value(req["cdb_hex"], "cdb_hex"))
                request_cdb[2] = drive
                payload = bytes.fromhex(str_value(req.get("data_hex", ""), "data_hex"))
                h.scsi(bytes(request_cdb), len(payload), data=payload)
        h.scsi(bytes([0xC0, 0x12, drive, 0]).ljust(16, b"\0"), 4)
        sector = int.from_bytes(h.last_response, "big")
        record["sector_size"] = sector
        if sector != 2048 or len(data) > capacity:
            raise RuntimeError("unexpected sector or insufficient actual capacity")
        sectors = (len(data) + sector - 1) // sector
        h.compact = True
        h.delay = 0.001
        if not read_only:
            for start in range(0, sectors, 4):
                count = min(4, sectors - start)
                payload = data[start * sector : (start + count) * sector].ljust(
                    count * sector, b"\xff"
                )
                cdb = bytes([0xC1, 0x23, drive]) + struct.pack(">QI", start, count) + b"\0"
                event = h.scsi(cdb, len(payload), data=payload)
                if event["csw"]["residue"]:
                    raise RuntimeError("original firmware write returned nonzero residue")
                record["writes"] += count
                if start % 512 == 0:
                    print(
                        json.dumps(
                            {
                                "progress": "write",
                                "tag": hex(tag),
                                "sector": start,
                                "sectors": sectors,
                                "elapsed": time.monotonic() - started,
                            }
                        ),
                        flush=True,
                    )
            for request in list_value(metadata.get("after_write", []), "after_write"):
                req = object_value(request, "updater metadata request")
                request_cdb = bytearray.fromhex(str_value(req["cdb_hex"], "cdb_hex"))
                request_cdb[2] = drive
                payload = bytes.fromhex(str_value(req.get("data_hex", ""), "data_hex"))
                h.scsi(bytes(request_cdb), len(payload), data=payload)
        original_hash = hashlib.sha256()
        padded_hash = hashlib.sha256()
        for start in range(0, sectors, 4):
            count = min(4, sectors - start)
            cdb = bytes([0xC0, 0x13, drive]) + struct.pack(">QI", start, count) + b"\0"
            event = h.scsi(cdb, count * sector)
            got = h.last_response
            expected = data[start * sector : (start + count) * sector].ljust(
                count * sector, b"\xff"
            )
            if got != expected:
                raise RuntimeError(f"original readback mismatch tag{tag:x} sector{start}")
            if event["csw"]["residue"]:
                raise RuntimeError("original firmware read returned nonzero residue")
            original_hash.update(got[: max(0, min(len(got), len(data) - start * sector))])
            padded_hash.update(got)
            record["reads"] += count
            if start % 512 == 0:
                print(
                    json.dumps(
                        {
                            "progress": "readback",
                            "tag": hex(tag),
                            "sector": start,
                            "sectors": sectors,
                            "elapsed": time.monotonic() - started,
                        }
                    ),
                    flush=True,
                )
        record.update(
            {
                "original_bytes_sha256": original_hash.hexdigest(),
                "padded_sha256": padded_hash.hexdigest(),
                "matches_input": original_hash.hexdigest() == digest,
            }
        )
        h.save(force=True)
        print(
            json.dumps(
                {
                    "completed_tag": hex(tag),
                    "original_sha256": original_hash.hexdigest(),
                    "matches_input": record["matches_input"],
                    "elapsed": time.monotonic() - started,
                }
            ),
            flush=True,
        )
    h.log["completed_operation"] = (
        "three complete specified firmware images verified by normal logical readback"
        if read_only
        else "three complete specified firmware images written and verified by normal logical readback"
    )


def session(rsp: RSPProtocol, out: Path, operation: str, firmware_path: Path) -> dict[str, object]:
    """Update/verify system drives only. No erase, format or media allocation."""
    if operation not in ("write-firmware", "verify-firmware"):
        raise ValueError("Unsupported updater operation")
    h = Host(rsp, out, incremental=True)
    try:
        h.log["gdb_physical_memory_mode"] = rsp.command("Qqemu.PhyMemMode:1")
        if h.log["gdb_physical_memory_mode"] != "OK":
            raise RuntimeError("Physical host memory access unavailable")
        h.enumerate()
        h.scsi(bytes.fromhex("120000002400"), 36)
        full_firmware_transfer(
            h, read_only=operation == "verify-firmware", firmware_path=firmware_path
        )
        h.log["first_failure"] = None
    except (OSError, RuntimeError, ValueError, TypeError, struct.error) as error:
        h.log["first_failure"] = repr(error)
        try:
            h.log["failure_state"] = h.state(full=True)
        except (OSError, RuntimeError, ValueError) as state_error:
            h.log["failure_state_error"] = repr(state_error)
    finally:
        try:
            h.log["gdb_physical_memory_mode_restored"] = rsp.command("Qqemu.PhyMemMode:0")
        except (OSError, RuntimeError, ValueError) as restore_error:
            h.log["gdb_physical_memory_mode_restore_error"] = repr(restore_error)
            if h.log.get("first_failure") is None:
                h.log["first_failure"] = repr(restore_error)
        h.finish_log()
    return h.log
