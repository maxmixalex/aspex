"""Independently reviewed original-updater inspection and fixed return checks."""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from contextlib import ExitStack
from dataclasses import asdict, dataclass
from pathlib import Path

from aspex_manager import ownership
from aspex_manager.ownership import retain_owners
from aspex_manager.recovery import bounded_file
from finalizer.windows_output import UnconfirmedWorkerExitError
from firmware.compatibility import check, profile_path
from tools.json_data import decode_object, int_value, object_value
from tools.model_deploy_journal import canonical, sha
from tools.usb_journal import EventJournal
from tools.windows_backup import BLOCK_BYTES, RAW_BYTES, BackupOwner, digest_string
from tools.windows_transaction_directory import WindowsDirectory, require_windows
from tools.windows_updater import PORT_SCHEME, WindowsReadOnly
from tools.windows_updater_inspection import MAX_IMAGE_BYTES, capture
from tools.windows_updater_return import WindowsReturnWorker, finish_inspection
from tools.windows_updater_worker import WindowsReadWorker

FIXED_UPDATER_SHA256 = "471915a767d1cbe4f9c1f0f919fef84984862eeb3568094c3173d09280c062b2"
FIXED_UPDATER_BYTES = 176992
MAX_LOADER_LOG = 8 * 1024 * 1024
ROOT = Path(__file__).resolve().parents[1]
FULL_INSPECTION = "full-system-inspection"
SHORT_RETURN = "short-metadata-return"
PRE_UPDATE_HISTORY = "pre-update-history"
FIXED_CONNECTION = "fixed"
CURRENT_CONNECTION = "current-loader-connection"
HISTORY_SOURCE_BINDING = "maintenance_history_source_sha256"
PRIOR_SYSTEM_BINDINGS = (
    "prior_system_review_sha256",
    "prior_system_trace_sha256",
    "prior_system_table_sha256",
    "prior_system_50_sha256",
    "prior_system_60_sha256",
    "prior_system_70_sha256",
)
SOURCE_FILES = (
    "aspex_manager/inspection.py",
    "aspex_manager/ownership.py",
    "aspex_manager/recovery.py",
    "aspex_manager/__main__.py",
    "aspex_manager/web.py",
    "aspex_manager/windows.py",
    "tools/windows_updater_inspection.py",
    "tools/windows_updater.py",
    "tools/windows_updater_worker.py",
    "tools/windows_updater_return.py",
    "tools/windows_backup.py",
    "tools/windows_transaction_directory.py",
    "tools/usb_journal.py",
    "tools/json_data.py",
    "tools/model_deploy_journal.py",
    "finalizer/windows_output.py",
    "firmware/compatibility.py",
    "firmware/sb_gate.py",
    "firmware/host_load.py",
)


def source_identity() -> str:
    return sha(canonical({name: sha((ROOT / name).read_bytes()) for name in SOURCE_FILES}))


@dataclass(frozen=True)
class PriorSystemReadback:
    """Hash identities supplied by the independent permit, not new device reads."""

    review_sha256: str
    trace_sha256: str
    table_sha256: str
    image_sha256: tuple[str, str, str]


@dataclass(frozen=True)
class Selection:
    path: Path
    digest: str
    revision: int
    port_sha256: str | None
    raw_sha256: str
    original_sha256: str
    loader_sha256: str | None = None
    return_command: str | None = None
    mode: str = FULL_INSPECTION
    prior_system_readback: PriorSystemReadback | None = None
    history_source_sha256: str | None = None
    connection_binding: str = FIXED_CONNECTION


def connection_selection(
    document: dict[str, object], bindings: dict[str, object]
) -> tuple[str, str | None]:
    """Select an explicit connection policy without inventing a device identity."""
    mode = document.get("connection_binding", FIXED_CONNECTION)
    if mode == FIXED_CONNECTION:
        return FIXED_CONNECTION, digest_string(bindings.get("physical_port_sha256"))
    if mode != CURRENT_CONNECTION:
        raise ValueError("Unknown reviewed connection binding")
    if {
        "physical_port_sha256",
        "device_instance_sha256",
        "storage_identity_sha256",
        "loader_receipt_sha256",
        "loader_log_sha256",
    }.intersection(bindings):
        raise ValueError("Current-loader connection must not also pin a package USB port")
    if int_value(document.get("revision")) != 17818:
        raise ValueError("Current-loader connection requires the reviewed Rev17818 loader")
    digest_string(bindings.get("fixed_updater_loader_sha256"))
    return CURRENT_CONNECTION, None


def load_selection(path: Path, expected_sha256: str) -> Selection:
    expected = digest_string(expected_sha256)
    raw = bounded_file(path, 65536)
    if sha(raw) != expected:
        raise ValueError("Updater inspection selection differs from its independent review")
    document = decode_object(raw)
    if (
        document.get("schema") != "aspex.windows.updater-inspection-permit.v1"
        or document.get("operation") != "inspect-original-updater"
        or document.get("predeployment_authorized") is not True
        or document.get("model_only") is not False
        or document.get("firmware_writes_permitted") is not False
    ):
        raise ValueError(
            "An independently reviewed read-only updater inspection permit is required"
        )
    revision = int_value(document.get("revision"))
    bindings = object_value(document.get("bindings"))
    return_command = document.get("return_command")
    if return_command is not None and (
        return_command != "c031"
        or revision != 17818
        or "fixed_updater_loader_sha256" not in bindings
    ):
        raise ValueError("Only the reviewed fixed Rev17818 loader has a C031 return path")
    if sha(profile_path(revision).read_bytes()) != digest_string(
        bindings.get("physical_profile_sha256")
    ) or source_identity() != digest_string(bindings.get("inspection_source_sha256")):
        raise ValueError("Reviewed inspection source or firmware profile differs")
    mode = document.get("inspection_mode", FULL_INSPECTION)
    if mode not in (FULL_INSPECTION, SHORT_RETURN, PRE_UPDATE_HISTORY):
        raise ValueError("Unknown reviewed inspection mode")
    history_source = None
    history_bindings = {name for name in bindings if name.startswith("maintenance_history_")}
    if mode == PRE_UPDATE_HISTORY:
        from aspex_manager.maintenance_history import source_hashes

        if (
            document.get("maintenance_history_authorized") is not True
            or document.get("physical_device_acceptance") is not False
            or revision != 17818
            or return_command != "c031"
            or history_bindings != {HISTORY_SOURCE_BINDING}
        ):
            raise ValueError("Separate fixed-loader pre-update history permission required")
        history_source = digest_string(bindings[HISTORY_SOURCE_BINDING])
        if history_source != sha(canonical(source_hashes())):
            raise ValueError("Maintenance history capture source differs from review")
    elif "maintenance_history_authorized" in document or history_bindings:
        raise ValueError("History permission belongs only to the explicit pre-update mode")
    original_digest = digest_string(bindings.get("original_sb_sha256"))
    prior_names = {name for name in bindings if name.startswith("prior_system_")}
    prior = None
    if mode == SHORT_RETURN:
        if return_command != "c031" or prior_names != set(PRIOR_SYSTEM_BINDINGS):
            raise ValueError(
                "Short return requires C031 and independently bound prior system reads"
            )
        hashes = tuple(digest_string(bindings[name]) for name in PRIOR_SYSTEM_BINDINGS)
        if hashes[3:] != (original_digest,) * 3:
            raise ValueError("All three prior system images must match the retained original SB")
        prior = PriorSystemReadback(
            hashes[0], hashes[1], hashes[2], (hashes[3], hashes[4], hashes[5])
        )
    elif prior_names:
        raise ValueError("Prior system evidence belongs only to the explicit short return mode")
    connection_binding, port = connection_selection(document, bindings)
    return Selection(
        path,
        expected,
        revision,
        port,
        digest_string(bindings.get("backup_raw_sha256")),
        digest_string(bindings.get("original_sb_sha256")),
        digest_string(bindings["fixed_updater_loader_sha256"])
        if "fixed_updater_loader_sha256" in bindings
        else None,
        "c031" if return_command is not None else None,
        str(mode),
        prior,
        history_source,
        connection_binding,
    )


def validate_loader(
    selected: Selection, receipt: bytes | None, log: bytes | None
) -> dict[str, object] | None:
    """Join optional execution evidence to the independent read permit, never issue one."""
    if selected.connection_binding not in (FIXED_CONNECTION, CURRENT_CONNECTION):
        raise ValueError("Unknown reviewed connection binding")
    if selected.connection_binding == CURRENT_CONNECTION:
        if selected.port_sha256 is not None or selected.loader_sha256 is None:
            raise ValueError("Current-loader connection requires fresh validated loading results")
    elif selected.port_sha256 is None:
        raise ValueError("Legacy fixed connection requires its reviewed port")
    if receipt is None and log is None and selected.loader_sha256 is None:
        return None
    if selected.loader_sha256 is None or receipt is None or log is None:
        raise ValueError("The reviewed loader and both loading-result files are required")
    if not 0 < len(receipt) <= 65536 or not 0 < len(log) <= MAX_LOADER_LOG:
        raise ValueError("The loading result exceeds its bounded size")
    record = decode_object(receipt)
    port = (
        digest_string(record.get("usb_port_sha256"))
        if selected.connection_binding == CURRENT_CONNECTION
        else selected.port_sha256
    )
    if port == "0" * 64:
        raise ValueError("A nonzero actual loading connection is required")
    expected: dict[str, object] = {
        "schema": "aspex.fixed-stock-updater-load.v1",
        "status": "rom-transfer-complete-awaiting-storage",
        "sb_sha256": FIXED_UPDATER_SHA256,
        "sb_bytes": FIXED_UPDATER_BYTES,
        "loader_sha256": selected.loader_sha256,
        "usb_port_sha256": port,
        "port_scheme": PORT_SCHEME,
        "rom_status_accepted": True,
        "worker_exit_observed": True,
        "worker_exit_code": 0,
        "updater_cdbs_sent": 0,
        "retry_attempted": False,
        "log_sha256": sha(log),
        "stock_updater_may_maintain_nand": True,
        "physical_device_acceptance": False,
    }
    if selected.revision != 17818:
        raise ValueError("Loading-result revision differs from the reviewed Rev17818 target")
    for key, value in expected.items():
        if type(record.get(key)) is not type(value) or record.get(key) != value:
            if key == "usb_port_sha256":
                raise ValueError(
                    "USB connection path (usb_port_sha256) does not match this reviewed package. "
                    "Manager has not sent updater commands. Keep the calculator connected and "
                    "preserve the loading results; do not retry or change ports. / "
                    "当前 USB 连接路径与审定包不符。Manager 尚未发送更新器命令。"
                    "请保持连接并保留加载结果，勿重试或换口。"
                )
            raise ValueError(
                f"Loading-result field '{key}' differs from this reviewed package / "
                f"加载结果字段 {key} 与审定包不符"
            )
    rom_path = digest_string(record.get("rom_path_sha256"))
    # The shipped Windows supervisor preserved the worker's CR, then appended
    # its own CRLF. Split only on LF so that legacy CRCRLF remains one event;
    # the receipt still binds the original bytes, including every delimiter.
    lines = log.split(b"\n")
    if lines[-1] == b"":
        lines.pop()
    lines = [line.removesuffix(b"\r").removesuffix(b"\r") for line in lines]
    if not 0 < len(lines) <= 16384 or any(
        not line or len(line) > 65536 or b"\r" in line for line in lines
    ):
        raise ValueError("Invalid bounded loader event log")
    events = [decode_object(line) for line in lines]
    results = [event for event in events if event.get("event") == "result"]
    exits = [event for event in events if event.get("event") == "worker-exit"]
    commands = [event for event in events if event.get("event") == "rom-command"]
    accepted = [event for event in events if event.get("event") == "rom-status-accepted"]
    if (
        len(results) != 2
        or len(exits) != 2
        or len(commands) != 1
        or len(accepted) != 1
        or results[0].get("status") != "rom-inspected-no-commands"
        or results[1].get("status") != expected["status"]
        or results[1].get("rom_status_accepted") is not True
        or type(results[1].get("updater_cdbs_sent")) is not int
        or results[1].get("updater_cdbs_sent") != 0
        or any(
            event.get("path_sha256") != rom_path
            or event.get("usb_port_sha256") != port
            or event.get("port_scheme") != PORT_SCHEME
            for event in results
        )
        or any(
            type(event.get("exit_code")) is not int
            or event.get("exit_code") != 0
            or event.get("exit_observed") is not True
            or event.get("reason") is not None
            or event.get("stderr") != ""
            for event in exits
        )
        or events[-2:] != [results[1], exits[1]]
        or events.index(exits[0]) != events.index(results[0]) + 1
        or events.index(exits[0]) >= events.index(commands[0])
        or events.index(commands[0]) >= events.index(accepted[0])
        or events.index(accepted[0]) >= events.index(results[1])
        or any(event.get("event") == "failure" for event in events)
    ):
        raise ValueError("The loader log lacks the completed supervised fixed transfer")
    command = commands[0]
    if (
        command.get("sb_sha256") != FIXED_UPDATER_SHA256
        or type(command.get("sb_bytes")) is not int
        or command.get("sb_bytes") != FIXED_UPDATER_BYTES
        or type(command.get("tag")) is not int
        or not 0 < int_value(command.get("tag")) <= 0xFFFFFFFF
        or type(accepted[0].get("tag")) is not int
        or accepted[0].get("tag") != command["tag"]
    ):
        raise ValueError("The loader log selects another fixed transfer")
    return record


def validate_connection(
    selected: Selection, receipt: bytes | None, log: bytes | None
) -> tuple[dict[str, object] | None, str]:
    """Derive this connection only after all fixed-loader and log checks pass."""
    loaded = validate_loader(selected, receipt, log)
    if selected.connection_binding == CURRENT_CONNECTION:
        if loaded is None:
            raise ValueError("This connection requires its completed fixed-loader results")
        return loaded, digest_string(loaded["usb_port_sha256"])
    assert selected.port_sha256 is not None
    return loaded, selected.port_sha256


def open_backup(path: Path, revision: int) -> BackupOwner:
    # These are retained content identities only. No existing provenance file
    # is rewritten or interpreted as permission for this newly observed updater.
    class SelectedBackup(BackupOwner):
        MEMBERS = (
            (f"Rev{revision}.bin", RAW_BYTES, RAW_BYTES),
            ("original.sb", 128, MAX_IMAGE_BYTES),
        )

    return SelectedBackup(path)


def verify_backup(owner: BackupOwner, selected: Selection) -> bytes:
    owner.check()
    handle = owner.files["original.sb"]
    original = owner.api.read(handle, owner.api.identity(handle).size)
    if (
        sha(original) != selected.original_sha256
        or not check(original, revision=selected.revision)["exact_original_image"]
    ):
        raise ValueError("Retained original SB differs from the exact reviewed stock profile")
    handle = owner.files[f"Rev{selected.revision}.bin"]
    digest = hashlib.sha256()
    for _ in range(RAW_BYTES // BLOCK_BYTES):
        block = owner.api.read_chunk(handle, BLOCK_BYTES)
        if len(block) != BLOCK_BYTES:
            raise ValueError("Retained original NAND is truncated")
        digest.update(block)
    if digest.hexdigest() != selected.raw_sha256:
        raise ValueError("Retained original NAND differs from independent review")
    owner.check()
    owner.verified = True
    return original


def _metadata_return_check(
    session: WindowsReadOnly,
    selected: Selection,
    publish: Callable[[str, bytes], None],
    guard: Callable[[], None],
) -> dict[str, object]:
    prior = selected.prior_system_readback
    if selected.mode != SHORT_RETURN or prior is None or selected.return_command != "c031":
        raise ValueError("An independently bound short return selection is required")
    guard()
    before = session.metadata()
    if sha(before.table) != prior.table_sha256:
        raise ValueError("Current logical metadata differs from the reviewed prior system reads")
    publish("logical-table.bin", before.table)
    publish("storage-identity.bin", session._identity)
    guard()
    if session.metadata() != before:
        raise OSError("Logical metadata changed during the short return check; no retry")
    guard()
    return {
        "schema": "aspex.windows.original-updater-return-check.v1",
        "inspection_mode": SHORT_RETURN,
        "endpoint": asdict(session._endpoint),
        "storage_identity_sha256": sha(session._identity),
        "logical_table_hex": before.table.hex(),
        "sectors": [list(pair) for pair in before.sectors],
        "metadata_checks_complete": True,
        "system_images_read_this_run": False,
        "prior_system_readback": {
            "review_sha256": prior.review_sha256,
            "trace_sha256": prior.trace_sha256,
            "logical_table_sha256": prior.table_sha256,
            "images": [
                {"tag": tag, "image_sha256": digest}
                for tag, digest in zip((0x50, 0x60, 0x70), prior.image_sha256, strict=True)
            ],
            "scope": "Earlier independently reviewed system-image reads, not this session",
        },
        "host_media_write_commands": 0,
        "physical_device_acceptance": False,
        "write_permission": False,
        "full_nand_backup": False,
        "updater_initialization_media_writes_excluded": False,
    }


def run(
    path: Path,
    expected_sha256: str,
    backup: Path,
    output: Path,
    trace_path: Path,
    *,
    loader_receipt: bytes | None = None,
    loader_log: bytes | None = None,
) -> dict[str, object]:
    if ownership._RETAINED_DEPLOYMENTS:
        raise OSError("Wait for the retained USB worker to exit before another operation")
    selected = load_selection(path, expected_sha256)
    loaded, port = validate_connection(selected, loader_receipt, loader_log)
    require_windows()
    with ExitStack() as owners:
        backup_owner = owners.enter_context(open_backup(backup, selected.revision))
        original = verify_backup(backup_owner, selected)
        directory = owners.enter_context(WindowsDirectory(output, create=True))
        trace_owner = owners.enter_context(WindowsDirectory(trace_path, create=True))
        trace = EventJournal(trace_path)
        if loaded is not None:
            assert loader_receipt is not None and loader_log is not None
            directory.publish("load-receipt.json", loader_receipt)
            directory.publish("loader-run.jsonl", loader_log)
        worker: WindowsReadWorker | None = None
        session: WindowsReadOnly | None = None
        history_raw: bytes | None = None
        try:
            if load_selection(path, expected_sha256) != selected:
                raise ValueError("The reviewed inspection selection changed before USB")
            backup_owner.check()
            worker_type = WindowsReturnWorker if selected.return_command else WindowsReadWorker
            worker = worker_type(None, trace, discover_port=port)
            endpoint = worker.endpoints()[0]
            if loaded is not None and endpoint.port_sha256 != loaded["usb_port_sha256"]:
                raise ValueError("The original updater is not on the loader's physical USB port")
            session = WindowsReadOnly(endpoint, trace, api=worker, owner_check=backup_owner.check)
            if selected.mode == PRE_UPDATE_HISTORY:
                from aspex_manager.maintenance_history import capture as capture_history
                from aspex_manager.maintenance_history import source_hashes
                from migration.maintenance_history import MAX_ARTIFACT

                history_raw = capture_history(session, selected.revision)
                if not isinstance(history_raw, bytes) or not 0 < len(history_raw) <= MAX_ARTIFACT:
                    raise ValueError("Invalid bounded maintenance history capture")
                backup_owner.check()
                if selected.history_source_sha256 != sha(canonical(source_hashes())):
                    raise ValueError("History capture source changed before return")
                result = {
                    "schema": "aspex.windows.maintenance-history-capture.v1",
                    "inspection_mode": PRE_UPDATE_HISTORY,
                    "endpoint": asdict(session._endpoint),
                    "storage_identity_sha256": sha(session._identity),
                    "system_images_read_this_run": False,
                    "write_permission": False,
                    "device_writes_performed": False,
                    "physical_device_acceptance": False,
                    "update_authorized": False,
                    "arm_performed": False,
                    "host_media_write_commands": 0,
                    "full_nand_backup": False,
                    "updater_initialization_media_writes_excluded": False,
                }
            elif selected.mode == SHORT_RETURN:
                result = _metadata_return_check(
                    session, selected, directory.publish, backup_owner.check
                )
            else:
                result = capture(
                    session, original, selected.revision, directory.publish, backup_owner.check
                )
            if selected.return_command:
                result.update(finish_inspection(session))
            session.close()
            session = None
            backup_owner.check()
            sealed = trace.seal()
            if history_raw is not None:
                backup_owner.check()
                directory.publish("maintenance-history.json", history_raw)
                result["maintenance_history"] = {
                    "file": "maintenance-history.json",
                    "bytes": len(history_raw),
                    "sha256": sha(history_raw),
                    "source_sha256": selected.history_source_sha256,
                    "session_closed": True,
                    "trace": sealed,
                }
            result.update(
                selection_sha256=selected.digest,
                connection_binding=selected.connection_binding,
                backup_raw_sha256=selected.raw_sha256,
                original_sb_sha256=selected.original_sha256,
                revision=selected.revision,
                backup_provenance_created=False,
                output=str(output.resolve()),
                trace=str(trace_path.resolve()),
            )
            if loaded is not None:
                assert loader_receipt is not None
                result["fixed_updater_load"] = {
                    "receipt_sha256": sha(loader_receipt),
                    "log_sha256": loaded["log_sha256"],
                    "loader_sha256": loaded["loader_sha256"],
                    "rom_path_sha256": loaded["rom_path_sha256"],
                    "physical_port_sha256": loaded["usb_port_sha256"],
                    "storage_port_matched": True,
                    "grants_permission": False,
                }
            directory.publish("result.json", canonical(result))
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
                retain_owners(
                    pending, owners, (backup_owner, directory, trace_owner, worker, session)
                )
                raise
            raise
