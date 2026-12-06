"""The physical RUN experiment never sends an event before all gates pass."""

import unittest

from aspex_manager.protocol import ProtocolError, StockClient, program_message
from tools.windows.usb_probe import (
    ARITHMETIC_SOURCE,
    EC_F6,
    REV17818_IDENTITY,
    collect_probe,
    run_existing_arithmetic,
)

ACK = b"\x01" + b"\xff" * 63
DONE = b"\x01\xff\x00" + b"\xff" * 61


def reply(message: bytes) -> list[bytes]:
    result = [ACK]
    for index, offset in enumerate(range(0, len(message), 62)):
        sequence = 0xFF if index == 0 else 1 + (index - 1) % 254
        result.append(bytes((1, sequence)) + message[offset : offset + 62].ljust(62, b"\xff"))
    return [*result, DONE]


def directory_reply(message: bytes) -> list[bytes]:
    # Original F9 sends ten initialized message bytes, then stale report
    # padding. The directory marker is separate from USB command completion.
    end = bytes.fromhex("01fff9000000000000000000") + b"\x41\0" * 26
    return [*reply(message)[:-1], end, DONE]


class ProbeTransport:
    def __init__(self, response: list[bytes]) -> None:
        self.response = response.copy()
        self.sent: list[bytes] = []

    def send_report(self, data: bytes) -> None:
        self.sent.append(data)

    def read_report(self, timeout: float = 4) -> bytes:
        return self.response.pop(0)

    def close(self) -> None:
        pass


def arithmetic_transport(
    source: str = ARITHMETIC_SOURCE, identity: bytes = REV17818_IDENTITY
) -> ProbeTransport:
    return ProbeTransport(
        reply(identity)
        + directory_reply(program_message("ASPEX5", ""))
        + reply(program_message("ASPEX5", source))
        + [ACK, DONE]
    )


class PhysicalProbeTests(unittest.TestCase):
    def test_exact_source_identity_and_selection_allow_only_one_ec_key(self) -> None:
        transport = arithmetic_transport()
        report: dict[str, object] = {}
        run_existing_arithmetic(StockClient(transport), report, lambda _: "ASPEX5")
        self.assertEqual([value[2] for value in transport.sent], [0xFA, 0xF9, 0xF8, 0xEC])
        self.assertEqual(transport.sent[-1], b"\x01\0" + EC_F6.ljust(62, b"\0"))
        self.assertEqual(report["usb_command_completed"], True)
        self.assertEqual(report["arithmetic_result_verified"], False)
        self.assertEqual(report["expected_lcd_text"], "ASPEX5 5")
        self.assertEqual(transport.response, [])

    def test_other_firmware_identity_never_reaches_directory_or_key(self) -> None:
        transport = arithmetic_transport(identity=bytes.fromhex("fa0100000000"))
        with self.assertRaisesRegex(ProtocolError, "exact observed Rev 17818"):
            run_existing_arithmetic(StockClient(transport), {}, lambda _: "ASPEX5")
        self.assertEqual([value[2] for value in transport.sent], [0xFA])

    def test_changed_source_never_prompts_or_runs(self) -> None:
        transport = arithmetic_transport(source=ARITHMETIC_SOURCE.replace("2+3", "2+4"))

        def confirm(prompt: str) -> str:
            self.fail("A changed source must be rejected before user confirmation")

        with self.assertRaisesRegex(ProtocolError, "exact harmless"):
            run_existing_arithmetic(StockClient(transport), {}, confirm)
        self.assertEqual([value[2] for value in transport.sent], [0xFA, 0xF9, 0xF8])

    def test_cancelled_selection_never_sends_key(self) -> None:
        transport = arithmetic_transport()
        report: dict[str, object] = {}
        with self.assertRaisesRegex(RuntimeError, "not confirmed"):
            run_existing_arithmetic(StockClient(transport), report, lambda _: "")
        self.assertFalse(report["execution_requested"])
        self.assertEqual([value[2] for value in transport.sent], [0xFA, 0xF9, 0xF8])

    def test_unexpected_event_response_is_not_replayed_or_reported_successful(self) -> None:
        transport = arithmetic_transport()
        transport.response[-2:] = reply(program_message("ASPEX5", ""))
        report: dict[str, object] = {}
        with self.assertRaisesRegex(ProtocolError, "Unexpected EC response"):
            run_existing_arithmetic(StockClient(transport), report, lambda _: "ASPEX5")
        self.assertTrue(report["execution_requested"])
        self.assertFalse(report["usb_command_completed"])
        self.assertEqual([value[2] for value in transport.sent].count(0xEC), 1)

    def test_read_only_probe_never_reads_source_or_posts_event(self) -> None:
        transport = ProbeTransport(
            reply(REV17818_IDENTITY) + directory_reply(program_message("ASPEX5", ""))
        )
        report: dict[str, object] = {}
        collect_probe(StockClient(transport), report)
        self.assertEqual([value[2] for value in transport.sent], [0xFA, 0xF9])
        self.assertEqual(report["object_count"], 1)
        self.assertFalse(report["complete_calculator_backup"])


if __name__ == "__main__":
    unittest.main()
