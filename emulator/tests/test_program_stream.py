"""Small host checks for explicit carrier authorization and return matching."""

import struct
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from apps.tools.make_installer import ExpectedCall
from emulator.contracts import Call, Fingerprint, ObserverRSP, RuntimeInput
from emulator.program_stream import StreamObserver, source_calls
from emulator.tests.fixtures import NoExecutionRSP


class PersistenceRSP(NoExecutionRSP):
    """Read-only stop fixtures; no guest memory/register write interface."""

    def __init__(self) -> None:
        self.seq = 0
        self.thread = 7
        self.g = {f"r{i}": i for i in range(16)}
        self.g["r13"] = 0x7000
        self.g["cpsr"] = 0x33
        self.breakpoints: set[int] = set()
        self.step_stop: dict[str, int] | None = None

    def at(
        self,
        pc: int,
        *,
        result: int = 0,
        sp: int = 0x7000,
        lr: int = 0x13B0AF,
        thread: int = 7,
        cpsr: int = 0x33,
    ) -> None:
        self.g.update({"r0": result, "r13": sp, "r14": lr, "r15": pc, "cpsr": cpsr})
        self.thread = thread

    def reg(self, index: int) -> int:
        self.seq += 1
        return self.g[f"r{index}"]

    def regs(self) -> dict[str, int]:
        self.seq += 1
        return dict(self.g)

    def word(self, address: int) -> int:
        self.seq += 1
        return self.thread if address == 0x1BB90 else 0

    def read(self, address: int, count: int) -> bytes:
        self.seq += 1
        return bytes(count)

    def bp(self, address: int, enabled: bool = True) -> None:
        self.seq += 1
        if enabled:
            self.breakpoints.add(address)
        else:
            self.breakpoints.discard(address)

    def command(self, command: str) -> str:
        if command != "s":
            raise AssertionError("fixture permits only an actual single-step request")
        self.seq += 1
        if self.step_stop is not None:
            self.g.update(self.step_stop)
            self.step_stop = None
        else:
            self.g["r15"] += 2
        return "T05"


class FixtureStreamObserver(StreamObserver):
    r: PersistenceRSP


class PersistenceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.observer = FixtureStreamObserver.__new__(FixtureStreamObserver)
        self.observer.r = PersistenceRSP()
        self.observer.out = Path(self.directory.name)
        self.observer.active = set()
        self.observer.pending = []
        self.observer.calls = []
        self.observer.events = []
        self.observer.seq = 0
        self.observer.last_save = 0
        self.observer.names = {}
        self.observer.persistence = None

    def test_source_only_import_requires_no_bootstrap_symbols(self) -> None:
        memory = PersistenceRSP()
        observer = StreamObserver(memory, Path(self.directory.name), {}, [])
        self.assertFalse(observer.active)
        self.assertEqual(
            observer.names,
            {0x198C02: "original_program_run", 0x198AAE: "original_program_evaluate"},
        )
        observer.begin_persistence({0x108408: "cache_flush"}, {0x13B0AE: "pre_power_reset"})
        memory.at(0x108408)
        observer.process()
        memory.at(0x13B0AE)
        observer.process()
        status = observer.persistence_status()
        self.assertEqual(len(status["functions"]["cache_flush"]["completed"]), 1)
        self.assertEqual(len(status["checkpoints"]["pre_power_reset"]["observations"]), 1)
        self.assertFalse(status["pending"])

    def test_storage_helper_scopes_stock_watches_and_matches_tail_returns(self) -> None:
        memory = PersistenceRSP()
        helper = 0x6B9274
        observer = StreamObserver(
            memory, Path(self.directory.name), {"ax_stock_storage_sync": helper}, []
        )
        self.assertEqual(observer.names[helper], "bootstrap_storage_sync")
        self.assertNotIn(0x3B5A80, observer.names)
        observer.resume()
        memory.at(helper, lr=0x6001)
        observer.process()
        self.assertEqual(observer.names[0x3B5A80], "storage_media_flush")
        memory.at(0x108408, lr=helper + 13)
        observer.process()
        memory.at(helper + 12)
        observer.process()
        # Model the helper's possible tail call: helper/media have the same
        # real caller return and must both be retained before watch removal.
        memory.at(0x3B5A80, lr=0x6001)
        observer.process()
        memory.at(0x107780, lr=0x3B5A91, sp=0x6FC0)
        observer.process()
        memory.at(0x3B5A90, sp=0x6FC0)
        observer.process()
        memory.at(0x6000)
        observer.process()
        self.assertFalse(observer.pending)
        self.assertFalse(observer.storage_watch_addresses)
        self.assertTrue(
            all(address not in observer.names for address in (0x108408, 0x3B5A80, 0x107780))
        )
        self.assertEqual(
            {call["name"] for call in observer.calls},
            {
                "bootstrap_storage_sync",
                "storage_cache_flush",
                "storage_media_flush",
                "storage_mapper_flush",
            },
        )
        self.assertTrue(all(call["return_signed"] == 0 for call in observer.calls))
        self.assertTrue(all(all(call["preserved"].values()) for call in observer.calls))
        barrier = next(call for call in observer.calls if call["name"] == "bootstrap_storage_sync")
        self.assertFalse(barrier["storage_barrier"]["cold_persistence_verified"])

    def test_storage_cache_failure_keeps_error_and_existing_watch(self) -> None:
        memory = PersistenceRSP()
        helper = 0x6B9274
        observer = StreamObserver(
            memory, Path(self.directory.name), {"ax_stock_storage_sync": helper}, []
        )
        observer.names[0x108408] = "existing_cache_watch"
        observer.resume()
        memory.at(helper, lr=0x6001)
        observer.process()
        memory.at(0x108408, lr=helper + 13)
        observer.process()
        memory.at(helper + 12, result=0xFFFFFFF1)
        observer.process()
        memory.at(0x6000, result=0xFFFFFFF1)
        observer.process()
        self.assertFalse(observer.pending)
        self.assertEqual(observer.names[0x108408], "existing_cache_watch")
        self.assertIn(0x108408, observer.active)
        self.assertNotIn(0x3B5A80, observer.names)
        self.assertEqual({call["return_signed"] for call in observer.calls}, {-15})
        self.assertEqual(
            {call["name"] for call in observer.calls},
            {"bootstrap_storage_sync", "existing_cache_watch"},
        )

    def test_verified_runtime_retains_relocated_storage_helper(self) -> None:
        memory = PersistenceRSP()
        base = 0x10000
        header = (0x54525841, 1, 64, 19148, 0x20003, 16, 4, 0, 0, 80, 0, 0, 0, 0, 0, 0)
        data = struct.pack("<16I", *header) + bytes(16)
        runtime: RuntimeInput = {
            "path": "fixture.axrt",
            "build_dir": "fixture",
            "build_receipt_sha256": "b" * 64,
            "header": header,
            "data": data,
            "sha256": "a" * 64,
            "symbols": {
                "ax_runtime_dispatch": 0,
                "aspex_finish": 4,
                "ax_stock_storage_sync": 8,
                "axl_load": 12,
            },
        }

        def read(address: int, count: int) -> bytes:
            memory.seq += 1
            return data[:64] if (address, count) == (base - 64, 64) else bytes(count)

        self.enterContext(patch.object(memory, "read", read))
        observer = StreamObserver(memory, Path(self.directory.name), {}, [runtime])
        call: Call = {}
        observer.module_entry({"r0": base, "r1": 0x9000, "r2": 0x9100}, call)
        module = call["module"]
        assert module is not None
        self.assertTrue(module["relocation_matches"])
        self.assertEqual(observer.names[base + 8], "ax_stock_storage_sync")
        self.assertIn(base + 8, observer.dynamic)
        self.assertNotIn(base + 12, observer.names)
        self.assertNotIn(0x3B5A80, observer.names)

    def test_entry_guard_precedes_function_and_shared_checkpoint_capture(self) -> None:
        observer = self.observer
        seen: list[int] = []

        def guard(rsp: ObserverRSP, pc: int) -> Fingerprint:
            seen.append(pc)
            rsp.read(pc, 12)
            return {"address": pc, "bytes": 12, "verified": True}

        observer.begin_persistence(
            {0x3B1328: "close_and_flush"},
            {0x13B0AE: "pre_power_reset"},
            entry_guard=guard,
        )
        self.assertFalse(seen)
        observer.r.at(0x3B1328)
        observer.process()
        observer.r.at(0x13B0AE)
        observer.process()
        status = observer.persistence_status()
        verification = status["entry_verification"]
        self.assertTrue(verification["enabled"])
        self.assertEqual(seen, [0x3B1328, 0x13B0AE])
        self.assertFalse(verification["failures"])
        returned = status["functions"]["close_and_flush"]["completed"][0]
        point = status["checkpoints"]["pre_power_reset"]["observations"][0]
        self.assertLess(verification["results"][0]["wire_seq"], returned["entry"]["wire_seq"])
        self.assertLess(verification["results"][1]["wire_seq"], point["wire_seq"])
        self.assertTrue(verification["results"][1]["result"]["verified"])
        self.assertFalse(status["pending"])

    def test_guard_failure_stops_before_new_frame_or_real_step(self) -> None:
        observer = self.observer

        def mismatch(rsp: ObserverRSP, pc: int) -> Fingerprint:
            rsp.read(pc, 12)
            raise RuntimeError("original code fingerprint mismatch")

        observer.begin_persistence({0x108408: "cache_flush"}, entry_guard=mismatch)
        observer.r.at(0x108408)
        with self.assertRaisesRegex(RuntimeError, "fingerprint mismatch"):
            observer.process()
        status = observer.persistence_status()
        failure = status["entry_verification"]["failures"][0]
        self.assertEqual(failure["address"], 0x108408)
        self.assertEqual(failure["name"], "cache_flush")
        self.assertIn("fingerprint mismatch", failure["error"])
        self.assertEqual(observer.r.g["r15"], 0x108408)
        self.assertFalse(status["entry_verification"]["results"])
        self.assertFalse(status["pending"])
        self.assertFalse(observer.calls)
        self.assertFalse(status["cold_persistence_verified"])

    def test_unmapped_entry_waits_for_real_prefetch_abort_then_verified_retry(self) -> None:
        observer = self.observer
        attempts: list[int] = []

        def guard(rsp: ObserverRSP, pc: int) -> Fingerprint:
            attempts.append(pc)
            rsp.read(pc, 12)
            if len(attempts) == 1:
                return {"deferred": True, "reason": "unmapped_instruction", "read_error": "E14"}
            return {"address": pc, "bytes": 12, "verified": True}

        observer.begin_persistence({}, {0x10B3EA: "full_save"}, entry_guard=guard)
        observer.r.at(0x10B3EA, lr=0x109F13)
        observer.r.step_stop = {"r15": 0xFFFF000C, "r14": 0x10B3EE, "cpsr": 0x197}
        observer.process()
        status = observer.persistence_status()
        deferred = status["entry_verification"]["deferrals"][0]
        self.assertTrue(deferred["prefetch_abort_observed"])
        self.assertTrue(deferred["breakpoint_rearmed"])
        self.assertEqual(deferred["after_registers"]["r15"], 0xFFFF000C)
        self.assertFalse(status["entry_verification"]["results"])
        self.assertFalse(status["checkpoints"]["full_save"]["observations"])
        self.assertFalse(observer.calls)
        self.assertFalse(observer.pending)
        self.assertIn(0x10B3EA, observer.active)
        # A later natural retry restores the caller state. The observer never
        # writes that state; this is a separate captured-stop fixture.
        observer.r.at(0x10B3EA, lr=0x109F13)
        observer.process()
        status = observer.persistence_status()
        verified = status["entry_verification"]["results"][0]
        self.assertGreater(verified["wire_seq_before"], deferred["wire_seq"])
        self.assertEqual(len(status["checkpoints"]["full_save"]["observations"]), 1)
        self.assertEqual(status["observations"], 2)

    def test_unmapped_entry_rejects_a_skipped_prologue(self) -> None:
        observer = self.observer
        observer.begin_persistence(
            {0x108408: "cache_flush"},
            entry_guard=lambda rsp, pc: {
                "deferred": True,
                "reason": "unmapped_instruction",
            },
        )
        observer.r.at(0x108408)
        # The fixture's ordinary step advances PC by two. It did not take a
        # prefetch abort, so accepting this would silently skip an entry.
        with self.assertRaisesRegex(RuntimeError, "prefetch abort"):
            observer.process()
        status = observer.persistence_status()
        self.assertEqual(observer.r.g["r15"], 0x10840A)
        self.assertFalse(status["entry_verification"]["deferrals"][0]["prefetch_abort_observed"])
        self.assertEqual(len(status["entry_verification"]["failures"]), 1)
        self.assertFalse(observer.pending)
        self.assertFalse(observer.calls)
        self.assertIn(0x108408, observer.active)

    def test_unmapped_deferrals_share_the_observation_budget(self) -> None:
        observer = self.observer
        observer.begin_persistence(
            {},
            {0x10B3EA: "full_save"},
            max_observations=1,
            entry_guard=lambda rsp, pc: {
                "deferred": True,
                "reason": "unmapped_instruction",
            },
        )
        observer.r.at(0x10B3EA)
        observer.r.step_stop = {"r15": 0xC, "r14": 0x10B3EE, "cpsr": 0x197}
        observer.process()
        observer.r.at(0x10B3EA)
        with self.assertRaisesRegex(RuntimeError, "budget exhausted"):
            observer.process()
        status = observer.persistence_status()
        self.assertTrue(status["budget_exhausted"])
        self.assertEqual(len(status["entry_verification"]["deferrals"]), 1)
        self.assertEqual(observer.r.g["r15"], 0x10B3EA)
        self.assertFalse(status["checkpoints"]["full_save"]["observations"])

    def test_completion_point_preserves_real_return_before_step(self) -> None:
        observer = self.observer
        observer.begin_persistence(
            {0x3B1328: "close_and_flush"},
            {0x10B3EA: "full_save", 0x13B0AE: "pre_power_reset"},
        )
        observer.r.at(0x10B3EA, lr=0x109F13)
        observer.process()
        self.assertFalse(observer.pending)
        observer.r.at(0x3B1328)
        observer.process()
        self.assertEqual(len(observer.pending), 1)
        observer.r.at(0x13B0AE, result=0)
        observer.process()
        status = observer.persistence_status()
        returned = status["functions"]["close_and_flush"]["completed"][0]
        point = status["checkpoints"]["pre_power_reset"]["observations"][0]
        self.assertEqual(returned["return_u32"], 0)
        self.assertEqual(returned["return"]["registers"]["r15"], 0x13B0AE)
        self.assertEqual(point["address"], 0x13B0AE)
        self.assertEqual(point["registers"]["r15"], 0x13B0AE)
        self.assertEqual(point["registers"]["r0"], 0)
        self.assertLess(point["wire_seq"], returned["return"]["wire_seq"])
        self.assertEqual(observer.r.g["r15"], 0x13B0B0)
        self.assertFalse(status["pending"])
        self.assertFalse(status["cold_persistence_verified"])
        self.assertIn(0x13B0AE, observer.active)

    def test_return_requires_original_thread_and_stack(self) -> None:
        observer = self.observer
        observer.begin_persistence({0x2ED7C: "drive_flush"})
        observer.r.at(0x2ED7C, lr=0x3B461D)
        observer.process()
        for thread, sp in [(8, 0x7000), (7, 0x6FF0)]:
            observer.r.at(0x3B461C, result=0, thread=thread, sp=sp)
            observer.process()
            status = observer.persistence_status()
            self.assertFalse(status["functions"]["drive_flush"]["completed"])
            self.assertEqual(len(status["pending"]), 1)
        observer.r.at(0x3B461C, result=0xF0208001)
        observer.process()
        status = observer.persistence_status()
        returned = status["functions"]["drive_flush"]["completed"][0]
        self.assertEqual(returned["return_u32"], 0xF0208001)
        self.assertLess(returned["return_signed"], 0)
        self.assertFalse(status["pending"])
        self.assertFalse(status["cold_persistence_verified"])

    def test_explicit_observation_budget_fails_without_claiming_success(self) -> None:
        observer = self.observer
        observer.begin_persistence(
            {0x108408: "cache_flush"}, {0x10B3EA: "full_save"}, max_observations=1
        )
        observer.r.at(0x10B3EA)
        observer.process()
        observer.r.at(0x108408)
        with self.assertRaisesRegex(RuntimeError, "budget exhausted"):
            observer.process()
        status = observer.persistence_status()
        self.assertTrue(status["budget_exhausted"])
        self.assertEqual(status["observations"], 1)
        self.assertEqual(observer.r.g["r15"], 0x108408)
        self.assertFalse(status["functions"]["cache_flush"]["completed"])

    def test_invalid_profile_does_not_install_breakpoints(self) -> None:
        observer = self.observer
        with self.assertRaisesRegex(ValueError, "unique even"):
            observer.begin_persistence({0x108408: "flush"}, {0x108408: "point"})
        self.assertIsNone(observer.persistence)
        self.assertFalse(observer.active)
        with self.assertRaisesRegex(ValueError, "mapping"):
            observer.begin_persistence({0x108408: "flush"}, [])
        self.assertIsNone(observer.persistence)
        self.assertFalse(observer.active)


class CarrierTests(unittest.TestCase):
    def test_program_name_stops_at_utf16_terminator(self) -> None:
        # Real third replacement retained invalid UTF-16 heap bytes after
        # AXCHUNK's terminator. They are not part of the original name.
        class Memory(NoExecutionRSP):
            seq = 1
            data = bytearray(8192)

            def read(self, address: int, size: int) -> bytes:
                return bytes(self.data[address : address + size])

            def word(self, address: int) -> int:
                if address == 0x91A4:
                    return 0x100
                if address == 0x91A8:
                    return 0x200
                return int.from_bytes(self.read(address, 4), "little")

            def put(self, address: int, value: int) -> None:
                struct.pack_into("<I", self.data, address, value)

        memory = Memory()
        for address, value in [
            (0x25C, 0x300),
            (0x348, 0x1986A9),
            (0x3C0, 0x19825F),
            (0x9D8, 1),
            (0x9DC, 0x400),
            (0x364, 1),
            (0x400, 0x500),
            (0x510, 0x1700),
            (0x514, 0x1000),
        ]:
            memory.put(address, value)
        name = "AXCHUNK".encode("utf-16le") + b"\0\0\0\xd8"
        memory.data[0x518 : 0x518 + len(name)] = name
        source = "EXPORT AXCHUNK() BEGIN RETURN(1); END;"
        encoded = source.encode("utf-16le") + b"\0\0"
        memory.data[0x1000 : 0x1000 + len(encoded)] = encoded
        observer = StreamObserver.__new__(StreamObserver)
        observer.r = memory
        selected = observer.program_selection("AXCHUNK", source)
        self.assertEqual(selected["selected_row"], 1)
        self.assertTrue(selected["source_in_memory_matches"])

    def test_straight_line_commands(self) -> None:
        source = 'EXPORT\nAXCHUNK()\nBEGIN\nASPEXRT(1,0,0);\nRETURN(ASPEXRT(2,0,"0102"));\nEND;\n'
        self.assertEqual(
            source_calls(source, "AXCHUNK"),
            [("ASPEXRT", [1, 0, 0]), ("ASPEXRT", [2, 0, b"\x01\x02"])],
        )

    def test_extra_program_or_expression_is_not_authorized(self) -> None:
        candidates = [
            'ASPEXPUT(0,"01");\nDELETE("note");\nRETURN(ASPEXPUT(1,"02"));',
            'RETURN(ASPEXPUT(0,EXPR("x")));',
            'RETURN(ASPEXPUT(0,"01"));\nASPEXPUT(1,"02");',
        ]
        for body in candidates:
            with self.subTest(body=body), self.assertRaises(ValueError):
                source_calls("EXPORT AXCHUNK()\nBEGIN\n" + body + "\nEND;\n", "AXCHUNK")

    def test_unexpected_real_result_stops_carrier(self) -> None:
        # This tests only return-matching logic; it supplies no guest input.
        observer = StreamObserver.__new__(StreamObserver)
        result = 256
        gateway: Call = {
            "id": 1,
            "name": "aspex_command",
            "command_name": "ASPEXRT",
            "preserved": {"r4": True, "r13": True},
            "entry": {"wire_seq": 10},
            "return": {"wire_seq": 40},
            "result_object_hex": (b"\x01\x01\x00" + result.to_bytes(5, "little")).hex(),
        }
        management: Call = {
            "id": 2,
            "name": "ax_boot_manage",
            "entry": {"wire_seq": 20, "registers": {"r0": 2, "r1": 0}},
            "return": {"wire_seq": 30},
            "return_signed": 0,
            "management_result_hex": struct.pack("<I", result).hex(),
        }
        observer.calls = [management, gateway]
        expected: list[ExpectedCall] = [
            {"command": "ASPEXRT", "operation": 2, "offset": 0, "result": result}
        ]
        self.assertEqual(observer.completed(0, expected)[0]["result"], result)
        management["return_signed"] = -15
        with self.assertRaisesRegex(RuntimeError, "failed"):
            observer.completed(0, expected)
        # The actual SEAL failure returned a paged-out stock error object.
        # No read retry or guessed integer may turn that failure into success.
        object_hex = gateway["result_object_hex"]
        gateway["result_object_hex"] = {"unmapped": "0x3e0134: E14"}
        management["return_signed"] = -5
        management["management_result_hex"] = {"unmapped": "E14"}
        with self.assertRaisesRegex(RuntimeError, "native status -5"):
            observer.completed(0, expected)
        management["return_signed"] = 0
        with self.assertRaisesRegex(RuntimeError, "management result is unavailable"):
            observer.completed(0, expected)
        management["management_result_hex"] = struct.pack("<I", result).hex()
        with self.assertRaisesRegex(RuntimeError, "original command result object is unavailable"):
            observer.completed(0, expected)
        gateway["result_object_hex"] = object_hex
        expected[0]["result"] = 512
        with self.assertRaisesRegex(RuntimeError, "unexpected"):
            observer.completed(0, expected)


if __name__ == "__main__":
    unittest.main()
