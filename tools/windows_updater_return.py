"""One fixed original C031 return after a separately admitted inspection.

The read transport's command whitelist is unchanged. A successful SCSI reply
accepts the original shutdown request; it does not prove a subsequent stock
boot or permit a retry after disconnection, timeout or worker failure.
"""

from __future__ import annotations

import ctypes
from collections.abc import Callable

from aspex_manager.windows import U32
from finalizer.windows_output import _Pipe
from tools.windows_updater import (
    SCSI_ADDRESS,
    SPT,
    PassThrough,
    StorageApi,
    WindowsReadOnly,
    packet,
    response,
)
from tools.windows_updater_worker import WindowsReadWorker, _worker

CDB = b"\xc0\x31" + bytes(14)


def return_packet(address: bytes) -> ctypes.Array[ctypes.c_char]:
    # Reuse the reviewed native layout and address checks. The returned
    # request has no data phase and cannot accept caller-selected commands.
    layout = packet(b"\xc0\x05" + bytes(14), 2, address, 7)
    original = PassThrough.from_buffer(layout)
    buffer = ctypes.create_string_buffer(original.data_offset)
    ctypes.memmove(buffer, layout, len(buffer))
    header = PassThrough.from_buffer(buffer)
    header.transfer = 0
    header.cdb[:] = CDB
    return buffer


def request_return(api: StorageApi, handle: int) -> None:
    """One synchronous buffered SPT; only a full successful response closes it."""
    address = api.query(handle, SCSI_ADDRESS, b"", 8)
    buffer = return_packet(address)
    before = buffer.raw
    returned = U32()
    if not api.control(
        handle, SPT, buffer, len(buffer), buffer, len(buffer), ctypes.byref(returned), None
    ):
        raise api.error("Original-updater return request; do not retry")
    # Zero payload still requires the complete fixed header/sense envelope.
    # A disconnect or short reply is never translated to successful return.
    if response(buffer, before, returned.value) != b"":
        raise OSError("Original-updater return unexpectedly supplied data")


class WindowsReturnWorker(WindowsReadWorker):
    """The inspected endpoint may receive one additional, fixed terminal action."""

    def _process_spec(self, child: _Pipe) -> tuple[Callable[..., None], tuple[object, ...]]:
        return _worker, (child, self._endpoint, self._discover_port, True)

    def return_to_stock(self, handle: int) -> None:
        self._require(handle)
        self._opened = False
        self._exchange(b"X", 0)
        self._shutdown(True)


def finish_inspection(session: WindowsReadOnly) -> dict[str, object]:
    """Consume the live inspected session without reopening or rediscovering it."""
    worker = session._api
    if not isinstance(worker, WindowsReturnWorker):
        raise TypeError("The reviewed inspection requires its dedicated return worker")
    if session._owner_check is not None:
        session._owner_check()
    session._check()
    assert session._handle is not None
    request: dict[str, object] = {
        "kind": "windows-updater-return",
        "cdb_hex": CDB.hex(),
        "requested_bytes": 0,
        "direction": "IN",
    }
    session._journal.append("transactions", [{**request, "phase": "issued"}])
    # No read, second return or recovery command can reuse this session even
    # when the native reply or subsequent worker close is uncertain.
    session._failed = True
    worker.return_to_stock(session._handle)
    session._handle = None
    session._journal.append("transactions", [{**request, "phase": "accepted"}])
    return {
        "updater_exit_command_accepted": True,
        "updater_exit_cdb": CDB.hex(),
        "updater_exit_worker_closed": True,
        "updater_exit_verified": False,
        "normal_stock_restart_verified": False,
        "safe_to_disconnect_established": False,
        "next_step": (
            "The original return request was accepted. Keep USB connected until the "
            "calculator shows its normal Home screen, then report the result. If it does "
            "not return, keep the files and connection; do not repeat the request. / "
            "原厂返回请求已被接受。请保持 USB 连接，等待计算器显示正常主界面并反馈结果。"
            "若未返回，请保留文件和连接，不要重复操作。"
        ),
    }
