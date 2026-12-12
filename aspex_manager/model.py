"""Desktop orchestration of the maintained original-OS emulator workflows."""

from __future__ import annotations

import json
import logging
import os
import time
from collections.abc import Callable
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import dataclass
from functools import partial
from pathlib import Path

from aspex_manager.control import prepare_control
from aspex_manager.operations import prepare_stream_packages
from aspex_manager.packages import inspect as inspect_package
from catalog.tools.observe_catalog import CatalogObserver
from emulator import save_profile
from emulator.program_stream import StreamObserver
from emulator.ui import Panel, PanelArguments
from emulator.usb_import import main as import_programs
from firmware.sb_gate import inspect
from tools.json_data import load_object, object_value, str_value
from tools.model_identity import check_model

LOGGER = logging.getLogger(__name__)


@dataclass
class ModelConfig:
    path: Path
    binary: Path
    binary_receipt: Path
    firmware: Path
    seed: Path
    bootstrap_build: Path
    runtime: Path
    runtime_build: Path
    sessions: Path
    library_path: Path | None = None

    @classmethod
    def load(cls, path: Path) -> ModelConfig:
        path = path.resolve(strict=True)
        data = load_object(path)
        if data.get("schema") != "aspex.desktop-model.v1":
            raise ValueError("Unsupported emulator configuration")

        def resolve(key: str) -> Path:
            return (path.parent / str_value(data[key], key)).resolve()

        config = cls(
            path,
            resolve("binary"),
            resolve("binary_receipt"),
            resolve("firmware"),
            resolve("seed"),
            resolve("bootstrap_build"),
            resolve("runtime"),
            resolve("runtime_build"),
            resolve("sessions"),
            resolve("library_path") if data.get("library_path") else None,
        )
        check_model(config.binary, config.binary_receipt, require_usb_inputs=True)
        return config

    def save(self) -> None:
        data: dict[str, object] = {"schema": "aspex.desktop-model.v1"}
        for key in (
            "binary",
            "binary_receipt",
            "firmware",
            "seed",
            "bootstrap_build",
            "runtime",
            "runtime_build",
            "sessions",
            "library_path",
        ):
            value = getattr(self, key)
            if value is None:
                continue
            if not isinstance(value, Path):
                raise TypeError("Model configuration paths must be Path objects")
            try:
                data[key] = os.path.relpath(value, self.path.parent)
            except ValueError:
                data[key] = str(value)
        temporary = self.path.with_suffix(".tmp")
        temporary.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        temporary.replace(self.path)


class Model:
    def __init__(self, config: ModelConfig) -> None:
        self.config = config
        self.panel: Panel | None = None
        self.current_run: Path | None = None
        self.last_frame = b""

    def new_directory(self, label: str) -> Path:
        self.config.sessions.mkdir(parents=True, exist_ok=True)
        name = (
            time.strftime("%Y%m%dT%H%M%S", time.gmtime())
            + f"-{time.time_ns() % 1000000000:09d}-{label}"
        )
        return self.config.sessions / name

    def boot(self, *, qtest_port: int = 0) -> dict[str, object]:
        if self.panel is not None:
            raise RuntimeError("The calculator environment is already running")
        args = PanelArguments(
            binary=self.config.binary,
            candidate=self.config.firmware,
            seed=self.config.seed,
            out=self.new_directory("panel"),
            library_path=self.config.library_path,
            port=0,
            boot_seconds=10.0,
            hold_ms=180,
            release_ms=200,
            qtest_port=qtest_port,
        )
        panel = Panel(args)
        try:
            panel.boot()
        except BaseException:
            panel.close()
            raise
        self.panel = panel
        self.current_run = panel.out
        return {"running": True, "physical_device": False, "session": str(panel.out)}

    def frame(self) -> bytes:
        panel = self.panel
        if panel is not None and panel.alive():
            self.last_frame = panel.screenshot()
        elif self.current_run is not None:
            pictures = list(self.current_run.glob("*.png"))
            if pictures:
                newest = max(pictures, key=lambda path: path.stat().st_mtime_ns)
                candidate = newest.read_bytes()
                if candidate.startswith(b"\x89PNG\r\n\x1a\n"):
                    self.last_frame = candidate
        return self.last_frame

    def action(self, request: dict[str, object]) -> dict[str, bool]:
        if self.panel is None:
            raise RuntimeError("Start the calculator environment first")
        return self.panel.action(request)

    def save_and_stop(self) -> dict[str, object]:
        panel = self.panel
        if panel is None:
            return {"running": False}
        try:
            self._save_panel(panel)
        except BaseException as error:
            # A failed observer can leave breakpoints or a stopped target.
            # Keep this working session for diagnosis, but never promote it
            # over the last confirmed seed or accept further input into it.
            panel.report["shutdown_error"] = repr(error)
            self.panel = None
            try:
                panel.close()
            except Exception:
                LOGGER.exception("Closing the failed emulator save session failed")
            raise
        try:
            self.last_frame = panel.screenshot(force=True)
        except Exception as error:
            LOGGER.exception("The saved emulator workspace screenshot failed")
            panel.report["shutdown_screenshot_error"] = repr(error)
        try:
            panel.close()
        finally:
            self.panel = None
        self.config.seed = panel.nand
        self.config.save()
        return {
            "running": False,
            "original_save_completed": True,
            "checkpoint": str(self.config.seed),
            "physical_device": False,
        }

    def _save_panel(self, panel: Panel) -> None:
        """Observe the original save; the caller owns target failure cleanup."""
        if panel.rsp is None or panel.qmp is None:
            raise RuntimeError("The emulator control connection is unavailable")
        # Ordinary keys leave the app and establish Home. Application-level
        # Save remains the app's explicit user action, as on the calculator.
        panel.action({"kind": "key", "key": "esc"})
        panel.action({"kind": "button", "name": "home"})
        rsp, qmp = panel.rsp, panel.qmp
        with panel.qmp_lock:
            rsp.wait_running(0.001)
            gate: dict[str, object] = {}
            sections = inspect(self.config.firmware.read_bytes(), gate)
            revision = save_profile.select_revision(sections)
            selected = save_profile.binding(revision)
            panel.report["shutdown_profile"] = save_profile.verify(rsp, sections, revision=revision)
            observer = StreamObserver(rsp, panel.out, {}, [])
            observer.begin_persistence(
                selected.functions,
                selected.checkpoints,
                entry_guard=partial(save_profile.live_entry_guard, revision=revision),
            )
            try:
                for key in ("shift", "esc"):
                    for down in (True, False):
                        # QEMU accepts physical input only while running.
                        # A save breakpoint can race that delivery; process
                        # the observed stop and retry without altering state.
                        for _ in range(1000):
                            if rsp.reg(15) in observer.active:
                                observer.process()
                            rsp.send("c")
                            if not object_value(qmp.command("query-status")).get("running"):
                                rsp.wait_running(0.001)
                                continue
                            try:
                                qmp.command(
                                    "input-send-event",
                                    events=[
                                        {
                                            "type": "key",
                                            "data": {
                                                "down": down,
                                                "key": {"type": "qcode", "data": key},
                                            },
                                        }
                                    ],
                                )
                                break
                            except RuntimeError as error:
                                if "VM not running" not in str(error):
                                    raise
                                rsp.wait_running(0.001)
                        else:
                            raise RuntimeError("Could not deliver the normal OFF key")
                        observer.until_virtual(300000, True)
                deadline = time.monotonic() + 180
                while True:
                    state = observer.persistence_status()
                    assessment = save_profile.assess(state, revision=revision)
                    panel.report["original_save"] = state
                    panel.report["original_save_assessment"] = assessment
                    if assessment["completed"]:
                        if not assessment["successful"]:
                            raise RuntimeError("The original OS reported a failed save")
                        break
                    if time.monotonic() >= deadline:
                        raise TimeoutError(
                            "The original OS save did not reach its completion boundary"
                        )
                    observer.until(0.1)
                observer.suspend()
                rsp.run(0.5)
            finally:
                observer.save(force=True)
                panel.save()

    def install(
        self,
        data: bytes,
        progress: Callable[[str], None],
        *,
        output: Path | None = None,
    ) -> dict[str, object]:
        package = inspect_package(data)
        if package.kind == "AXAPP":
            return self.send_app(data, progress, output=output)
        if package.kind == "AXRT" and data != self.config.runtime.read_bytes():
            raise ValueError(
                "This model receipt is bound to its supplied Runtime. Select the matching AXRT or create a configuration with the new Runtime build receipt."
            )
        if package.app_id is not None:
            self.check_newer_version(package.app_id, package.version)
        output = output.resolve() if output is not None else self.new_directory("install")
        output.mkdir(parents=True)
        if self.panel is not None:
            progress("Saving the original calculator workspace")
            self.save_and_stop()
        plan = prepare_stream_packages([data], output / "programs")
        self.current_run = output / "run"
        arguments = [
            *self.import_arguments(self.current_run),
            "--imports",
            str_value(plan["manifest"]),
            "--execute-stream",
            "--usb-ui",
        ]
        progress(f"Installing {package.name} through bounded original-OS Program transfers")
        report = self.run_import(arguments, output, progress)
        stream = object_value(report["stream"], "installation execution")
        if not stream.get("completed"):
            raise RuntimeError("The installer did not verify execution of every Program")
        self.accept_checkpoint(progress)
        return {
            **plan,
            "transferred": True,
            "executed": True,
            "physical_device": False,
            "receipt": str(output / "run" / "run.json"),
            "original_os_save_verified": True,
        }

    def send_app(
        self,
        data: bytes,
        progress: Callable[[str], None],
        *,
        output: Path | None = None,
        name: str | None = None,
    ) -> dict[str, object]:
        """Receive one complete new workspace through the original F7 path.

        The maintained importer checks the live directory and aliases before
        sending, and verifies all sections afterwards. This operation does not
        replace an existing workspace and does not execute its first START.
        """
        package = inspect_package(data)
        if package.kind != "AXAPP":
            raise ValueError("send-app requires a complete executable-bearing .axapp")
        output = output.resolve() if output is not None else self.new_directory("app-receive")
        output.mkdir(parents=True)
        if self.panel is not None:
            progress("Saving the original calculator workspace")
            self.save_and_stop()
        source = output / "incoming.axapp"
        source.write_bytes(data)
        self.current_run = output / "run"
        arguments = [*self.import_arguments(self.current_run), "--restore-app", str(source)]
        if name is not None:
            arguments += ["--app-name", name]
        progress(f"Receiving the complete {name or package.name} App through original USB")
        report = self.run_import(arguments, output, progress)
        if not report.get("app_workspace_restored"):
            raise RuntimeError("The original App receiver did not verify the imported workspace")
        self.accept_checkpoint(progress)
        return {
            "kind": "AXAPP",
            "workspace_name": name or package.name,
            "app_id": package.app_id,
            "transferred": True,
            "executed": False,
            "physical_device": False,
            "original_os_save_verified": True,
            "receipt": str(output / "run" / "run.json"),
            "next_step": "Open Apps, select the received workspace, and press START to install and run its independent AXF.",
        }

    def check_newer_version(self, app_id: int, version: int) -> None:
        """Avoid an unnecessary upload when a loaded App proves the old version.

        Unloaded original App objects do not expose their bodies here. The
        Runtime's installation gate remains authoritative for every package.
        """
        panel = self.panel
        if panel is None or panel.rsp is None:
            return
        with panel.qmp_lock:
            panel.rsp.wait_running(0.001)
            try:
                catalog = CatalogObserver.read_catalog(panel.rsp)
            finally:
                panel.rsp.send("c")
        for app in catalog["apps"]:
            header = app.get("body_header")
            if header and header[3] == app_id and header[4] >= version:
                raise ValueError(
                    "This application already has the same or a newer version. Choose a newer AXF to update it."
                )

    def manage(
        self,
        action: str,
        app_id: int | None,
        progress: Callable[[str], None],
        *,
        output: Path | None = None,
        name: str = "AXSETUP",
    ) -> dict[str, object]:
        plan = prepare_control(action, app_id, name)
        output = output.resolve() if output is not None else self.new_directory("manage")
        output.mkdir(parents=True)
        if self.panel is not None:
            progress("Saving the original calculator workspace")
            self.save_and_stop()
        self.current_run = output / "run"
        arguments = [
            *self.import_arguments(self.current_run),
            "--execute-control",
            plan.action,
            "--name",
            plan.name,
        ]
        if plan.app_id is not None:
            arguments.extend(["--app-id", str(plan.app_id)])
        progress("Running the management operation through the original USB Program interface")
        report = self.run_import(arguments, output, progress)
        if not report.get("native_control_executed"):
            raise RuntimeError("The management operation did not return through the original OS")
        self.accept_checkpoint(progress)
        return {
            "operation": plan.action,
            "app_id": plan.app_id,
            "result": report.get("control_result"),
            "transferred": True,
            "executed": True,
            "physical_device": False,
            "original_os_save_verified": True,
            "receipt": str(output / "run" / "run.json"),
        }

    def import_arguments(self, run: Path) -> list[str]:
        arguments = [
            "--out",
            str(run),
            "--seed",
            str(self.config.seed),
            "--firmware",
            str(self.config.firmware),
            "--binary",
            str(self.config.binary),
            "--binary-receipt",
            str(self.config.binary_receipt),
            "--build-dir",
            str(self.config.bootstrap_build),
            "--runtime",
            str(self.config.runtime),
            "--runtime-build",
            str(self.config.runtime_build),
        ]
        if self.config.library_path:
            arguments.extend(["--library-path", str(self.config.library_path)])
        return arguments

    def run_import(
        self, arguments: list[str], output: Path, progress: Callable[[str], None]
    ) -> dict[str, object]:
        with (output / "console.txt").open("w", encoding="utf-8") as log:
            with redirect_stdout(log), redirect_stderr(log):
                try:
                    result = import_programs(arguments, progress=progress)
                except SystemExit as error:
                    raise RuntimeError(
                        "The original-OS operation failed its input validation; see console.txt"
                    ) from error
        report = load_object(output / "run" / "run.json")
        if result or report.get("error"):
            raise RuntimeError(
                f"Original-OS operation failed: {report.get('error', 'see run.json')}"
            )
        if not report.get("checkpoint_raw_verified"):
            raise RuntimeError("The operation did not verify its saved environment")
        assessment = object_value(report.get("original_save_assessment"), "original OS save")
        if not assessment.get("completed") or not assessment.get("successful"):
            raise RuntimeError("The original OS did not confirm a successful workspace save")
        return report

    def accept_checkpoint(self, progress: Callable[[str], None]) -> None:
        if self.current_run is None:
            raise RuntimeError("No completed operation is available")
        self.config.seed = self.current_run / "nand-checkpoint.bin.gz"
        self.config.save()
        progress("Operation completed; starting the saved original OS")
        self.boot()

    def close(self) -> None:
        if self.panel is not None:
            self.panel.close()
            self.panel = None
