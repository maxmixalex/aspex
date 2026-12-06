"""Independent AXURJNL2 oracle plus abstract persistence failure injection.

No original firmware, emulator, filesystem deletion or apply entry is involved.
"""

from __future__ import annotations

import hashlib
import itertools
import os
import struct
import subprocess
import tempfile
import unittest
import zlib
from dataclasses import replace
from pathlib import Path

from migration.check_removal import compile_command
from migration.removal_protocol import (
    ZERO,
    Binding,
    Evidence,
    EvidenceKind,
    PairState,
    Phase,
    Record,
    chain,
    classify_pair,
    decode,
    encode,
    transition,
    validate,
)


def bindings(record: Record, values: dict[Binding, bytes]) -> Record:
    hashes = list(record.hashes)
    for binding, value in values.items():
        hashes[binding] = value
    return replace(record, hashes=tuple(hashes))


def follow(record: Record) -> Record:
    return bindings(
        replace(record, generation=record.generation + 1),
        {Binding.PREVIOUS_RECORD: hashlib.sha256(encode(record)).digest()},
    )


def fixtures() -> list[Record]:
    first = Record(1, Phase.PREPARING, bytes(range(1, 17)), 0, 7, 0, 0, (ZERO,) * 13)
    first = bindings(
        first,
        {Binding(i): bytes([i + 1]) * 32 for i in (4, 5, 6, 8)},
    )
    result = [first, follow(first)]
    captured = bindings(
        replace(follow(result[-1]), phase=Phase.CAPTURED, capture_sequence=9, total=4, typed=2),
        {Binding(i): bytes([i + 1]) * 32 for i in (0, 1, 2)},
    )
    result.append(captured)
    result.append(
        bindings(
            replace(follow(result[-1]), phase=Phase.BACKUP_VERIFIED),
            {Binding.BACKUP_RECEIPT: bytes([4]) * 32},
        )
    )
    result.append(
        bindings(
            replace(follow(result[-1]), phase=Phase.AUTHORIZED),
            {Binding.INITIAL_AUTHORIZATION: bytes([10]) * 32},
        )
    )
    for index in range(2):
        result.append(
            bindings(
                replace(follow(result[-1]), phase=Phase.APPLYING),
                {Binding.PENDING_ACTION: bytes([0xA0 + index]) * 32},
            )
        )
        result.append(
            bindings(replace(follow(result[-1]), cursor=index + 1), {Binding.PENDING_ACTION: ZERO})
        )
    result.append(
        bindings(
            replace(follow(result[-1]), phase=Phase.DATA_VERIFIED),
            {Binding.TERMINAL_INVENTORY: bytes([11]) * 32},
        )
    )
    result.append(
        bindings(
            replace(follow(result[-1]), phase=Phase.FINAL_PURGE_READY),
            {Binding.EXPECTED_CAPSULE: bytes([8]) * 32},
        )
    )
    for index in range(2, 4):
        result.append(
            bindings(
                replace(follow(result[-1]), phase=Phase.FINAL_PURGING),
                {Binding.PENDING_ACTION: bytes([0xA0 + index]) * 32},
            )
        )
        result.append(
            bindings(replace(follow(result[-1]), cursor=index + 1), {Binding.PENDING_ACTION: ZERO})
        )
    result.append(replace(follow(result[-1]), phase=Phase.TERMINAL_SEALED))
    return result


def proof(a: Record, b: Record) -> Evidence:
    kind = chain(a, b)
    if kind == EvidenceKind.NONE:
        return Evidence(kind)
    binding = Binding.PENDING_ACTION if kind == EvidenceKind.ACTION else Binding.EXPECTED_CAPSULE
    return Evidence(kind, a.hashes[binding])


def wire_edit(data: bytes, offset: int, value: bytes) -> bytes:
    edited = bytearray(data)
    edited[offset : offset + len(value)] = value
    struct.pack_into("<I", edited, 508, zlib.crc32(edited[:508]))
    return bytes(edited)


class RemovalProtocol(unittest.TestCase):
    temporary: tempfile.TemporaryDirectory[str]
    root: Path
    executable: Path

    @classmethod
    def setUpClass(cls) -> None:
        cls.temporary = tempfile.TemporaryDirectory(prefix="aspex-removal-")
        cls.root = Path(cls.temporary.name)
        cls.executable = cls.root / "removal"
        result = subprocess.run(
            compile_command(cls.executable), check=False, capture_output=True, text=True
        )
        if result.returncode:
            cls.temporary.cleanup()
            raise RuntimeError(result.stdout + result.stderr)

    @classmethod
    def tearDownClass(cls) -> None:
        cls.temporary.cleanup()

    def run_native(self, *arguments: str) -> None:
        result = subprocess.run(
            [str(self.executable), *arguments],
            check=False,
            capture_output=True,
            text=True,
            env=dict(os.environ, ASAN_OPTIONS="detect_leaks=0"),
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def compare(
        self,
        wires: tuple[bytes, ...] = (),
        transitions: tuple[tuple[bytes, bytes, Evidence], ...] = (),
        pairs: tuple[tuple[bytes | None, bytes | None], ...] = (),
    ) -> None:
        payload = bytearray(struct.pack("<I", len(wires)))
        for wire in wires:
            payload += struct.pack("<I", len(wire)) + wire
        payload += struct.pack("<I", len(transitions))
        for a, b, evidence in transitions:
            self.assertEqual((len(a), len(b)), (512, 512))
            payload += a + b + struct.pack("<I", evidence.kind) + evidence.digest
        payload += struct.pack("<I", len(pairs))
        for pair in pairs:
            for data in pair:
                payload += (
                    struct.pack("<I", 0xFFFFFFFF)
                    if data is None
                    else struct.pack("<I", len(data)) + data
                )
        source, target = self.root / "input", self.root / "output"
        source.write_bytes(payload)
        self.run_native("evaluate", str(source), str(target))
        actual = target.read_bytes()
        position = 0
        for index, wire in enumerate(wires):
            status = struct.unpack_from("<i", actual, position)[0]
            encoded = actual[position + 4 : position + 516]
            position += 516
            try:
                expected = encode(decode(wire))
            except (ValueError, TypeError):
                self.assertNotEqual(status, 0, f"wire {index} accepted by C only")
                self.assertEqual(encoded, bytes(512))
            else:
                self.assertEqual(status, 0, f"wire {index} rejected by C only")
                self.assertEqual(encoded, expected)
        for index, (a, b, evidence) in enumerate(transitions):
            structural, publication = struct.unpack_from("<ii", actual, position)
            position += 8
            try:
                chain(decode(a), decode(b))
            except (ValueError, TypeError):
                self.assertNotEqual(structural, 0, f"edge {index} accepted by C only")
            else:
                self.assertEqual(structural, 0, f"edge {index} rejected by C only")
            try:
                transition(decode(a), decode(b), evidence)
            except (ValueError, TypeError):
                self.assertNotEqual(publication, 0, f"proof {index} accepted by C only")
            else:
                self.assertEqual(publication, 0, f"proof {index} rejected by C only")
        for pair in pairs:
            state, selected = struct.unpack_from("<ii", actual, position)
            position += 8
            expected_state, expected_index = classify_pair(*pair)
            self.assertEqual(
                (state, selected),
                (expected_state, -1 if expected_index is None else expected_index),
            )
        self.assertEqual(position, len(actual))

    def test_native_abstract_fault_matrix(self) -> None:
        self.run_native()

    def test_all_stages_have_identical_independent_c_and_python_bytes(self) -> None:
        target = self.root / "c-records"
        self.run_native("emit", str(target))
        records = fixtures()
        self.assertEqual(target.read_bytes(), b"".join(encode(r) for r in records))
        self.compare(wires=tuple(encode(r) for r in records))
        for a, b in itertools.pairwise(records):
            transition(a, b, proof(a, b))
        # A checked-in algorithm-level vector anchors independent encoders.
        self.assertEqual(
            encode(records[0])[:32].hex(),
            "415855524a4e4c32020000000002000001000000010000000100000000000000",
        )

    def test_every_single_bit_and_each_truncation_is_rejected(self) -> None:
        base = encode(fixtures()[10])
        wires = []
        for index in range(512 * 8):
            mutated = bytearray(base)
            mutated[index // 8] ^= 1 << (index % 8)
            wires.append(bytes(mutated))
        wires.extend(base[:length] for length in range(512))
        wires.extend((base + b"\0", base * 2))
        for wire in wires:
            with self.assertRaises(ValueError):
                decode(wire)
        self.compare(wires=tuple(wires))

    def test_recomputed_crc_cannot_hide_phase_or_reserved_field_changes(self) -> None:
        cases = []
        for record in fixtures():
            base = encode(record)
            for offset in (8, 12, 16, 20, 24, 28, 48, 52, 56, 60, 484):
                for value in (0, 1, 2, 10, 0xFFFFFFFF):
                    cases.append(wire_edit(base, offset, struct.pack("<I", value)))
            for binding in Binding:
                for digest in (ZERO, b"x" * 32):
                    cases.append(wire_edit(base, 64 + binding * 32, digest))
            for offset in range(488, 508):
                changed = wire_edit(base, offset, b"\1")
                with self.assertRaises(ValueError):
                    decode(changed)
                cases.append(changed)
            cases.extend(
                wire_edit(base, 480, struct.pack("<i", status))
                for status in (-(2**31), -1, 0, 2**31 - 1)
            )
        self.compare(wires=tuple(cases))

    def test_phase_cursor_matrix_and_explicit_proof(self) -> None:
        records = fixtures()
        cases = []
        for a in records:
            for source in records:
                b = bindings(
                    replace(source, generation=a.generation + 1),
                    {Binding.PREVIOUS_RECORD: hashlib.sha256(encode(a)).digest()},
                )
                for evidence in (
                    Evidence(EvidenceKind.NONE),
                    Evidence(EvidenceKind.ACTION, b"x" * 32),
                ):
                    cases.append((encode(a), encode(b), evidence))
        for a, b in itertools.pairwise(records):
            correct = proof(a, b)
            transition(a, b, correct)
            cases.append((encode(a), encode(b), correct))
            cases.append((encode(a), encode(b), Evidence(EvidenceKind.CAPSULE, ZERO)))
            if correct.kind != EvidenceKind.NONE:
                with self.assertRaises(ValueError):
                    transition(a, b)
                with self.assertRaises(ValueError):
                    transition(a, b, replace(correct, digest=b"x" * 32))
        self.compare(transitions=tuple(cases))

    def test_immutable_bindings_status_updates_and_no_generation_wrap(self) -> None:
        cases: list[tuple[bytes, bytes, Evidence]] = []
        for a in fixtures():
            b = follow(a)
            transition(a, b)
            diagnostic = replace(b, status=-71)
            transition(a, diagnostic)
            cases.extend(
                (
                    (encode(a), encode(b), Evidence(EvidenceKind.NONE)),
                    (encode(a), encode(diagnostic), Evidence(EvidenceKind.NONE)),
                )
            )
            for binding in Binding:
                if binding in (Binding.PREVIOUS_RECORD, Binding.PENDING_ACTION):
                    continue
                changed = bindings(b, {binding: b"y" * 32})
                try:
                    raw = encode(changed)
                except ValueError:
                    continue
                with self.assertRaises(ValueError):
                    transition(a, changed)
                cases.append((encode(a), raw, Evidence(EvidenceKind.NONE)))
            for changed in (
                replace(b, generation=b.generation + 1),
                replace(b, boot_sequence=b.boot_sequence + 1),
                replace(b, transaction=b"q" * 16),
                bindings(b, {Binding.PREVIOUS_RECORD: b"w" * 32}),
            ):
                with self.assertRaises(ValueError):
                    transition(a, changed)
                cases.append((encode(a), encode(changed), Evidence(EvidenceKind.NONE)))
        highest = replace(fixtures()[1], generation=0xFFFFFFFF)
        wrapped = fixtures()[0]
        with self.assertRaises(ValueError):
            transition(highest, wrapped)
        cases.append((encode(highest), encode(wrapped), Evidence(EvidenceKind.NONE)))
        self.compare(transitions=tuple(cases))

    def test_cancel_preserves_attained_bindings_and_cannot_resume(self) -> None:
        cases = []
        for a in fixtures()[1:4]:
            cancelled = replace(follow(a), phase=Phase.CANCELLED)
            transition(a, cancelled)
            transition(cancelled, replace(follow(cancelled), status=-9))
            cases.append((encode(a), encode(cancelled), Evidence(EvidenceKind.NONE)))
            resumed = bindings(
                replace(a, generation=cancelled.generation + 1),
                {Binding.PREVIOUS_RECORD: hashlib.sha256(encode(cancelled)).digest()},
            )
            with self.assertRaises(ValueError):
                transition(cancelled, resumed)
            cases.append((encode(cancelled), encode(resumed), Evidence(EvidenceKind.NONE)))
        # Cancelling PREPARING must not smuggle newly available capture fields.
        a = fixtures()[1]
        c = replace(fixtures()[2], phase=Phase.CANCELLED)
        with self.assertRaises(ValueError):
            transition(a, c)
        cases.append((encode(a), encode(c), Evidence(EvidenceKind.NONE)))
        self.compare(transitions=tuple(cases))

    def test_zero_typed_prefix_and_terminal_capsule_intent_order(self) -> None:
        a = replace(fixtures()[4], typed=0, total=1)
        b = bindings(
            replace(follow(a), phase=Phase.DATA_VERIFIED),
            {Binding.TERMINAL_INVENTORY: b"t" * 32},
        )
        transition(a, b)
        ready = bindings(
            replace(follow(b), phase=Phase.FINAL_PURGE_READY),
            {Binding.EXPECTED_CAPSULE: b"c" * 32},
        )
        transition(b, ready)
        purging = bindings(
            replace(follow(ready), phase=Phase.FINAL_PURGING),
            {Binding.PENDING_ACTION: b"p" * 32},
        )
        with self.assertRaises(ValueError):
            transition(ready, purging)
        with self.assertRaises(ValueError):
            transition(ready, purging, Evidence(EvidenceKind.CAPSULE, b"d" * 32))
        actual = Evidence(EvidenceKind.CAPSULE, b"c" * 32)
        transition(ready, purging, actual)
        skipped = bindings(
            replace(purging, generation=b.generation + 1),
            {Binding.PREVIOUS_RECORD: hashlib.sha256(encode(b)).digest()},
        )
        with self.assertRaises(ValueError):
            transition(b, skipped, actual)
        self.compare(
            transitions=(
                (encode(a), encode(b), Evidence(EvidenceKind.NONE)),
                (encode(b), encode(ready), Evidence(EvidenceKind.NONE)),
                (encode(ready), encode(purging), Evidence(EvidenceKind.NONE)),
                (encode(ready), encode(purging), actual),
                (encode(b), encode(skipped), actual),
            )
        )

    def test_slot_pair_classifier_never_promotes_surviving_or_conflicting_record(self) -> None:
        wires = [encode(r) for r in fixtures()]
        choices: list[bytes | None] = [None, b"", b"bad", wires[0] + b"\0", *wires]
        pairs = tuple((a, b) for a in choices for b in choices)
        self.compare(pairs=pairs)
        self.assertEqual(classify_pair(None, None), (PairState.EMPTY, None))
        for wire in wires:
            self.assertEqual(classify_pair(wire, None), (PairState.SINGLE, 0))
            self.assertEqual(classify_pair(wire, b"bad"), (PairState.CORRUPT, None))
        self.assertEqual(classify_pair(wires[0], wires[0]), (PairState.CONFLICT, None))
        self.assertEqual(classify_pair(wires[-1], wires[-1]), (PairState.TERMINAL_MIRROR, 0))
        self.assertEqual(classify_pair(wires[0], wires[2]), (PairState.CONFLICT, None))

    def test_old_formats_and_noncanonical_python_values_do_not_promote(self) -> None:
        base = encode(fixtures()[4])
        old = tuple(
            wire_edit(base, 0, magic) for magic in (b"AXMSCAP1", b"AXMSEND1", b"AMI1\0\0\0\0")
        )
        for wire in old:
            with self.assertRaises(ValueError):
                decode(wire)
        self.compare(wires=old)
        for record in (
            replace(fixtures()[0], generation=True),
            replace(fixtures()[0], status=2**31),
            replace(fixtures()[0], transaction=bytes(16)),
            replace(fixtures()[2], total=65537),
            replace(fixtures()[2], total=67, typed=2),
            replace(fixtures()[2], total=2, typed=2),
        ):
            with self.assertRaises(ValueError):
                validate(record)


if __name__ == "__main__":
    unittest.main()
