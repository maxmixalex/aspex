"""Append-only USB evidence for long model transfers; never a resume grant.

An interrupted JSONL journal remains available for inspection. Only a sealed,
hashed journal can supply events to an acceptance audit. The original JSON log
format stays readable for historical evidence.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import os
import shutil
from collections.abc import Iterator, Mapping
from pathlib import Path

from tools.json_data import decode_object, int_value, list_value, object_value, str_value
from tools.model_checkpoint import digest

STREAMS = ("transactions", "staging", "mmio_writes")
SCHEMA = "aspex.usb-events.v1"
MAX_RECORD_BYTES = 1024 * 1024


class EventJournal:
    """Keep completed events on disk instead of retaining and rewriting them."""

    def __init__(self, directory: Path) -> None:
        self.path = directory / "usb-events.jsonl"
        self.sequence = 0
        self.counts = dict.fromkeys(STREAMS, 0)
        self.hasher = hashlib.sha256()
        self.failed = False
        self.sealed = False
        # Refuse reuse of an earlier run's evidence.
        with self.path.open("xb"):
            pass

    def append(self, stream: str, values: list[Mapping[str, object]]) -> None:
        if self.failed or self.sealed:
            raise RuntimeError("USB evidence journal is no longer writable")
        if stream not in STREAMS:
            raise ValueError("Unknown USB evidence stream")
        if not values:
            return
        try:
            with self.path.open("ab") as output:
                for value in values:
                    row = {"seq": self.sequence + 1, "stream": stream, "value": value}
                    raw = (json.dumps(row, separators=(",", ":")) + "\n").encode()
                    if len(raw) > MAX_RECORD_BYTES:
                        raise ValueError("USB evidence record exceeds the bounded record size")
                    if output.write(raw) != len(raw):
                        raise OSError("Short USB evidence write")
                    self.hasher.update(raw)
                    self.sequence += 1
                    self.counts[stream] += 1
                output.flush()
                os.fsync(output.fileno())
        except BaseException:
            # Never retry into an uncertain/partial tail or silently duplicate it.
            self.failed = True
            raise

    def receipt(self) -> dict[str, object]:
        return {
            "schema": SCHEMA,
            "path": self.path.name,
            "raw_sha256": self.hasher.hexdigest(),
            "records": self.sequence,
            "counts": dict(self.counts),
            "sealed": False,
        }

    def seal(self) -> dict[str, object]:
        if self.failed or self.sealed:
            raise RuntimeError("USB evidence journal cannot be sealed")
        raw_digest = self.hasher.hexdigest()
        if digest(self.path) != raw_digest:
            raise ValueError("USB evidence changed before sealing")
        compressed = self.path.with_suffix(".jsonl.gz")
        # x mode preserves earlier evidence; the raw journal survives every error.
        with self.path.open("rb") as source, compressed.open("xb") as destination:
            with gzip.GzipFile(fileobj=destination, mode="wb", mtime=0, compresslevel=1) as target:
                shutil.copyfileobj(source, target, 1024 * 1024)
            destination.flush()
            os.fsync(destination.fileno())
        with gzip.open(compressed, "rb") as source:
            if hashlib.file_digest(source, "sha256").hexdigest() != raw_digest:
                raise ValueError("USB evidence compression changed its contents")
        self.sealed = True
        return {
            **self.receipt(),
            "path": compressed.name,
            "gzip_sha256": digest(compressed),
            "sealed": True,
        }


def load_session(directory: Path, receipt: Mapping[str, object]) -> dict[str, object]:
    path = directory / str_value(receipt["path"], "USB log path")
    if digest(path) != receipt["gzip_sha256"]:
        raise ValueError("USB log compressed hash mismatch")
    with gzip.open(path, "rb") as source:
        if hashlib.file_digest(source, "sha256").hexdigest() != receipt["raw_sha256"]:
            raise ValueError("USB log raw hash mismatch")
    # New sessions contain only bounded metadata; historical JSON remains valid.
    with gzip.open(path, "rt", encoding="utf-8") as source:
        decoded: object = json.load(source)
    return object_value(decoded, "USB session")


def events(
    directory: Path, session: Mapping[str, object], stream: str
) -> Iterator[dict[str, object]]:
    if stream not in STREAMS:
        raise ValueError("Unknown USB evidence stream")
    if "event_log" not in session:
        for value in list_value(session[stream], stream):
            yield object_value(value, stream)
        return
    receipt = object_value(session["event_log"], "USB event log")
    if receipt.get("schema") != SCHEMA or receipt.get("sealed") is not True:
        raise ValueError("USB event journal is incomplete; inspection cannot authorize acceptance")
    path = directory / str_value(receipt["path"], "USB event path")
    if digest(path) != receipt["gzip_sha256"]:
        raise ValueError("USB event compressed hash mismatch")
    hasher = hashlib.sha256()
    counts = dict.fromkeys(STREAMS, 0)
    sequence = 0
    with gzip.open(path, "rb") as source:
        while raw := source.readline(MAX_RECORD_BYTES + 1):
            if len(raw) > MAX_RECORD_BYTES or not raw.endswith(b"\n"):
                raise ValueError("USB event journal has an oversized or interrupted record")
            hasher.update(raw)
            row = decode_object(raw, "USB event")
            sequence += 1
            name = str_value(row["stream"], "USB event stream")
            if int_value(row["seq"], "USB event sequence") != sequence or name not in STREAMS:
                raise ValueError("USB event sequence or stream is invalid")
            counts[name] += 1
            value = object_value(row["value"], "USB event value")
            if name == stream:
                yield value
    if (
        hasher.hexdigest() != receipt["raw_sha256"]
        or sequence != receipt["records"]
        or counts != receipt["counts"]
    ):
        raise ValueError("USB event journal hash or counts mismatch")
