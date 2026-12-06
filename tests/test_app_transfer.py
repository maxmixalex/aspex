"""Native workspace transport preflight; actual F7/F8 acceptance is separate."""

import struct
import unittest

from aspex_manager.app_transfer import NativeWorkspace, WorkspaceBlob, prepare_restore
from aspex_manager.protocol import ProtocolError
from runtime.tools.axf import encode_metadata


def workspace_tlv(name: bytes, data: bytes) -> bytes:
    payload = struct.pack("<III", 0x31465357, len(name), len(data)) + name + data
    return struct.pack("<HHI", 0xA501, 0, len(payload)) + payload + b"\0" * (-len(payload) % 4)


def native_message(
    private: bytes = b"", *, name: str = "Tally", kind: int = 15, padding: int = 0
) -> bytes:
    metadata = encode_metadata({"name": "Tally", "description": "Count things"}) + private
    catalog = struct.pack("<8I", 0x41435841, 1, 32 + len(metadata), 9, 0x10000, 1, 1, len(metadata))
    body = (
        struct.pack("<7I", kind, 1, 0, 0, 4, 0, len(catalog) + len(metadata)) + catalog + metadata
    )
    sections = (
        body,
        "My count\n".encode("utf-16le"),
        "EXPORT OPEN() BEGIN END;".encode("utf-16le"),
    )
    encoded_name = name.encode("utf-16le")
    payload = bytes((2, len(encoded_name), 0, padding)) + encoded_name
    payload += b"".join(struct.pack(">I", len(section)) + section for section in sections)
    return b"\xf7\x01" + struct.pack(">I", len(payload)) + payload


class AppRestoreTests(unittest.TestCase):
    def test_rename_preserves_app_body_note_program_and_independent_private_data(self) -> None:
        message = native_message(workspace_tlv(b"count", struct.pack("<I", 42)), padding=72)
        plan = prepare_restore(
            message,
            name="Tally Copy",
            existing_names=("Tally", "&Function"),
            available_app_ids=(9,),
        )
        self.assertEqual(plan.target.item.name, "Tally Copy")
        self.assertEqual(plan.target.sections, plan.source.sections)
        self.assertEqual(plan.target.workspace_blobs, (WorkspaceBlob(b"count", b"*\0\0\0"),))
        self.assertEqual(plan.target.item.message[9], 0)
        self.assertEqual(plan.source.item.message, message)

    def test_original_name_aliases_prevent_overwriting_stock_or_user_workspaces(self) -> None:
        for target, existing in (("Function", "&Function"), ("Tally_Copy", "Tally Copy")):
            with self.subTest(target=target), self.assertRaisesRegex(ValueError, "existing"):
                prepare_restore(
                    native_message(),
                    name=target,
                    existing_names=(existing,),
                    available_app_ids=(9,),
                )
        with self.assertRaisesRegex(ValueError, "matching native application"):
            prepare_restore(
                native_message(), name="Copy", existing_names=(), available_app_ids=(5,)
            )

    def test_new_name_uses_utf16_units_and_cannot_be_a_path(self) -> None:
        for target in ("", "../Tally", "&Function", "Tally.", "a" * 32, "😀" * 16):
            with self.subTest(target=target), self.assertRaises(ValueError):
                prepare_restore(
                    native_message(), name=target, existing_names=(), available_app_ids=(9,)
                )
        plan = prepare_restore(
            native_message(), name="😀" * 15 + "A", existing_names=(), available_app_ids=(9,)
        )
        self.assertEqual(plan.target.item.message[7], 62)

    def test_truncated_body_and_other_original_classes_are_rejected(self) -> None:
        message = native_message()
        for count in range(len(message)):
            with self.subTest(count=count), self.assertRaises((ValueError, ProtocolError)):
                NativeWorkspace.parse(message[:count])
        with self.assertRaisesRegex(ProtocolError, "class-15"):
            NativeWorkspace.parse(native_message(kind=0))
        changed = bytearray(message)
        body_start = 10 + changed[7] + 4
        struct.pack_into("<I", changed, body_start + 24, 0xFFFFFFFF)
        with self.assertRaisesRegex(ProtocolError, "class-15"):
            NativeWorkspace.parse(bytes(changed))

    def test_workspace_lengths_duplicates_and_padding_are_checked(self) -> None:
        good = workspace_tlv(b"count", b"42")
        malformed = [good + good, workspace_tlv(b"", b"42"), workspace_tlv(b"a\0b", b"42")]
        for offset in (8, 12, 16):
            changed = bytearray(good)
            struct.pack_into("<I", changed, offset, 0xFFFFFFFF)
            malformed.append(bytes(changed))
        changed = bytearray(good)
        changed[-1] = 1
        malformed.append(bytes(changed))
        for private in malformed:
            with self.subTest(private=private.hex()), self.assertRaises(ProtocolError):
                NativeWorkspace.parse(native_message(private))

    def test_unknown_optional_metadata_and_byte_names_are_preserved(self) -> None:
        unknown = struct.pack("<HHI", 1234, 0, 4) + b"data"
        private = workspace_tlv(b"\xff", b"opaque\0data")
        parsed = NativeWorkspace.parse(native_message(unknown + private))
        self.assertEqual(parsed.workspace_blobs, (WorkspaceBlob(b"\xff", b"opaque\0data"),))
        self.assertIn(unknown, parsed.sections.body)


if __name__ == "__main__":
    unittest.main()
