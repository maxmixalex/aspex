"""Synthetic canonical SB/ROM vectors from the maintained Python codec; no USB."""

from __future__ import annotations

import hashlib
import json
import struct
from pathlib import Path
from unittest.mock import patch

from hardware.reader import host, image

ROOT = Path(__file__).resolve().parents[3]


class Capture:
    def __init__(self) -> None:
        self.writes: list[bytes] = []

    def set_report(self, kind: int, ident: int, data: bytes, timeout_ms: int = 2000) -> int:
        assert kind == 2 and ident in (1, 2) and data[0] == ident
        assert len(data) == (32 if ident == 1 else 49) and timeout_ms > 0
        self.writes.append(bytes(data))
        return len(data)

    def get_report(self, kind: int, ident: int, length: int, timeout_ms: int = 2000) -> bytes:
        raise AssertionError("ROM codec must not use feature reads")

    def interrupt(self, length: int, timeout_ms: int = 2000) -> bytes:
        assert length == 14 and timeout_ms > 0
        tag = struct.unpack_from("<I", self.writes[0], 5)[0]
        return struct.pack("<BIIIB", 4, 0x53544C42, tag, 0, 0)


def write(path: Path) -> dict[str, object]:
    vectors = []
    # Every input is a deterministic byte pattern, never the executable reader.
    for size in (4, 128, 132, 4096, 57344):
        binary = bytes((i * 37 + 11) & 255 for i in range(size))
        raw = image.encode(binary)
        bss_start = (image.START + size + 4095) & ~4095
        record: dict[str, object] = {
            "schema": "aspex.sram-reader-build.v1",
            "load_address": image.START,
            "entry": image.START,
            "sram_end": image.END,
            "bss_start": bss_start,
            "bss_end": bss_start,
            "stack_bottom": image.END - image.STACK_BYTES,
            "binary_bytes": len(binary),
            "binary_sha256": hashlib.sha256(binary).hexdigest(),
            "image_sha256": hashlib.sha256(raw).hexdigest(),
        }
        capture = Capture()
        with patch("ctypes.CDLL", side_effect=AssertionError("No native USB in ROM vectors")):
            result = host.download(capture, raw, record, tag=0x12345678)
        assert result["reader_execution_verified"] is False
        assert result["physical_acquisition_verified"] is False
        vectors.append(
            {
                "binary_bytes": size,
                "binary_sha256": record["binary_sha256"],
                "bss_start": bss_start,
                "image_bytes": len(raw),
                "image_sha256": record["image_sha256"],
                "command_hex": capture.writes[0].hex(),
                "last_data_hex": capture.writes[-1].hex(),
                "data_reports": len(capture.writes) - 1,
                "transcript_sha256": hashlib.sha256(b"".join(capture.writes)).hexdigest(),
            }
        )
    report: dict[str, object] = {
        "schema": "aspex.reader-v2.synthetic-rom-vectors.v1",
        "synthetic_nonexecutable_pattern": "byte[i] = (i * 37 + 11) & 255",
        "physical_device": False,
        "native_usb_calls": 0,
        "tag": 0x12345678,
        "source_sha256": {
            name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest()
            for name in (
                "hardware/reader/host.py",
                "hardware/reader/image.py",
                "firmware/sb_gate.py",
                "hardware/reader/v2/rom_vectors.py",
            )
        },
        "vectors": vectors,
    }
    path.write_text(json.dumps(report, indent=2) + "\n")
    return report
