"""Original-driver HP 39gII collection and a guarded stock-PPL RUN experiment.

The read-only actions use FE/FF, FA, F9 and F8. The explicit arithmetic action
adds one contextual EC F6 event after verifying the existing Program source.
It never uploads a Program, sends firmware data or runs native Aspex code.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections.abc import Callable
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from aspex_manager.backup import backup_device
from aspex_manager.protocol import DONE, ProtocolError, ReportTransport, StockClient, StockObject
from aspex_manager.windows import Device, WindowsHid, enumerate_devices

REV17818_IDENTITY = bytes.fromhex("fa010000000c000000007904201200000000")
ARITHMETIC_NAME = "ASPEX5"
ARITHMETIC_SOURCE = "EXPORT ASPEX5()\nBEGIN\nRETURN 2+3;\nEND;\n"
EC_F6 = bytes.fromhex("ec010000000105")


class ProbeArguments(argparse.Namespace):
    action: str
    out: Path
    backup: Path | None
    device_index: int | None


class JournalTransport:
    """Keep framing diagnostics without copying complete user data into JSON."""

    def __init__(self, transport: ReportTransport, events: list[dict[str, object]]) -> None:
        self.transport = transport
        self.events = events

    def send_report(self, data: bytes) -> None:
        event: dict[str, object] = {
            "direction": "out",
            "bytes": len(data),
            "prefix_hex": data[:12].hex(),
            "sha256": hashlib.sha256(data).hexdigest(),
            "completed": False,
        }
        self.events.append(event)
        self.transport.send_report(data)
        event["completed"] = True

    def read_report(self, timeout: float = 4) -> bytes:
        event: dict[str, object] = {"direction": "in", "timeout": timeout, "completed": False}
        self.events.append(event)
        data = self.transport.read_report(timeout)
        event.update(
            bytes=len(data),
            prefix_hex=data[:12].hex(),
            sha256=hashlib.sha256(data).hexdigest(),
            completed=True,
        )
        return data

    def close(self) -> None:
        self.transport.close()


def describe_device(device: Device) -> dict[str, int]:
    """Exclude the Windows instance path, which can contain a device identifier."""
    return {
        "vendor_id": device.vendor_id,
        "product_id": device.product_id,
        "usb_release": device.usb_release,
        "usage_page": device.usage_page,
        "usage": device.usage,
        "input_bytes": device.input_bytes,
        "output_bytes": device.output_bytes,
    }


def describe_object(item: StockObject) -> dict[str, object]:
    return {"kind": item.kind, "index": item.index, "name": item.name}


def collect_probe(client: StockClient, report: dict[str, object]) -> None:
    """Read identity and the ordinary USB object directory; do not read sources."""
    identity = client.identity()
    report["fa_identity_hex"] = identity.hex()
    report["known_rev17818_identity"] = identity == REV17818_IDENTITY
    directory = client.list_objects()
    report["objects"] = [describe_object(item) for item in directory]
    report["object_count"] = len(directory)
    report["complete_calculator_backup"] = False


def run_existing_arithmetic(
    client: StockClient,
    report: dict[str, object],
    confirm: Callable[[str], str] = input,
) -> None:
    """Send exactly one contextual RUN key after identity, source and user checks.

    The numeric result remains a visual observation. A successful USB response
    alone is not evidence of a returned numeric value or native execution.
    """
    report["execution_requested"] = False
    report["usb_command_completed"] = False
    report["arithmetic_result_verified"] = False
    identity = client.identity()
    report["fa_identity_hex"] = identity.hex()
    if identity != REV17818_IDENTITY:
        raise ProtocolError("This experiment requires the exact observed Rev 17818 identity")
    directory = client.list_objects()
    candidates = [item for item in directory if item.kind == 6 and item.name == ARITHMETIC_NAME]
    if len(candidates) != 1:
        raise ProtocolError("The existing ASPEX5 Program was not found uniquely; no RUN was sent")
    program = client.get_object(candidates[0])
    if program.source != ARITHMETIC_SOURCE:
        raise ProtocolError("ASPEX5 is not the exact harmless 2+3 source; no RUN was sent")
    report["verified_program"] = {
        "name": program.name,
        "source": program.source,
        "utf16_bytes": len(program.payload),
        "source_sha256": hashlib.sha256(program.payload).hexdigest(),
    }
    answer = confirm(
        "The existing ASPEX5 source is exactly RETURN 2+3.\n"
        "On the calculator, open the original Program Catalog (Shift, then 1),\n"
        "highlight ASPEX5, and leave the RUN menu visible. Do not press RUN.\n"
        "Type ASPEX5 here only after checking that exact selection: "
    )
    if answer != ARITHMETIC_NAME:
        raise RuntimeError("Selection was not confirmed; no RUN was sent")
    report["selection_confirmed_by_user"] = True
    report["execution_requested"] = True
    report["event_message_hex"] = EC_F6.hex()
    # send_message consumes the initial receipt before the firmware dispatches
    # the event, then waits for the original command's completion report.
    response = client.send_message(EC_F6, timeout=30)
    report["event_response_reports"] = [packet.hex() for packet in response]
    if len(response) != 2 or response[0][:3] != b"\x01\xff\xff" or not response[1].startswith(DONE):
        raise ProtocolError("Unexpected EC response; do not automatically repeat the RUN key")
    report["usb_command_completed"] = True
    report["expected_lcd_text"] = "ASPEX5 5"
    report["result_evidence_required"] = "Photograph the actual calculator display"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("probe", "backup", "run-existing-arithmetic"))
    parser.add_argument("--out", type=Path, required=True, help="new JSON evidence filename")
    parser.add_argument("--backup", type=Path, help="new stock-object backup filename")
    parser.add_argument("--device-index", type=int, help="explicit zero-based choice if needed")
    args = parser.parse_args(argv, namespace=ProbeArguments())
    if (args.action == "backup") != (args.backup is not None):
        parser.error("--backup is required only for the backup action")
    if args.device_index is not None and args.device_index < 0:
        parser.error("--device-index cannot be negative")
    if args.out.exists():
        parser.error("the evidence file already exists; choose a new --out filename")
    if args.backup is not None:
        if args.backup.exists():
            parser.error("the backup already exists; choose a new --backup filename")
        if args.backup.resolve() == args.out.resolve():
            parser.error("the backup and evidence files must have different names")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    report: dict[str, object] = {
        "schema": "aspex.windows-usb-probe.v1",
        "created_utc": datetime.now(UTC).isoformat(),
        "action": args.action,
        "physical_device_test": True,
        "native_execution": False,
        "program_upload": False,
        "firmware_write": False,
        "runtime_installation": False,
        "read_only": args.action != "run-existing-arithmetic",
        "success": False,
    }
    journal: list[dict[str, object]] = []
    report["usb_report_journal"] = journal
    client: StockClient | None = None
    code = 1
    try:
        print("Close HP Connectivity Kit. Keep the calculator connected and powered on.")
        devices = enumerate_devices()
        report["devices"] = [describe_device(device) for device in devices]
        if not devices:
            raise OSError("No original HP 39gII HID device was found")
        if args.device_index is None and len(devices) != 1:
            raise OSError("More than one calculator was found; select --device-index explicitly")
        index = args.device_index if args.device_index is not None else 0
        if index >= len(devices):
            raise ValueError("The selected device index does not exist")
        report["selected_device_index"] = index
        client = StockClient(JournalTransport(WindowsHid(devices[index]), journal))
        client.handshake()
        if args.action == "run-existing-arithmetic":
            run_existing_arithmetic(client, report)
            print("USB RUN completed. Photograph the actual result; expected display: ASPEX5 5.")
            print("Then press the calculator's OK key. No native Aspex code was executed.")
        elif args.action == "backup":
            assert args.backup is not None
            summary = backup_device(client, args.backup, print)
            report["backup"] = {**asdict(summary), "path": str(summary.path)}
            report["complete_calculator_backup"] = False
            print("Saved the listed stock USB objects. This does not include all App workspaces.")
        else:
            collect_probe(client, report)
            print("Read-only identity and object enumeration completed.")
        report["success"] = True
        code = 0
    except (OSError, ValueError, RuntimeError, EOFError) as error:
        report["error"] = str(error)
        print(f"Stopped: {error}", file=sys.stderr)
    except KeyboardInterrupt:
        report["error"] = "Interrupted by the user; an already sent event must not be replayed"
        print("Interrupted; no automatic retry will be attempted.", file=sys.stderr)
        code = 130
    finally:
        if client is not None:
            try:
                client.close()
            except OSError as error:
                report["close_error"] = str(error)
                report["success"] = False
                code = 1
        with args.out.open("x", encoding="utf-8") as stream:
            json.dump(report, stream, indent=2, ensure_ascii=False)
            stream.write("\n")
        print(f"Evidence: {args.out}")
    return code


if __name__ == "__main__":
    raise SystemExit(main())
