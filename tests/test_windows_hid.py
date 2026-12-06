"""Windows FFI ownership faults; no native Windows driver is exercised here."""

from __future__ import annotations

import unittest
from unittest.mock import patch

from aspex_manager.windows import Device, PendingInput, WindowsHid

DEVICE = Device("fixture", 0x03F0, 0xD507, 1, 0xFF00, 1, 64, 64)
REPORT = bytes((1, 255)) + bytes(range(62))
PENDING = 0x103
CANCELLED = 0xC0000120


class FaultingApi:
    """Preserve the OVERLAPPED status transitions of the narrow Win32 boundary."""

    def __init__(self) -> None:
        self.connection: WindowsHid | None = None
        self.calls: list[str] = []
        self.queued = False
        self.read_interrupt = False
        self.cancel_interrupts = 0
        self.result_interrupts = 0
        self.wait_status = 0
        self.read_error = 0
        self.completion_error = 0
        self.unresolved = False
        self.error_code = 0
        self.bytes_read = 64
        self.event_failure = False

    def request(self) -> PendingInput:
        assert self.connection is not None
        request = self.connection._pending
        assert request is not None
        return request

    def open(self, path: str, *, writable: bool) -> int:
        assert path == DEVICE.path and writable
        return 7

    def create_event(self, *arguments: object) -> int | None:
        self.calls.append("event")
        if self.event_failure:
            self.error_code = 8
            return None
        return 55

    def close_handle(self, handle: int) -> int:
        request = self.connection._pending if self.connection else None
        assert request is None or not request.issued or request.completed
        self.calls.append(f"close {handle}")
        return 1

    def set_output(self, *arguments: object) -> int:
        self.calls.append("send")
        return 1

    def read_file(self, *arguments: object) -> int:
        request = self.request()
        assert request.issued and request.event == 55
        self.calls.append("read")
        if self.read_error:
            self.error_code = self.read_error
            return 0
        if self.queued or self.read_interrupt:
            request.overlapped.internal = PENDING
            self.error_code = 997
            if self.read_interrupt:
                raise KeyboardInterrupt("first interruption after queueing")
            return 0
        request.data.raw = REPORT
        request.count.value = self.bytes_read
        return 1

    def wait(self, *arguments: object) -> int:
        self.calls.append("wait")
        return self.wait_status

    def cancel(self, *arguments: object) -> int:
        self.calls.append("cancel")
        if self.cancel_interrupts:
            self.cancel_interrupts -= 1
            raise KeyboardInterrupt("second interruption in cancellation")
        return 1

    def get_result(self, *arguments: object) -> int:
        request = self.request()
        blocking = arguments[-1] == 1
        self.calls.append("drain" if blocking else "result")
        if self.result_interrupts:
            self.result_interrupts -= 1
            raise KeyboardInterrupt("second interruption in completion")
        if self.unresolved:
            request.overlapped.internal = PENDING
            self.error_code = 996
            return 0
        if blocking or self.completion_error:
            request.overlapped.internal = CANCELLED
            self.error_code = self.completion_error or 995
            return 0
        request.overlapped.internal = 0
        request.data.raw = REPORT
        request.count.value = self.bytes_read
        return 1

    def get_error(self) -> int:
        return self.error_code

    def error(self, operation: str, code: int | None = None) -> OSError:
        return OSError(self.error_code if code is None else code, operation)


def connection(api: FaultingApi) -> WindowsHid:
    with (
        patch("aspex_manager.windows.Api", return_value=api),
        patch("aspex_manager.windows.describe", return_value=DEVICE),
    ):
        result = WindowsHid(DEVICE)
    api.connection = result
    return result


class WindowsHidOwnershipTests(unittest.TestCase):
    def test_immediate_and_queued_completion_release_event_once(self) -> None:
        for queued in (False, True):
            with self.subTest(queued=queued):
                api = FaultingApi()
                api.queued = queued
                client = connection(api)
                self.assertEqual(client.read_report(), REPORT)
                self.assertIsNone(client._pending)
                self.assertNotIn("cancel", api.calls)
                self.assertEqual(api.calls.count("close 55"), 1)
                client.close()
                client.close()
                self.assertEqual(api.calls.count("close 7"), 1)

    def test_timeout_cancels_and_drains_before_event_close(self) -> None:
        api = FaultingApi()
        api.queued = True
        api.wait_status = 258
        client = connection(api)
        with self.assertRaises(TimeoutError):
            client.read_report(0.01)
        self.assertEqual(api.calls, ["event", "read", "wait", "cancel", "drain", "close 55"])
        self.assertIsNone(client._pending)
        client.close()

    def test_interrupted_read_return_already_has_a_durable_owner(self) -> None:
        api = FaultingApi()
        api.read_interrupt = True
        client = connection(api)
        with self.assertRaisesRegex(KeyboardInterrupt, "first interruption"):
            client.read_report()
        self.assertEqual(api.calls, ["event", "read", "cancel", "drain", "close 55"])
        self.assertIsNone(client._pending)
        client.close()

    def test_second_interruption_does_not_skip_completion(self) -> None:
        for interrupted in ("cancel", "result"):
            with self.subTest(interrupted=interrupted):
                api = FaultingApi()
                api.read_interrupt = True
                api.cancel_interrupts = int(interrupted == "cancel")
                api.result_interrupts = int(interrupted == "result")
                client = connection(api)
                with self.assertRaisesRegex(KeyboardInterrupt, "first interruption"):
                    client.read_report()
                self.assertGreaterEqual(api.calls.count("cancel"), 2)
                self.assertEqual(api.calls[-2:], ["drain", "close 55"])
                self.assertIsNone(client._pending)
                client.close()

    def test_unresolved_cleanup_retains_memory_and_prevents_handle_close(self) -> None:
        api = FaultingApi()
        api.queued = True
        api.wait_status = 258
        api.unresolved = True
        client = connection(api)
        with self.assertRaises(OSError):
            client.read_report()
        owned = client._pending
        self.assertIsNotNone(owned)
        with self.assertRaisesRegex(OSError, "owns this connection"):
            client.read_report()
        with self.assertRaisesRegex(OSError, "owns this connection"):
            client.send_report(REPORT)
        with self.assertRaises(OSError):
            client.close()
        self.assertIs(client._pending, owned)
        self.assertEqual(client.handle, 7)
        self.assertNotIn("close 55", api.calls)
        self.assertNotIn("close 7", api.calls)
        api.unresolved = False
        client.close()
        self.assertEqual(api.calls[-2:], ["close 55", "close 7"])
        self.assertIsNone(client._pending)
        self.assertIsNone(client.handle)

    def test_native_failures_and_short_report_release_completed_requests(self) -> None:
        for failure in ("event", "read", "completion", "short"):
            with self.subTest(failure=failure):
                api = FaultingApi()
                api.event_failure = failure == "event"
                api.read_error = 5 if failure == "read" else 0
                api.completion_error = 995 if failure == "completion" else 0
                api.queued = failure == "completion"
                api.bytes_read = 3 if failure == "short" else 64
                client = connection(api)
                with self.assertRaises(OSError):
                    client.read_report()
                self.assertIsNone(client._pending)
                self.assertNotIn("cancel", api.calls)
                self.assertEqual(api.calls.count("close 55"), int(failure != "event"))
                client.close()

    def test_large_finite_deadline_does_not_overflow_before_native_wait(self) -> None:
        api = FaultingApi()
        client = connection(api)
        self.assertEqual(client.read_report(1e308), REPORT)
        client.close()


if __name__ == "__main__":
    unittest.main()
