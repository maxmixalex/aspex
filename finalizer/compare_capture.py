"""Compare two independently replayed F5 captures after native Catalog removal.

Only the exact canonical entry and the existing typed settings transformation
are selected. Every other original file, including opaque names and platform
containers, must remain byte-identical. This is a host report, not permission
to purge a container, restore firmware, or claim complete uninstall.
"""

from __future__ import annotations

import argparse
import hashlib
from pathlib import Path
from typing import Any

from finalizer.plan_capture import captured_files
from finalizer.verify_capture import Audit
from migration.plan import StockProfile, make_plan
from migration.receipt import verify_transformed_inventory
from migration.snapshot import FileRecord, validate_inventory
from migration.typed import PLATFORM_APP_NAME
from tools.model_checkpoint import digest
from tools.run_resources import atomic_json


def compare_files(
    before: tuple[FileRecord, ...], after: tuple[FileRecord, ...], profile: StockProfile
) -> dict[str, Any]:
    """Report all mismatches without treating an ordinary SAVE as an allowlist."""
    validate_inventory(before)
    validate_inventory(after)
    plan = make_plan(before, profile, remove_platform=True)
    if not plan.transformable:
        raise ValueError("The original capture has unclassified persistent roots")
    if any(
        item.references
        or (item.native_app_id is not None and item.classification != "platform-entry-removal")
        or (item.changed and item.original.name != "calc.settings")
        for item in plan.files
    ):
        raise ValueError("Native Catalog removal cannot perform another typed conversion")
    selected = PLATFORM_APP_NAME.encode("utf-16le")
    expected = {item.original.name_utf16: item for item in plan.files}
    if expected[selected].classification != "platform-entry-removal":
        raise ValueError("Missing exact canonical platform entry")
    del expected[selected]
    actual = {item.name_utf16: item for item in after}
    rows = []
    for name, item in expected.items():
        found = actual.get(name)
        rows.append(
            {
                "name_utf16_hex": name.hex(),
                "classification": item.classification,
                "before_bytes": len(item.original.data),
                "before_sha256": item.original.sha256,
                "expected_bytes": len(item.replacement),
                "expected_sha256": hashlib.sha256(item.replacement).hexdigest(),
                "after_bytes": len(found.data) if found else None,
                "after_sha256": found.sha256 if found else None,
                "expected_content_matches": found is not None and found.data == item.replacement,
                "attributes_match": found is not None
                and found.attributes == item.original.attributes,
                "typed_change": item.changed,
            }
        )
    error = None
    try:
        verify_transformed_inventory(plan, after, (selected,))
    except ValueError as failure:
        # File names may contain unmatched UTF16 units. Keep the diagnostic
        # JSON encodable while preserving exact names separately as hex.
        error = str(failure).encode("ascii", "backslashreplace").decode("ascii")
    return {
        "schema": "aspex.finalizer.native-catalog-file-comparison.v1",
        "verified": error is None,
        "error": error,
        "canonical_entry_absent": selected not in actual,
        "before_files": len(before),
        "after_files": len(after),
        "unexpected_names_utf16_hex": sorted(name.hex() for name in set(actual) - set(expected)),
        "missing_names_utf16_hex": sorted(name.hex() for name in set(expected) - set(actual)),
        "retained_files": rows,
        "container_cleanup_authorized": False,
        "firmware_restore_authorized": False,
        "full_uninstall_accepted": False,
        "physical_device_test": False,
    }


def compare(before: Path, after: Path, candidate: Path, stock: Path) -> dict[str, Any]:
    """Reconstruct both raw wires rather than trust supplied success flags."""
    first = Audit(before, candidate)
    first_verified = first.verify()
    second = Audit(after, candidate)
    second_verified = second.verify()
    result = compare_files(
        captured_files(before, first.capture),
        captured_files(after, second.capture),
        StockProfile.from_image(stock.read_bytes()),
    )
    result["before_verification"] = first_verified
    result["after_verification"] = second_verified
    result["before_report_sha256"] = digest(before / "report.json")
    result["after_report_sha256"] = digest(after / "report.json")
    # Each capture proves its actual handle -> constructor -> raw-slot link.
    # Separately expose changed storage placement; equal content alone never
    # means the same physical directory identity survived a native SAVE.
    original = {
        row["identity"]["name"]["name_utf16_hex"]: row["identity"] for row in first.capture["files"]
    }
    locations = []
    for row in second.capture["files"]:
        current = row["identity"]
        name = current["name"]["name_utf16_hex"]
        old = original.get(name)
        if old is None:
            continue
        fields = ("slot_index", "token", "first_cluster", "raw_slot_hex", "name")
        locations.append(
            {
                "name_utf16_hex": name,
                "before": {key: old[key] for key in fields},
                "after": {key: current[key] for key in fields},
                "exact_raw_identity_unchanged": all(old[key] == current[key] for key in fields),
            }
        )
    result["raw_identity_comparison"] = locations
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--before", type=Path, required=True)
    parser.add_argument("--after", type=Path, required=True)
    parser.add_argument("--candidate-dir", type=Path, required=True)
    parser.add_argument("--stock-image", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.out.exists():
        raise FileExistsError("A new comparison output is required")
    result = compare(args.before, args.after, args.candidate_dir, args.stock_image)
    result["verifier_sha256"] = digest(Path(__file__))
    atomic_json(args.out, result)
    return 0 if result["verified"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
