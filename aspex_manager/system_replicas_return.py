"""Return from a verified V2 installation through the fixed original updater."""

from __future__ import annotations

import argparse
from contextlib import ExitStack
from pathlib import Path

from aspex_manager import ownership
from aspex_manager.inspection import MAX_LOADER_LOG
from aspex_manager.recovery import bounded_file
from tools.json_data import decode_object
from tools.model_deploy_journal import canonical, sha
from tools.usb_journal import EventJournal
from tools.windows_backup import BackupOwner
from tools.windows_existing_backup import ExistingBackupOwner
from tools.windows_system_replicas import ORDER, Transaction
from tools.windows_system_return import RETURN_MARKER, WindowsCompletedReturnWorker, inspect
from tools.windows_transaction_directory import WindowsDirectory, require_windows
from tools.windows_updater import WindowsReadOnly
from tools.windows_updater_return import finish_inspection
from tools.windows_updater_worker import UnconfirmedWorkerExitError


def run(
    permit_path: Path,
    permit_sha256: str,
    journal_path: Path,
    transaction_sha256: str,
    completion_path: Path,
    output_path: Path,
    backup_path: Path,
    backup_contract_path: Path,
    loader_results: Path,
) -> dict[str, object]:
    if ownership._RETAINED_DEPLOYMENTS:
        raise OSError("A previous USB worker still retains its owners")
    permission = bounded_file(permit_path, 65536)
    contract = bounded_file(backup_contract_path, 65536)
    receipt = bounded_file(loader_results / "load-receipt.json", 65536)
    loader_log = bounded_file(loader_results / "run.jsonl", MAX_LOADER_LOG)
    if completion_path.name != "result.json":
        raise ValueError("Use the actual completed V2 writer result.json")
    require_windows()
    with ExitStack() as owners:
        directory = owners.enter_context(WindowsDirectory(journal_path, create=False))
        # An existing return marker makes Transaction.open reject the journal.
        # It is deliberately not removed even if opening the new device fails.
        transaction = Transaction.open(directory, transaction_sha256)
        history = tuple(
            directory.read(f"state-{n:08d}.json") for n in range(transaction.state.generation + 1)
        )
        completed_owner = owners.enter_context(
            WindowsDirectory(completion_path.parent, create=False)
        )
        completed = completed_owner.read(completion_path.name)
        selected = inspect(
            permission,
            permit_sha256,
            transaction.plan,
            history,
            completed,
            contract,
            receipt,
            loader_log,
        )
        if Path(selected.output_directory).resolve() != output_path.resolve():
            raise ValueError("Use the one independently admitted return output")
        owner = (
            ExistingBackupOwner
            if decode_object(contract).get("backup_kind") == "existing-user-backup"
            else BackupOwner
        )
        backup = owners.enter_context(owner(backup_path))
        saved = backup.verify_admitted(decode_object(contract), selected.backup_bindings)
        if saved.get("raw_sha256") != selected.backup_bindings["backup_raw_sha256"]:
            raise ValueError("Retained original backup differs")
        output = owners.enter_context(WindowsDirectory(output_path, create=True))
        trace = EventJournal(output_path)
        for name, data in (
            ("return-permission.json", permission),
            ("writer-result.json", completed),
            ("load-receipt.json", receipt),
            ("loader-run.jsonl", loader_log),
            ("backup-contract.json", contract),
        ):
            output.publish(name, data)
        marker = selected.marker()
        directory.publish(RETURN_MARKER, marker)
        if directory.read(RETURN_MARKER) != marker:
            raise OSError("Durable once-only return reservation differs")
        worker: WindowsCompletedReturnWorker | None = None
        session: WindowsReadOnly | None = None

        def guard() -> None:
            backup.check()
            transaction.check()
            if (
                transaction.state != selected.state
                or directory.read(RETURN_MARKER) != marker
                or completed_owner.read(completion_path.name) != completed
            ):
                raise OSError("Completed transaction or once-only reservation changed")

        try:
            guard()
            worker = WindowsCompletedReturnWorker(selected, trace)
            if worker.endpoints() != (selected.endpoint,):
                raise OSError("Return endpoint changed")
            session = WindowsReadOnly(selected.endpoint, trace, api=worker, owner_check=guard)
            if sha(session._identity) != selected.storage_identity_sha256:
                raise OSError("Return storage identity changed")
            before = session.metadata()
            if before.table != transaction.plan.table or any(
                dict(before.sectors).get(tag) != 2048 for tag in ORDER
            ):
                raise ValueError("Current metadata differs from the completed installation")
            guard()
            if session.metadata() != before:
                raise OSError("Metadata changed before return")
            result = finish_inspection(session)
            session.close()
            session = None
            guard()
            result.update(
                schema="aspex.windows.completed-system-return-result.v2",
                next_step=(
                    "Return request accepted. Keep the current USB connection and report the "
                    "screen state. With USB-only power, waiting for Home is not a success check. "
                    "This receipt does not confirm normal boot; do not repeat the request. / "
                    "返回请求已接受。请保持当前 USB 连接并反馈屏幕状态。仅靠 USB 供电时，"
                    "不能以等待 Home 作为成功条件；此记录尚未确认正常启动，请勿重复操作。"
                ),
                transaction_sha256=transaction.plan.digest,
                state_sha256=transaction.state.digest,
                completion_sha256=sha(completed),
                permission_sha256=permit_sha256,
                target_sb_sha256=sha(transaction.plan.target),
                metadata_checks_complete=True,
                return_retry_permitted=False,
                host_media_write_commands=0,
                physical_acceptance_proven=False,
                event_log=trace.seal(),
            )
            output.publish("result.json", canonical(result))
            return result
        except BaseException as error:
            try:
                if isinstance(error, UnconfirmedWorkerExitError):
                    raise
                if session is not None:
                    session.close()
                elif worker is not None and not worker._closed:
                    worker.abort()
            except UnconfirmedWorkerExitError as pending:
                ownership.retain_owners(
                    pending, owners, (backup, directory, completed_owner, output, worker, session)
                )
                raise
            output.publish(
                "failure.json",
                canonical(
                    {
                        "success": False,
                        "error": str(error),
                        "transaction_sha256": transaction.plan.digest,
                        "state_sha256": transaction.state.digest,
                        "once_only_return_reserved": True,
                        "retry_permitted": False,
                        "normal_home_verified": False,
                    }
                ),
            )
            trace.seal()
            raise


def add_arguments(parser: argparse.ArgumentParser) -> None:
    for name in (
        "permit",
        "journal",
        "completion",
        "out",
        "backup",
        "backup-contract",
        "loader-results",
    ):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--permit-sha256", required=True)
    parser.add_argument("--transaction-sha256", required=True)


def run_arguments(args: argparse.Namespace) -> dict[str, object]:
    try:
        return run(
            args.permit,
            args.permit_sha256,
            args.journal,
            args.transaction_sha256,
            args.completion,
            args.out,
            args.backup,
            args.backup_contract,
            args.loader_results,
        )
    except UnconfirmedWorkerExitError as error:
        from aspex_manager.original_data_backup import wait_for_retained_exit

        wait_for_retained_exit(error)
        raise
