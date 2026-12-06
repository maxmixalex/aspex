"""Authorize one ordinary driver RUN only after every bounded helper is verified."""

from __future__ import annotations

import hashlib
import json
import re
import struct
import tempfile
import unittest
import zlib
from copy import deepcopy
from pathlib import Path
from typing import TypedDict

from apps.tools.make_installer import (
    DriverSource,
    SourcePart,
    make_chain_driver,
    make_chain_sources,
)
from emulator.contracts import ChainDriver, StreamPackage, StreamPart
from emulator.program_stream import driver_calls, validate_chain, validate_stream
from runtime.tools import axf
from tools import axrt


class FixtureManifest(TypedDict):
    schema: str
    program_name: str
    part_bytes: int
    packages: list[StreamPackage]
    parts: list[StreamPart]
    driver: ChainDriver


def runtime_package() -> bytes:
    image = bytes.fromhex("1eff2fe1") * 768
    size = axrt.HEADER.size + len(image)
    blob = bytearray(
        axrt.HEADER.pack(
            axrt.MAGIC, 1, 64, 19148, 0x20100, len(image), 0, 0, 0, size, 0, 0, 0, 0, 0, 0
        )
        + image
    )
    struct.pack_into("<I", blob, 40, zlib.crc32(blob))
    return bytes(blob)


def application_package() -> bytes:
    image = bytes.fromhex("1eff2fe1") * 576
    fields = [
        axf.ARCH,
        axf.ABI,
        axf.PLATFORM,
        axf.CORE,
        7,
        0x10000,
        0,
        len(image),
        len(image),
        0,
        0,
        0,
        0,
        0,
        8,
        0,
        axf.align8(len(image)) + 8,
        1,
        0,
    ]
    blob = bytearray(
        axf.HEADER.pack(axf.MAGIC, 1, 128, *fields, b"chain-test\0".ljust(32, b"\0"), bytes(8))
        + image
    )
    struct.pack_into("<I", blob, 84, axf.checksum(blob))
    return bytes(blob)


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class ProgramChainTests(unittest.TestCase):
    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        self.runtime = runtime_package()
        self.application = application_package()
        runtime = make_chain_sources(self.runtime, "AXSETUP", runtime=True)
        application = make_chain_sources(
            self.application, "AXSETUP", first_helper=1 + len(runtime["parts"])
        )
        self.parts = runtime["parts"] + application["parts"]
        self.driver = make_chain_driver("AXSETUP", self.parts)
        self.manifest = self.make_manifest(self.parts, self.driver)
        self.path = self.directory / "setup.chain.json"
        self.save_manifest()

    def make_manifest(self, parts: list[SourcePart], driver: DriverSource) -> FixtureManifest:
        rendered: list[StreamPart] = []
        for row in parts:
            filename = row["name"] + ".ppl"
            text = row["text"]
            (self.directory / filename).write_text(text)
            rendered.append(
                {
                    "name": row["name"],
                    "index": row["index"],
                    "count": row["count"],
                    "package_sha256": row["package_sha256"],
                    "expected_result": row["expected_result"],
                    "expected_calls": row["expected_calls"],
                    "source": filename,
                    "source_sha256": digest(text.encode()),
                    "source_utf16_bytes": len(text.encode("utf-16le")),
                }
            )
        text = driver["text"]
        (self.directory / "AXSETUP.ppl").write_text(text)
        return {
            "schema": "aspex.program-chain.v1",
            "program_name": "AXSETUP",
            "part_bytes": 2048,
            "packages": [
                {
                    "kind": "AXRT",
                    "sha256": digest(self.runtime),
                    "file_bytes": len(self.runtime),
                    "app_id": None,
                    "version": 0x20100,
                },
                {
                    "kind": "AXF",
                    "sha256": digest(self.application),
                    "file_bytes": len(self.application),
                    "app_id": 7,
                    "version": 0x10000,
                },
            ],
            "parts": rendered,
            "driver": {
                "name": driver["name"],
                "helpers": driver["helpers"],
                "expected_calls": driver["expected_calls"],
                "expected_result": driver["expected_result"],
                "source": "AXSETUP.ppl",
                "source_sha256": digest(text.encode()),
                "source_utf16_bytes": len(text.encode("utf-16le")),
            },
        }

    def save_manifest(self) -> None:
        self.path.write_text(json.dumps(self.manifest))

    def replace_driver(self, text: str) -> None:
        row = self.manifest["driver"]
        (self.directory / row["source"]).write_text(text)
        row["source_sha256"] = digest(text.encode())
        row["source_utf16_bytes"] = len(text.encode("utf-16le"))
        self.save_manifest()

    def test_complete_runtime_and_application_roundtrip_with_one_ordered_driver(self) -> None:
        verified = validate_chain(self.path)
        self.assertEqual(len(verified["parts"]), 4)
        self.assertEqual(verified["driver"]["helpers"], [part["name"] for part in self.parts])
        self.assertEqual(driver_calls(self.driver["text"], "AXSETUP"), self.driver["helpers"])
        self.assertEqual(verified["driver"]["expected_result"], 7)
        self.assertEqual(
            verified["driver"]["expected_calls"],
            [call for part in self.parts for call in part["expected_calls"]],
        )
        decoded = b"".join(
            bytes.fromhex(value)
            for part in self.parts
            for value in re.findall(r'"([0-9A-F]+)"', part["text"])
        )
        self.assertEqual(decoded, self.runtime + self.application)
        self.assertTrue(all(part["source_utf16_bytes"] < 9000 for part in verified["parts"]))
        with self.assertRaises(ValueError):
            validate_stream(self.path)

    def test_driver_rejects_added_expressions_missing_helpers_and_changed_order(self) -> None:
        original = self.driver["text"]
        first, second = self.driver["helpers"][:2]
        variants = (
            original.replace("BEGIN\n", "BEGIN\n1+2;\n"),
            original.replace("BEGIN\n", "BEGIN\nASPEXCTL(3,7);\n"),
            original.replace(first + "();\n", ""),
            original.replace(first + "();\n", second + "();\n"),
            original.replace(first + "();\n" + second + "();", second + "();\n" + first + "();"),
            original + "EXPORT EVIL() BEGIN RETURN(1); END;\n",
            original.replace("RETURN(", "(", 1),
        )
        for text in variants:
            with self.subTest(source=text):
                self.replace_driver(text)
                with self.assertRaises(ValueError):
                    validate_chain(self.path)

    def test_duplicate_names_driver_collision_and_reordered_parts_fail(self) -> None:
        parts = self.manifest["parts"]
        original = parts[1]["name"]
        parts[1]["name"] = parts[0]["name"]
        self.save_manifest()
        with self.assertRaises(ValueError):
            validate_chain(self.path)
        parts[1]["name"] = original
        self.manifest["program_name"] = parts[0]["name"]
        self.save_manifest()
        with self.assertRaises(ValueError):
            validate_chain(self.path)
        self.manifest["program_name"] = "AXSETUP"
        parts[0], parts[1] = parts[1], parts[0]
        self.save_manifest()
        with self.assertRaises(ValueError):
            validate_chain(self.path)

    def test_helper_source_is_checked_even_when_hash_metadata_is_updated(self) -> None:
        part = self.manifest["parts"][0]
        source = self.parts[0]["text"].replace("ASPEXRT(1,0,0)", "ASPEXRT(5,0,0)")
        (self.directory / part["source"]).write_text(source)
        part["source_sha256"] = digest(source.encode())
        part["source_utf16_bytes"] = len(source.encode("utf-16le"))
        self.save_manifest()
        with self.assertRaises(ValueError):
            validate_chain(self.path)

    def test_declared_expected_values_cannot_authorize_different_execution(self) -> None:
        self.manifest["driver"]["expected_calls"] = []
        self.save_manifest()
        with self.assertRaises(ValueError):
            validate_chain(self.path)
        self.manifest["driver"]["expected_calls"] = deepcopy(self.driver["expected_calls"])
        # bool compares equal to 1 in Python, but is not valid result metadata.
        self.manifest["driver"]["expected_calls"][0]["result"] = True
        self.save_manifest()
        with self.assertRaises(ValueError):
            validate_chain(self.path)

    def test_declared_budget_and_export_names_are_enforced(self) -> None:
        self.manifest["part_bytes"] = 256
        self.save_manifest()
        with self.assertRaises(ValueError):
            validate_chain(self.path)
        self.manifest["part_bytes"] = 2048
        self.manifest["parts"][0]["name"] = "DIFFNAME"
        self.save_manifest()
        with self.assertRaises(ValueError):
            validate_chain(self.path)

    def test_source_hashes_and_order_metadata_are_mandatory(self) -> None:
        self.manifest["driver"]["helpers"].reverse()
        self.save_manifest()
        with self.assertRaises(ValueError):
            validate_chain(self.path)
        self.manifest["driver"]["helpers"].reverse()
        (self.directory / self.manifest["parts"][0]["source"]).write_text("changed")
        with self.assertRaises(ValueError):
            validate_chain(self.path)

    def test_generator_rejects_colliding_or_unrepresentable_names(self) -> None:
        with self.assertRaises(ValueError):
            make_chain_driver(self.parts[0]["name"], self.parts)
        with self.assertRaises(ValueError):
            make_chain_driver("AXSETUP", [self.parts[0], self.parts[0]])
        with self.assertRaises(ValueError):
            make_chain_sources(self.runtime, "AXSETUP", True, first_helper=99999)
        with self.assertRaises(ValueError):
            make_chain_sources(self.runtime, "ASPEXRT", True)
        with self.assertRaises(ValueError):
            make_chain_sources(self.runtime, "AXSETUP", True, helper_prefix="TOOLONG")


if __name__ == "__main__":
    unittest.main()
