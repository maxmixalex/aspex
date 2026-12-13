"""Wire batching preserves records and keeps post-boot guest writes forbidden."""

import gzip
import json
import tempfile
import unittest
from pathlib import Path
from typing import TextIO, cast
from unittest.mock import MagicMock, patch

from emulator.observer_transport import ObservedRSP


class ObservedWire(unittest.TestCase):
    def test_byte_time_and_close_boundaries_preserve_every_record(self) -> None:
        with (
            tempfile.TemporaryDirectory() as directory,
            patch("emulator.observer_transport.check_reserve"),
            patch("emulator.observer_transport.RSP.__init__", return_value=None),
            patch("emulator.observer_transport.time.monotonic", return_value=0.0) as clock,
        ):
            out = Path(directory)
            rsp = ObservedRSP(0, out)
            observed = MagicMock(wraps=rsp.log)
            rsp.log = cast(TextIO, observed)
            rows = [("tx", "m100,10"), ("rx", "a" * 40000), ("rx", "b" * 40000)]
            for direction, body in rows[:2]:
                rsp.record(direction, body)
            observed.flush.assert_not_called()
            rsp.record(*rows[2])
            observed.flush.assert_called_once()
            clock.return_value = 0.25
            rows.append(("tx", "p0"))
            rsp.record(*rows[-1])
            self.assertEqual(observed.flush.call_count, 2)
            rows.append(("rx", "尾部"))
            rsp.record(*rows[-1])
            self.assertEqual(observed.flush.call_count, 2)
            rsp.close()
            with gzip.open(out / "rsp-wire.jsonl.gz", "rt", encoding="utf-8") as stream:
                actual = stream.read()
            expected = "".join(
                json.dumps({"seq": seq, "direction": direction, "body": body}) + "\n"
                for seq, (direction, body) in enumerate(rows, 1)
            )
            self.assertEqual(actual, expected)

    def test_sealed_transport_rejects_writes_before_logging_or_sending(self) -> None:
        with (
            tempfile.TemporaryDirectory() as directory,
            patch("emulator.observer_transport.check_reserve"),
            patch("emulator.observer_transport.RSP.__init__", return_value=None),
            patch("emulator.observer_transport.RSP.send") as send,
        ):
            out = Path(directory)
            rsp = ObservedRSP(0, out)
            rsp.sealed = True
            for body in ("M100,1:00", "X100,1:a", "P0=00", "G00", "Z0,100,2", "c100"):
                with self.assertRaises(RuntimeError):
                    rsp.send(body)
            send.assert_not_called()
            self.assertEqual(rsp.seq, 0)
            rsp.send("c")
            send.assert_called_once_with("c")
            rsp.close()
            with gzip.open(out / "rsp-wire.jsonl.gz", "rt", encoding="utf-8") as stream:
                self.assertEqual(
                    json.loads(stream.read()), {"seq": 1, "direction": "tx", "body": "c"}
                )
