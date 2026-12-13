"""Offline converter inputs retain raw names and reject changed host files."""

import hashlib
import tempfile
import unittest
from pathlib import Path
from typing import Any

from finalizer.plan_capture import captured_files
from tests.test_finalizer_capture import identity


class PlanCapture(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.run_root = Path(self.temp.name)
        (self.run_root / "content-capture").mkdir()

    def row(self, number: int, name: str, data: bytes) -> dict[str, Any]:
        path = f"{number:06d}.dat"
        (self.run_root / "content-capture" / path).write_bytes(data)
        selected = identity(len(data))
        selected["ordinal"] = number
        selected["name"] = {
            "kind": "opaque-utf16-sfn-open-only",
            "name_utf16_hex": name.encode("utf-16le", "surrogatepass").hex(),
        }
        return {
            "identity": selected,
            "path": path,
            "bytes": len(data),
            "sha256": hashlib.sha256(data).hexdigest(),
        }

    def test_opaque_name_and_surrogate_units_are_not_normalized(self) -> None:
        name = "Object\ud800\uffff.hpappprgm"
        row = self.row(1, name, b"saved source")
        files = captured_files(self.run_root, {"files": [row]})
        self.assertEqual(files[0].name_utf16, name.encode("utf-16le", "surrogatepass"))
        self.assertEqual(files[0].data, b"saved source")

    def test_changed_content_and_host_path_cannot_become_plan_input(self) -> None:
        row = self.row(1, "Name.bin", b"abc")
        (self.run_root / "content-capture/000001.dat").write_bytes(b"abX")
        with self.assertRaisesRegex(ValueError, "changed"):
            captured_files(self.run_root, {"files": [row]})
        row["path"] = "../other.dat"
        with self.assertRaisesRegex(ValueError, "ordinal"):
            captured_files(self.run_root, {"files": [row]})

    def test_unresolved_or_case_ambiguous_names_stay_blocked(self) -> None:
        first = self.row(1, "Name.bin", b"a")
        second = self.row(2, "NAME.BIN", b"b")
        with self.assertRaisesRegex(ValueError, "case-ambiguous"):
            captured_files(self.run_root, {"files": [first, second]})
        first["identity"]["name"]["kind"] = "unresolved-raw-lfn"
        with self.assertRaisesRegex(ValueError, "preserved raw name"):
            captured_files(self.run_root, {"files": [first]})


if __name__ == "__main__":
    unittest.main()
