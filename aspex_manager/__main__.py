"""Aspex Manager command-line entry point and local desktop UI launcher."""

from __future__ import annotations

import argparse
import json
import multiprocessing
import sys
from dataclasses import asdict
from pathlib import Path

from aspex_manager import VERSION
from aspex_manager.protocol import StockClient
from aspex_manager.windows import WindowsHid, enumerate_devices


def connect() -> StockClient:
    devices = enumerate_devices()
    if len(devices) != 1:
        raise OSError(f"Connect exactly one HP 39gII in normal mode (found {len(devices)})")
    client = StockClient(WindowsHid(devices[0]))
    try:
        client.handshake()
    except BaseException:
        client.close()
        raise
    return client


def probe() -> dict[str, object]:
    devices = enumerate_devices()
    result: dict[str, object] = {
        "schema": "aspex.desktop-probe.v1",
        "physical_device": True,
        "firmware_write_available": False,
        "devices": [asdict(device) for device in devices],
    }
    if len(devices) == 1:
        client = StockClient(WindowsHid(devices[0]))
        try:
            client.handshake()
            result["identity_hex"] = client.identity().hex()
            objects = client.list_objects()
            result["objects"] = [
                {"key": item.key, "kind": item.kind, "index": item.index, "name": item.name}
                for item in objects
            ]
            result["original_usb_read_verified"] = True
            result["runtime_execution_verified"] = False
            result["firmware_revision_from_usb_release"] = False
        finally:
            client.close()
    return result


def print_json(value: object, output: Path | None = None) -> None:
    text = json.dumps(value, indent=2, ensure_ascii=False, default=str) + "\n"
    if output:
        output.parent.mkdir(parents=True, exist_ok=True)
        with output.open("x", encoding="utf-8") as file:
            file.write(text)
    print(text, end="")


def parser() -> argparse.ArgumentParser:
    argument_parser = argparse.ArgumentParser(description="Aspex Manager for HP 39gII")
    argument_parser.add_argument("--version", action="version", version=f"Aspex Manager {VERSION}")
    argument_parser.add_argument("--model", type=Path, help="local emulator session configuration")
    argument_parser.add_argument(
        "--no-browser", action="store_true", help="print the local UI address"
    )
    argument_parser.add_argument(
        "--finalizer-program", type=Path, help="public immutable uninstall program proof"
    )
    argument_parser.add_argument(
        "--finalizer-review-sha256", help="independent release/program review digest"
    )
    argument_parser.add_argument(
        "--read-kit", type=Path, help="independently reviewed physical proof-read kit"
    )
    argument_parser.add_argument(
        "--read-kit-sha256", help="independent review digest supplied by the private kit launcher"
    )
    argument_parser.add_argument(
        "--read-kit-backup", type=Path, help="complete backup bound by the read kit"
    )
    argument_parser.add_argument(
        "--inspection-kit", type=Path, help="reviewed read-only original-updater inspection permit"
    )
    argument_parser.add_argument(
        "--inspection-kit-sha256",
        help="independent inspection digest supplied by the private launcher",
    )
    argument_parser.add_argument(
        "--inspection-backup",
        type=Path,
        help="retained original raw NAND and original.sb directory",
    )
    argument_parser.add_argument(
        "--maintenance-history",
        action="store_true",
        help="open only the separately reviewed pre-update maintenance-history task",
    )
    argument_parser.add_argument(
        "--data-backup-kit", type=Path, help="independently reviewed original data-backup permit"
    )
    argument_parser.add_argument(
        "--data-backup-kit-sha256", help="independent data-backup permit digest"
    )
    argument_parser.add_argument(
        "--data-backup-original",
        type=Path,
        help="retained original raw NAND and original.sb directory",
    )
    argument_parser.add_argument(
        "--data-backup-archive",
        type=Path,
        help="complete v4 archive selected by the data-backup launcher",
    )
    argument_parser.add_argument(
        "--data-backup-installed-image",
        type=Path,
        help="installed image selected for local removal preparation",
    )
    argument_parser.add_argument(
        "--data-backup-all-aspex-resources",
        action="store_true",
        help="explicitly select all exact Aspex resources for local removal preparation",
    )
    argument_parser.add_argument(
        "--data-backup-history",
        type=Path,
        help="maintenance history selected by the independent data-backup launcher",
    )
    argument_parser.add_argument(
        "--data-backup-history-sha256",
        help="independent SHA256 of the selected maintenance history",
    )
    argument_parser.add_argument(
        "--deployment-config",
        type=Path,
        help="preselected Windows installation/update configuration",
    )
    argument_parser.add_argument(
        "--deployment-admission",
        type=Path,
        help="independent admission supplied by the maintenance launcher",
    )
    argument_parser.add_argument(
        "--deployment-admission-sha256", help="independently selected admission digest"
    )
    argument_parser.add_argument(
        "--deployment-backup",
        type=Path,
        help="retained original-system backup for the selected maintenance operation",
    )
    argument_parser.add_argument(
        "--loader-results",
        dest="launcher_loader_results",
        type=Path,
        help="completed current-connection loading results fixed by the kit launcher",
    )
    argument_parser.add_argument(
        "--deployment-journal",
        type=Path,
        help="exact saved transaction selected by the kit launcher",
    )
    argument_parser.add_argument(
        "--deployment-job-sha256", help="independently selected immutable transaction digest"
    )
    argument_parser.add_argument(
        "--deployment-cancel-admission",
        type=Path,
        help="original read-only admission for cancelling the selected unwritten job",
    )
    argument_parser.add_argument(
        "--deployment-cancel-admission-sha256",
        help="independently selected original read-admission digest",
    )
    commands = argument_parser.add_subparsers(dest="command")
    inspect_parser = commands.add_parser(
        "inspect", help="validate an AXF, AXRT or complete AXAPP distribution"
    )
    inspect_parser.add_argument("package", type=Path)
    prepare_parser = commands.add_parser(
        "prepare", help="prepare sequential bounded Program sources"
    )
    prepare_parser.add_argument("package", type=Path)
    prepare_parser.add_argument("--out", type=Path, required=True)
    prepare_parser.add_argument("--name", default="AXSETUP")
    probe_parser = commands.add_parser(
        "probe", help="read the connected calculator identity and objects"
    )
    probe_parser.add_argument("--out", type=Path)
    backup_parser = commands.add_parser("backup", help="back up objects exposed by original USB")
    backup_parser.add_argument("output", type=Path)
    archive_copy = commands.add_parser(
        "archive-copy", help="copy a completed original-file archive and mounted FAT tree"
    )
    archive_copy.add_argument("--mount", type=Path, required=True)
    archive_copy.add_argument("--capture", type=Path, required=True)
    archive_copy.add_argument("--out", type=Path, required=True)
    archive_verify = commands.add_parser(
        "archive-verify", help="independently reopen a complete external archive"
    )
    archive_verify.add_argument("backup", type=Path)
    archive_verify.add_argument("--receipt-sha256", required=True)
    catalog_preparation = commands.add_parser(
        "catalog-preparation", help="check saved Catalog dependencies in a complete v4 backup"
    )
    catalog_preparation.add_argument("backup", type=Path)
    catalog_preparation.add_argument("--receipt-sha256", required=True)
    native_backup = commands.add_parser(
        "original-data-backup",
        help="capture the original logical data volume under a separate reviewed permit",
    )
    native_backup.add_argument("--permit", type=Path, required=True)
    native_backup.add_argument("--permit-sha256", required=True)
    native_backup.add_argument("--original-backup", type=Path, required=True)
    native_backup.add_argument("--archive", type=Path, required=True)
    native_backup.add_argument("--out", type=Path, required=True)
    native_backup.add_argument("--trace", type=Path, required=True)
    native_backup.add_argument("--loader-receipt", type=Path, required=True)
    native_backup.add_argument("--loader-log", type=Path, required=True)
    cleanup = native_backup.add_argument_group(
        "optional local uninstall preparation (all four required)"
    )
    cleanup.add_argument("--installed-image", type=Path)
    cleanup.add_argument("--maintenance-history-file", dest="history_path", type=Path)
    cleanup.add_argument("--maintenance-history-sha256", dest="expected_history_sha256")
    cleanup.add_argument("--finalizer-program", dest="cleanup_program", type=Path)
    cleanup.add_argument("--finalizer-review-sha256", dest="cleanup_review_sha256")
    cleanup.add_argument(
        "--all-aspex-resources",
        action="store_true",
        help="select all exactly proved Aspex resources; create files only, never execute removal",
    )
    for name, help_text in (
        ("finalizer-verify", "verify saved USB terminal proof against its exact image and backup"),
        ("finalizer-continue", "prepare an immutable continuation package from verified USB proof"),
    ):
        recovery_parser = commands.add_parser(name, help=help_text)
        recovery_parser.add_argument("--image", type=Path, required=True)
        recovery_parser.add_argument("--image-sha256", required=True)
        recovery_parser.add_argument("--usb-output", type=Path, required=True)
        recovery_parser.add_argument("--backup", type=Path, required=True)
        if name == "finalizer-continue":
            recovery_parser.add_argument("--out", type=Path, required=True)
    diagnostic = commands.add_parser(
        "updater-diagnose",
        help="perform independently scoped system reads without writes or return",
    )
    for name in ("permit", "config", "journal", "out", "owner-exit-review", "loader-results"):
        diagnostic.add_argument("--" + name, type=Path, required=True)
    diagnostic.add_argument("--permit-sha256", required=True)
    diagnostic.add_argument(
        "--previous-diagnostic",
        type=Path,
        help="exact closed diagnostic result required by a complete healthy-read permit",
    )
    from aspex_manager.replica_recovery import add_arguments as recovery_arguments

    recovery_arguments(
        commands.add_parser(
            "updater-restore-replica",
            help="independently scoped original system replica recovery",
        )
    )
    from aspex_manager.system_replicas_return import add_arguments as completed_return_arguments

    completed_return_arguments(
        commands.add_parser(
            "updater-return-system", help="return once after a complete verified system transaction"
        )
    )
    for operation in ("updater-prepare", "updater-deploy", "updater-recover"):
        updater_parser = commands.add_parser(
            operation, help="execute an independently reviewed physical updater transaction"
        )
        updater_parser.add_argument("--config", type=Path, required=True)
        updater_parser.add_argument("--admission", type=Path, required=True)
        updater_parser.add_argument("--admission-sha256", required=True)
        updater_parser.add_argument("--backup", type=Path, required=True)
        updater_parser.add_argument("--journal", type=Path, required=True)
        updater_parser.add_argument("--trace", type=Path, required=True)
        updater_parser.add_argument(
            "--loader-results",
            type=Path,
            help="explicit completed Loader run folder from this uninterrupted USB connection",
            required=operation == "updater-recover",
        )
        if operation != "updater-prepare":
            updater_parser.add_argument("--job-sha256", required=True)
    restore_parser = commands.add_parser(
        "restore", help="restore selected Program sources from a backup"
    )
    restore_parser.add_argument("backup", type=Path)
    restore_parser.add_argument("--program", action="append", required=True)
    restore_parser.add_argument("--safety-backup", type=Path, required=True)
    install_parser = commands.add_parser(
        "install", help="install a package in a verified emulator environment"
    )
    install_parser.add_argument("package", type=Path)
    install_parser.add_argument(
        "--out", type=Path, required=True, help="save transferred sources and receipt"
    )
    send_parser = commands.add_parser(
        "send-app", help="receive a complete .axapp as a new original App workspace in the model"
    )
    send_parser.add_argument("package", type=Path)
    send_parser.add_argument("--out", type=Path, required=True)
    send_parser.add_argument("--name", help="new original App name; existing names are refused")
    manage_parser = commands.add_parser(
        "manage", help="manage a model installation or prepare a physical management Program"
    )
    manage_parser.add_argument("action")
    manage_parser.add_argument("--app-id", type=lambda value: int(value, 0))
    manage_parser.add_argument("--out", type=Path, required=True)
    manage_parser.add_argument("--name", default="AXSETUP")
    return argument_parser


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    try:
        finalizer = (args.finalizer_program, args.finalizer_review_sha256)
        if any(value is not None for value in finalizer) and not all(
            value is not None for value in finalizer
        ):
            raise ValueError(
                "The uninstall program and independent release review must be selected together"
            )
        if args.finalizer_program and (
            args.model or args.command is not None or args.inspection_kit
        ):
            raise ValueError(
                "The uninstall program launcher cannot use model, inspection-only or CLI command mode"
            )
        selected = (args.read_kit, args.read_kit_sha256, args.read_kit_backup)
        inspection = (args.inspection_kit, args.inspection_kit_sha256, args.inspection_backup)
        data_backup = (
            args.data_backup_kit,
            args.data_backup_kit_sha256,
            args.data_backup_original,
            args.data_backup_archive,
        )
        data_cleanup = (args.data_backup_installed_image, args.data_backup_all_aspex_resources)
        if any(data_cleanup) and not args.data_backup_kit:
            raise ValueError("Data-backup preparation requires its independent kit")
        if (
            args.data_backup_kit
            and (any(data_cleanup) or args.finalizer_program)
            and (not all(data_cleanup) or not all(finalizer))
        ):
            raise ValueError(
                "Data-backup preparation requires installed image, reviewed program and explicit all-resources selection together"
            )
        history = (args.data_backup_history, args.data_backup_history_sha256)
        if any(value is not None for value in history) and not all(
            value is not None for value in history
        ):
            raise ValueError("Select the history file and its independent digest together")
        if any(value is not None for value in history) and (
            not args.data_backup_kit or not all(data_cleanup) or not all(finalizer)
        ):
            raise ValueError("Maintenance history requires the complete data-backup cleanup kit")
        maintenance = (
            args.deployment_config,
            args.deployment_admission,
            args.deployment_admission_sha256,
            args.deployment_backup,
        )
        for values, message in (
            (
                selected,
                "The read kit launcher must bind its kit, independent review digest and complete backup",
            ),
            (
                inspection,
                "The inspection launcher must bind its permit, independent digest and retained original backup",
            ),
            (
                data_backup,
                "The data-backup launcher must bind its permit, digest, original backup and complete v4 archive",
            ),
            (
                maintenance,
                "The maintenance launcher must bind its configuration, admission, independent digest and retained original backup",
            ),
        ):
            if any(value is not None for value in values) and not all(
                value is not None for value in values
            ):
                raise ValueError(message)
        kits = sum(
            (
                args.read_kit is not None,
                args.inspection_kit is not None,
                args.deployment_config is not None,
                args.data_backup_kit is not None,
            )
        )
        if kits > 1:
            raise ValueError("Choose one maintenance, inspection or uninstall read-kit launcher")
        if kits and (args.model or args.command is not None):
            raise ValueError(
                "A physical kit launcher only opens its desktop; do not combine it with model mode or a command"
            )
        if args.launcher_loader_results is not None and (
            not (args.inspection_kit or args.deployment_config or args.data_backup_kit)
            or args.command is not None
        ):
            raise ValueError("Loading results require the matching physical kit launcher")
        saved_transaction = (args.deployment_journal, args.deployment_job_sha256)
        if any(value is not None for value in saved_transaction) and (
            not all(value is not None for value in saved_transaction)
            or args.deployment_config is None
            or args.command is not None
        ):
            raise ValueError(
                "Saved transaction directory and independent digest require the deployment kit"
            )
        cancel_selection = (
            args.deployment_cancel_admission,
            args.deployment_cancel_admission_sha256,
        )
        if any(value is not None for value in cancel_selection) and (
            not all(value is not None for value in cancel_selection)
            or args.deployment_journal is None
            or args.launcher_loader_results is None
        ):
            raise ValueError(
                "Cancellation selection requires its original read admission, digest, saved transaction and current loading results"
            )
        if args.maintenance_history:
            from aspex_manager.inspection import PRE_UPDATE_HISTORY, load_selection

            if (
                args.inspection_kit is None
                or load_selection(args.inspection_kit, args.inspection_kit_sha256).mode
                != PRE_UPDATE_HISTORY
            ):
                raise ValueError("Select the independently reviewed pre-update history launcher")
        if args.command is None:
            from aspex_manager.web import serve

            return serve(
                args.model,
                open_browser=not args.no_browser,
                read_kit=selected if args.read_kit else None,
                inspection_kit=inspection if args.inspection_kit else None,
                deployment_inputs=maintenance if args.deployment_config else None,
                finalizer_program=finalizer if args.finalizer_program else None,
                data_backup_kit=data_backup if args.data_backup_kit else None,
                data_backup_cleanup=data_cleanup if args.data_backup_installed_image else None,
                data_backup_history=history if args.data_backup_history else None,
                loader_results=args.launcher_loader_results,
                deployment_transaction=(
                    (args.deployment_journal, args.deployment_job_sha256)
                    if args.deployment_journal is not None
                    else None
                ),
                cancellation_admission=(
                    (args.deployment_cancel_admission, args.deployment_cancel_admission_sha256)
                    if args.deployment_cancel_admission is not None
                    else None
                ),
            )
        if args.command == "send-app" and not args.model:
            raise ValueError(
                "send-app currently requires --model; Files imports complete Apps on the calculator"
            )
        if args.model and args.command in ("install", "send-app", "manage"):
            from aspex_manager.model import Model, ModelConfig

            model = Model(ModelConfig.load(args.model))
            try:
                if args.command == "install":
                    result = model.install(args.package.read_bytes(), print, output=args.out)
                elif args.command == "send-app":
                    result = model.send_app(
                        args.package.read_bytes(), print, output=args.out, name=args.name
                    )
                else:
                    result = model.manage(
                        args.action, args.app_id, print, output=args.out, name=args.name
                    )
                print_json(result)
                model.save_and_stop()
            finally:
                model.close()
            return 0
        if args.model and args.command in ("probe", "backup", "restore"):
            raise ValueError("This command uses physical USB; omit --model or use the model UI")
        if args.command == "original-data-backup":
            if args.model:
                raise ValueError("The reviewed Windows data-backup command cannot use model mode")
            cleanup_fields = (
                args.installed_image is not None,
                args.cleanup_program is not None,
                args.cleanup_review_sha256 is not None,
                args.all_aspex_resources,
            )
            if any(cleanup_fields) and not all(cleanup_fields):
                raise ValueError("Supply all four cleanup preparation options together")
            history_fields = (
                args.history_path is not None,
                args.expected_history_sha256 is not None,
            )
            if any(history_fields) and (not all(history_fields) or not all(cleanup_fields)):
                raise ValueError("Maintenance history needs its digest and all cleanup inputs")
            from aspex_manager.inspection import MAX_LOADER_LOG
            from aspex_manager.original_data_backup import run as capture_original_data
            from aspex_manager.original_data_backup import wait_for_retained_exit
            from aspex_manager.recovery import bounded_file
            from finalizer.windows_output import UnconfirmedWorkerExitError

            try:
                result = capture_original_data(
                    args.permit,
                    args.permit_sha256,
                    args.original_backup,
                    args.archive,
                    args.out,
                    args.trace,
                    loader_receipt=bounded_file(args.loader_receipt, 65536),
                    loader_log=bounded_file(args.loader_log, MAX_LOADER_LOG),
                    installed_image=args.installed_image,
                    finalizer_program=args.cleanup_program,
                    finalizer_review_sha256=args.cleanup_review_sha256,
                    all_aspex_resources=args.all_aspex_resources,
                    history_path=args.history_path,
                    expected_history_sha256=args.expected_history_sha256,
                )
            except UnconfirmedWorkerExitError as error:
                wait_for_retained_exit(error)
                raise
            print_json(result)
            return 0
        if args.command == "updater-restore-replica":
            if args.model:
                raise ValueError(
                    "Replica recovery requires its independently reviewed Windows connection"
                )
            from aspex_manager.replica_recovery import run_arguments as restore_replica

            print_json(restore_replica(args))
            return 0
        if args.command == "updater-return-system":
            if args.model:
                raise ValueError("Completed-system return requires its reviewed Windows connection")
            from aspex_manager.system_replicas_return import run_arguments as return_system

            print_json(return_system(args))
            return 0
        if args.command == "updater-diagnose":
            if args.model:
                raise ValueError(
                    "This reviewed diagnostic requires its original Windows connection"
                )
            from aspex_manager.original_data_backup import wait_for_retained_exit
            from aspex_manager.updater_diagnostic import run as diagnose_updater
            from finalizer.windows_output import UnconfirmedWorkerExitError

            try:
                result = diagnose_updater(
                    args.permit,
                    args.permit_sha256,
                    args.config,
                    args.journal,
                    args.out,
                    args.owner_exit_review,
                    args.loader_results,
                    **(
                        {"previous_diagnostic_path": args.previous_diagnostic}
                        if args.previous_diagnostic is not None
                        else {}
                    ),
                )
            except UnconfirmedWorkerExitError as error:
                wait_for_retained_exit(error)
                raise
            print_json(result)
            return 0
        if args.command in ("updater-prepare", "updater-deploy", "updater-recover"):
            if args.model:
                raise ValueError(
                    "The Windows updater requires the separately admitted physical device; omit --model"
                )
            from aspex_manager.deployment import LoaderInputs, RecoveryInputs, run
            from aspex_manager.inspection import MAX_LOADER_LOG
            from aspex_manager.recovery import bounded_file

            loading: LoaderInputs = (
                {
                    "loader_receipt": bounded_file(
                        args.loader_results / "load-receipt.json", 65536
                    ),
                    "loader_log": bounded_file(args.loader_results / "run.jsonl", MAX_LOADER_LOG),
                }
                if args.loader_results is not None
                else {}
            )
            from aspex_manager.original_data_backup import wait_for_retained_exit
            from finalizer.windows_output import UnconfirmedWorkerExitError

            recovery: RecoveryInputs = (
                {"recover_connection": True} if args.command == "updater-recover" else {}
            )
            try:
                result = run(
                    args.config,
                    args.admission,
                    args.admission_sha256,
                    args.backup,
                    args.journal,
                    args.trace,
                    job_sha256=getattr(args, "job_sha256", None),
                    **loading,
                    **recovery,
                )
            except UnconfirmedWorkerExitError as error:
                wait_for_retained_exit(error)
                raise
            print_json(result)
            return 0
        if args.command in ("finalizer-verify", "finalizer-continue"):
            from aspex_manager.recovery import prepare_continuation, verify_recovery

            if args.command == "finalizer-continue":
                print_json(
                    prepare_continuation(
                        args.image, args.image_sha256, args.usb_output, args.backup, args.out
                    )
                )
            else:
                print_json(
                    verify_recovery(args.image, args.image_sha256, args.usb_output, args.backup)
                )
        elif args.command == "archive-copy":
            from aspex_manager.archive import copy_archive

            print_json(copy_archive(args.mount, args.capture, args.out))
        elif args.command == "archive-verify":
            from aspex_manager.archive import verify_archive

            print_json(verify_archive(args.backup, args.receipt_sha256))
        elif args.command == "catalog-preparation":
            from aspex_manager.catalog_preparation import prepare_catalog

            print_json(prepare_catalog(args.backup, args.receipt_sha256))
        elif args.command == "probe":
            print_json(probe(), args.out)
        elif args.command == "inspect":
            from aspex_manager.packages import inspect

            print_json(asdict(inspect(args.package.read_bytes())))
        elif args.command == "prepare":
            from aspex_manager.operations import prepare_stream_packages

            print_json(prepare_stream_packages([args.package.read_bytes()], args.out, args.name))
        elif args.command == "manage":
            from aspex_manager.packages import control_source

            source = control_source(args.action, args.app_id, args.name)
            args.out.mkdir(parents=True, exist_ok=True)
            destination = args.out / f"{args.name}.ppl"
            with destination.open("x", encoding="utf-8", newline="\n") as file:
                file.write(source)
            print_json({"program": args.name, "source": str(destination), "executed": False})
        elif args.command in ("backup", "restore", "install"):
            from aspex_manager.backup import backup_device, restore_programs

            client = connect()
            try:
                if args.command == "backup":
                    print_json(asdict(backup_device(client, args.output)))
                elif args.command == "restore":
                    safety = backup_device(client, args.safety_backup)
                    restored = restore_programs(client, args.backup, set(args.program))
                    print_json({"programs_restored": restored, "safety_backup": asdict(safety)})
                else:
                    from aspex_manager.operations import install_package

                    print_json(install_package(client, args.package.read_bytes(), args.out))
            finally:
                client.close()
        return 0
    except (OSError, ValueError, RuntimeError, TypeError) as error:
        print(f"Aspex Manager: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    multiprocessing.freeze_support()
    raise SystemExit(main())
