"""Bounded original-object parsing; these fixtures do not execute a calculator."""

import struct
import unittest

from emulator.usb_transport import HidHost, app_sections, validate_app_name


def app_message(body: bytes, note: bytes, program: bytes, name: str = "GraphPad") -> bytes:
    encoded_name = name.encode("utf-16le")
    sections = b"".join(struct.pack(">I", len(value)) + value for value in (body, note, program))
    payload = bytes((2, len(encoded_name), 0, 0x3C)) + encoded_name + sections
    return b"\xf7\x01" + struct.pack(">I", len(payload)) + payload


def input_reports(message: bytes) -> list[bytes]:
    reports = [b"\x01" + b"\xff" * 63]
    for index, offset in enumerate(range(0, len(message), 62)):
        sequence = 0xFF if index == 0 else 1 + (index - 1) % 254
        reports.append(bytes((1, sequence)) + message[offset : offset + 62].ljust(62, b"\xff"))
    reports.append(b"\x01\xff\x00" + b"\xff" * 61)
    return reports


class ObjectHost(HidHost):
    """Only the complete-message transport exists in this fixture."""

    def __init__(self, response: list[bytes]) -> None:
        self.response = response
        self.requests: list[bytes] = []

    def send_message(self, data: bytes) -> list[bytes]:
        self.requests.append(data)
        return self.response


class AppTransferTests(unittest.TestCase):
    def test_full_app_sections_and_utf16_names(self) -> None:
        expected = (
            bytes(range(256)) * 70,
            b"note\0bytes",
            "EXPORT A()\nBEGIN\nEND;".encode("utf-16le"),
        )
        message = app_message(*expected)
        host = ObjectHost(input_reports(message))
        self.assertEqual(host.get_app("GraphPad"), message)
        self.assertEqual(app_sections(message), expected)
        self.assertEqual(
            host.requests,
            [bytes.fromhex("f801000000140210000047007200610070006800500061006400")],
        )
        self.assertEqual(app_sections(app_message(b"a", b"", b"", "图形")), (b"a", b"", b""))

    def test_truncation_extents_and_extra_data_are_rejected(self) -> None:
        message = app_message(b"body", b"note", b"A\0")
        malformed = [message[:n] for n in range(len(message))]
        name_end = 10 + message[7]
        # Keep the outer count consistent while corrupting an inner extent.
        for offset in (name_end, name_end + 8, name_end + 16):
            value = bytearray(message)
            struct.pack_into(">I", value, offset, 0xFFFFFFFF)
            malformed.append(bytes(value))
        trailing = bytearray(message + b"\0")
        struct.pack_into(">I", trailing, 2, len(trailing) - 6)
        malformed.append(bytes(trailing))
        malformed.extend((app_message(b"", b"", b"A"), app_message(b"", b"", b"\x00\xd8")))
        for candidate in malformed:
            with self.subTest(length=len(candidate)), self.assertRaises(ValueError):
                app_sections(candidate)

    def test_unknown_name_is_never_silently_accepted(self) -> None:
        message = app_message(b"body", b"", b"", name="Other")
        with self.assertRaisesRegex(RuntimeError, "different object"):
            ObjectHost(input_reports(message)).get_app("GraphPad")
        value = bytearray(app_message(b"body", b"", b""))
        value[6] = 6
        with self.assertRaisesRegex(RuntimeError, "different object"):
            ObjectHost(input_reports(bytes(value))).get_app("GraphPad")

    def test_missing_and_reordered_reports_are_rejected(self) -> None:
        response = input_reports(app_message(b"body" * 100, b"", b""))
        with self.assertRaisesRegex(RuntimeError, "continuation"):
            ObjectHost(response[:2] + response[3:]).get_app("GraphPad")
        with self.assertRaisesRegex(RuntimeError, "no complete"):
            ObjectHost(response[:2] + response[-1:]).get_app("GraphPad")

    def test_app_name_bound_counts_utf16_units(self) -> None:
        for name in ("", "a\0b", "a" * 32, "😀" * 16):
            with self.subTest(name=name), self.assertRaises(ValueError):
                validate_app_name(name)
        validate_app_name("a" * 31)
        validate_app_name("😀" * 15 + "a")


if __name__ == "__main__":
    unittest.main()
