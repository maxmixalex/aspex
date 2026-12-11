"""Build, capture and verify reversible original-filesystem migration."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from migration.archive import read_archive, write_archive
from migration.plan import StockProfile, make_plan
from migration.snapshot import decode_snapshot
from migration.uninstall import (
    check_removal_receipt,
    cleanup_selection,
    removal_plan,
    removal_receipt,
    write_json_new,
)
from tools.json_data import load_object


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    plan_command = commands.add_parser("plan", help="classify a complete stock file capture")
    plan_command.add_argument("snapshot", type=Path)
    plan_command.add_argument("--stock-image", type=Path, required=True)
    plan_command.add_argument("--capture-receipt", type=Path, required=True)
    plan_command.add_argument("--output", type=Path, required=True)
    plan_command.add_argument("--mode", choices=("uninstall", "legacy"), default="uninstall")
    helper = commands.add_parser("build-helper", help="build a standalone native migration AXF")
    helper.add_argument("--output", type=Path, required=True)
    helper.add_argument(
        "--mode",
        choices=(
            "uninstall",
            "legacy",
            "archive",
            "archive-v2",
            "archive-v2-ui",
            "archive-v3",
            "archive-v4",
        ),
        required=True,
    )
    helper.add_argument("--cc")
    helper.add_argument("--revision", type=int, choices=(19148, 17818), default=19148)
    helper.add_argument("--model-only-native", action="store_true")
    model = commands.add_parser(
        "model-helper",
        help="capture and gate an already launched helper through ordinary model keys",
    )
    model.add_argument("--gdb-port", type=int, required=True)
    model.add_argument("--qmp-port", type=int, required=True)
    model.add_argument("--model-pid", type=int, required=True)
    model.add_argument("--binary", type=Path, required=True)
    model.add_argument("--binary-receipt", type=Path, required=True)
    model.add_argument("--helper-elf", type=Path, required=True)
    model.add_argument("--helper-build", type=Path, required=True)
    model.add_argument("--stock-image", type=Path, required=True)
    model.add_argument("--output", type=Path, required=True)
    model.add_argument("--name-bindings", type=Path)
    model.add_argument("--purge-selection", type=Path)
    model.add_argument("--capture-only", action="store_true")
    names = commands.add_parser(
        "prepare-name-bindings",
        help="validate exact FAT LFN/SFN identity for truncated original names",
    )
    names.add_argument("inventory", type=Path)
    names.add_argument("--output", type=Path, required=True)
    cleanup = commands.add_parser(
        "select-cleanup", help="select archived resources or the proved canonical platform entry"
    )
    cleanup.add_argument("archive", type=Path)
    cleanup.add_argument("--name", action="append", required=True)
    cleanup.add_argument("--output", type=Path, required=True)
    inspect_command = commands.add_parser("inspect", help="revalidate an existing recovery archive")
    inspect_command.add_argument("archive", type=Path)
    uninstall = commands.add_parser(
        "uninstall-plan", help="prepare the full original-firmware removal checklist"
    )
    uninstall.add_argument("archive", type=Path)
    uninstall.add_argument("--output", type=Path, required=True)
    removal = commands.add_parser(
        "uninstall-receipt", help="bind observed migration to a closed model NAND"
    )
    validate = commands.add_parser(
        "uninstall-check", help="revalidate a removal receipt against all actual inputs"
    )
    for command in (removal, validate):
        command.add_argument("--archive", type=Path, required=True)
        command.add_argument("--before", type=Path, required=True)
        command.add_argument("--after", type=Path, required=True)
        command.add_argument("--nand", type=Path, required=True)
        command.add_argument("--base-image", type=Path, required=True)
        command.add_argument("--stock-image", type=Path, required=True)
    removal.add_argument("--observations", type=Path, required=True)
    removal.add_argument("--output", type=Path, required=True)
    validate.add_argument("receipt", type=Path)
    args = parser.parse_args()
    if args.command == "select-cleanup":
        result = cleanup_selection(args.archive, args.name)
        write_json_new(args.output, result)
        print(json.dumps(result, indent=2))
        return 0
    if args.command == "prepare-name-bindings":
        from migration.names import prepare_bindings

        document = prepare_bindings(args.inventory, args.output)
        print(json.dumps({"output": str(args.output), "schema": document["schema"]}, indent=2))
        return 0
    if args.command == "build-helper":
        from migration.build_helper import build_helper

        print(
            json.dumps(
                build_helper(
                    args.output,
                    args.mode,
                    args.cc,
                    revision=args.revision,
                    model_only_native=args.model_only_native,
                ),
                indent=2,
            )
        )
        return 0
    if args.command == "model-helper":
        from migration.model_helper import run_model_helper

        arguments = vars(args).copy()
        del arguments["command"]
        print(json.dumps(run_model_helper(**arguments), indent=2))
        return 0
    if args.command == "uninstall-plan":
        result = removal_plan(args.archive)
        write_json_new(args.output, result)
        print(json.dumps(result, indent=2))
        return 0 if result["file_transformations_available"] else 2
    if args.command in ("uninstall-receipt", "uninstall-check"):
        paths = {
            "archive": args.archive,
            "before": args.before,
            "after": args.after,
            "nand": args.nand,
            "base_image": args.base_image,
            "stock_image": args.stock_image,
        }
        if args.command == "uninstall-receipt":
            result = removal_receipt(**paths, observations=args.observations)
            write_json_new(args.output, result)
        else:
            result = check_removal_receipt(args.receipt, **paths)
        print(json.dumps(result, indent=2))
        return 0
    if args.command == "plan":
        profile = StockProfile.from_image(args.stock_image.read_bytes())
        files = decode_snapshot(args.snapshot.read_bytes())
        plan = make_plan(files, profile, args.mode)
        receipt = load_object(args.capture_receipt)
        write_archive(args.output, plan, receipt)
    else:
        plan, _ = read_archive(args.archive)
    print(json.dumps(plan.summary(), indent=2))
    return 0 if plan.transformable else 2


if __name__ == "__main__":
    raise SystemExit(main())
