"""Finalizer consumers retain exact candidate, ancestry and base bindings."""

from __future__ import annotations

import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import cast
from unittest.mock import patch

from finalizer import observe_journal_trial
from finalizer.admission import Admission
from migration import terminal_provenance
from migration.terminal_provenance import Provenance, system_link, verify_precontrol_chain
from migration.terminal_receipt import EvidenceFiles, _check_install
from tests import test_model_replica_source as fixtures
from tests.test_model_replica_source import sha
from tools import model_replica_source
from tools.model_checkpoint import digest
from tools.model_replica_source import create_source


class ReplicaSourceConsumers(unittest.TestCase):
    def setUp(self) -> None:
        self.fixture = fixtures.SourceTest(
            next(name for name in dir(fixtures.SourceTest) if name.startswith("test_"))
        )
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        f = self.fixture
        self.report = f.root / "source.json"
        create_source(f.dirs, f.construction, f.qualification, self.report)
        self.closed = f.dirs[-1] / "run/nand-working.bin"
        self.base, self.target = f.root / "base.sb", f.root / "target.sb"
        self.base.write_bytes(f.base)
        self.target.write_bytes(f.target)
        self.native: dict[str, object] = {
            "candidate_sha256": sha(f.target),
            "seed_sha256": sha(self.closed.read_bytes()),
            "qemu_sha256": f.model,
        }

    def test_source_is_accepted_without_legacy_firmware_transfer_fields(self) -> None:
        f = self.fixture
        with patch.object(observe_journal_trial, "NAND_BYTES", 4096):
            result = observe_journal_trial.seed_identity(self.closed, self.report, sha(f.target))
        self.assertEqual(result["raw_sha256"], self.native["seed_sha256"])
        self.assertEqual(
            system_link(self.report, self.closed, self.base, self.target, f.initial, f.model),
            self.native["seed_sha256"],
        )
        _check_install(
            self.report,
            self.native,
            source_hash=f.initial,
            image_hash=sha(f.target),
            model_hash=f.model,
        )

    def test_consumer_ancestry_candidate_and_base_cannot_be_substituted(self) -> None:
        f = self.fixture
        for key in ("candidate_sha256", "seed_sha256", "qemu_sha256"):
            with self.subTest(key=key), self.assertRaises(ValueError):
                _check_install(
                    self.report,
                    {**self.native, key: "f" * 64},
                    source_hash=f.initial,
                    image_hash=sha(f.target),
                    model_hash=f.model,
                )
        with self.assertRaises(ValueError):
            observe_journal_trial.seed_identity(self.closed, self.report, "f" * 64)
        self.base.write_bytes(b"different base")
        with self.assertRaisesRegex(ValueError, "different complete base"):
            system_link(self.report, self.closed, self.base, self.target, f.initial, f.model)

    def test_precontrol_reuses_the_real_verified_link_once(self) -> None:
        f = self.fixture
        model = f.root / "synthetic-model.bin"
        model.write_bytes(b"synthetic model hash acquisition seam")
        proof = cast(
            Provenance,
            SimpleNamespace(
                record={
                    "install_chain": [
                        {
                            "base_image": self.base,
                            "target_image": self.target,
                            "report": self.report,
                            "nand": self.closed,
                        }
                    ],
                    "interrupted": None,
                },
                ref=lambda value: Path(value),
            ),
        )
        files = cast(
            EvidenceFiles,
            SimpleNamespace(
                model_binary=model,
                precontrol_installation_report=self.report,
                precontrol_image=self.target,
            ),
        )
        admission = cast(
            Admission,
            SimpleNamespace(
                source_nand_sha256=f.initial,
                installed_sha256=sha(f.base),
            ),
        )
        native = {**self.native, "installation_report_sha256": digest(self.report)}
        with (
            patch.object(
                terminal_provenance,
                "digest",
                side_effect=lambda path: f.model if path == model else digest(path),
            ),
            patch.object(
                model_replica_source, "validate_source", wraps=model_replica_source.validate_source
            ) as validator,
        ):
            result = verify_precontrol_chain(proof, files, admission, native)
            self.assertEqual(validator.call_count, 1)
            self.assertEqual(result["precontrol_execution_source_sha256"], native["seed_sha256"])
            for key in (
                "candidate_sha256",
                "qemu_sha256",
                "seed_sha256",
                "installation_report_sha256",
            ):
                with self.subTest(key=key), self.assertRaises(ValueError):
                    verify_precontrol_chain(proof, files, admission, {**native, key: "f" * 64})

    def test_erase_program_source_is_never_zero_write_cut_recovery(self) -> None:
        f = self.fixture
        with self.assertRaises(ValueError):
            system_link(
                self.report,
                self.closed,
                self.base,
                self.target,
                f.initial,
                f.model,
                zero_write=True,
            )


if __name__ == "__main__":
    unittest.main()
