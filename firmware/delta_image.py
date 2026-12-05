#!/usr/bin/env python3
"""Measure actual SB sector differences; emit a model updater plan, no writes.

Inputs are complete externally supplied SB images. This never assumes CBC
encryption or moved resources preserve locality. Actual updater media padding
is checked separately by model_deploy.py before writing anything.
"""

from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path
from compatibility import check

SECTOR_BYTES = 2048


def sha(data):
    return hashlib.sha256(data).hexdigest()


def ranges(indices, maximum=None):
    result = []
    for index in indices:
        if (
            result
            and result[-1]["start"] + result[-1]["count"] == index
            and (maximum is None or result[-1]["count"] < maximum)
        ):
            result[-1]["count"] += 1
        else:
            result.append({"start": index, "count": 1})
    return result


def plan(base: bytes, target: bytes):
    base_identity, target_identity = check(base), check(target)
    if base_identity["profile"] != target_identity["profile"]:
        raise ValueError("Different firmware profiles")
    sectors = (max(len(base), len(target)) + SECTOR_BYTES - 1) // SECTOR_BYTES
    left = base.ljust(sectors * SECTOR_BYTES, b"\xff")
    right = target.ljust(sectors * SECTOR_BYTES, b"\xff")
    changes = []
    for sector in range(sectors):
        a, b = (
            left[sector * SECTOR_BYTES : (sector + 1) * SECTOR_BYTES],
            right[sector * SECTOR_BYTES : (sector + 1) * SECTOR_BYTES],
        )
        if a != b:
            changes.append({"sector": sector, "before_sha256": sha(a), "after_sha256": sha(b)})
    indices = [item["sector"] for item in changes]
    return {
        "schema": "aspex.firmware.delta-plan.v1",
        "base": base_identity,
        "target": target_identity,
        "sector_bytes": SECTOR_BYTES,
        "span_sectors": sectors,
        "changed_sectors": len(changes),
        "bytes_per_replica": len(changes) * SECTOR_BYTES,
        "runs": ranges(indices),
        "changes": changes,
        "padding_assumption_for_offline_count": "0xff outside both complete SB inputs",
        "execution_requirement": "read all three complete base replicas before writes; recompute changes from actual media including its tail; full target readback",
        "system_tags_in_write_order": [112, 96, 80],
        "user_data_drive_writes": False,
        "physical_device_test": False,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", type=Path, required=True)
    parser.add_argument("--target", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    result = plan(args.base.read_bytes(), args.target.read_bytes())
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("x") as stream:
        stream.write(json.dumps(result, indent=2) + "\n")
    print(
        json.dumps(
            {
                key: result[key]
                for key in ("span_sectors", "changed_sectors", "bytes_per_replica", "runs")
            }
        )
    )


if __name__ == "__main__":
    main()
