"""Physical cable inputs precede original SB execution; no guest is launched."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from emulator.linux_usb import PhysicalUSB
from emulator.ui import BootRSP, Panel, PanelArguments


class PhysicalBootTests(unittest.TestCase):
    def boot(self, *, qtest: bool, rejected_input: int = 0) -> tuple[list[str], Panel, Mock]:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        for name in ("model", "firmware", "seed"):
            (root / name).write_bytes(b"non-executable host fixture")
        panel = Panel(
            PanelArguments(
                binary=root / "model",
                candidate=root / "firmware",
                seed=root / "seed",
                out=root / "session",
                library_path=None,
                port=0,
                boot_seconds=10.0,
                hold_ms=180,
                release_ms=200,
                qtest_port=31002 if qtest else 0,
            )
        )
        events: list[str] = []
        rsp = Mock(spec=BootRSP)
        rsp.writes = 0
        rsp.run.side_effect = lambda _seconds: events.append("cpu-run")
        process = Mock()
        process.pid = 12345
        qmp = Mock()
        qmp.command.side_effect = lambda command: events.append(command)
        dispatch = Mock(side_effect=lambda *_args: events.append("original-sb"))

        def qtest_command(command: str) -> str:
            events.append(command)
            if rejected_input and len(events) == rejected_input:
                raise RuntimeError("Physical USB input rejected")
            return "OK"

        with (
            patch("emulator.ui.inspect", return_value=[]),
            patch("emulator.ui.stream_copy", return_value=(27, "fixture-sha256")),
            patch("emulator.ui.port", side_effect=[31000, 31001]),
            patch("emulator.ui.subprocess.Popen", return_value=process) as spawn,
            patch("emulator.ui.QMP", return_value=qmp),
            patch("emulator.ui.BootRSP", return_value=rsp),
            patch("emulator.ui.dispatch_updater", dispatch),
            patch.object(PhysicalUSB, "qtest", side_effect=qtest_command),
            patch.object(panel, "screenshot"),
            patch.object(panel, "save"),
        ):
            try:
                if rejected_input:
                    with self.assertRaisesRegex(RuntimeError, "Physical USB input rejected"):
                        panel.boot()
                else:
                    panel.boot()
            finally:
                if panel.errors is not None:
                    panel.errors.close()
            self.assertIn("-S", spawn.call_args.args[0])
        return events, panel, dispatch

    def test_device_id_and_disconnection_are_established_before_any_sb_execution(self) -> None:
        events, panel, dispatch = self.boot(qtest=True)
        physical = [
            "set_irq_in /machine/soc/pinctrl pin 60 1",
            "set_irq_in /machine/soc/usbphy host-connected 0 0",
            "set_irq_in /machine/soc/power vbus-present 0 0",
        ]
        self.assertEqual(events, [*physical, "original-sb", "cpu-run", "cont"])
        self.assertEqual(
            panel.report["pre_boot_physical_usb_inputs"],
            [{"command": command, "response": "OK"} for command in physical],
        )
        dispatch.assert_called_once()

    def test_rejected_physical_input_prevents_original_boot(self) -> None:
        for rejected_input in (1, 2, 3):
            with self.subTest(rejected_input=rejected_input):
                events, _panel, dispatch = self.boot(qtest=True, rejected_input=rejected_input)
                self.assertEqual(len(events), rejected_input)
                self.assertNotIn("cpu-run", events)
                self.assertNotIn("cont", events)
                dispatch.assert_not_called()

    def test_panel_without_qtest_does_not_claim_physical_inputs(self) -> None:
        events, panel, dispatch = self.boot(qtest=False)
        self.assertEqual(events, ["original-sb", "cpu-run", "cont"])
        self.assertNotIn("pre_boot_physical_usb_inputs", panel.report)
        dispatch.assert_called_once()


if __name__ == "__main__":
    unittest.main()
