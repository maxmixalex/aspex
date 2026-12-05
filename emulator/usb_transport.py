"""Original-OS HID Program transport over EmuGII virtual transfers.

This sends normal SET_REPORT and interrupt-IN transfers. Staging bytes are
saved and restored while the CPU is stopped by the inherited USB host helper.
No original-system parser, file routine or application entry is called by the
host. The consumer is the original main-OS USB task. Importing an ordinary
installer Program does not itself install or execute its native AXF package.
"""

import hashlib
import re
import struct
import time


def make_host_class(base_host):
    class HidHost(base_host):
        physical_staging_read = None
        observe_dispatch = False

        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self.dispatch_breakpoints = set()

        def run(self, seconds=None):
            result = super().run(seconds)
            while self.observe_dispatch and not result.get("timeout"):
                pc = self.rsp.reg(15)
                if pc not in (0x13FC1E, 0x1401A6):
                    break
                event = {"pc": hex(pc), "r0_r1_r2_r3": [self.rsp.reg(i) for i in range(4)]}
                pointer = self.rsp.reg(4 if pc == 0x13FC1E else 1)
                event["packet_hex"] = self.read(pointer, 62).hex()
                self.log.setdefault("original_dispatch_observation", []).append(event)
                self.rsp.bp(pc, False)
                self.dispatch_breakpoints.discard(pc)
                result = super().run(seconds)
            return result

        def read(self, address, count):
            if self.physical_staging_read and 0x78000 <= address < 0x80000:
                return self.physical_staging_read(address, count)
            return super().read(address, count)

        def state(self, full=False):
            state = {
                "pc": hex(self.rsp.reg(15)),
                "usb": {
                    hex(x): hex(self.word(0x80080000 + x))
                    for x in (
                        0x140,
                        0x144,
                        0x148,
                        0x154,
                        0x158,
                        0x1AC,
                        0x1B0,
                        0x1B8,
                        0x1BC,
                        0x1C0,
                        0x1C4,
                        0x1C8,
                    )
                },
            }
            if full:
                state["power_phy"] = {
                    hex(x): hex(self.word(x))
                    for x in (
                        0x80044000,
                        0x80044010,
                        0x800440B0,
                        0x800440F0,
                        0x8007C000,
                        0x8007C030,
                        0x8007C040,
                    )
                }
                state["os_transport"] = self.rsp.read(0x11488, 0x58).hex()
            return state

        def observe_control_out(self, event, seconds=4):
            """Wait for this SET_REPORT's EP0 OUT prime, ignoring other stores.

            ENDPTPRIME is shared by all endpoints. A write watchpoint can stop
            before or after an unrelated prime, so one stop is not evidence
            that EP0 OUT is ready. Only the original ENDPTSTAT bit decides.
            The watchpoint schedules ordinary host DATA delivery; each step
            executes the next real guest instruction, with no CPU patching.
            """
            deadline = time.monotonic() + seconds
            observations = event.setdefault("out_prime_observations", [])
            installed = True  # control_data arms it before sending SETUP.
            try:
                while True:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise RuntimeError(
                            "original driver did not prime control OUT before deadline"
                        )
                    stop = self.run(remaining)
                    observation = {
                        "stop": stop,
                        "pc": hex(self.rsp.reg(15)),
                        "endptstat_before_step": hex(self.word(0x800801B8)),
                    }
                    observations.append(observation)
                    event["out_prime_observation"] = observation
                    if self.word(0x800801B8) & 1:
                        return
                    if stop.get("timeout"):
                        raise RuntimeError(
                            "original driver did not prime control OUT before deadline"
                        )
                    watched = re.search(
                        r"(?:watch|awatch|rwatch):([0-9a-fA-F]+);", stop.get("reason", "")
                    )
                    if not watched or int(watched.group(1), 16) != 0x800801B0:
                        raise RuntimeError(
                            "unexpected stop while observing control OUT prime: " + str(stop)
                        )
                    self.rsp.command("z2,800801b0,4")
                    installed = False
                    observation["step"] = self.rsp.command("s")
                    observation["endptstat_after_step"] = hex(self.word(0x800801B8))
                    if self.word(0x800801B8) & 1:
                        return
                    # An IN/other-endpoint/zero PRIME store is legal. Re-arm
                    # and let the original driver reach the EP0 OUT store.
                    if self.rsp.command("Z2,800801b0,4") != "OK":
                        raise RuntimeError("cannot continue observing control OUT prime")
                    installed = True
            finally:
                if installed:
                    self.rsp.command("z2,800801b0,4")

        def control_data(self, setup, data=None):
            # The model's host transfer interface does not itself reject a
            # SETUP before device initialization. Avoid DMA into a zero QH
            # base when the original OS has not started its USB controller.
            if not self.word(0x80080158):
                raise RuntimeError("original OS has not initialized USB ENDPOINTLISTADDR")
            if len(setup) != 8:
                raise ValueError("8-byte USB setup required")
            size = int.from_bytes(setup[6:8], "little")
            device_to_host = bool(setup[0] & 0x80)
            if data is not None and (device_to_host or len(data) != size):
                raise ValueError("control OUT length mismatch")
            event = {"kind": "HID-control", "setup": setup.hex(), "before": self.state()}
            self.log["transactions"].append(event)
            # Deliver SET_REPORT data as soon as the original driver primes
            # the OUT endpoint. Running a complete scheduler timeslice between
            # SETUP and DATA lets the stock event task consume its old report.
            # A hardware watchpoint supplies host scheduling only: no register,
            # instruction or guest buffer is rewritten by this observation.
            watch_out = not device_to_host and bool(size)
            if watch_out and self.rsp.command("Z2,800801b0,4") != "OK":
                raise RuntimeError("cannot observe original OUT endpoint prime")
            self.write(0x804, int.from_bytes(setup[:4], "little"))
            self.write(0x808, int.from_bytes(setup[4:], "little"))
            self.write(0x800, 0x80000000)
            if not device_to_host and size:
                self.observe_control_out(event)
                self.wait_ready(0, False, 4)
                self.staged(0, False, data)
                self.run()
            self.wait_ready(0, True, 4)
            response = self.staged(0, True)
            self.run()
            if device_to_host:
                self.wait_ready(0, False, 4)
                self.staged(0, False, b"")
                self.run()
            event.update(response_hex=response.hex(), after=self.state())
            if data is not None:
                event["out_hex"] = data.hex()
            self.save()
            return response

        def enumerate_hid(self):
            device = self.control_data(bytes.fromhex("8006000100001200"))
            if len(device) != 18 or device[:2] != b"\x12\x01":
                raise RuntimeError("invalid device descriptor")
            self.control_data(bytes.fromhex("0005010000000000"))
            cfg = self.control_data(bytes.fromhex("8006000200000900"))
            size = int.from_bytes(cfg[2:4], "little")
            cfg = self.control_data(struct.pack("<BBHHH", 0x80, 6, 0x200, 0, size))
            endpoint = None
            i = 0
            while i < len(cfg):
                n = cfg[i]
                if n < 2 or i + n > len(cfg):
                    raise RuntimeError("invalid configuration descriptor")
                if cfg[i + 1] == 5 and cfg[i + 3] & 3 == 3 and cfg[i + 2] & 0x80:
                    endpoint = cfg[i + 2] & 15
                i += n
            if endpoint is None:
                raise RuntimeError("no HID interrupt-IN endpoint")
            self.ep_in = endpoint
            self.control_data(struct.pack("<BBHHH", 0, 9, cfg[5], 0, 0))
            self.control_data(bytes.fromhex("210a000000000000"))
            self.log["hid"] = {
                "device_descriptor_hex": device.hex(),
                "configuration_descriptor_hex": cfg.hex(),
                "interrupt_in": endpoint,
            }
            self.save()

        def send_report(self, data):
            if len(data) != 64:
                raise ValueError("64-byte HID report required")
            return self.control_data(bytes.fromhex("2109010200004000"), data)

        def read_report(self, timeout=4):
            self.wait_ready(self.ep_in, True, timeout)
            data = self.staged(self.ep_in, True)
            self.run()
            self.log["transactions"].append({"kind": "HID-IN", "report_hex": data.hex()})
            self.save()
            return data

        def read_until_done(self, timeout=120):
            result = []
            deadline = time.monotonic() + timeout
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise RuntimeError("HID command completion timed out")
                # The final response follows original-OS parsing and file
                # writes. Its budget is the command deadline, not the short
                # per-report ACK budget used while streaming the request.
                packet = self.read_report(timeout=remaining)
                result.append(packet)
                if len(packet) == 64 and packet[:3] == b"\x01\xff\x00":
                    return result

        def send_message(self, data):
            # The original receive stream uses 62 bytes/report; continuation
            # and wraparound are also covered by main-OS Program imports.
            responses = []
            if self.observe_dispatch:
                for pc in (0x13FC1E, 0x1401A6):
                    if pc not in self.dispatch_breakpoints:
                        self.rsp.bp(pc)
                        self.dispatch_breakpoints.add(pc)
            for index, offset in enumerate(range(0, len(data), 62)):
                part = data[offset : offset + 62]
                # Original 0x13b394 increments the continuation sequence and
                # skips 0xff back to 1. Only the first report uses zero.
                sequence = 0 if index == 0 else 1 + (index - 1) % 254
                self.send_report(bytes((1, sequence)) + part.ljust(62, b"\0"))
                if offset + 62 < len(data):
                    responses.append(self.read_report())
            responses += self.read_until_done()
            return responses

        def handshake(self):
            first = self.send_message(bytes.fromhex("feaa"))
            second = self.send_message(bytes.fromhex("ff"))
            self.log["handshake_reports"] = [[x.hex() for x in first], [x.hex() for x in second]]
            self.save()

        def put_program(self, name, source):
            if not re.fullmatch(r"[A-Z][A-Z0-9]{0,7}", name):
                raise ValueError("use a 1..8 character uppercase Program name")
            name_bytes = name.encode("utf-16le")
            source_bytes = source.encode("utf-16le")
            if len(source_bytes) > 0xFFFFFFFF - 4 - len(name_bytes):
                raise ValueError("Program source exceeds the u32 message-length representation")
            body = bytes((6, len(name_bytes), 0, 0x3C)) + name_bytes + source_bytes
            message = bytes((0xF7, 1)) + struct.pack(">I", len(body)) + body
            result = self.send_message(message)
            upload = {
                "name": name,
                "source_bytes": len(source_bytes),
                "source_sha256": hashlib.sha256(source_bytes).hexdigest(),
                "message_hex": message.hex(),
                "reports": [x.hex() for x in result],
            }
            self.log["program_upload"] = upload
            self.log.setdefault("program_uploads", []).append(upload)
            self.save()
            return result

        def get_program(self, name):
            if not re.fullmatch(r"[A-Z][A-Z0-9]{0,7}", name):
                raise ValueError("use a 1..8 character uppercase Program name")
            name_bytes = name.encode("utf-16le")
            body = bytes((6, len(name_bytes), 0, 0)) + name_bytes
            response = self.send_message(bytes((0xF8, 1)) + struct.pack(">I", len(body)) + body)
            chunks, needed = bytearray(), None
            for report in response:
                if len(report) != 64 or report[0] != 1:
                    continue
                data = report[2:]
                if needed is None:
                    if data[:2] != b"\xf7\x01":
                        continue
                    needed = 6 + int.from_bytes(data[2:6], "big")
                    if needed < 10:
                        raise RuntimeError("original USB response reports no matching Program")
                chunks.extend(data)
                if len(chunks) >= needed:
                    return bytes(chunks[:needed])
            raise RuntimeError("no complete Program response")

    return HidHost
