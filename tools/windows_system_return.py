"""Independent, once-only return after a complete V2 system transaction."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from aspex_manager.inspection import (
    CURRENT_CONNECTION,
    FIXED_UPDATER_SHA256,
    Selection,
    validate_loader,
)
from finalizer.windows_output import _Pipe
from firmware.compatibility import check as firmware_check
from tools.json_data import decode_object, object_value, str_value
from tools.model_deploy_journal import canonical, sha
from tools.windows_replica_rewrite_admission import _document, _require
from tools.windows_system_replicas import ORDER, State, SystemPlan, Transaction
from tools.windows_system_replicas_admission import SOURCE_FILES as WRITE_SOURCES
from tools.windows_system_replicas_admission import _hashes, _nonzero
from tools.windows_system_replicas_admission import source_identity as writer_identity
from tools.windows_updater import Endpoint, StorageApi
from tools.windows_updater_return import CDB, WindowsReturnWorker
from tools.windows_updater_worker import _worker

if TYPE_CHECKING:
    from tools.usb_journal import EventJournal

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = "aspex.windows.completed-system-return-admission.v2"
RETURN_MARKER = "completed-system-return-attempt.json"
SOURCE_FILES = tuple(
    sorted(
        {
            *WRITE_SOURCES,
            "aspex_manager/system_replicas_return.py",
            "tools/windows_system_return.py",
        }
    )
)


def source_identity() -> str:
    return sha(canonical({name: sha((ROOT / name).read_bytes()) for name in SOURCE_FILES}))


def completed_history(plan: SystemPlan, history: tuple[bytes, ...]) -> State:
    _require(
        0 < len(history) <= 128 and sum(map(len, history)) <= 1048576,
        "Bounded complete V2 history required",
    )
    previous: State | None = None
    attempts: set[str] = set()
    for generation, raw in enumerate(history):
        _require(0 < len(raw) <= 8192, "Oversized saved state")
        value = decode_object(raw)
        _require(canonical(value) == raw, "Noncanonical saved state")
        Transaction._validate_state(value, generation, plan, previous)
        cursor, pending, attempt = value["cursor"], value["pending"], value["attempt"]
        assert type(cursor) is int and type(pending) is bool
        assert attempt is None or isinstance(attempt, str)
        if value["kind"] == "begin":
            assert isinstance(attempt, str)
            _require(attempt not in attempts, "Repeated attempt in completed history")
            attempts.add(attempt)
        previous = State(raw, generation, cursor, pending, attempt)
    assert previous is not None
    _require(
        previous.cursor == 3 and not previous.pending,
        "Return requires all three verified replicas and no pending attempt",
    )
    return previous


@dataclass(frozen=True)
class Admission:
    raw: bytes
    digest: str
    plan: SystemPlan
    history: tuple[bytes, ...]
    completion: bytes
    backup_contract: bytes
    loader_receipt: bytes
    loader_log: bytes
    state: State
    endpoint: Endpoint
    storage_identity_sha256: str
    output_directory: str
    backup_bindings: dict[str, str]

    def validate_bound(self) -> None:
        _require(
            inspect(
                self.raw,
                self.digest,
                self.plan,
                self.history,
                self.completion,
                self.backup_contract,
                self.loader_receipt,
                self.loader_log,
            )
            == self,
            "Completed return admission was substituted",
        )

    def check_device(self, api: StorageApi, handle: int) -> None:
        """Native final check on the same handle; never reads or writes a new image."""
        _require(
            api.endpoints() == (self.endpoint,)
            and sha(api.identity(handle)) == self.storage_identity_sha256,
            "Return endpoint or storage identity changed",
        )
        count = b"\xc0\x05" + bytes(14)
        table = b"\xc0\x05\x01" + bytes(13)
        _require(
            api.read(handle, count, 2) == self.plan.table[:2]
            and api.read(handle, table, len(self.plan.table)) == self.plan.table,
            "Current return table differs from the completed transaction",
        )
        for tag in ORDER:
            command = b"\xc0\x12" + bytes([tag]) + bytes(13)
            _require(
                api.read(handle, command, 4) == (2048).to_bytes(4, "big"),
                "Current return sector geometry differs",
            )
        _require(
            api.endpoints() == (self.endpoint,)
            and sha(api.identity(handle)) == self.storage_identity_sha256,
            "Return connection changed during metadata checks",
        )

    def marker(self) -> bytes:
        return canonical(
            {
                "schema": "aspex.windows.completed-system-return-attempt.v2",
                "transaction_sha256": self.plan.digest,
                "state_sha256": self.state.digest,
                "permission_sha256": self.digest,
                "completion_sha256": sha(self.completion),
                "cdb_hex": CDB.hex(),
                "retry_permitted": False,
            }
        )


def inspect(
    raw: bytes,
    expected_sha256: str,
    plan: SystemPlan,
    history: tuple[bytes, ...],
    completion: bytes,
    backup_contract: bytes,
    loader_receipt: bytes,
    loader_log: bytes,
) -> Admission:
    permit = _document(raw, expected_sha256, "Completed-system return permission")
    plan.validate()
    state = completed_history(plan, history)
    _require(
        permit.get("schema") == SCHEMA
        and permit.get("operation") == "return-completed-system"
        and permit.get("return_authorized") is True
        and permit.get("system_write_authorized") is False
        and permit.get("return_command") == "c031"
        and permit.get("retry_permitted") is False
        and permit.get("connection_binding") == CURRENT_CONNECTION
        and permit.get("revision") == 17818
        and firmware_check(plan.target)["revision"] == 17818
        and permit.get("source_sha256") == source_identity()
        and permit.get("writer_source_sha256") == writer_identity()
        and permit.get("transaction_sha256") == plan.digest
        and permit.get("completed_state_sha256") == state.digest
        and permit.get("target_sb_sha256") == sha(plan.target)
        and permit.get("target_full_sha256") == _hashes(plan.after)
        and permit.get("logical_table_sha256") == sha(plan.table)
        and permit.get("fixed_updater_sb_sha256") == FIXED_UPDATER_SHA256,
        "Separate exact completed-transaction return permission required",
    )
    _require(0 < len(completion) <= 65536, "Bounded actual completion receipt required")
    result = decode_object(completion)
    _require(
        result.get("schema") == "aspex.manager.system-replicas-complete.v2"
        and result.get("transaction_sha256") == plan.digest
        and result.get("state_sha256") == state.digest
        and result.get("permit_sha256") == _nonzero(permit.get("writer_permission_sha256"))
        and result.get("source_sha256") == writer_identity()
        and result.get("target_sha256") == _hashes(plan.after)
        and result.get("original_sha256") == _hashes(plan.originals)
        and result.get("all_three_replicas_verified") is True
        and result.get("worker_closed_successfully") is True
        and result.get("return_command_issued") is False
        and result.get("record_sha256")
        == sha(canonical({"transaction": plan.digest, "state": state.digest})),
        "Actual completed writer receipt and closed state must match",
    )
    _document(backup_contract, permit.get("backup_contract_sha256"), "Retained backup contract")
    fields = object_value(permit.get("endpoint"))
    _require(
        set(fields) == {"path", "instance_sha256", "port_sha256"}, "Exact return endpoint required"
    )
    endpoint = Endpoint(
        str_value(fields["path"]),
        _nonzero(fields["instance_sha256"]),
        _nonzero(fields["port_sha256"]),
    )
    endpoint.validate()
    identity = _nonzero(permit.get("storage_identity_sha256"))
    bindings = {
        key: _nonzero(value) for key, value in object_value(permit.get("backup_bindings")).items()
    }
    original = object_value(decode_object(plan.raw)["input_bindings"])
    _require(
        bindings.get("backup_raw_sha256") == original["backup_raw_sha256"]
        and bindings.get("device_instance_sha256") == endpoint.instance_sha256
        and bindings.get("physical_port_sha256") == endpoint.port_sha256
        and bindings.get("storage_identity_sha256") == identity
        and bindings.get("base_sha256") == sha(plan.base)
        and bindings.get("target_sha256") == sha(plan.target),
        "Return backup and connection bindings differ",
    )
    _nonzero(bindings.get("backup_receipt_sha256"))
    _require(
        sha(loader_receipt) == _nonzero(permit.get("loader_receipt_sha256"))
        and sha(loader_log) == _nonzero(permit.get("loader_log_sha256")),
        "Return requires the same complete Loader execution",
    )
    loaded = validate_loader(
        Selection(
            Path("completed-return"),
            expected_sha256,
            17818,
            None,
            str_value(original["backup_raw_sha256"]),
            sha(plan.original_sb),
            loader_sha256=_nonzero(permit.get("fixed_updater_loader_sha256")),
            connection_binding=CURRENT_CONNECTION,
        ),
        loader_receipt,
        loader_log,
    )
    _require(
        loaded is not None and loaded["usb_port_sha256"] == endpoint.port_sha256,
        "Return endpoint differs from the actual Loader connection",
    )
    output = str_value(permit.get("output_directory"))
    _require(bool(output) and "\0" not in output, "One unique return output required")
    return Admission(
        raw,
        expected_sha256,
        plan,
        history,
        completion,
        backup_contract,
        loader_receipt,
        loader_log,
        state,
        endpoint,
        identity,
        output,
        bindings,
    )


class WindowsCompletedReturnWorker(WindowsReturnWorker):
    def __init__(self, admitted: Admission, journal: EventJournal) -> None:
        admitted.validate_bound()
        self._completed_return = admitted
        super().__init__(admitted.endpoint, journal)

    def _process_spec(self, child: _Pipe) -> tuple[Callable[..., None], tuple[object, ...]]:
        return _worker, (child, self._endpoint, None, True, False, self._completed_return)
