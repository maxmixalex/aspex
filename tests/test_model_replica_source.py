"""Synthetic public contracts; no firmware, user data or private model wire."""

from __future__ import annotations

import gzip
import hashlib
import json
import struct
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import patch

from tools import model_replica_source as m


def sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def put(path: Path, value: Any) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = (json.dumps(value, sort_keys=True, separators=(",", ":")) + "\n").encode()
    path.write_bytes(raw)
    return sha(raw)


def get(path: Path) -> dict[str, Any]:
    return dict(json.loads(path.read_bytes()))


class SourceTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        # Four sectors exercise every real phase without a 138 MiB public fixture.
        # The full-capacity real-record replay is kept separately from these units.
        for name, value in (("CAPACITY", 8192), ("NAND_BYTES", 4096)):
            p = patch.object(m, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.table = b"\0\3" + b"".join(
            bytes([tag, 1, tag]) + (8192).to_bytes(8, "big") for tag in m.ORDER
        )
        self.base = b"B" * 512
        self.target = b"T" * 768
        self.before = dict.fromkeys(m.ORDER, self.base + b"\xff" * (8192 - 512))
        self.after = {tag: self.target + self.before[tag][768:] for tag in m.ORDER}
        self.model, self.lock, self.updater, self.profile = (str(i) * 64 for i in range(1, 5))
        self.dirs = [self.root / f"stage-{tag:02x}" for tag in m.ORDER]
        self.construction = self.root / "construction.json"
        put(
            self.construction,
            {
                "schema": "aspex.firmware.full-replica-plan.v1",
                "capacity_bytes": 8192,
                "sector_bytes": 2048,
                "physical_device_admission": False,
                "device_writes_performed": False,
                "logical_table_sha256": sha(self.table),
                "base": {"image_sha256": sha(self.base), "image_bytes": 512, "revision": 17818},
                "target": {
                    "image_sha256": sha(self.target),
                    "image_bytes": 768,
                    "revision": 17818,
                    "profile_sha256": self.profile,
                },
                "replicas": [
                    {
                        "tag": t,
                        "drive": t,
                        "capacity_bytes": 8192,
                        "preimage_sha256": sha(self.before[t]),
                        "image_sha256": sha(self.after[t]),
                        "preserved_suffix_sha256": sha(self.after[t][768:]),
                    }
                    for t in m.ORDER
                ],
            },
        )
        self.build = self.root / "model-receipt.json"
        build_sha = put(
            self.build,
            {
                "schema": "aspex.emulator.build.v1",
                "model_revision": "nand-program-bits-v5",
                "completed": True,
                "fresh_objects": True,
                "binary_sha256": self.model,
                "source_lock_sha256": self.lock,
            },
        )
        seed = self.root / "seed.bin"
        seed.write_bytes(b"S" * 4096)
        self.initial = sha(seed.read_bytes())
        current = dict(self.before)
        prior = None
        self.event_rows: list[list[dict[str, Any]]] = []
        qstages = []
        for index, (tag, directory) in enumerate(zip(m.ORDER, self.dirs, strict=True)):
            run = directory / "run"
            attempt = run / "rewrite-attempt"
            attempt.mkdir(parents=True)
            closed = run / "nand-working.bin"
            closed.write_bytes(bytes([tag]) * 4096)
            source_sha, closed_sha = sha(seed.read_bytes()), sha(closed.read_bytes())
            images = {**current, tag: self.after[tag]}
            target = self.image(images[tag], 768)
            peers = {
                f"{t:02x}": self.image(images[t], 768 if t in m.ORDER[:index] else 512)
                for t in m.ORDER
                if t != tag
            }
            result = {
                "schema": "aspex.model-system-rewrite.v1",
                "model_only": True,
                "physical_write_authorized": False,
                "physical_acceptance_proven": False,
                "revision": 17818,
                "selected_tag": tag,
                "selected_drive": tag,
                "logical_table_hex": self.table.hex(),
                "bindings": {
                    "model_binary_sha256": self.model,
                    "model_source_lock_sha256": self.lock,
                    "source_nand_sha256": source_sha,
                    "input_receipt_sha256": sha(self.construction.read_bytes()),
                },
                "target": target,
                "protected_peers": peers,
                "erase_contract": "C12F-tag-OUT0; full-capacity C013 must return FF",
                "resume_policy": "new attempt, recheck peers, fresh erase, program from zero",
                "status": "model-replica-rewritten-and-verified",
                "programmed_sectors": 4,
                "target_full_readback_matches": True,
                "protected_peers_full_readback_match": True,
                "c031_issued": False,
                "model_process_closed": False,
            }
            final_keys = {
                "status",
                "programmed_sectors",
                "target_full_readback_matches",
                "protected_peers_full_readback_match",
                "c031_issued",
                "model_process_closed",
                "physical_acceptance_proven",
            }
            put(attempt / "plan.json", {k: v for k, v in result.items() if k not in final_keys})
            put(attempt / "complete.json", result)
            put(
                attempt / "erase-issued.json",
                {"cdb_hex": bytes([0xC1, 0x2F, tag]).ljust(16, b"\0").hex()},
            )
            put(attempt / "erase-verified.json", {"capacity_bytes": 8192})
            put(attempt / "program-started.json", {"first_sector": 0})
            put(attempt / "peers-verified.json", peers)
            (attempt / "target-full.bin").write_bytes(images[tag])
            for t in m.ORDER:
                if t != tag:
                    (attempt / f"peer-{t:02x}-full.bin").write_bytes(images[t])
            current[tag] = images[tag]
            hashes = {f"{t:02x}": sha(data) for t, data in current.items()}
            stage = {"selected_tag": tag, "expected_full_images": hashes, "rewrite_result": result}
            put(run / "stage-result.json", stage)
            report = {
                "schema": "aspex.private.runtime-replica-stage.v1",
                "status": "replica-stage-completed-and-readback-verified",
                "error": None,
                "exit_code": 0,
                "process_exit_before_cleanup": 0,
                "seed_unchanged": True,
                "physical_device_test": False,
                "data_volume_formatted": False,
                "input_seed_overwritten": False,
                "candidate_sha256": sha(self.target),
                "qemu_sha256": self.model,
                "updater_sha256": self.updater,
                "seed_sha256": source_sha,
                "nand": {
                    "path": str(closed),
                    "before_sha256": source_sha,
                    "after_sha256": closed_sha,
                    "bytes": 4096,
                },
                "qemu_identity": {
                    "model_revision": "nand-program-bits-v5",
                    "binary_sha256": self.model,
                    "source_lock_sha256": self.lock,
                    "vendor_manifest_sha256": self.lock,
                    "receipt": {"path": str(self.build), "sha256": build_sha},
                },
                "replica_stage": stage,
                "all_three_candidate_replicas_verified": index == 2,
                "deployment": {
                    "source_nand_sha256": source_sha,
                    "stage_is_not_complete_install": index != 2,
                    "construction_sha256": sha(self.construction.read_bytes()),
                    "predecessor": prior,
                    "expected_full_images": hashes,
                },
            }
            put(run / "run.json", report)
            put(
                directory / "closed-review.json",
                {
                    "source_sha256": source_sha,
                    "closed_sha256": closed_sha,
                    "outside_selected_pages_vs_source": [],
                    "direct_raw_full_images": hashes,
                    "all_mapped_user_blocks_raw_unchanged": True,
                },
            )
            put(
                directory / "completion.json",
                {
                    "exit": 0,
                    "qemu_exit": 0,
                    "source_unchanged": True,
                    "source_nand": str(seed),
                    "source_nand_sha256": source_sha,
                    "closed_nand_sha256": closed_sha,
                    "all_three_candidate_replicas_verified": index == 2,
                },
            )
            self.event_rows.append(self.transactions(tag, images))
            self.refresh(index)
            prior = {"sha256": sha((directory / "completion.json").read_bytes())}
            seed = closed
            qstages.append(
                {
                    "selected_tag": tag,
                    "source_nand_sha256": source_sha,
                    "closed_nand_sha256": closed_sha,
                    "model_exit_code": 0,
                    "programmed_sectors": 4,
                    "target_full_sha256": sha(images[tag]),
                    "unexplained_outside_changed_pages": [],
                    "protected_peer_full_sha256": {k: v["full_sha256"] for k, v in peers.items()},
                    **dict.fromkeys(
                        (
                            "actual_sequence_completed",
                            "erase_confirmed_by_full_read",
                            "target_full_readback_matches",
                            "protected_peers_full_readback_match",
                            "original_inputs_unchanged",
                            "outside_scope_review_passed",
                        ),
                        True,
                    ),
                }
            )
        self.qualification = self.root / "qualification.json"
        put(
            self.qualification,
            {
                "schema": "aspex.model.full-system-replicas-qualification.v2",
                "order": list(m.ORDER),
                "capacity_bytes": 8192,
                "physical_acceptance_proven": False,
                "physical_write_authorized": False,
                "model_binary_sha256": self.model,
                "model_source_lock_sha256": self.lock,
                "updater_sha256": self.updater,
                "source_rewrite_sha256": "5" * 64,
                "target_sb_sha256": sha(self.target),
                "logical_table_sha256": sha(self.table),
                "stages": qstages,
                "initial_nand_sha256": self.initial,
                "closed_nand_sha256": qstages[-1]["closed_nand_sha256"],
                "before_full_sha256": {f"{t:02x}": sha(self.before[t]) for t in m.ORDER},
                "after_full_sha256": {f"{t:02x}": sha(self.after[t]) for t in m.ORDER},
                "model_limitations": ["Synthetic unit fixture; not a hardware proof"],
            },
        )

    def image(self, data: bytes, extent: int) -> dict[str, Any]:
        return {
            "capacity_bytes": len(data),
            "full_sha256": sha(data),
            "image_bytes": extent,
            "image_sha256": sha(data[:extent]),
            "profile_sha256": self.profile,
            "tail_sha256": sha(data[extent:]),
        }

    def transactions(self, tag: int, images: dict[int, bytes]) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        counter = 0

        def command(cdb: bytes, data: bytes, out: bool = False) -> None:
            nonlocal counter
            counter += 1
            if cdb[:2] == b"\xc1\x23":
                for start in range(0, len(data), 2048):
                    part = data[start : start + 2048]
                    rows.append(
                        {
                            "stream": "staging",
                            "value": {
                                "direction": "OUT",
                                "length": len(part),
                                "data_sha256": sha(part),
                                "before_sha256": "0" * 64,
                                "after_sha256": "0" * 64,
                                "restored_before_cpu_resume": True,
                            },
                        }
                    )
            cbw = struct.pack(
                "<IIIBBB", 0x43425355, counter, len(data), 0 if out else 0x80, 0, len(cdb)
            ) + cdb.ljust(16, b"\0")
            csw = struct.pack("<IIIB", 0x53425355, counter, 0, 0)
            rows.append(
                {
                    "stream": "transactions",
                    "value": {
                        "kind": "BOT/SCSI",
                        "cdb_hex": cdb.hex(),
                        "cbw_hex": cbw.hex(),
                        "csw_hex": csw.hex(),
                        "requested_bytes": len(data),
                        "direction": "OUT" if out else "IN",
                        "response_bytes": 0 if out else len(data),
                        "response_sha256": sha(b"" if out else data),
                        "csw": {
                            "signature": "0x53425355",
                            "tag": counter,
                            "residue": 0,
                            "status": 0,
                        },
                    },
                }
            )

        def metadata() -> None:
            command(bytes.fromhex("c00500").ljust(16, b"\0"), b"\0\3")
            command(bytes.fromhex("c00503").ljust(16, b"\0"), self.table)
            for t in (0x70, 0x60, 0x50):
                command(bytes([0xC0, 0x12, t]).ljust(16, b"\0"), b"\0\0\x08\0")

        def read(t: int, data: bytes) -> None:
            command(bytes([0xC0, 0x13, t]) + b"\0" * 8 + b"\0\0\0\4\0", data)

        metadata()
        for t in (0x70, 0x60, 0x50):
            if t != tag:
                read(t, images[t])
        metadata()
        command(bytes([0xC1, 0x2F, tag]).ljust(16, b"\0"), b"", True)
        read(tag, b"\xff" * 8192)
        command(bytes([0xC1, 0x23, tag]) + b"\0" * 8 + b"\0\0\0\4\0", images[tag], True)
        read(tag, images[tag])
        for t in (0x70, 0x60, 0x50):
            if t != tag:
                read(t, images[t])
        metadata()
        return rows

    def refresh(self, index: int) -> None:
        directory = self.dirs[index]
        run = directory / "run"
        rows = self.event_rows[index]
        counts = dict.fromkeys(("transactions", "staging", "mmio_writes"), 0)
        raw = b""
        for number, row in enumerate(rows, 1):
            counts[row["stream"]] += 1
            raw += (json.dumps({"seq": number, **row}, separators=(",", ":")) + "\n").encode()
        packed = gzip.compress(raw, mtime=0)
        (run / "usb-events.jsonl.gz").write_bytes(packed)
        report = get(run / "run.json")
        session = {
            "first_failure": None,
            "completed_operation": "one-replica-full-install-stage",
            "replica_stage": report["replica_stage"],
            "c031_issued": False,
            "physical_device_test": False,
            "guest_code_patch": False,
            "gdb_physical_memory_mode_restored": "OK",
            "event_log": {
                "schema": "aspex.usb-events.v1",
                "sealed": True,
                "path": "usb-events.jsonl.gz",
                "raw_sha256": sha(raw),
                "gzip_sha256": sha(packed),
                "records": len(rows),
                "counts": counts,
            },
        }
        session_raw = json.dumps(session, separators=(",", ":")).encode()
        session_gz = gzip.compress(session_raw, mtime=0)
        (run / "usb-session.json.gz").write_bytes(session_gz)
        report["usb_log"] = {
            "path": "usb-session.json.gz",
            "raw_sha256": sha(session_raw),
            "gzip_sha256": sha(session_gz),
        }
        run_sha = put(run / "run.json", report)
        completion = get(directory / "completion.json")
        completion.update(
            run_sha256=run_sha, stage_result_sha256=sha((run / "stage-result.json").read_bytes())
        )
        put(directory / "completion.json", completion)

    def create(self) -> Path:
        out = self.root / "source.json"
        m.create_source(self.dirs, self.construction, self.qualification, out)
        return out

    def test_valid_and_distinct_mechanism_payload(self) -> None:
        q = get(self.qualification)
        q["target_sb_sha256"] = "a" * 64
        put(self.qualification, q)
        report = self.create()
        result = m.validate_source(
            report,
            candidate_sha256=sha(self.target),
            model_sha256=self.model,
            source_sha256=self.initial,
            stopped_nand=self.dirs[-1] / "run/nand-working.bin",
        )
        self.assertEqual(result["verified_command_counts"], [23, 23, 23])
        self.assertEqual(result["mechanism_tested_candidate_sha256"], "a" * 64)
        self.assertEqual(result["candidate_sha256"], sha(self.target))
        self.assertFalse(result["physical_write_authorized"])

    def test_broken_chain(self) -> None:
        p = self.dirs[1] / "run/run.json"
        r = get(p)
        r["deployment"]["predecessor"]["sha256"] = "0" * 64
        put(p, r)
        self.refresh(1)
        with self.assertRaisesRegex(ValueError, "Predecessor"):
            self.create()

    def test_not_closed(self) -> None:
        p = self.dirs[0] / "run/run.json"
        r = get(p)
        r["exit_code"] = None
        put(p, r)
        self.refresh(0)
        with self.assertRaisesRegex(ValueError, "normally closed"):
            self.create()

    def test_wrong_order(self) -> None:
        self.dirs.reverse()
        with self.assertRaises(ValueError):
            self.create()

    def test_non_v5(self) -> None:
        p = self.dirs[0] / "run/run.json"
        r = get(p)
        r["qemu_identity"]["model_revision"] = "usb-setup-v4"
        put(p, r)
        self.refresh(0)
        with self.assertRaisesRegex(ValueError, "qualified v5"):
            self.create()

    def corrupt_event(self, command: str, occurrence: int = 0) -> None:
        matches = [
            r["value"]
            for r in self.event_rows[0]
            if r["value"].get("cdb_hex", "").startswith(command)
        ]
        matches[occurrence]["response_sha256"] = "0" * 64
        self.refresh(0)

    def test_false_blank(self) -> None:
        self.corrupt_event("c01370", 0)
        with self.assertRaisesRegex(ValueError, "USB command"):
            self.create()

    def test_false_program(self) -> None:
        next(r["value"] for r in self.event_rows[0] if r["stream"] == "staging")["data_sha256"] = (
            "0" * 64
        )
        self.refresh(0)
        with self.assertRaisesRegex(ValueError, "Program payload"):
            self.create()

    def test_false_full_read(self) -> None:
        self.corrupt_event("c01370", 1)
        with self.assertRaisesRegex(ValueError, "USB command"):
            self.create()

    def test_false_peer_read(self) -> None:
        self.corrupt_event("c01360")
        with self.assertRaisesRegex(ValueError, "USB command"):
            self.create()

    def test_wrong_candidate(self) -> None:
        p = self.create()
        with self.assertRaisesRegex(ValueError, "Construction"):
            m.validate_source(p, candidate_sha256="0" * 64)

    def test_wrong_nand(self) -> None:
        p = self.create()
        wrong = self.root / "wrong.bin"
        wrong.write_bytes(b"X" * 4096)
        with self.assertRaisesRegex(ValueError, "Stopped NAND"):
            m.validate_source(p, candidate_sha256=sha(self.target), stopped_nand=wrong)

    def test_zero_write_is_not_erase(self) -> None:
        p = self.create()
        with self.assertRaisesRegex(ValueError, "zero-System-write"):
            m.validate_source(p, candidate_sha256=sha(self.target), zero_write=True)

    def test_missing_stage(self) -> None:
        self.dirs.pop()
        with self.assertRaisesRegex(ValueError, "three stages"):
            self.create()

    def test_legacy_is_not_relabelled(self) -> None:
        p = self.root / "legacy.json"
        put(p, {"schema": "aspex.runtime.model-install.v1"})
        with self.assertRaises(ValueError):
            m.validate_source(p, candidate_sha256=sha(self.target))

    def test_unknown_capacity(self) -> None:
        r = get(self.construction)
        r["capacity_bytes"] = 10240
        put(self.construction, r)
        with self.assertRaisesRegex(ValueError, "exact capacity"):
            self.create()

    def test_false_base_identity(self) -> None:
        value = get(self.construction)
        value["base"]["image_sha256"] = "0" * 64
        put(self.construction, value)
        changed = sha(self.construction.read_bytes())
        prior = None
        for index, directory in enumerate(self.dirs):
            run_path = directory / "run/run.json"
            run = get(run_path)
            run["deployment"]["construction_sha256"] = changed
            run["deployment"]["predecessor"] = prior
            run["replica_stage"]["rewrite_result"]["bindings"]["input_receipt_sha256"] = changed
            put(run_path, run)
            put(directory / "run/stage-result.json", run["replica_stage"])
            put(
                directory / "run/rewrite-attempt/complete.json",
                run["replica_stage"]["rewrite_result"],
            )
            plan_path = directory / "run/rewrite-attempt/plan.json"
            plan = get(plan_path)
            plan["bindings"]["input_receipt_sha256"] = changed
            put(plan_path, plan)
            self.refresh(index)
            prior = {"sha256": sha((directory / "completion.json").read_bytes())}
        # All new receipt hashes agree, but actual peer bytes are still the old base.
        with self.assertRaisesRegex(ValueError, "Protected peer bytes or extent"):
            self.create()

    def test_nonzero_bot_status(self) -> None:
        value = next(
            r["value"]
            for r in self.event_rows[0]
            if r["value"].get("cdb_hex", "").startswith("c12f")
        )
        value["csw_hex"] = value["csw_hex"][:-2] + "01"
        self.refresh(0)
        with self.assertRaisesRegex(ValueError, "USB command"):
            self.create()

    def test_extra_write(self) -> None:
        self.event_rows[0].append(
            next(r for r in self.event_rows[0] if r["value"].get("cdb_hex", "").startswith("c123"))
        )
        self.refresh(0)
        with self.assertRaisesRegex(ValueError, "Extra transaction"):
            self.create()

    def test_mapper_selector_rejects_a_different_updater(self) -> None:
        put(self.dirs[0] / "native-mapper-review.json", {})
        with self.assertRaisesRegex(ValueError, "reviewed original updater"):
            self.create()

    def test_mapper_sidecar_adds_both_retained_initialization_references(self) -> None:
        first = self.dirs[0]
        scope = get(first / "closed-review.json")
        mapper = {
            "initialization_sha256": put(first / "run/native-initialization.json", {}),
            "source_sha256": scope["source_sha256"],
            "closed_sha256": scope["closed_sha256"],
            "outside_pages": [],
        }
        put(first / "run/nand-scope.json", {})
        put(first / "native-mapper-review.json", mapper)
        with (
            patch.object(m, "MAPPER_UPDATER_SHA256", self.updater),
            patch.object(m, "review_mapper_checkpoint", return_value=mapper) as review,
            patch.object(m, "_initialized_mapper_scope") as retained,
        ):
            record = get(self.create())
        refs = record["stages"][0]
        self.assertEqual(refs["scope_initialization"]["sha256"], mapper["initialization_sha256"])
        self.assertEqual(refs["scope_delta"]["sha256"], sha(b"{}\n"))
        self.assertEqual(
            review.call_args.kwargs["initialization"], first / "run/native-initialization.json"
        )
        self.assertEqual(retained.call_args.args[2], scope)
        self.assertNotIn("initialization_sha256", scope)


class InitializedMapperScopeTest(unittest.TestCase):
    """Exercise retained delta binding with real raw pages, without a model or firmware."""

    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.patch = patch.object(m, "NAND_BYTES", 4 * 2112)
        self.patch.start()
        self.addCleanup(self.patch.stop)
        original = [bytes([n]) * 2112 for n in range(4)]
        initialized = [b"I" * 2112, b"J" * 2112, original[2], original[3]]
        closed = [initialized[0], initialized[1], b"T" * 2112, b"M" * 2112]
        self.paths = {
            key: self.root / name
            for key, name in {
                "source_nand": "source.bin",
                "closed_nand": "closed.bin",
                "scope_initialization": "init.json",
                "scope_delta": "delta.json",
            }.items()
        }
        self.paths["source_nand"].write_bytes(b"".join(original))
        self.paths["closed_nand"].write_bytes(b"".join(closed))
        init = {
            "source_nand_sha256": sha(b"".join(original)),
            "initialized_sha256": sha(b"".join(initialized)),
            "native_initialization_is_not_host_rewrite": True,
            "changed_pages": [
                {"page": n, "before_sha256": sha(original[n]), "after_hex": initialized[n].hex()}
                for n in (0, 1)
            ],
        }
        outside = {
            "page": 3,
            "before_sha256": sha(initialized[3]),
            "after_sha256": sha(closed[3]),
            "before_hex": initialized[3].hex(),
            "after_hex": closed[3].hex(),
        }
        delta = {
            "selected_pages": [2, 3],
            "changed_pages": [2, 3],
            "data_changed_pages": [2, 3],
            "oob_changed_pages": [2, 3],
            "outside": [outside],
            "outside_unchanged": False,
            "semantic_review_needed": True,
            "physical_admission": False,
        }
        self.refs = {
            "scope_initialization": {"sha256": put(self.paths["scope_initialization"], init)},
            "scope_delta": {"sha256": put(self.paths["scope_delta"], delta)},
        }
        self.mapper = {
            "initialization_sha256": self.refs["scope_initialization"]["sha256"],
            "source_sha256": init["source_nand_sha256"],
            "initialized_sha256": init["initialized_sha256"],
            "selected_pages": [2, 3],
            "reinitialized_metadata_pages": [
                {"page": n, "before_sha256": sha(original[n]), "after_sha256": sha(initialized[n])}
                for n in (0, 1)
            ],
            "new_metadata_pages": [
                {k: outside[k] for k in ("page", "before_sha256", "after_sha256")}
                | {"kind": "EXMA"}
            ],
        }
        self.scope = {
            "all_mapped_user_blocks_raw_unchanged": False,
            "all_outside_selected_pages_data_and_oob_compared": True,
            "compared_nand_pages": 4,
            "physical_admission": False,
            "changed_pages": 4,
        }

    def check(self) -> None:
        m._initialized_mapper_scope(self.paths, self.refs, self.scope, self.mapper)

    def test_exact_initialized_delta_preserves_original_scope(self) -> None:
        before = {k: p.read_bytes() for k, p in self.paths.items()}
        self.check()
        self.assertEqual(before, {k: p.read_bytes() for k, p in self.paths.items()})
        self.assertIs(self.scope["all_mapped_user_blocks_raw_unchanged"], False)

    def test_missing_initialization_reference(self) -> None:
        del self.paths["scope_initialization"]
        with self.assertRaisesRegex(ValueError, "requires its retained"):
            self.check()

    def test_independent_initialization_digest(self) -> None:
        self.refs["scope_initialization"]["sha256"] = "0" * 64
        with self.assertRaisesRegex(ValueError, "original strict scope"):
            self.check()

    def test_scope_cannot_be_relabelled_strict_success(self) -> None:
        self.scope["all_mapped_user_blocks_raw_unchanged"] = True
        with self.assertRaisesRegex(ValueError, "original strict scope"):
            self.check()

    def test_actual_selected_change_cannot_be_omitted(self) -> None:
        value = get(self.paths["scope_delta"])
        value["changed_pages"] = [3]
        put(self.paths["scope_delta"], value)
        with self.assertRaisesRegex(ValueError, "actual media"):
            self.check()

    def test_delta_raw_bytes_hashes_range_and_duplicate_rejected(self) -> None:
        original = self.paths["scope_delta"].read_bytes()
        for field in (
            "before_hex",
            "after_hex",
            "before_sha256",
            "after_sha256",
            "range",
            "duplicate",
        ):
            with self.subTest(field=field):
                self.paths["scope_delta"].write_bytes(original)
                value = get(self.paths["scope_delta"])
                if field == "range":
                    value["selected_pages"] = [1, 3]
                elif field == "duplicate":
                    value["outside"].append(dict(value["outside"][0]))
                elif field.endswith("_hex"):
                    value["outside"][0][field] = "ff" * 2112
                else:
                    value["outside"][0][field] = "0" * 64
                put(self.paths["scope_delta"], value)
                with self.assertRaisesRegex(ValueError, "actual media"):
                    self.check()

    def test_changed_initialized_or_closed_media_rejected(self) -> None:
        for key in ("source_nand", "closed_nand"):
            with self.subTest(key=key):
                p = self.paths[key]
                original = p.read_bytes()
                p.write_bytes(original[:-1] + bytes([original[-1] ^ 1]))
                with self.assertRaisesRegex(ValueError, "actual media"):
                    self.check()
                p.write_bytes(original)


if __name__ == "__main__":
    unittest.main()
