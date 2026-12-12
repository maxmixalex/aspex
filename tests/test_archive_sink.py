"""Execute the native archive sink through real FatFs, then parse its disk protocol."""

from __future__ import annotations

import hashlib
import io
import json
import os
import struct
import subprocess
import tempfile
import unittest
from pathlib import Path

from migration.msc_format import decode_begin, decode_complete, scan_native
from migration.msc_v2_records import u32
from storage.fetch_fatfs import fetch
from tests.test_catalog_control import ROOT, compile_command
from tests.test_msc_v2 import fixture as v2_fixture
from tests.test_msc_v3 import fixture as v3_fixture

LEGACY_STREAM_SHA256 = "2992df350916b46aef8618d8ed2a71f91792c7df5424379d93b4988858e88981"
LEGACY_COMPLETE_SHA256 = "eece2b59ddc829486c8cb08e36ed163826297b751ae15b323fab7a7a0fcdbd03"


def sink_v3_fixture() -> list[bytes]:
    """Reuse the binding fixture, with the real sink's active-container extent."""
    backing_bytes = 4096 + 8192 * 512
    excluded = {
        u32(item, 4): item
        for item in v2_fixture(backing_bytes=backing_bytes, empty=True)
        if u32(item, 8) == 2
    }
    result = []
    for item in v3_fixture():
        if u32(item, 8) == 2:
            item = struct.pack("<I", 0x33434D41) + excluded[u32(item, 4)][4:]
        result.append(item)
    return result


def archive_compile_command(binary: Path) -> list[str]:
    command = compile_command(
        [
            "services/src/archive.c",
            "services/src/archive_v2.c",
            "services/src/archive_tree.c",
            "migration/src/archive_tree.c",
            "migration/src/archive_v2.c",
            "migration/src/archive_binding.c",
            "services/src/resources.c",
            "services/src/exchange.c",
            "bootstrap/src/sha256.c",
            "storage/src/exchange.c",
            "storage/src/inspect.c",
            "external/fatfs/ff.c",
            "external/fatfs/ffunicode.c",
            "services/tests/archive_test.c",
        ],
        (),
        binary,
    )
    for directory in ("runtime/src", "storage/include", "storage", "external/fatfs"):
        command[1:1] = ["-I", str(ROOT / directory)]
    command.append("-Wl,--wrap=ax_exchange_rename")
    command.append("-Wl,--wrap=ax_exchange_file_write")
    return command


class NativeArchiveSink(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        # This suite can run first, or alone, in a clean checkout. Verify its
        # own dependency cache before compiling the production FatFs writer.
        fetch(ROOT / "external/fatfs")

    def test_native_writer_failures_and_independent_host_parser(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aspex-archive-sink-") as temporary:
            root = Path(temporary)
            executable = root / "sink"
            compiled = subprocess.run(
                archive_compile_command(executable), check=False, capture_output=True, text=True
            )
            self.assertEqual(compiled.returncode, 0, compiled.stdout + compiled.stderr)
            stream, complete = root / "native.axs", root / "complete.axc"
            checked = subprocess.run(
                [str(executable), str(stream), str(complete)],
                check=False,
                capture_output=True,
                text=True,
                env=dict(os.environ, ASAN_OPTIONS="detect_leaks=0"),
            )
            self.assertEqual(checked.returncode, 0, checked.stdout + checked.stderr)
            begin = decode_begin(stream.read_bytes()[:256])
            # Captured before coalescing writes: the independently parsed wire
            # and final completion record must stay byte-for-byte compatible.
            self.assertEqual(
                hashlib.sha256(stream.read_bytes()).hexdigest(),
                LEGACY_STREAM_SHA256,
            )
            self.assertEqual(
                hashlib.sha256(complete.read_bytes()).hexdigest(),
                LEGACY_COMPLETE_SHA256,
            )
            self.assertEqual(begin.sectors, 8192)
            end = decode_complete(complete.read_bytes())
            with stream.open("rb") as source:
                report = scan_native(source, end)
            self.assertEqual(report["original_file_count"], 3)

    def test_v2_native_writer_validates_raw_identity_order_and_sealed_content(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aspex-archive-v2-sink-") as temporary:
            root = Path(temporary)
            executable = root / "sink"
            compiled = subprocess.run(
                archive_compile_command(executable), check=False, capture_output=True, text=True
            )
            self.assertEqual(compiled.returncode, 0, compiled.stdout + compiled.stderr)
            source, stream, complete = root / "frames", root / "native.axs", root / "complete.axc"

            def run(frames: list[bytes], *, reject: bool = False, ui: bool = False) -> None:
                source.write_bytes(
                    b"".join(
                        item[:36] + struct.pack("<I", sequence) + item[40:]
                        for sequence, item in enumerate(frames[2:], 2)
                    )
                )
                checked = subprocess.run(
                    [
                        str(executable),
                        "--v2-reject" if reject else "--v2-ui" if ui else "--v2",
                        str(source),
                        str(stream),
                        str(complete),
                    ],
                    check=False,
                    capture_output=True,
                    text=True,
                    env=dict(os.environ, ASAN_OPTIONS="detect_leaks=0"),
                )
                self.assertEqual(checked.returncode, 0, checked.stdout + checked.stderr)

            backing_bytes = 4096 + 8192 * 512
            run(v2_fixture(payload=bytes(range(256)) * 21, empty=True, backing_bytes=backing_bytes))
            result = scan_native(
                io.BytesIO(stream.read_bytes()), decode_complete(complete.read_bytes())
            )
            self.assertEqual(result["schema"], "aspex.msc-native-summary.v2")
            self.assertEqual(result["original_file_count"], 4)
            self.assertEqual(result["active_sectors"], 8192)
            self.assertFalse(result["conversion_authorized"])
            run(
                v2_fixture(
                    payload=b"UI version preserves disk format",
                    empty=True,
                    backing_bytes=backing_bytes,
                ),
                ui=True,
            )
            self.assertEqual(
                decode_begin(stream.read_bytes()[:256]).context["helper_version"], 0x30002
            )
            ui_result = scan_native(
                io.BytesIO(stream.read_bytes()), decode_complete(complete.read_bytes())
            )
            self.assertEqual(ui_result["original_file_count"], 4)
            self.assertFalse(ui_result["conversion_authorized"])
            original = v2_fixture(backing_bytes=backing_bytes)
            variants = [original[:6] + original[7:]]
            for frame_index, offset, value in (
                (2, 560 + 36, 2),
                (3, 560 + 28, 3),
                (4, 560 + 44, 0xF030500D),
                (5, 560, 0),
                (6, 560 + 44, 1),
                (13, 560 + 60, 7),
                (14, 560 + 24, 1),
                (5, 0, 0x31434D41),
                (5, 40, 1),
            ):
                modified = bytearray(original[frame_index])
                struct.pack_into("<I", modified, offset, value)
                variants.append(
                    [*original[:frame_index], bytes(modified), *original[frame_index + 1 :]]
                )
            for index, frames in enumerate(variants):
                with self.subTest(variant=index):
                    run(frames, reject=True)

    def test_v4_nested_directory_archive_survives_real_fat_readback(self) -> None:
        from tests.test_msc_v4 import fixture

        with tempfile.TemporaryDirectory(prefix="aspex-archive-v4-sink-") as temporary:
            root = Path(temporary)
            executable = root / "sink"
            subprocess.run(archive_compile_command(executable), check=True, capture_output=True)
            rows = fixture(revision=19148, backing_bytes=4096 + 8192 * 512, payload=b"desktop")
            for name, frames, mode in (
                ("complete", rows, "--v4"),
                ("unfinished", rows[:-1], "--v4-incomplete"),
            ):
                case = root / name
                case.mkdir()
                source = case / "frames"
                source.write_bytes(
                    b"".join(
                        item[:36] + struct.pack("<I", sequence) + item[40:]
                        for sequence, item in enumerate(frames[2:], 2)
                    )
                )
                stream, complete = case / "native.axs", case / "complete.axc"
                old_stream, old_complete = case / "old.axs", case / "old.axc"
                checked = subprocess.run(
                    [
                        str(executable),
                        mode,
                        str(source),
                        str(stream),
                        str(complete),
                        str(old_stream),
                        str(old_complete),
                    ],
                    check=False,
                    capture_output=True,
                    text=True,
                    env=dict(
                        os.environ, ASAN_OPTIONS="detect_leaks=0", UBSAN_OPTIONS="halt_on_error=1"
                    ),
                )
                self.assertEqual(checked.returncode, 0, checked.stdout + checked.stderr)
                self.assertEqual(
                    hashlib.sha256(old_stream.read_bytes()).hexdigest(), LEGACY_STREAM_SHA256
                )
                self.assertEqual(
                    hashlib.sha256(old_complete.read_bytes()).hexdigest(), LEGACY_COMPLETE_SHA256
                )
                if mode != "--v4":
                    self.assertFalse(complete.exists())
                    continue
                report = scan_native(
                    io.BytesIO(stream.read_bytes()),
                    decode_complete(complete.read_bytes()),
                    destination=case / "readback",
                )
                self.assertEqual(report["schema"], "aspex.msc-native-summary.v4")
                self.assertTrue(report["raw_directory_end_proven"])
                self.assertFalse(report["deletion_authorized"])
                self.assertEqual((case / "readback/00000002.dat").read_bytes(), b"desktop")

    def test_v4_idle_bitmap_batches_and_empty_scope_flush_failures(self) -> None:
        from tests.test_msc_v2 import seal_record
        from tests.test_msc_v4 import ending, fixture, frame, member, raw
        from tests.test_msc_v4_empty import fixture as empty_fixture

        packets = empty_fixture(19148)
        backing = 4096 + 8192 * 512
        directory = next(p[560:] for p in packets if u32(p, 4) == 14)
        active = member(1, 1, b"ASPEXUSB.DAT", backing, 120, 100, directory[112:144])
        parent = next(p[560:] for p in packets if u32(p, 4) == 15)
        roots = [
            raw(0, 100, directory[112:144]),
            raw(1, 100, active[112:144]),
            raw(2, 100, bytes(32)),
        ]
        for i, packet in enumerate(packets):
            kind, index = u32(packet, 4), u32(packet, 8)
            if kind in (17, 18) and index == 0 and u32(packet, 560) == 1:
                packets[i] = frame(kind, 0, roots[1], offset=1, attributes=0)
            elif kind == 9 and index == 1:
                packets[i] = frame(9, 1, active, total=backing)
            elif kind == 8:
                packets[i] = frame(8, 1, total=backing)
            elif kind == 11:
                packets[i] = frame(11, 1, seal_record(active, b"", excluded=True), total=backing)
            elif kind == 2:
                packets[i] = frame(2, 0, ending(parent, roots, 2, 1, 19148), attributes=0)

        with tempfile.TemporaryDirectory(prefix="aspex-archive-bitmap-sink-") as temporary:
            root = Path(temporary)
            executable = root / "sink"
            built = subprocess.run(
                archive_compile_command(executable), check=False, capture_output=True, text=True
            )
            self.assertEqual(built.returncode, 0, built.stdout + built.stderr)

            def run(name: str, rows: list[bytes], mode: str) -> bytes:
                case = root / name
                case.mkdir()
                source = case / "frames"
                expected = b"".join(
                    p[:36] + struct.pack("<I", sequence) + p[40:]
                    for sequence, p in enumerate(rows[2:], 2)
                )
                source.write_bytes(expected)
                stream, complete = case / "native.axs", case / "complete.axc"
                old_stream, old_complete = case / "old.axs", case / "old.axc"
                checked = subprocess.run(
                    [
                        str(executable),
                        mode,
                        str(source),
                        str(stream),
                        str(complete),
                        str(old_stream),
                        str(old_complete),
                    ],
                    check=False,
                    capture_output=True,
                    text=True,
                    env=dict(
                        os.environ, ASAN_OPTIONS="detect_leaks=0", UBSAN_OPTIONS="halt_on_error=1"
                    ),
                )
                self.assertEqual(checked.returncode, 0, checked.stdout + checked.stderr)
                self.assertEqual(
                    hashlib.sha256(old_stream.read_bytes()).hexdigest(), LEGACY_STREAM_SHA256
                )
                self.assertEqual(
                    hashlib.sha256(old_complete.read_bytes()).hexdigest(), LEGACY_COMPLETE_SHA256
                )
                if mode == "--v4":
                    self.assertEqual(stream.read_bytes()[256 + 2 * 560 + 400 + 96 :], expected)
                    result = scan_native(
                        io.BytesIO(stream.read_bytes()), decode_complete(complete.read_bytes())
                    )
                    self.assertTrue(result["raw_directory_end_proven"])
                    self.assertFalse(result["deletion_authorized"])
                else:
                    self.assertFalse(complete.exists())
                return stream.read_bytes()

            run("empty-roundtrip", packets, "--v4")
            # The idle bitmap is filled with stream bytes, then cleared for a
            # real two-cluster proof. After empty-end it becomes a buffer again.
            for kind in (19, 20, 8192):
                rows = packets if kind != 8192 else fixture(backing_bytes=backing)
                for fault in (1, 2, 3):
                    run(f"fault-{kind}-{fault}", rows, f"--v4-fault-{kind}-{fault}")
            link = [i for i, p in enumerate(packets) if u32(p, 4) == 21][1]
            cycle = bytearray(packets[link])
            struct.pack_into("<I", cycle, 564, 111)
            run("cycle", [*packets[:link], bytes(cycle), *packets[link + 1 :]], "--v4-reject")
            for kind, offset in ((19, 48), (20, 28)):
                at = next(i for i, p in enumerate(packets) if u32(p, 4) == kind)
                bad = bytearray(packets[at])
                bad[560 + offset] ^= 1
                run(
                    f"invalid-boundary-{kind}",
                    [*packets[:at], bytes(bad), *packets[at + 1 :]],
                    "--v4-reject",
                )

    def test_v3_fatfs_seals_bound_records_and_preserves_old_archive_on_rejection(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aspex-archive-v3-sink-") as temporary:
            root = Path(temporary)
            executable = root / "sink"
            compiled = subprocess.run(
                archive_compile_command(executable), check=False, capture_output=True, text=True
            )
            self.assertEqual(compiled.returncode, 0, compiled.stdout + compiled.stderr)

            def run(name: str, frames: list[bytes], mode: str = "--v3") -> None:
                case = root / name
                case.mkdir()
                source = case / "frames"
                stream, complete = case / "native.axs", case / "complete.axc"
                old_stream, old_complete = case / "old.axs", case / "old.axc"
                source.write_bytes(
                    b"".join(
                        item[:36] + struct.pack("<I", sequence) + item[40:]
                        for sequence, item in enumerate(frames[2:], 2)
                    )
                )
                checked = subprocess.run(
                    [
                        str(executable),
                        mode,
                        str(source),
                        str(stream),
                        str(complete),
                        str(old_stream),
                        str(old_complete),
                    ],
                    check=False,
                    capture_output=True,
                    text=True,
                    env=dict(
                        os.environ, ASAN_OPTIONS="detect_leaks=0", UBSAN_OPTIONS="halt_on_error=1"
                    ),
                )
                self.assertEqual(checked.returncode, 0, checked.stdout + checked.stderr)
                # These files were read from FatFs only after full service/volume
                # teardown and remount. The legacy archive must retain every byte.
                self.assertEqual(
                    hashlib.sha256(old_stream.read_bytes()).hexdigest(), LEGACY_STREAM_SHA256
                )
                self.assertEqual(
                    hashlib.sha256(old_complete.read_bytes()).hexdigest(), LEGACY_COMPLETE_SHA256
                )
                legacy = scan_native(
                    io.BytesIO(old_stream.read_bytes()), decode_complete(old_complete.read_bytes())
                )
                self.assertEqual(legacy["schema"], "aspex.msc-native-summary.v1")
                self.assertEqual(legacy["original_file_count"], 3)
                self.assertFalse(legacy["conversion_authorized"])
                begin = decode_begin(stream.read_bytes()[:256])
                self.assertEqual(begin.format, 3)
                self.assertEqual(begin.context["helper_version"], 0x30003)
                if mode != "--v3":
                    self.assertFalse(complete.exists())
                    return
                self.assertEqual(
                    stream.read_bytes()[256 + 560 + 400 + 560 + 96 :], source.read_bytes()
                )
                end = decode_complete(complete.read_bytes())
                self.assertEqual(end.format, 3)
                destination = case / "readback"
                report = scan_native(io.BytesIO(stream.read_bytes()), end, destination=destination)
                self.assertEqual(report["schema"], "aspex.msc-native-summary.v3")
                self.assertEqual(report["original_file_count"], 4)
                self.assertEqual(report["handle_bindings"], 3)
                self.assertTrue(report["opened_handle_to_raw_slot_proven"])
                self.assertEqual(report["guarantee_level"], "logical-tree")
                for field in (
                    "raw_directory_end_proven",
                    "conversion_authorized",
                    "deletion_authorized",
                ):
                    self.assertFalse(report[field])
                self.assertEqual((destination / "00000003.dat").read_bytes(), b"")
                self.assertEqual(
                    (destination / "00000000.dat").read_bytes(),
                    (destination / "00000001.dat").read_bytes(),
                )
                rows = [
                    json.loads(line)
                    for line in (destination / "manifest.jsonl").read_text().splitlines()
                ]
                files = [row for row in rows if row["kind"] == "file"]
                self.assertEqual(len(files), 3)
                for row in files:
                    self.assertTrue(row["opened_handle_to_raw_slot_proven"])
                    self.assertEqual(len(bytes.fromhex(row["handle_binding_hex"])), 224)
                self.assertEqual(
                    scan_native(io.BytesIO(stream.read_bytes()), end, verify_payloads=destination),
                    report,
                )

            frames = sink_v3_fixture()
            run("valid", frames)
            bindings = [index for index, item in enumerate(frames) if u32(item, 4) == 13]
            first, second, empty = bindings
            variants = {
                "missing-first-binding": frames[:first] + frames[first + 1 :],
                "missing-empty-file-binding": frames[:empty] + frames[empty + 1 :],
                "duplicate-binding": [*frames[:first], frames[first], *frames[first:]],
                "binding-after-data": [
                    *frames[:first],
                    frames[first + 1],
                    frames[first],
                    *frames[first + 2 :],
                ],
                "wrong-file-binding": [
                    *frames[:first],
                    frames[first][:560] + frames[second][560:],
                    *frames[first + 1 :],
                ],
            }
            for name, offset in (("wrong-identity-digest", 160), ("wrong-open-digest", 192)):
                changed = bytearray(frames[first])
                changed[560 + offset] ^= 1
                variants[name] = [*frames[:first], bytes(changed), *frames[first + 1 :]]
            for name, changed_frames in variants.items():
                with self.subTest(case=name):
                    run(name, changed_frames, "--v3-reject")
            for name, prefix in (
                ("finish-after-open", frames[:first]),
                ("finish-after-binding", frames[: first + 1]),
                ("finish-without-end", frames[:-1]),
            ):
                with self.subTest(case=name):
                    run(name, prefix, "--v3-incomplete")
            run("abandon-after-open", frames[:first], "--v3-abandon")
            run("abandon-after-binding", frames[: first + 1], "--v3-abandon")
            run("cancel-after-binding", frames[: first + 1], "--v3-cancel")


if __name__ == "__main__":
    unittest.main()
