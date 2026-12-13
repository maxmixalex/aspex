"""Compare the target C converter with independently parsed Python records."""

import subprocess
import tempfile
import unittest
from pathlib import Path

from aspex_manager.protocol import AppSections
from migration.check import compile_command
from migration.typed import (
    SETTINGS_BYTES,
    migrate_app,
    migrate_program,
    migrate_settings,
    read_records,
    write_records,
)
from migration.values import EXTENDED_COMMANDS, parse_value, unbind_native_calls
from tests.test_app_transfer import native_message
from tests.test_migration import command, integer, profile, settings


class MigrationCTests(unittest.TestCase):
    temporary: tempfile.TemporaryDirectory[str]
    driver: Path

    @classmethod
    def setUpClass(cls) -> None:
        cls.temporary = tempfile.TemporaryDirectory()
        cls.driver = Path(cls.temporary.name) / "migration-test"
        subprocess.run(compile_command(cls.driver), check=True, capture_output=True)

    @classmethod
    def tearDownClass(cls) -> None:
        cls.temporary.cleanup()

    def run_c(
        self, data: bytes, kind: int = 1, fail_at: int = 0, mask: int = 15
    ) -> subprocess.CompletedProcess[bytes]:
        return subprocess.run(
            [str(self.driver), str(kind), str(fail_at), str(mask)],
            input=data,
            capture_output=True,
            check=False,
        )

    def test_upgrade_mask_preserves_runtime_descriptor_and_unbinds_nested_legacy(self) -> None:
        value = command("ASPEXRT", command("ASPEX", integer(3)), command("ASPEXPUT", integer(8)))
        selected = EXTENDED_COMMANDS - {"ASPEXRT"}
        expected, references = unbind_native_calls(value, selected)
        self.assertEqual({row.name for row in references}, {"ASPEX", "ASPEXPUT"})
        result = self.run_c(value, mask=7)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, expected)
        self.assertEqual({row.name for row in parse_value(result.stdout).references}, {"ASPEXRT"})
        self.assertEqual(self.run_c(value, mask=0).stdout, value)
        for mask in (16, 0xFFFFFFFF):
            invalid = self.run_c(value, mask=mask)
            self.assertEqual(invalid.returncode, 3)
            self.assertEqual(invalid.stdout, b"")

    def test_value_graphs_match_and_each_allocation_failure_releases_ownership(self) -> None:
        value = command("SIN", command("ASPEX", integer(7), command("ASPEXCTL", integer(4))))
        for _ in range(80):
            value = command("ASPEXRT", value, integer(1))
        expected, _ = unbind_native_calls(value)
        result = self.run_c(value)
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stdout, expected)
        # Every allocator boundary encountered during this representative graph
        # must either succeed or cleanly unwind without emitting a partial file.
        for fail_at in range(1, 500):
            result = self.run_c(value, fail_at=fail_at)
            if result.returncode == 0:
                self.assertEqual(result.stdout, expected)
                break
            self.assertEqual(result.returncode, 4, result.stderr)
            self.assertEqual(result.stdout, b"")
        else:
            self.fail("Allocation fault sweep did not reach the end of conversion")

    def test_truncated_and_overflowing_values_never_emit_a_replacement(self) -> None:
        value = command("ASPEX", integer(42))
        for count in range(len(value)):
            with self.subTest(count=count):
                result = self.run_c(value[:count])
                self.assertEqual(result.returncode, 3)
                self.assertEqual(result.stdout, b"")
        for malformed in (
            value + b"x",
            b"\x04\x10\0\0" + bytes(4) + b"\xff" * 8,
            b"\x08\1\0\0" + bytes(4) + b"\1\0\0\0\0\xd8\0\0",
        ):
            self.assertEqual(self.run_c(malformed).returncode, 3)

    def test_typed_program_history_and_app_match_host_plan(self) -> None:
        program = write_records(
            [bytes(12), command("ASPEX", integer(7)), "RETURN ASPEX(7,0,0);\0".encode("utf-16le")]
        )
        state = settings(("Tally",), (command("ASPEXPUT", integer(0), integer(12)),))
        app = AppSections.parse(native_message()).body
        fixtures = (
            (2, program, migrate_program(program).data),
            (3, state, migrate_settings(state, profile().configuration_tag).data),
            (4, app, migrate_app("Tally", app, profile().function_template).data),
        )
        for kind, data, expected in fixtures:
            with self.subTest(kind=kind):
                result = self.run_c(data, kind)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout, expected)
                for fail_at in range(1, 100):
                    result = self.run_c(data, kind, fail_at)
                    if result.returncode == 0:
                        self.assertEqual(result.stdout, expected)
                        break
                    self.assertEqual(result.returncode, 4)
                    self.assertEqual(result.stdout, b"")
                else:
                    self.fail("Typed-file allocation sweep did not complete")

    def test_exact_original_home_view_marker_matches_host(self) -> None:
        state = settings()
        records = read_records(state, SETTINGS_BYTES)
        marker = b"\xff" * 4 + bytes(16)
        records[0] = marker
        captured = state[:SETTINGS_BYTES] + write_records(records)
        result = self.run_c(captured, 3)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, migrate_settings(captured, b"\x3c\0\0\0").data)
        for bad in (marker[:-1], marker + b"\0", marker[:-1] + b"\1"):
            records[0] = bad
            result = self.run_c(state[:SETTINGS_BYTES] + write_records(records), 3)
            self.assertEqual(result.returncode, 3)
            self.assertEqual(result.stdout, b"")


if __name__ == "__main__":
    unittest.main()
