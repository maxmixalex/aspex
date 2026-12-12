"""Normal model USB host transfers for the resident terminal output profile.

Uses the existing physical cable/host-staging transport. No guest register,
instruction, filesystem routine or evidence buffer is written by this observer.
"""

from __future__ import annotations

import struct
from pathlib import Path
from typing import Any

from emulator.linux_usb import PhysicalUSB
from emulator.ui import BootRSP
from emulator.usb_transport import HidHost
from finalizer.admission import Admission
from finalizer.output_host import FEATURE_BYTES, read_output
from tools.json_data import object_value


def wait_stop(rsp: BootRSP, state_address: int) -> list[dict[str, int]]:
    """Consume actual completion after ordinary scheduler ticks, with a bound."""
    observations = []
    for _ in range(100):
        value = rsp.word(state_address)
        observations.append({"value": value, "wire_seq": rsp.seq})
        if value not in (3, 4):
            break
        rsp.run(0.02)
    return observations


def collect(
    rsp: BootRSP,
    qtest_port: int,
    out: Path,
    admission: Admission,
    base: int,
    symbols: dict[str, int],
    result: dict[str, Any],
) -> dict[str, Any]:
    physical = PhysicalUSB(rsp, qtest_port)
    ready = (base + symbols["ax_stock_producer_output_check"]) & ~1
    rsp.bp(ready)
    stop = rsp.run(10)
    if stop.get("timeout") or rsp.reg(15) != ready:
        raise ValueError("Native output did not acquire its private USB controller")
    rsp.bp(ready, False)

    def sample(addresses: tuple[int, ...]) -> list[dict[str, int]]:
        return [
            {"address": address, "value": rsp.word(address), "wire_seq": rsp.seq}
            for address in addresses
        ]

    state_address = base + symbols["ax_finalizer_output_state"]
    admitted_address = base + symbols["ax_finalizer_output_admitted"]
    state = sample((state_address, admitted_address))
    if [row["value"] for row in state] != [3, 1]:
        raise ValueError("Native terminal output was not admitted")
    power_addresses = (
        0x80044000,
        0x800440B0,
        0x800440E0,
        0x80000020,
        0x80000170,
        0x80000030,
        0x80000040,
        0x80000050,
    )
    result.update(ready=state, power_before=sample(power_addresses))
    if result["power_before"][2]["value"] != 2:
        raise ValueError("Actual original POWER_RESET protection differs")
    physical.cable(True)
    result["physical_cable_inputs"] = physical.inputs

    class Host(HidHost):
        def read(self, address: int, count: int) -> bytes:
            if count == 0:
                return b""
            # DMA pointers are physical. RSP m is a virtual-memory view when
            # the original MMU is on. Observe SRAM through qtest's read-only
            # physical view, including save/restore of host staging pages.
            if 0 <= address < address + count <= 0x80000:
                data = bytes.fromhex(
                    physical.qtest(f"read {address:#x} {count:#x}").split("0x", 1)[1]
                )
                if len(data) != count:
                    raise ValueError("Short physical DMA observation")
                return data
            return super().read(address, count)

    host = Host(physical, out)
    host.delay = 0.003
    host.compact = True

    class Features:
        def set_report(self, kind: int, ident: int, data: bytes, timeout_ms: int = 2000) -> int:
            if (kind, ident, len(data), timeout_ms) != (3, 1, FEATURE_BYTES, 2000):
                raise ValueError("Unexpected output feature command")
            reply = host.control_data(struct.pack("<BBHHH", 0x21, 9, 0x301, 0, len(data)), data)
            if reply:
                raise ValueError("Unexpected control OUT status payload")
            return len(data)

        def get_report(self, kind: int, ident: int, length: int, timeout_ms: int = 2000) -> bytes:
            if (kind, ident, length, timeout_ms) != (3, 2, FEATURE_BYTES, 2000):
                raise ValueError("Unexpected output feature read")
            return host.control_data(struct.pack("<BBHHH", 0xA1, 1, 0x302, 0, length))

    try:
        host.enumerate_hid()
        expected_device = "120100020000004009120100000301020001"
        if object_value(host.log["hid"])["device_descriptor_hex"] != expected_device:
            raise ValueError("Unexpected resident output USB device descriptor")
        descriptor = bytes.fromhex(
            "0600ff0901a101150026ff00750885010901962004b10285020902962004b1028503090395018102c0"
        )
        actual = host.control_data(struct.pack("<BBHHH", 0x81, 6, 0x2200, 0, len(descriptor)))
        if actual != descriptor:
            raise ValueError("Unexpected resident output feature geometry")
        result["usb_receipt"] = read_output(Features(), admission, out / "usb-output")
        # GET_REPORT's host STATUS_OUT completion is not a scheduler barrier.
        # The native Main can still be in its ordinary one-tick sleep. Resume
        # naturally until it consumes that completion; never alter PC/timers.
        result["stop_wait_observations"] = wait_stop(rsp, state_address)
        result["stopped"] = sample(
            (
                state_address,
                admitted_address,
                0x80080140,
                0x80080148,
                0x80080158,
                0x800801B0,
                0x800801B8,
            )
        )
        values = [row["value"] for row in result["stopped"]]
        if values[:2] != [5, 1] or values[2] & 1 or any(values[3:]):
            raise ValueError("STOP did not close the actual resident DMA controller")
        result["power_after"] = sample(power_addresses)
        if result["power_after"][2]["value"] != 2:
            raise ValueError("Original power protection changed during output")
    finally:
        host.finish_log()
    return result
