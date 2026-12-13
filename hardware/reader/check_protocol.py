#!/usr/bin/env python3
"""Exercise the actual C decoder against malformed and forbidden requests."""

from __future__ import annotations

import ctypes
import json
import os
import struct
import subprocess
import tempfile
import zlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
MAGIC = 0x31524E41
PAGE_BYTES = 2112
RESPONSE_BYTES = 2144


def compile_command(output: Path) -> list[str]:
    """Compile the production decoder for this host contract and static checks."""
    return [
        os.environ.get("CC", "cc"),
        "-std=c11",
        "-O2",
        "-shared",
        "-fPIC",
        "-Wall",
        "-Wextra",
        "-Werror",
        str(HERE / "protocol.c"),
        "-o",
        str(output),
    ]


def frame(
    operation: int,
    page: int = 0,
    offset: int = 0,
    length: int = 0,
    reserved: int = 0,
    version: int = 1,
) -> bytes:
    head = struct.pack("<7I", MAGIC, version << 16 | operation, 19, page, offset, length, reserved)
    return head + struct.pack("<I", zlib.crc32(head))


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="aspex-reader-test-") as directory:
        library = Path(directory) / "protocol.so"
        subprocess.run(compile_command(library), check=True)
        code = ctypes.CDLL(str(library))
        byte = ctypes.c_uint8
        pointer = ctypes.POINTER(byte)
        id_function = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_void_p, pointer)
        page_function = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32, pointer)

        class Backend(ctypes.Structure):
            _fields_ = [
                ("context", ctypes.c_void_p),
                ("read_id", id_function),
                ("read_page", page_function),
            ]

        class Reader(ctypes.Structure):
            _fields_ = [
                ("backend", ctypes.POINTER(Backend)),
                ("pages_read", ctypes.c_uint32),
                ("stopped", byte),
                ("known_geometry", byte),
                ("id", byte * 8),
                ("build_id", byte * 16),
            ]

        requests: list[tuple[str, int | None]] = []
        identity = bytearray.fromhex("ecf1009540000000")
        inject_error = False
        inject_id_error = False

        def read_id(context: int | None, output: ctypes._Pointer[ctypes.c_uint8]) -> int:
            requests.append(("id", None))
            for i, value in enumerate(identity):
                output[i] = value
            return -1 if inject_id_error else 0

        def read_page(
            context: int | None, page: int, output: ctypes._Pointer[ctypes.c_uint8]
        ) -> int:
            requests.append(("page", page))
            # Includes spare bytes; errors deliberately leave partial data.
            for i in range(PAGE_BYTES):
                output[i] = (page + i) & 255
            return -1 if inject_error else 0

        read_id_callback = id_function(read_id)
        read_page_callback = page_function(read_page)
        backend = Backend(None, read_id_callback, read_page_callback)
        reader = Reader()
        build_id = (byte * 16)(*range(16))
        code.anr_reader_init.argtypes = [ctypes.POINTER(Reader), ctypes.POINTER(Backend), pointer]
        code.anr_handle.argtypes = [ctypes.POINTER(Reader), pointer, ctypes.c_size_t, pointer]
        code.anr_handle.restype = ctypes.c_int

        def initialize() -> None:
            code.anr_reader_init(ctypes.byref(reader), ctypes.byref(backend), build_id)

        def run(request: bytes) -> tuple[int, bytes]:
            inp = (byte * len(request)).from_buffer_copy(request)
            out = (byte * RESPONSE_BYTES)(*([0xA5] * RESPONSE_BYTES))
            status = int(code.anr_handle(ctypes.byref(reader), inp, len(request), out))
            response = bytes(out)
            fields = struct.unpack_from("<8I", response)
            assert fields[0] == MAGIC
            assert fields[7] == zlib.crc32(response[:28])
            size = fields[5]
            assert size <= PAGE_BYTES
            assert fields[6] == zlib.crc32(response[32 : 32 + size])
            assert response[32 + size :] == bytes(RESPONSE_BYTES - 32 - size)
            return status, response

        initialize()
        assert run(frame(2, length=PAGE_BYTES))[0] == -4
        assert not requests
        status, response = run(frame(1))
        assert status == 0 and response[32:40] == identity
        assert struct.unpack_from("<4I", response, 40) == (2048, 64, 65536, 64)
        assert response[64:80] == bytes(range(16))
        for page in (0, 1, 63, 64, 32768, 65535):
            status, response = run(frame(2, page, length=PAGE_BYTES))
            assert status == 0
            assert response[32:] == bytes((page + i) & 255 for i in range(PAGE_BYTES))
        before = len(requests)
        rejected = 0
        for operation in range(65536):
            if operation in (1, 2, 3):
                continue
            assert run(frame(operation))[0] == -2
            rejected += 1
        assert len(requests) == before
        malformed = [
            b"",
            b"\x00" * 31,
            b"\x00" * 33,
            frame(1, reserved=1),
            frame(1, version=2),
            frame(2, 65536, length=PAGE_BYTES),
            frame(2, 0xFFFFFFFF, length=PAGE_BYTES),
            frame(2, offset=1, length=PAGE_BYTES),
            frame(2, length=PAGE_BYTES - 1),
            frame(1, page=1),
            frame(3, length=1),
        ]
        valid = frame(2, length=PAGE_BYTES)
        for index in range(len(valid)):
            corrupt = bytearray(valid)
            corrupt[index] ^= 0x80
            malformed.append(bytes(corrupt))
        for request in malformed:
            assert run(request)[0] < 0
        assert len(requests) == before
        inject_error = True
        status, response = run(frame(2, length=PAGE_BYTES))
        assert status == -5 and response[32:] == bytes(PAGE_BYTES)
        inject_error = False
        inject_id_error = True
        assert run(frame(1))[0] == -5
        before = len(requests)
        assert run(frame(2, length=PAGE_BYTES))[0] == -4
        assert len(requests) == before
        inject_id_error = False
        assert run(frame(1))[0] == 0
        identity[0] = 0xAD
        assert run(frame(1))[0] == 0
        before = len(requests)
        assert run(frame(2, length=PAGE_BYTES))[0] == -4
        assert len(requests) == before
        assert run(frame(3))[0] == 0
        for request in (frame(1), frame(2, length=PAGE_BYTES), frame(3)):
            assert run(request)[0] == -6
        assert len(requests) == before
        # Only the exact repeated Hynix READ_ID signature enables this geometry.
        hynix = bytes.fromhex("adf1001dadf1001d")
        identity[:] = hynix
        initialize()
        assert run(frame(1))[0] == 0
        assert struct.unpack_from("<4I", run(frame(1))[1], 40) == (2048, 64, 65536, 64)
        for page in (0, 1, 63, 64, 32768, 65535):
            status, response = run(frame(2, page, length=PAGE_BYTES))
            assert status == 0
            assert response[32:] == bytes((page + i) & 255 for i in range(PAGE_BYTES))
        for index in range(8):
            identity[:] = hynix
            identity[index] ^= 0x80 if index == 2 else 1
            initialize()
            status, response = run(frame(1))
            assert status == 0 and not any(response[40:56])
            before = len(requests)
            assert run(frame(2, length=PAGE_BYTES))[0] == -4
            assert len(requests) == before
        print(
            json.dumps(
                {
                    "status": "pass",
                    "unknown_operations_rejected": rejected,
                    "malformed_frames_rejected": len(malformed),
                    "raw_main_and_spare_pages_checked": 12,
                    "hynix_exact_id_mutations_rejected": 8,
                    "error_payload_erased": True,
                    "unknown_geometry_blocked": True,
                    "stop_latches_closed": True,
                    "physical_device": False,
                }
            )
        )


if __name__ == "__main__":
    main()
