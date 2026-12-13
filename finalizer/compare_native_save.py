"""Separate semantic comparison after exact native Catalog removal and SAVE.

The ordinary byte comparator is unchanged. This report permits only parsed
type-6/+8 and type-8/+12 child-pointer words to be reconstructed by the pinned
original serializer. It compares every other byte, including callee/descriptor
words, and carries both captures' independently verified physical identities.
It does not grant removal authority or establish a pure-stock cold boot.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import struct
from pathlib import Path
from typing import Any

from finalizer import compare_capture
from finalizer.plan_capture import captured_files
from firmware.sb_gate import inspect
from migration.plan import StockProfile, make_plan
from migration.snapshot import FileRecord
from migration.typed import SETTINGS_BYTES, read_records
from migration.values import parse_value
from tools.model_checkpoint import digest
from tools.run_resources import atomic_json

SOURCE_SPANS = (
    (0x136AAA, 0x136B28, "27eba5c58e0ba8366d5881b2795a0770515a4a0c76580dd2a7efcd1ff6d003c2"),
    (0x136B28, 0x136B8E, "21a464e4af61563d9b95d602453bd6fe0b00807fdc26161e82b8836069e512af"),
    (0x136B8E, 0x136BF2, "481a985a86045991f71b3b10ea06ee947ab6d70924fb8279cd972f46e19fa18b"),
    (0x136E7E, 0x136EAE, "3b2c3df0208097916424d4ce680fe7421589222ec384ea437bf3b44449d9c6ba"),
    (0x136ECC, 0x136F2A, "227380c03ac787fb12e8f471889646605e5ef9c29f1120f7d07068256a5769d7"),
)


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def value_record(expected: bytes, actual: bytes, file_offset: int) -> dict[str, Any]:
    """Compare complete bounded trees, skipping only their parsed child slots."""
    require(len(expected) == len(actual), "Serialized value length changed")
    left, right = parse_value(expected), parse_value(actual)
    require(
        left.nodes == right.nodes, "Serialized value type, nesting or command structure changed"
    )
    cursor = 0
    rows = []
    changes = 0
    changed_bytes = 0
    for node in left.nodes:
        # All other classes remain byte-exact, even when their readers also
        # reconstruct pointers. Type-8 callee/descriptor words are not skipped.
        first = 8 if node.kind == 6 else 12 if node.kind == 8 else None
        fields = []
        if first is not None:
            child_count = len(node.children) - int(node.has_callee)
            require(
                node.header_end == node.start + first + 4 * child_count,
                "Child-pointer extent differs from the complete parsed tree",
            )
            for offset in range(node.start + first, node.header_end, 4):
                require(cursor <= offset, "Overlapping parsed child-pointer fields")
                require(
                    expected[cursor:offset] == actual[cursor:offset],
                    "Non-child-pointer value bytes changed",
                )
                old = int.from_bytes(expected[offset : offset + 4], "little")
                new = int.from_bytes(actual[offset : offset + 4], "little")
                require(bool(old) == bool(new), "Child-pointer null presence changed")
                if old != new:
                    fields.append(
                        {
                            "record_offset": offset,
                            "file_offset": file_offset + offset,
                            "expected": old,
                            "actual": new,
                            "nonzero_presence_preserved": True,
                        }
                    )
                    changes += 1
                    changed_bytes += sum(
                        a != b
                        for a, b in zip(
                            expected[offset : offset + 4], actual[offset : offset + 4], strict=True
                        )
                    )
                cursor = offset + 4
        rows.append(
            {
                "kind": node.kind,
                "record_offset": node.start,
                "file_offset": file_offset + node.start,
                "header_end": node.header_end,
                "end": node.end,
                "child_count": len(node.children),
                "changed_child_pointers": fields,
            }
        )
    require(expected[cursor:] == actual[cursor:], "Non-child-pointer value bytes changed")
    return {"nodes": rows, "changed_child_pointer_words": changes, "changed_bytes": changed_bytes}


def settings_comparison(expected: bytes, actual: bytes) -> dict[str, Any]:
    """Explain a SAVE representation change without accepting arbitrary settings."""
    result: dict[str, Any] = {
        "verified": False,
        "error": None,
        "expected_sha256": hashlib.sha256(expected).hexdigest(),
        "actual_sha256": hashlib.sha256(actual).hexdigest(),
        "records": [],
    }
    try:
        require(
            len(expected) == len(actual) and len(expected) >= SETTINGS_BYTES,
            "Settings length changed outside the typed-removal plan",
        )
        require(
            expected[:SETTINGS_BYTES] == actual[:SETTINGS_BYTES], "Fixed settings header changed"
        )
        left = read_records(expected, SETTINGS_BYTES)
        right = read_records(actual, SETTINGS_BYTES)
        apps = struct.unpack_from("<I", expected, 0x1BC)[0]
        history = struct.unpack_from("<I", expected, 0x1C8)[0]
        require(
            len(left) == len(right) and len(left) in (apps + history + 9, apps + history + 10),
            "Typed settings record counts differ",
        )
        selected = set(range(apps, apps + history)) | {apps + history + 7}
        position = SETTINGS_BYTES
        for index, (a, b) in enumerate(zip(left, right, strict=True)):
            require(len(a) == len(b), "Typed record length changed")
            start = position + 4
            position = start + len(a)
            if index in selected:
                result["records"].append(dict(index=index, **value_record(a, b, start)))
            else:
                require(a == b, "Non-value typed settings record changed")
        result.update(
            verified=True,
            changed_child_pointer_words=sum(
                row["changed_child_pointer_words"] for row in result["records"]
            ),
            changed_bytes=sum(row["changed_bytes"] for row in result["records"]),
            compared_value_records=len(result["records"]),
            compared_value_nodes=sum(len(row["nodes"]) for row in result["records"]),
        )
    except ValueError as error:
        result["error"] = str(error)
    return result


def compare_files(
    before: tuple[FileRecord, ...], after: tuple[FileRecord, ...], profile: StockProfile
) -> dict[str, Any]:
    strict = compare_capture.compare_files(before, after, profile)
    # The strict comparator first rejects any extra typed conversion or command
    # unbinding. Reuse that existing plan; do not derive a new deletion policy.
    plan = make_plan(before, profile, remove_platform=True)
    expected = next(
        item.replacement for item in plan.files if item.original.name == "calc.settings"
    )
    actual = next((item for item in after if item.name == "calc.settings"), None)
    settings = settings_comparison(expected, actual.data if actual else b"")
    settings_name = "calc.settings".encode("utf-16le").hex()
    retained_exact = all(
        row["expected_content_matches"] and row["attributes_match"]
        for row in strict["retained_files"]
        if row["name_utf16_hex"] != settings_name
    )
    attributes_exact = all(row["attributes_match"] for row in strict["retained_files"])
    names_exact = (
        strict["canonical_entry_absent"]
        and not strict["unexpected_names_utf16_hex"]
        and not strict["missing_names_utf16_hex"]
    )
    return {
        "schema": "aspex.finalizer.native-save-semantic-comparison.v1",
        "verified": bool(
            names_exact and retained_exact and attributes_exact and settings["verified"]
        ),
        "byte_exact_comparison_verified": strict["verified"],
        "byte_exact_comparison_error": strict["error"],
        "before_files": len(before),
        "after_files": len(after),
        "canonical_entry_absent": strict["canonical_entry_absent"],
        "retained_names_exact": bool(names_exact),
        "all_nonsettings_contents_and_attributes_exact": retained_exact,
        "all_retained_attributes_exact": attributes_exact,
        "settings": settings,
        "strict_comparator_policy_changed": False,
        "physical_directory_identity_relaxed": False,
        "container_cleanup_authorized": False,
        "firmware_restore_authorized": False,
        "full_uninstall_accepted": False,
        "physical_device_test": False,
    }


def compare(
    before: Path, after: Path, candidate: Path, stock: Path, strict_report: Path
) -> dict[str, Any]:
    image = stock.read_bytes()
    profile = StockProfile.from_image(image)
    sections = inspect(image, {})
    spans = []
    for start, end, expected_hash in SOURCE_SPANS:
        code = sections["hvmi"][start - 0xE8000 : end - 0xE8000]
        require(
            hashlib.sha256(code).hexdigest() == expected_hash, "Original serializer source differs"
        )
        spans.append({"start": start, "end": end, "sha256": expected_hash})
    # Reconstruct both full raw wires again. The earlier JSON never substitutes
    # for either source proof, and the earlier strict result is not overwritten.
    replayed = compare_capture.compare(before, after, candidate, stock)
    saved = json.loads(strict_report.read_text())
    require(
        saved.pop("verifier_sha256", None) == digest(Path(compare_capture.__file__))
        and saved == replayed,
        "Existing strict report differs from complete independent replay",
    )
    first = json.loads((before / "content-capture/capture.json").read_text())
    second = json.loads((after / "content-capture/capture.json").read_text())
    result = compare_files(captured_files(before, first), captured_files(after, second), profile)
    result.update(
        strict_report_sha256=digest(strict_report),
        source_firmware_sha256=profile.image_sha256,
        serializer_source_spans=spans,
        before_verification=replayed["before_verification"],
        after_verification=replayed["after_verification"],
        raw_identity_comparison=replayed["raw_identity_comparison"],
        before_report_sha256=replayed["before_report_sha256"],
        after_report_sha256=replayed["after_report_sha256"],
    )
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("before", "after", "candidate-dir", "stock-image", "strict-report", "out"):
        parser.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args()
    require(not args.out.exists(), "A new semantic-comparison output is required")
    result = compare(
        args.before, args.after, args.candidate_dir, args.stock_image, args.strict_report
    )
    result["verifier_sha256"] = digest(Path(__file__))
    atomic_json(args.out, result)
    return 0 if result["verified"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
