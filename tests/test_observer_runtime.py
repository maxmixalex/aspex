"""Bind observed Core symbols to fully checked monolithic or paired packages."""

from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from catalog.tools.observe_catalog import load_runtime
from tests.test_axrt import package


class ObservedRuntime(unittest.TestCase):
    def test_pair_and_monolith_bind_to_exact_receipt(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            build = Path(temporary)
            binary = build / "aspex-runtime.axrt"
            (build / "symbols.txt").write_text("00000000 T ax_runtime_dispatch\n")
            for paired in (False, True):
                with self.subTest(paired=paired):
                    data = package(shell=package() if paired else None)
                    binary.write_bytes(data)
                    digest = hashlib.sha256(data).hexdigest()
                    (build / "build.json").write_text(json.dumps({"sha256": digest}))
                    loaded = load_runtime(binary, build)
                    self.assertEqual(loaded["sha256"], digest)
                    self.assertEqual(loaded["header"][1], 2 if paired else 1)
                    self.assertEqual(loaded["symbols"]["ax_runtime_dispatch"], 0)
                    data[-1] ^= 1
                    binary.write_bytes(data)
                    # Even a matching receipt must not authorize corrupt code.
                    (build / "build.json").write_text(
                        json.dumps({"sha256": hashlib.sha256(data).hexdigest()})
                    )
                    with self.assertRaises(ValueError):
                        load_runtime(binary, build)


if __name__ == "__main__":
    unittest.main()
