"""Run a natural, model-only cold start of an exact read-only F candidate.

The seed must be the stopped result of an exact three-replica model install.
Default operation verifies inputs only; --execute starts one new model copy.
The only post-boot input is an ordinary QMP F6 down/up. Completion is a
diagnostic park, never original SAVE/OFF, full removal or physical acceptance.
The separate --usb-admission-only mode reads original USB RAM at first F entry
and stops before F executes; it sends no keys and invokes no USB service.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import time
import traceback
from collections.abc import Callable
from pathlib import Path
from typing import Any

from emulator import ui
from finalizer.observation import Bindings, FenceObserver, require
from finalizer.usb_admission import AdmissionCaptured
from tools.model_checkpoint import NAND_BYTES, digest, source_stream
from tools.model_identity import check_model
from tools.model_protocol import RunStop, port
from tools.run_resources import atomic_json

ROOT = Path(__file__).resolve().parents[1]
SOURCE_FILES = (
    "finalizer/observe.py",
    "finalizer/observation.py",
    "finalizer/raw_directory.py",
    "finalizer/file_identity.py",
    "finalizer/content.py",
    "finalizer/event_codec.py",
    "finalizer/fault_chain.py",
    "finalizer/stock_tasks.py",
    "finalizer/usb_admission.py",
    "finalizer/update_io.py",
    "finalizer/name_evidence.py",
    "migration/msc_v2_records.py",
    "finalizer/pager_identity.py",
    "finalizer/profile.py",
    "emulator/ui.py",
    "emulator/observer_transport.py",
    "emulator/linux_usb.py",
    "emulator/input_keys.py",
    "tools/model_protocol.py",
    "tools/model_identity.py",
    "tools/model_install.py",
    "tools/model_checkpoint.py",
    "tools/run_resources.py",
    "firmware/sb_gate.py",
    "firmware/compatibility.py",
    "firmware/host_load.py",
    "emulator/sources.lock.json",
)


def installed_seed(seed: Path, receipt_path: Path, candidate: Bindings) -> dict[str, Any]:
    report = json.loads(receipt_path.read_text())
    require(report["schema"] == "aspex.runtime.model-install.v1", "Installer receipt schema")
    require(
        report["status"] == "installed-and-readback-verified" and not report.get("error"),
        "Installer did not complete",
    )
    require(
        report["exit_code"] == 0 and report["seed_unchanged"], "Installer did not close normally"
    )
    require(
        report["candidate_sha256"] == candidate.data["candidate_sha256"],
        "Installed a different candidate",
    )
    require(
        not report["data_volume_formatted"] and not report["input_seed_overwritten"],
        "Unexpected install scope",
    )
    transfers = report["usb_session"]["firmware_transfers"]
    require(
        len(transfers) == 3 and {row["tag"] for row in transfers} == {"0x50", "0x60", "0x70"},
        "Incomplete system-drive set",
    )
    sectors = (candidate.candidate.stat().st_size + 2047) // 2048
    for row in transfers:
        require(
            row["matches_input"]
            and row["original_bytes_sha256"] == candidate.data["candidate_sha256"]
            and not row["read_only"]
            and row["sector_size"] == 2048
            and row["writes"] == row["reads"] == sectors,
            "Incomplete exact replica transfer",
        )
    sha = hashlib.sha256()
    count = 0
    with source_stream(seed) as stream:
        while block := stream.read(1024 * 1024):
            sha.update(block)
            count += len(block)
    require(
        count == NAND_BYTES and sha.hexdigest() == report["nand"]["after_sha256"],
        "Seed differs from stopped installed NAND",
    )
    return {
        "receipt": str(receipt_path),
        "receipt_sha256": digest(receipt_path),
        "seed": str(seed),
        "seed_sha256": digest(seed),
        "raw_bytes": count,
        "raw_sha256": sha.hexdigest(),
        "candidate_sha256": report["candidate_sha256"],
        "replicas": transfers,
        "provenance_only": True,
    }


def install_observer(
    bindings: Bindings,
    holders: list[Any],
    *,
    raw_directory: bool = False,
    file_identity: bool = False,
    usb_admission_only: bool = False,
) -> type[ui.BootRSP]:
    original = ui.BootRSP

    class NaturalFenceRSP(ui.BootRSP):
        def __init__(self, tcp_port: int, out: Path) -> None:
            super().__init__(tcp_port, out)
            self.fence_observer: FenceObserver | None = None
            # Publish before observer construction: every startup failure must
            # still close the transport and any partially opened journal.
            holders.append(self)
            self.fence_observer = FenceObserver(
                self,
                bindings,
                out,
                raw_directory=raw_directory,
                file_identity=file_identity,
                usb_admission_only=usb_admission_only,
            )

        def run(self, seconds: float) -> RunStop:
            observer = self.fence_observer
            assert observer is not None
            deadline = time.monotonic() + seconds
            result: RunStop = {"timeout": True, "reason": "bounded natural F observation"}
            while time.monotonic() < deadline:
                pc = self.reg(15)
                if pc in observer.active:
                    observer.process(pc)
                    if observer.done:
                        return {"timeout": False, "reason": "diagnostic park"}
                    continue
                result = super().run(max(0.001, min(0.05, deadline - time.monotonic())))
                if not result["timeout"] and self.reg(15) not in observer.active:
                    require(
                        not usb_admission_only or not getattr(self, "sealed", False),
                        "Early USB admission stopped outside its F entry",
                    )
                    # Preserve the original SB CALL return sentinel. No call
                    # target/argument or returned register is supplied here.
                    return result
            if usb_admission_only:
                raise TimeoutError("Early USB admission did not reach F entry before deadline")
            # A breakpoint stop may already have been consumed by process(),
            # including its ordinary step, when that work exhausts this slice.
            # Only the immediate unowned-stop branch above returns a stop;
            # never replay a consumed T05 as a new post-boot exception.
            return {"timeout": True, "reason": "bounded natural F observation"}

    ui.__dict__["BootRSP"] = NaturalFenceRSP
    return original


def wait_for(
    rsp: ui.BootRSP, observer: FenceObserver, predicate: Callable[[], bool], seconds: float
) -> None:
    deadline = time.monotonic() + seconds
    while not predicate():
        require(not observer.done, "F parked before the requested observation")
        require(time.monotonic() < deadline, "Natural F observation deadline exceeded")
        result = rsp.run(min(0.1, deadline - time.monotonic()))
        require(
            result["timeout"]
            or result["reason"] == "diagnostic park"
            or rsp.reg(15) in observer.active,
            "Unexpected post-boot stop: " + result["reason"],
        )


def boot_handoff(panel: ui.Panel) -> dict[str, Any]:
    assert panel.rsp is not None and panel.qmp is not None
    initial = panel.qmp.command("query-status")
    require(isinstance(initial, dict) and isinstance(initial.get("running"), bool), "QMP run state")
    assert isinstance(initial, dict)
    try:
        if initial["running"]:
            panel.rsp.wait_running(0.001)
        else:
            # QMP cont may hit a breakpoint without an outstanding RSP
            # continue. An optional stop packet is not a required second reply.
            panel.rsp.receive(0.01)
    except TimeoutError:
        status = panel.qmp.command("query-status")
        require(
            isinstance(status, dict) and status.get("running") is False,
            "Boot handoff timed out while model was still running",
        )
    return {"initial_running": initial["running"], "paused_pc": panel.rsp.reg(15)}


def advance_virtual(rsp: ui.BootRSP, observer: FenceObserver, microseconds: int) -> dict[str, int]:
    start = rsp.word(0x8001C0C0)
    deadline = time.monotonic() + 30
    while (elapsed := (rsp.word(0x8001C0C0) - start) & 0xFFFFFFFF) < microseconds:
        require(time.monotonic() < deadline, "Ordinary input virtual interval timed out")
        result = rsp.run(0.01)
        require(
            result["timeout"]
            or result["reason"] == "diagnostic park"
            or rsp.reg(15) in observer.active,
            "Unexpected stop while observing ordinary input",
        )
    return {"start_us": start, "elapsed_us": elapsed, "requested_us": microseconds}


def deliver_input_edge(panel: ui.Panel, observer: FenceObserver, down: bool) -> dict[str, Any]:
    """Retry only an explicit paused-VM rejection, retaining all pending stops."""
    assert panel.rsp is not None and panel.qmp is not None
    rsp, qmp = panel.rsp, panel.qmp
    start = rsp.word(0x8001C0C0)
    deadline = time.monotonic() + 30
    attempts = 0
    while True:
        pc = rsp.reg(15)
        if pc in observer.active:
            observer.process(pc)
        before = rsp.word(0x8001C0C0)
        elapsed = (before - start) & 0xFFFFFFFF
        require(
            elapsed <= 50000 and time.monotonic() < deadline,
            "Ordinary input delivery exceeded clock bounds",
        )
        attempts += 1
        rsp.send("c")
        try:
            response = qmp.command(
                "input-send-event",
                events=[
                    {"type": "key", "data": {"down": down, "key": {"type": "qcode", "data": "f6"}}}
                ],
            )
        except RuntimeError as error:
            if not str(error).startswith("QMP input-send-event:") or "VM not running" not in str(
                error
            ):
                raise
            rsp.wait_running(0.001)
            observer.record(
                "physical_input_rejected_paused",
                down=down,
                attempt=attempts,
                elapsed_us=elapsed,
                error=str(error),
            )
            continue
        # No retry after an accepted or uncertain request. The real trace is
        # checked by the caller, independently of QMP's empty success response.
        rsp.wait_running(0.001)
        end = rsp.word(0x8001C0C0)
        result = {
            "down": down,
            "attempts": attempts,
            "qmp_response": response,
            "start_us": start,
            "accepted_upper_bound_us": end,
            "retry_elapsed_us": elapsed,
            "post_request_observation_us": (end - before) & 0xFFFFFFFF,
            "virtual_budget_us": 50000,
        }
        observer.record("physical_input_accepted", **result)
        return result


def physical_f6(panel: ui.Panel, observer: FenceObserver) -> dict[str, Any]:
    """Ordinary down/up with bounded explicit-rejection retries and real trace."""
    assert panel.rsp is not None and panel.qmp is not None
    rsp, qmp = panel.rsp, panel.qmp
    trace = panel.out / "physical-key-trace.log"
    require(
        not trace.exists() and re.fullmatch(r"/[a-zA-Z0-9_./-]+", str(trace)) is not None,
        "Input trace requires a fresh unambiguous path",
    )
    event = "input_event_key_qcode"
    state = qmp.command("human-monitor-command", **{"command-line": "info trace-events " + event})
    require(
        isinstance(state, str) and state.strip() == event + " : state 0", "Input trace unavailable"
    )
    for command in ("logfile " + str(trace), "log trace:" + event):
        answer = qmp.command("human-monitor-command", **{"command-line": command})
        require(answer in ("", None), "Input trace setup failed")
    state = qmp.command("human-monitor-command", **{"command-line": "info trace-events " + event})
    require(
        isinstance(state, str) and state.strip() == event + " : state 1", "Input trace not enabled"
    )

    def edges() -> tuple[bytes, list[bool]]:
        with trace.open("rb") as stream:
            raw = stream.read(1025)
        require(len(raw) <= 1024, "Input trace bound")
        found = re.findall(
            rb"^input_event_key_qcode con -1, key qcode f6, down ([01])\r?$", raw, re.MULTILINE
        )
        require(len(found) == len(raw.splitlines()), "Unexpected input trace line")
        return raw, [value == b"1" for value in found]

    press = deliver_input_edge(panel, observer, True)
    _, dispatched = edges()
    require(dispatched == [True], "Accepted F6 press lacks exactly one actual input trace")
    hold = advance_virtual(rsp, observer, 180000)
    release_edge = deliver_input_edge(panel, observer, False)
    raw, dispatched = edges()
    require(dispatched == [True, False], "Accepted F6 release lacks exactly one actual input trace")
    release = advance_virtual(rsp, observer, 200000)
    final_raw, final_edges = edges()
    require(final_raw == raw and final_edges == dispatched, "Input trace changed after release")
    result = {
        "method": "QMP input-send-event with explicit paused-rejection retry and actual trace",
        "key": "f6",
        "observed_edges": dispatched,
        "press": press,
        "release": release_edge,
        "hold_progress": hold,
        "after_release_progress": release,
        "trace_path": str(trace),
        "trace_bytes": len(raw),
        "trace_sha256": hashlib.sha256(raw).hexdigest(),
        "exact_physical_edge_timestamps_observed": False,
        "ordinary_qmp_input": True,
    }
    observer.record("physical_f6_complete", **result)
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate-dir", type=Path, required=True)
    parser.add_argument(
        "--inspect-only",
        action="store_true",
        help="Check only the complete SB and source-bound point map",
    )
    parser.add_argument("--binary", type=Path)
    parser.add_argument("--binary-receipt", type=Path)
    parser.add_argument("--seed", type=Path)
    parser.add_argument("--install-receipt", type=Path)
    parser.add_argument("--library-path", type=Path)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--execute", action="store_true")
    parser.add_argument(
        "--usb-admission-only",
        action="store_true",
        help="Read only original USB RAM at first F entry, then stop before F executes",
    )
    parser.add_argument(
        "--observe-raw-directory",
        action="store_true",
        help="Observe original raw slots and the actual zero terminator",
    )
    parser.add_argument(
        "--observe-file-identity",
        action="store_true",
        help="Bind actual read-only open/constructor/close to each raw SFN",
    )
    args = parser.parse_args()
    bindings = Bindings(args.candidate_dir)
    require(
        not args.usb_admission_only
        or (
            not (args.observe_raw_directory or args.observe_file_identity)
            and bindings.open_mode == "r"
        ),
        "Early USB admission requires the read-only candidate and no file-probe observation",
    )
    raw_points = bindings.raw_directory_points() if args.observe_raw_directory else {}
    require(
        not args.observe_file_identity or args.observe_raw_directory,
        "--observe-file-identity requires --observe-raw-directory",
    )
    file_points = bindings.file_identity_points() if args.observe_file_identity else {}
    io_points = bindings.original_io_points() if bindings.open_mode == "r+" else {}
    lock_points = (
        bindings.lock_fault_points()
        if bindings.open_mode == "r+" and "lock_fault_points" in bindings.data
        else {}
    )
    page_points = (
        bindings.expanded_page_points()
        if args.observe_file_identity
        and bindings.receipt["image_layout"] == "f4-single-page-expansion"
        else {}
    )
    require(
        not args.execute or args.observe_file_identity or args.usb_admission_only,
        "F5 execution requires --observe-file-identity for both content passes",
    )
    if args.inspect_only:
        require(not args.execute, "Inspect-only cannot execute")
        print(
            json.dumps(
                {
                    "candidate_sha256": bindings.data["candidate_sha256"],
                    "binding_sha256": digest(bindings.path),
                    "source_points": len(bindings.points),
                    "raw_directory_points": raw_points,
                    "file_identity_points": file_points,
                    "original_io_points": io_points,
                    "lock_fault_points": lock_points,
                    "expanded_page_points": page_points,
                    "model_started": False,
                }
            )
        )
        return 0
    if any(getattr(args, key) is None for key in ("binary", "seed", "install_receipt", "out")):
        parser.error("--binary, --seed, --install-receipt and --out are required")
    for name in ("binary", "seed", "install_receipt"):
        setattr(args, name, getattr(args, name).resolve(strict=True))
    model = check_model(args.binary, args.binary_receipt, require_usb_inputs=True)
    seed = installed_seed(args.seed, args.install_receipt, bindings)
    environment = {key: value for key, value in os.environ.items() if key.startswith("ASPEX_")}
    require(
        not set(environment) - {"ASPEX_MODEL_TCG_CACHE_MIB"},
        "Remove unrelated ASPEX environment before this isolated F run",
    )
    sources = {name: digest(ROOT / name) for name in SOURCE_FILES}
    report: dict[str, Any] = {
        "schema": "aspex.finalizer.natural-observation.v1",
        "model_only": True,
        "usb_admission_only": args.usb_admission_only,
        "candidate_sha256": bindings.data["candidate_sha256"],
        "binding_sha256": digest(bindings.path),
        "raw_directory_points": raw_points,
        "file_identity_points": file_points,
        "original_io_points": io_points,
        "lock_fault_points": lock_points,
        "stock_task_layout_bindings": bindings.data.get("stock_task_layout_bindings", {}),
        "expanded_page_points": page_points,
        "model": model,
        "installed_seed": seed,
        "sources": sources,
        "ASPEX_environment": environment,
        "completed": False,
        "full_uninstall_acceptance": False,
        "normal_off_performed": False,
        "physical_device_acceptance": False,
        "model_started": False,
        "finalization_errors": [],
    }
    args.out = args.out.resolve()
    if args.out.exists():
        raise FileExistsError("A new output directory is required: " + str(args.out))
    if not args.execute:
        args.out.mkdir(parents=True, exist_ok=False)
        atomic_json(args.out / "preflight.json", report)
        print(json.dumps({"verified": True, "model_started": False, "out": str(args.out)}))
        return 0
    holders: list[Any] = []
    original = install_observer(
        bindings,
        holders,
        raw_directory=args.observe_raw_directory,
        file_identity=args.observe_file_identity,
        usb_admission_only=args.usb_admission_only,
    )
    panel: ui.Panel | None = None
    observer: FenceObserver | None = None
    try:
        panel = ui.Panel(
            ui.PanelArguments(
                binary=args.binary,
                candidate=bindings.candidate,
                seed=args.seed,
                out=args.out,
                library_path=args.library_path,
                port=0,
                boot_seconds=5,
                hold_ms=150,
                release_ms=100,
                qtest_port=port(),
            )
        )
        atomic_json(args.out / "preflight.json", report)
        panel.boot()
        require(
            not args.usb_admission_only,
            "Early USB admission returned from boot without its expected entry stop",
        )
        report["model_started"] = True
        require(panel.rsp is not None and len(holders) == 1, "Missing original startup transport")
        observer = holders[0].fence_observer
        require(observer is not None, "Missing startup observer")
        assert observer is not None and panel.rsp is not None
        active_observer = observer
        report["boot_observer_handoff"] = boot_handoff(panel)
        wait_for(
            panel.rsp,
            observer,
            lambda: (
                active_observer.terminal is not None
                and (
                    active_observer.pass_number == 2
                    or active_observer.terminal["status"] != 0
                    or (
                        active_observer.file_state is not None
                        and active_observer.file_state["status"] != 0
                    )
                )
            ),
            1200,
        )
        require(
            observer.terminal is not None
            and observer.terminal["status"] == 0
            and observer.terminal["owns_handle"] == 0,
            "Inventory or close did not complete",
        )
        if bindings.open_mode == "r":
            require(
                observer.content is not None
                and observer.content.summary()["content_two_pass_proven"],
                "Both complete, stable original file-content passes are required",
            )
        else:
            require(
                observer.update_io is not None
                and len(observer.pass_summaries) == 2
                and observer.update_io.summary(
                    sum(row["files"]["successfully_closed"] for row in observer.pass_summaries)
                )["observed_update_open_close_pass"],
                "Both complete update-open/close identity passes are required",
            )
        ready = panel.screenshot(force=True)
        (args.out / "inventory-ready.png").write_bytes(ready)
        report["actual_panel_frame"] = {
            "path": str(args.out / "inventory-ready.png"),
            "sha256": hashlib.sha256(ready).hexdigest(),
        }
        report["f6_input"] = physical_f6(panel, observer)
        wait_for(panel.rsp, observer, lambda: active_observer.done, 60)
        report["assessment"] = observer.assessment()
        require(
            report["assessment"]["diagnostic_pass"], "Natural diagnostic acceptance checks failed"
        )
        report["completed"] = True
    except AdmissionCaptured:
        observer = holders[0].fence_observer if holders else None
        if not args.usb_admission_only or observer is None or observer.usb_admission is None:
            report["error"] = "Unexpected admission stop without complete USB RAM evidence"
        else:
            report["usb_admission"] = observer.usb_admission
            report["observation_complete"] = True
            report["stopped_before_first_f_instruction"] = True
            report["completed"] = observer.usb_admission["binding_prerequisites_match"]
    except Exception as error:  # noqa: BLE001 -- preserve evidence for any startup failure
        report["error"] = repr(error)
        report["traceback"] = traceback.format_exc()
    finally:
        # Adopt even when boot() failed before returning to this scope.
        if holders:
            observer = holders[0].fence_observer
        if observer is not None:
            if report.get("error"):
                observer.failed = str(report["error"])
            try:
                observer.close()
                report["assessment"] = observer.assessment()
            except Exception as error:  # noqa: BLE001 -- continue closing other owned resources
                report["finalization_errors"].append("observer: " + repr(error))
        if panel is not None:
            report["model_started"] = panel.process is not None
            try:
                panel.close()
                report["panel_closed"] = panel.closed
                report["panel_shutdown_errors"] = panel.report.get("shutdown_errors", [])
            except Exception as error:  # noqa: BLE001 -- continue closing other owned resources
                report["finalization_errors"].append("panel: " + repr(error))
        # A constructor failure may have created a transport that Panel never
        # received. Close it independently instead of leaving an open gzip.
        for transport in holders:
            try:
                transport.close()
                transport.s.close()
            except Exception as error:  # noqa: BLE001 -- record independent transport cleanup failure
                report["finalization_errors"].append("transport: " + repr(error))
        ui.__dict__["BootRSP"] = original
        report["sources_unchanged"] = sources == {
            name: digest(ROOT / name) for name in SOURCE_FILES
        }
        report["seed_unchanged"] = digest(args.seed) == seed["seed_sha256"]
        if (
            report["finalization_errors"]
            or not report["sources_unchanged"]
            or not report["seed_unchanged"]
        ):
            report["completed"] = False
        if panel is not None and args.out.is_dir():
            atomic_json(args.out / "report.json", report)
    print(
        json.dumps(
            {
                key: report.get(key)
                for key in ("completed", "error", "model_started", "finalization_errors")
            }
        )
    )
    return int(not report["completed"])


if __name__ == "__main__":
    raise SystemExit(main())
