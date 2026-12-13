"""Reject incomplete or failed original-save observations without claiming durability."""

import copy
import hashlib
import struct
import sys
import unittest
from collections.abc import Callable
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import emulator.save_profile as profile
from emulator.contracts import Fingerprint, GuardEvent, PersistenceStatus, Snapshot


def snapshot(seq: int, pc: int, r0: int = 0, lr: int = 0, thread: int = 7) -> Snapshot:
    registers = {f"r{i}": i * 16 for i in range(16)}
    registers.update({"r0": r0, "r1": 0, "r13": 0x7000, "r14": lr, "r15": pc})
    return {"wire_seq": seq, "thread": thread, "registers": registers}


def complete_observation() -> PersistenceStatus:
    status: PersistenceStatus = {
        "schema": "aspex.stock-persistence-observation.v1",
        "functions": {
            n: {"address": a, "completed": [], "pending": []} for a, n in profile.FUNCTIONS.items()
        },
        "checkpoints": {
            n: {"address": a, "observations": []} for a, n in profile.CHECKPOINTS.items()
        },
        "pending": [],
        "budget_exhausted": False,
    }
    for address, seq, lr in [(0x10B3EA, 10, 0x109F13), (0x13B098, 20, 0), (0x13B0AE, 100, 0)]:
        name = profile.CHECKPOINTS[address]
        status["checkpoints"][name]["observations"].append(
            {"address": address, "name": name, **snapshot(seq, address, lr=lr)}
        )

    def call(address: int, start: int, end: int, returned: int, r0: int = 0) -> None:
        name = profile.FUNCTIONS[address]
        status["functions"][name]["completed"].append(
            {
                "id": start,
                "name": name,
                "address": address,
                "entry": snapshot(start, address, r0=r0, lr=returned | 1),
                "return": snapshot(end, returned),
                "return_address": returned,
                "return_u32": 0,
                "return_signed": 0,
                "preserved": {f"r{i}": True for i in (*range(4, 12), 13)},
            }
        )

    call(0x108408, 25, 45, 0x13B0AA)
    call(0x3B45C2, 30, 40, 0x108420)
    call(0x2ED7C, 32, 35, 0x3B461C, r0=0)
    call(0x3B1328, 50, 102, 0x13B0AE)
    call(0x108408, 60, 90, 0x3B134C)
    call(0x3B45C2, 65, 85, 0x108420)
    call(0x2ED7C, 70, 80, 0x3B461C, r0=3)
    entries = [
        (a, c["entry"]["wire_seq"])
        for a, name in profile.FUNCTIONS.items()
        for c in status["functions"][name]["completed"]
    ]
    entries.extend(
        (a, p["wire_seq"])
        for a, name in profile.CHECKPOINTS.items()
        for p in status["checkpoints"][name]["observations"]
    )
    spans = {span[0]: span for span in profile.SPANS}
    guards: list[GuardEvent] = []
    for address, seq in sorted(entries, key=lambda item: item[1]):
        _, size, digest, name = spans[address]
        guards.append(
            {
                "address": address,
                "name": name,
                "wire_seq_before": seq - 2,
                "wire_seq": seq - 1,
                "result": {
                    "profile": profile.PROFILE,
                    "address": address,
                    "bytes": size,
                    "sha256": digest,
                    "name": name,
                },
            }
        )
    status["entry_verification"] = {
        "enabled": True,
        "results": guards,
        "failures": [],
        "deferrals": [],
    }
    return status


class SaveProfileTests(unittest.TestCase):
    @staticmethod
    def sections(address: int, data: bytes) -> dict[str, bytes]:
        def command(op: int, address: int = 0, size: int = 0) -> bytes:
            return bytes((0, op, 0, 0)) + struct.pack("<III", address, size, 0)

        return {
            "hvmi": b"",
            "host": command(5)
            + command(2, address, len(data))
            + data
            + bytes((-len(data)) % 16)
            + command(4),
        }

    def test_verified_reads_only_and_mismatch_fails(self) -> None:
        class ReadOnly:
            def __init__(self) -> None:
                self.calls: list[tuple[int, int]] = []

            def read(self, address: int, size: int) -> bytes:
                self.calls.append((address, size))
                return b"test"[:size]

        rsp = ReadOnly()
        with patch.object(profile, "SPANS", ((4, 4, hashlib.sha256(b"test").hexdigest(), "test"),)):
            self.assertTrue(profile.verify(rsp, self.sections(4, b"test"))["read_only"])
        self.assertEqual(rsp.calls, [(4, 4)])
        with patch.object(profile, "SPANS", ((4, 4, "0" * 64, "test"),)):
            with self.assertRaisesRegex(RuntimeError, "fingerprint mismatch"):
                profile.verify(rsp, self.sections(4, b"test"))

    def test_static_candidate_fails_before_any_live_read(self) -> None:
        class NeverRead:
            def read(self, address: int, size: int) -> bytes:
                raise AssertionError("must reject static bytes first")

        with patch.object(profile, "SPANS", ((4, 4, hashlib.sha256(b"test").hexdigest(), "test"),)):
            with self.assertRaisesRegex(RuntimeError, "candidate.*fingerprint mismatch"):
                profile.verify(NeverRead(), self.sections(4, b"tast"))

    def test_unmapped_entry_is_deferred_without_claiming_verification(self) -> None:
        class Unmapped:
            def read(self, address: int, size: int) -> bytes:
                raise RuntimeError(("memory read", hex(address), size, "E14"))

        span = (0x108408, 4, hashlib.sha256(b"test").hexdigest(), "global_cache_flush")
        with patch.object(profile, "SPANS", (span,)):
            result = profile.verify(Unmapped(), self.sections(span[0], b"test"))
            self.assertEqual(result["verified_spans"], [])
            self.assertEqual(len(result["static_verified_spans"]), 1)
            self.assertEqual(result["deferred_live_spans"][0]["read_error"], "E14")
            deferred = profile.live_entry_guard(Unmapped(), span[0])
            self.assertTrue(deferred["deferred"])
            self.assertEqual(deferred["reason"], "unmapped_instruction")
            self.assertEqual(deferred["expected_sha256"], span[2])
            self.assertNotIn("sha256", deferred)

    def test_other_preflight_read_errors_fail(self) -> None:
        class Failed:
            def read(self, address: int, size: int) -> bytes:
                raise RuntimeError(("memory read", hex(address), size, "E22"))

        with patch.object(profile, "SPANS", ((4, 4, hashlib.sha256(b"test").hexdigest(), "test"),)):
            with self.assertRaises(RuntimeError):
                profile.verify(Failed(), self.sections(4, b"test"))

    def test_shared_completion_return_snapshot_can_be_later(self) -> None:
        result = profile.assess(complete_observation())
        self.assertTrue(result["completed"])
        self.assertTrue(result["successful"], result)
        self.assertFalse(result["cold_persistence_verified"])
        self.assertEqual([d["drive_id"] for d in result["drive_results"]], [0, 3])

    def test_cache_success_does_not_hide_unsupported_drive(self) -> None:
        status = complete_observation()
        drive = status["functions"]["drive_flush"]["completed"][1]
        drive["return_u32"] = drive["return"]["registers"]["r0"] = 0xF0208020
        drive["return_signed"] = 0xF0208020 - 2**32
        result = profile.assess(status)
        self.assertTrue(result["completed"])
        self.assertFalse(result["successful"])
        self.assertIn("zero_flush_returns", result["issues"])
        self.assertEqual(result["drive_results"][1]["return_u32"], 0xF0208020)

    def test_no_completion_remains_pending(self) -> None:
        status = complete_observation()
        status["checkpoints"]["pre_power_reset_save_completion"]["observations"] = []
        result = profile.assess(status)
        self.assertFalse(result["completed"])
        self.assertFalse(result["successful"])

    def test_serialization_flush_error_before_tail_is_not_hidden(self) -> None:
        status = complete_observation()
        earlier = copy.deepcopy(status["functions"]["global_cache_flush"]["completed"][0])
        earlier["id"] = 15
        earlier["entry"]["wire_seq"] = 15
        earlier["return"]["wire_seq"] = 18
        earlier["return_u32"] = earlier["return"]["registers"]["r0"] = 1
        status["functions"]["global_cache_flush"]["completed"].append(earlier)
        result = profile.assess(status)
        self.assertTrue(result["completed"])
        self.assertFalse(result["successful"])
        self.assertFalse(result["checks"]["zero_flush_returns"])

    def test_wrong_path_nested_return_registers_and_pending_each_fail(self) -> None:
        mutations: list[Callable[[PersistenceStatus], None]] = [
            lambda s: s["checkpoints"]["full_state_save"]["observations"][0]["registers"].update(
                {"r14": 0x1235}
            ),
            lambda s: s["checkpoints"]["shutdown_tail"]["observations"][0].update({"wire_seq": 5}),
            lambda s: s["functions"]["global_cache_flush"]["completed"][1].update(
                {"return_address": 0x13B0AA}
            ),
            lambda s: s["functions"]["cache_flush_request"]["completed"][0]["preserved"].update(
                {"r4": False}
            ),
            lambda s: s["functions"]["drive_flush"]["completed"][0]["return"].update({"thread": 8}),
            lambda s: s["pending"].append({"name": "drive_flush"}),
            lambda s: s.update({"budget_exhausted": True}),
        ]
        for mutation in mutations:
            with self.subTest(mutation=mutation):
                status = copy.deepcopy(complete_observation())
                mutation(status)
                result = profile.assess(status)
                self.assertTrue(result["completed"])
                self.assertFalse(result["successful"], result)

    def test_missing_or_failed_live_guard_cannot_pass(self) -> None:
        for field in ("disabled", "missing", "failed", "mismatch"):
            with self.subTest(field=field):
                status = complete_observation()
                guards = status["entry_verification"]
                if field == "disabled":
                    guards["enabled"] = False
                elif field == "missing":
                    guards["results"].pop(0)
                elif field == "failed":
                    guards["failures"].append({"error": "E14"})
                else:
                    guards["results"][0]["result"]["sha256"] = "0" * 64
                self.assertFalse(profile.assess(status)["successful"])

    def test_prefetch_deferral_requires_real_abort_and_verified_reentry(self) -> None:
        status = complete_observation()
        guard = status["entry_verification"]["results"][0]
        address = guard["address"]
        wanted: Fingerprint = {**guard["result"]}
        wanted["expected_sha256"] = wanted.pop("sha256")
        wanted.update({"deferred": True, "reason": "unmapped_instruction", "read_error": "E14"})
        before = snapshot(1, address)["registers"]
        before["cpsr"] = 0x33
        after = {**before, "r15": 0xFFFF000C, "r14": address + 4, "cpsr": 0x97}
        deferred: GuardEvent = {
            "address": address,
            "name": guard["name"],
            "result": wanted,
            "wire_seq_before": 1,
            "step_wire_seq": 2,
            "wire_seq": 5,
            "before_registers": before,
            "after_registers": after,
            "step_reply": "T05",
            "prefetch_abort_observed": True,
            "breakpoint_rearmed": True,
        }
        status["entry_verification"]["deferrals"].append(deferred)
        self.assertTrue(profile.assess(status)["successful"])
        skipped = copy.deepcopy(status)
        skipped["entry_verification"]["deferrals"][0]["after_registers"].update(
            {"r15": address + 2, "cpsr": 0x33}
        )
        self.assertFalse(profile.assess(skipped)["successful"])
        unresolved = copy.deepcopy(status)
        unresolved["entry_verification"]["deferrals"][0]["wire_seq"] = 105
        self.assertFalse(profile.assess(unresolved)["successful"])

    def test_revision_selection_never_defaults_on_unknown_or_ambiguous_words(self) -> None:
        first = self.sections(0x3E433C, struct.pack("<I", 19148))
        second = self.sections(0x3E42F4, struct.pack("<I", 17818))
        self.assertEqual(profile.select_revision(first), 19148)
        self.assertEqual(profile.select_revision(second), 17818)
        both = {"hvmi": b"", "host": first["host"][:-16] + second["host"]}
        for sections in (both, self.sections(0x3E42F4, struct.pack("<I", 17819))):
            with self.assertRaises(ValueError):
                profile.select_revision(sections)
        with self.assertRaises(ValueError):
            profile.binding(17819)

    def test_rev17818_requires_its_own_entries_returns_and_complete_live_guards(self) -> None:
        # Independently specified nonuniform address changes. The common OFF
        # caller/full-save/cache wrapper retain their existing exact addresses.
        relocated = {
            0x3B45C2: 0x3B4592,
            0x2ED7C: 0x2ED78,
            0x3B1328: 0x3B12F8,
            0x13B098: 0x13B060,
            0x13B0AE: 0x13B076,
            0x13B0AA: 0x13B072,
            0x3B134C: 0x3B131C,
            0x3B461C: 0x3B45EC,
            0x3B4676: 0x3B4646,
        }
        status = complete_observation()

        def move(value: object) -> None:
            if isinstance(value, dict):
                for key, item in value.items():
                    if key in ("address", "return_address", "r14", "r15") and type(item) is int:
                        value[key] = relocated.get(item & ~1, item & ~1) | (item & 1)
                    else:
                        move(item)
            elif isinstance(value, list):
                for item in value:
                    move(item)

        move(status)
        selected = profile.binding(17818)
        spans = {a: (size, sha, name) for a, size, sha, name in selected.spans}
        for guard in status["entry_verification"]["results"]:
            size, sha, name = spans[guard["address"]]
            guard["result"].update(
                {"profile": selected.profile, "bytes": size, "sha256": sha, "name": name}
            )
        self.assertTrue(profile.assess(status, revision=17818)["successful"])
        self.assertFalse(profile.assess(status)["successful"])
        wrong_return = copy.deepcopy(status)
        wrong_return["functions"]["global_cache_flush"]["completed"][1]["return_address"] = 0x3B134C
        self.assertFalse(profile.assess(wrong_return, revision=17818)["successful"])
        failed_drive = copy.deepcopy(status)
        failed_drive["functions"]["drive_flush"]["completed"][0]["return_u32"] = 1
        self.assertFalse(profile.assess(failed_drive, revision=17818)["successful"])

    def test_wrong_revision_live_entry_is_rejected_before_read(self) -> None:
        class NeverRead:
            def read(self, address: int, size: int) -> bytes:
                raise AssertionError("the other revision's entry must never be read")

        for revision, address in ((17818, 0x13B0AE), (19148, 0x13B076)):
            with self.subTest(revision=revision), self.assertRaises(ValueError):
                profile.live_entry_guard(NeverRead(), address, revision=revision)


if __name__ == "__main__":
    unittest.main()
