"""Inspect and prepare reversible Bootstrap migration data; no device writes."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from migration.archive import read_archive, write_archive
from migration.plan import StockProfile, make_plan
from migration.snapshot import decode_snapshot
from tools.json_data import load_object


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    plan_command = commands.add_parser("plan", help="classify a complete stock file capture")
    plan_command.add_argument("snapshot", type=Path)
    plan_command.add_argument("--stock-image", type=Path, required=True)
    plan_command.add_argument("--capture-receipt", type=Path, required=True)
    plan_command.add_argument("--output", type=Path, required=True)
    inspect_command = commands.add_parser("inspect", help="revalidate an existing recovery archive")
    inspect_command.add_argument("archive", type=Path)
    args = parser.parse_args()
    if args.command == "plan":
        profile = StockProfile.from_image(args.stock_image.read_bytes())
        files = decode_snapshot(args.snapshot.read_bytes())
        plan = make_plan(files, profile)
        receipt = load_object(args.capture_receipt)
        write_archive(args.output, plan, receipt)
    else:
        plan, _ = read_archive(args.archive)
    print(json.dumps(plan.summary(), indent=2))
    return 0 if plan.transformable else 2


if __name__ == "__main__":
    raise SystemExit(main())
