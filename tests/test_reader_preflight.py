"""Offline Windows preflight tests. No physical device is opened by this suite."""

from __future__ import annotations

import ctypes
import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from typing import cast
from unittest.mock import Mock, patch

from hardware.reader import preflight as p
from hardware.reader.preflight_package import package

ORIGINAL = r"\\?\hid#vid_03f0&pid_d507#PRIVATE-ORIGINAL-SERIAL#{collection}"
ROM = r"\\?\hid#vid_066f&pid_3770#PRIVATE-ROM-SERIAL#{collection}"
READER = r"\\?\hid#vid_1209&pid_0001#PRIVATE-READER-SERIAL#{collection}"
KEYBOARD = r"\\?\hid#vid_046d&pid_c31c#PRIVATE-KEYBOARD-SERIAL#{collection}"


def put(pointer: object, value: ctypes.Structure | ctypes.c_uint32 | ctypes.c_void_p) -> None:
    ctypes.memmove(cast(ctypes.c_void_p, pointer), ctypes.byref(value), ctypes.sizeof(value))


class Function:
    argtypes: list[object]
    restype: object

    def __init__(self, callback: Callable[..., object]) -> None:
        self.callback = callback

    def __call__(self, *args: object) -> object:
        return self.callback(*args)


class Library:
    def __init__(self, owner: NativeMock, names: tuple[str, ...]) -> None:
        self.owner, self.names = owner, names

    def __getattr__(self, name: str) -> Function:
        if name not in self.names:
            raise AssertionError("Unexpected native binding: " + name)
        self.owner.bindings.append(name)
        return Function(lambda *args: self.owner.call(name, *args))


class NativeMock:
    def __init__(self, paths: tuple[str, ...] = (ORIGINAL,)) -> None:
        self.paths = paths
        self.bindings: list[str] = []
        self.calls: Counter[str] = Counter()
        self.opens: list[tuple[object, ...]] = []
        self.error, self.current = 0, ""
        self.failure = ""
        self.detail_size: int | None = None
        self.unterminated = False
        self.identity_mismatch = False
        self.output_bytes: int | None = None

    def loader(self, name: str, *, winmode: int) -> ctypes.CDLL:
        assert winmode == 0x800
        names = {
            "kernel32.dll": ("GetLastError", "CreateFileW", "CloseHandle"),
            "hid.dll": (
                "HidD_GetHidGuid",
                "HidD_GetAttributes",
                "HidD_GetPreparsedData",
                "HidD_FreePreparsedData",
                "HidP_GetCaps",
            ),
            "setupapi.dll": (
                "SetupDiGetClassDevsW",
                "SetupDiEnumDeviceInterfaces",
                "SetupDiGetDeviceInterfaceDetailW",
                "SetupDiDestroyDeviceInfoList",
            ),
        }[name]
        return cast(ctypes.CDLL, Library(self, names))

    def call(self, name: str, *args: object) -> object:
        self.calls[name] += 1
        if name == self.failure:
            self.error = 5
            return None if name in ("CreateFileW", "SetupDiGetClassDevsW") else 0
        if name == "GetLastError":
            return self.error
        if name == "HidD_GetHidGuid":
            put(args[0], p.Guid())
            return None
        if name == "SetupDiGetClassDevsW":
            assert args[3] == 0x12
            return 101
        if name == "SetupDiEnumDeviceInterfaces":
            index = p.integer(args[3])
            if index == len(self.paths):
                self.error = 259
                return 0
            value = p.InterfaceData()
            value.size, value.reserved = ctypes.sizeof(value), index + 1
            put(args[4], value)
            return 1
        if name == "SetupDiGetDeviceInterfaceDetailW":
            interface = ctypes.cast(
                cast(ctypes.c_void_p, args[1]), ctypes.POINTER(p.InterfaceData)
            ).contents
            raw = self.paths[interface.reserved - 1].encode("utf-16-le") + b"\0\0"
            needed = self.detail_size if self.detail_size is not None else len(raw) + 4
            put(args[4], p.U32(needed))
            if args[2] is None:
                assert args[3] == 0
                self.error = 122
                return 0
            buffer = cast(ctypes.Array[ctypes.c_char], args[2])
            assert p.U32.from_buffer(buffer).value == (8 if ctypes.sizeof(p.HANDLE) == 8 else 6)
            if self.unterminated:
                raw = b"A\0" * ((needed - 4) // 2)
            ctypes.memmove(ctypes.addressof(buffer) + 4, raw, len(raw))
            return 1
        if name == "CreateFileW":
            assert args[1:] == (0, 3, None, 3, 0, None)
            self.opens.append(args)
            assert isinstance(args[0], str)
            self.current = args[0]
            return 202
        if name == "HidD_GetAttributes":
            identity = p.path_identity(self.current)
            assert identity is not None
            attributes = p.Attributes()
            attributes.size = ctypes.sizeof(attributes)
            attributes.vendor = 0xFFFF if self.identity_mismatch else identity[0]
            attributes.product, attributes.release = identity[1], 0x0100
            put(args[1], attributes)
            return 1
        if name == "HidD_GetPreparsedData":
            put(args[1], p.HANDLE(303))
            return 1
        if name == "HidP_GetCaps":
            caps = p.Capabilities()
            caps.usage_page, caps.usage = 0xFF00, 1
            if self.current == READER:
                caps.input_bytes, caps.output_bytes, caps.feature_bytes = 2, 0, 2145
            elif self.current == ROM:
                caps.input_bytes, caps.output_bytes, caps.feature_bytes = 14, 49, 33
            else:
                caps.input_bytes, caps.output_bytes, caps.feature_bytes = 64, 64, 0
            if self.output_bytes is not None:
                caps.output_bytes = self.output_bytes
            caps.link_nodes, caps.input_values, caps.output_values = 1, 1, 1
            put(args[1], caps)
            return 0x00110000
        if name in ("HidD_FreePreparsedData", "CloseHandle", "SetupDiDestroyDeviceInfoList"):
            return 1
        raise AssertionError(name)


class ReaderPreflight(unittest.TestCase):
    def test_only_known_identities_and_no_report_bindings(self) -> None:
        native = NativeMock((KEYBOARD, ORIGINAL, ROM, READER))
        report = p.collect(p.WindowsDescriptors(native.loader))
        self.assertEqual(report["status"], "complete")
        devices = cast(list[dict[str, object]], report["devices"])
        self.assertEqual([x["kind"] for x in devices], ["original-hp", "rom", "sram-reader"])
        self.assertEqual(len(native.bindings), 12)
        self.assertEqual([x[0] for x in native.opens], [ORIGINAL, ROM, READER])
        self.assertEqual(native.calls["CloseHandle"], 3)
        self.assertEqual(native.calls["HidD_FreePreparsedData"], 3)
        self.assertEqual(native.calls["SetupDiDestroyDeviceInfoList"], 1)
        self.assertNotIn("PRIVATE", json.dumps(report))
        self.assertEqual(
            devices[0]["path_sha256"],
            hashlib.sha256(ORIGINAL.casefold().encode("utf-16-le")).hexdigest(),
        )
        for item in devices:
            self.assertFalse(cast(dict[str, object], item["profile"])["transport_authorized"])
        self.assertEqual(
            cast(dict[str, object], devices[1]["profile"])["status"],
            "no-verified-rom-report-profile",
        )

    def test_malformed_path_and_id_substrings_are_rejected(self) -> None:
        for path in (
            ORIGINAL.replace("d507", "d5070"),
            ORIGINAL.replace("03f0", "103f0"),
            "prefix" + ORIGINAL,
            ORIGINAL.replace("hid#", "disk#"),
            KEYBOARD,
        ):
            self.assertIsNone(p.path_identity(path))
        self.assertEqual(p.path_identity(ORIGINAL.upper()), (0x03F0, 0xD507))

    def test_attribute_identity_rechecked_before_preparsed_data(self) -> None:
        native = NativeMock()
        native.identity_mismatch = True
        report = p.collect(p.WindowsDescriptors(native.loader))
        self.assertEqual(report["status"], "partial")
        self.assertEqual(native.calls["HidD_GetPreparsedData"], 0)
        self.assertEqual(native.calls["CloseHandle"], 1)

    def test_wrong_report_length_never_matches_profile(self) -> None:
        native = NativeMock()
        native.output_bytes = 65
        report = p.collect(p.WindowsDescriptors(native.loader))
        device = cast(list[dict[str, object]], report["devices"])[0]
        profile = cast(dict[str, object], device["profile"])
        self.assertEqual(profile["status"], "descriptor-mismatch")
        self.assertEqual(profile["mismatches"], ["output_bytes"])
        self.assertFalse(profile["transport_authorized"])

    def test_bounded_detail_allocation_and_terminated_utf16(self) -> None:
        for size in (0, 6, 9, p.MAX_DETAIL_BYTES + 2):
            native = NativeMock()
            native.detail_size = size
            with self.subTest(size=size), self.assertRaises(p.InspectionError):
                p.collect(p.WindowsDescriptors(native.loader))
            self.assertEqual(native.calls["SetupDiDestroyDeviceInfoList"], 1)
            self.assertEqual(len(native.opens), 0)
        native = NativeMock()
        native.unterminated = True
        with self.assertRaises(p.InspectionError):
            p.collect(p.WindowsDescriptors(native.loader))
        self.assertEqual(native.calls["SetupDiDestroyDeviceInfoList"], 1)

    def test_native_failures_release_owned_resources(self) -> None:
        for operation, frees in (
            ("HidD_GetAttributes", 0),
            ("HidD_GetPreparsedData", 0),
            ("HidP_GetCaps", 1),
            ("HidD_FreePreparsedData", 1),
        ):
            native = NativeMock()
            native.failure = operation
            with self.subTest(operation=operation):
                report = p.collect(p.WindowsDescriptors(native.loader))
                self.assertEqual(report["status"], "partial")
                self.assertEqual(native.calls["HidD_FreePreparsedData"], frees)
                self.assertEqual(native.calls["CloseHandle"], 1)

    def test_interface_and_match_limits(self) -> None:
        with patch.object(p, "MAX_INTERFACES", 1):
            native = NativeMock((ORIGINAL, ROM))
            with self.assertRaises(p.InspectionError):
                p.collect(p.WindowsDescriptors(native.loader))
            self.assertEqual(native.calls["SetupDiDestroyDeviceInfoList"], 1)
        with patch.object(p, "MAX_MATCHES", 1):
            with self.assertRaises(p.InspectionError):
                p.collect(p.WindowsDescriptors(NativeMock((ORIGINAL, ROM)).loader))

    def test_worker_deadline_and_bounded_termination(self) -> None:
        process = Mock()
        process.communicate.side_effect = subprocess.TimeoutExpired("inspection", 1)
        process.poll.return_value = None
        with patch("hardware.reader.preflight.subprocess.Popen", return_value=process) as opened:
            report = p.bounded_worker(1)
        self.assertEqual(report["status"], "timed-out")
        self.assertFalse(report["worker_exit_observed"])
        process.kill.assert_called_once()
        self.assertEqual(process.communicate.call_args_list[0].kwargs, {"timeout": 1})
        self.assertEqual(process.communicate.call_args_list[1].kwargs, {"timeout": 2})
        process.stdout.close.assert_not_called()
        self.assertIn("-I", opened.call_args.args[0])
        for timeout in (0, 31):
            with self.assertRaises(ValueError):
                p.bounded_worker(timeout)

    def test_worker_output_limits_and_schema(self) -> None:
        for data in (b"not-json", b"{}", bytes(p.MAX_WORKER_BYTES + 1)):
            process = Mock(returncode=0)
            process.communicate.return_value = (data, b"private-path-error")
            with (
                patch("hardware.reader.preflight.subprocess.Popen", return_value=process),
                self.assertRaises(p.InspectionError),
            ):
                p.bounded_worker(1)

    def test_existing_report_prevents_worker_start(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary) / "existing.json"
            output.write_text("keep")
            with (
                patch.object(sys, "argv", ["preflight", "--out", str(output)]),
                patch.object(p, "bounded_worker") as worker,
            ):
                with self.assertRaises(FileExistsError):
                    p.main()
                worker.assert_not_called()
            self.assertEqual(output.read_text(), "keep")

    def test_extracted_package_is_standalone_and_offline(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            output = root / "preflight.zip"
            receipt = package(output)
            self.assertFalse(receipt["firmware_payload_included"])
            self.assertFalse(receipt["native_windows_tested"])
            with zipfile.ZipFile(output) as archive:
                self.assertEqual(len(archive.namelist()), 5)
                archive.extractall(root)
            extracted = root / "aspex-windows-hid-preflight"
            script = extracted / "preflight.py"
            result = subprocess.run(
                [sys.executable, "-I", str(script), "--self-check"],
                cwd=root,
                check=True,
                capture_output=True,
                text=True,
                timeout=10,
            )
            self.assertEqual(json.loads(result.stdout)["package_integrity"], "passed")
            (extracted / "README.md").write_text("changed")
            changed = subprocess.run(
                [sys.executable, "-I", str(script), "--self-check"],
                cwd=root,
                check=False,
                capture_output=True,
                text=True,
                timeout=10,
            )
            self.assertEqual(changed.returncode, 2)
            with self.assertRaises(FileExistsError):
                package(output)

    @unittest.skipIf(sys.platform == "win32", "No native Windows calls in the offline suite")
    def test_non_windows_worker_fails_closed(self) -> None:
        report = p.bounded_worker(5)
        self.assertEqual(report["status"], "failed")
        self.assertEqual(cast(dict[str, object], report["error"])["operation"], "windows-required")
        self.assertEqual(report["devices"], [])


if __name__ == "__main__":
    unittest.main()
