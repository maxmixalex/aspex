"""Management plans and observed returns must agree at both ABI boundaries."""

import struct
import unittest

from aspex_manager.control import prepare_control
from emulator.contracts import Call
from emulator.program_stream import StreamObserver, source_calls


class ControlTests(unittest.TestCase):
    def test_control_source_contains_only_the_selected_operation(self) -> None:
        plan = prepare_control("app-disable", 4101)
        self.assertEqual(source_calls(plan.source, plan.name), [("ASPEXCTL", [6, 4101])])
        self.assertEqual(plan.expected_result, 4101)
        self.assertFalse(plan.variable_result)
        self.assertEqual(
            source_calls(prepare_control("runtime-remove").source, "AXSETUP"),
            [("ASPEXRT", [6, 0, 0])],
        )
        self.assertIsNone(prepare_control("runtime-status").expected_result)
        for action, app_id in [("app-disable", None), ("app-disable", True), ("sync", 1)]:
            with self.subTest(action=action, app_id=app_id), self.assertRaises(ValueError):
                prepare_control(action, app_id)
        with self.assertRaises(ValueError):
            prepare_control("sync", name="AXSETUP();DELETE")

    def test_version_query_matches_original_integer_and_rejects_error(self) -> None:
        plan = prepare_control("runtime-status")
        version = 0x20100
        observer = StreamObserver.__new__(StreamObserver)
        gateway: Call = {
            "id": 1,
            "name": "aspex_command",
            "command_name": "ASPEXRT",
            "entry": {"wire_seq": 10},
            "return": {"wire_seq": 50},
            "preserved": {"r4": True, "r13": True},
            "result_object_hex": (b"\x01\x01\x00" + version.to_bytes(5, "little")).hex(),
        }
        management: Call = {
            "id": 2,
            "name": "ax_boot_manage",
            "entry": {"wire_seq": 20, "registers": {"r0": 0, "r1": 0}},
            "return": {"wire_seq": 40},
            "return_signed": 0,
            "management_result_hex": struct.pack("<I", version).hex(),
        }
        observer.calls = [management, gateway]
        expected = [plan.expected_call]
        self.assertEqual(
            observer.completed(0, expected, variable_result=True)[0]["result"], version
        )
        gateway["result_object_hex"] = (b"\x01\x01\x00" + bytes(5)).hex()
        with self.assertRaisesRegex(RuntimeError, "unexpected"):
            observer.completed(0, expected, variable_result=True)
        management["return_signed"] = -5
        with self.assertRaisesRegex(RuntimeError, "native status -5"):
            observer.completed(0, expected, variable_result=True)
        with self.assertRaisesRegex(ValueError, "Only management"):
            observer.completed(
                0,
                [{"command": "ASPEXRT", "operation": 2, "offset": 0, "result": version}],
                variable_result=True,
            )

    def test_application_result_alone_does_not_authorize_another_operation(self) -> None:
        plan = prepare_control("app-disable", 4101)
        observer = StreamObserver.__new__(StreamObserver)
        observer.observe_control = True
        gateway: Call = {
            "id": 1,
            "name": "aspex_command",
            "command_name": "ASPEXCTL",
            "entry": {"wire_seq": 10},
            "return": {"wire_seq": 70},
            "preserved": {"r4": True, "r13": True},
            "result_object_hex": (b"\x01\x01\x00" + (4101).to_bytes(5, "little")).hex(),
        }
        operation: Call = {
            "id": 2,
            "name": "axl_control",
            "entry": {"wire_seq": 20, "registers": {"r2": 6, "r3": 4101}},
            "return": {"wire_seq": 30},
            "return_signed": 0,
            "preserved": {"r4": True, "r13": True},
        }
        finish: Call = {
            "id": 3,
            "name": "aspex_finish",
            "entry": {"wire_seq": 40},
            "return": {"wire_seq": 60},
            "status": 0,
            "result_hex": struct.pack("<II", 0, 4101).hex(),
        }
        observer.calls = [operation, finish, gateway]
        expected = [plan.expected_call]
        self.assertEqual(observer.completed(0, expected)[0]["result"], 4101)
        operation["entry"]["registers"]["r2"] = 3
        with self.assertRaisesRegex(RuntimeError, "arguments or ABI"):
            observer.completed(0, expected)
        operation["entry"]["registers"]["r2"] = 6
        operation["return_signed"] = -15
        with self.assertRaisesRegex(RuntimeError, "failure became"):
            observer.completed(0, expected)
        operation["return_signed"] = 0
        observer.calls.remove(operation)
        with self.assertRaisesRegex(RuntimeError, "unique native application"):
            observer.completed(0, expected)


if __name__ == "__main__":
    unittest.main()
