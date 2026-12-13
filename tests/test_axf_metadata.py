"""Package metadata cannot impersonate Runtime-owned Catalog workspace data."""

from __future__ import annotations

import unittest

from runtime.tools.axf import (
    PACKAGE_TAG,
    TLV,
    WORKSPACE_TAG,
    FormatError,
    decode_metadata,
    encode_metadata,
)


class ApplicationMetadata(unittest.TestCase):
    def test_private_workspace_record_is_rejected(self) -> None:
        title = encode_metadata({"name": "Example"})
        private = TLV.pack(WORKSPACE_TAG, 0, 8) + bytes(8)
        with self.assertRaisesRegex(FormatError, "reserved for the Catalog"):
            decode_metadata(title + private)

    def test_catalog_distribution_record_is_rejected(self) -> None:
        title = encode_metadata({"name": "Example"})
        private = TLV.pack(PACKAGE_TAG, 0, 8) + bytes(8)
        with self.assertRaisesRegex(FormatError, "reserved for the Catalog"):
            decode_metadata(title + private)

    def test_optional_unknown_record_remains_forward_compatible(self) -> None:
        title = encode_metadata({"name": "Example"})
        extension = TLV.pack(0xA503, 0, 4) + b"next"
        self.assertEqual(decode_metadata(title + extension), {1: "Example"})


if __name__ == "__main__":
    unittest.main()
