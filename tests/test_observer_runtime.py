"""Bind observed Core symbols to fully checked monolithic or paired packages."""

from __future__ import annotations

import hashlib
import json
import struct
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from catalog.tools.observe_catalog import CatalogObserver, load_runtime
from emulator.contracts import ObserverRSP
from tests.test_axrt import package


class ObservedRuntime(unittest.TestCase):
    def test_catalog_selection_uses_the_exact_revision_and_complete_order(self) -> None:
        manager, surface, widget, array, order = (0x10000, 0x20000, 0x30000, 0x40000, 0x50000)
        apps = [0x60000 + 128 * i for i in range(16)]
        words = {
            0x91A4: manager,
            0x91A8: surface,
            manager + 0x370: 16,
            manager + 0x374: 1,
            manager + 0x1C: array,
            manager + 0x178: order,
            manager + 0x18: apps[0],
            manager + 0x10: 0,
            surface + 0x5C: widget,
            widget + 0x64: 15,
        }
        for index, address in enumerate(apps):
            words[array + index * 4] = words[order + index * 4] = address
        payloads = {}
        for index, address in enumerate(apps):
            data = bytearray(108)
            name = ("Aspex" if index == 15 else f"Stock {index}").encode("utf-16le")
            data[: len(name)] = name
            struct.pack_into("<I", data, 72, index)
            payloads[address] = bytes(data)
        reader = Mock(spec=ObserverRSP)
        reader.word.side_effect = words.__getitem__
        reader.read.side_effect = lambda address, count: payloads[address][:count]
        for revision, provider in ((17818, 0x14130B), (19148, 0x14132B)):
            words[widget + 0xC0] = provider
            with self.subTest(revision=revision):
                result = CatalogObserver.read_catalog(reader, include_ui=True, revision=revision)
                self.assertTrue(result["ui"]["is_apps_catalog"])
                self.assertEqual(result["ui"]["selected_name"], "Aspex")
                self.assertEqual(result["ui"]["row_addresses"], apps)
                other = 19148 if revision == 17818 else 17818
                self.assertFalse(
                    CatalogObserver.read_catalog(reader, include_ui=True, revision=other)["ui"][
                        "is_apps_catalog"
                    ]
                )
        words[order + 15 * 4] = apps[14]
        with self.assertRaisesRegex(RuntimeError, "complete object permutation"):
            CatalogObserver.read_catalog(reader, include_ui=True)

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
