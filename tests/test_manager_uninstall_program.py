"""Public immutable program selection and this user's continuation; no device execution."""

from __future__ import annotations

import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from typing import Any, Self
from unittest.mock import patch

from aspex_manager import lifecycle, uninstall_program
from aspex_manager.__main__ import main
from finalizer import template_qualification
from finalizer.admission import parse
from finalizer.build_transaction_core import FINALIZER_MODEL_FLAGS
from migration.removal_protocol import Binding
from tests.test_finalizer_program_qualification import continued
from tests.test_finalizer_template import fixture, transaction
from tests.test_finalizer_windows_output import ENDPOINT
from tests.test_platform_bundle import archive_at, native_members
from tools import platform_finalizer as distribution
from tools.model_deploy_journal import canonical, sha
from tools.windows_deploy_admission import CONNECTION_BINDINGS

ROOT = Path(__file__).resolve().parents[1]


def package(revision: int) -> tuple[dict[str, bytes], dict[str, Any], str]:
    admission = parse(transaction(revision, 2))
    _, template = fixture(revision, transaction(revision, 2))
    blank = b"\xfe\xff\xff\xea" * 16 + bytes(8 + 196608)
    component_elf, template_elf = b"synthetic component ELF", b"synthetic readonly template ELF"
    source = "finalizer/loader_template.py"
    sources = {source: sha((ROOT / source).read_bytes())}
    component: dict[str, object] = {
        "firmware_revision": revision,
        "axrt": admission.code,
        "status": "built-native-finalizer-component",
        "entry_target": "ax_finalizer_entry",
        "stock_purge_adapter_linked": True,
        "stock_power_live_linked": True,
        "native_terminal_output": True,
        "data_bytes": 0,
        "deployable_sb": False,
        "native_member_capacity": 16,
        "elf_sha256": sha(component_elf),
        "sources": sources,
    }
    if revision == 17818:
        component.update(
            native_admission="finalizer-model-only",
            physical_device_admission=False,
            commands=[["fixture", "-c", *FINALIZER_MODEL_FLAGS]],
        )
    component_raw = canonical(component)
    template.update(
        component_receipt_sha256=sha(component_raw),
        binary_bytes=len(blank),
        elf_sha256=sha(template_elf),
        sources=sources,
        commands=[["synthetic fixture"]],
    )
    template_raw = canonical(template)
    facts = template_qualification._facts(
        template_raw,
        component_raw,
        "1" * 64,
        dict.fromkeys(template_qualification.WITNESS_KEYS, "2" * 64),
    )
    review = canonical(template_qualification.review_document(facts))
    program = {
        "schema": template_qualification.PROGRAM_SCHEMA,
        "template_receipt_hex": template_raw.hex(),
        "component_receipt_hex": component_raw.hex(),
        "facts": facts,
        "review_hex": review.hex(),
    }
    files = {
        distribution.PROGRAM: canonical(program),
        distribution.COMPONENT + "build.json": component_raw,
        distribution.COMPONENT + "purge-core.axrt": admission.segments[Binding.FINALIZER_IMAGE],
        distribution.COMPONENT + "purge-core.elf": component_elf,
        distribution.TEMPLATE + "template.json": template_raw,
        distribution.TEMPLATE + "addon.bin": blank,
        distribution.TEMPLATE + "addon.elf": template_elf,
        distribution.COMPONENT + "source-snapshot/" + source: (ROOT / source).read_bytes(),
        distribution.TEMPLATE + "source-snapshot/" + source: (ROOT / source).read_bytes(),
    }
    return files, template, sha(review)


def put(directory: Path, files: dict[str, bytes]) -> None:
    for name, raw in files.items():
        destination = directory / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(raw)


class PublicProgramTests(unittest.TestCase):
    def test_exact_public_files_and_independent_launcher_anchor_for_both_revisions(self) -> None:
        for revision in (17818, 19148):
            files, template, review = package(revision)
            with (
                self.subTest(revision=revision),
                tempfile.TemporaryDirectory() as temporary,
                patch(
                    "finalizer.loader_template._sections", return_value=(template["symbols"], {})
                ),
                patch("subprocess.run", side_effect=AssertionError("no compiler")),
                patch("subprocess.Popen", side_effect=AssertionError("no worker")),
            ):
                root = Path(temporary)
                put(root, files)
                proof = root / distribution.PROGRAM
                selected = uninstall_program.select(proof, review)
                self.assertEqual(selected.facts["revision"], revision)
                self.assertFalse(selected.facts["model_execution_covers_new_user_data"])
                self.assertEqual(
                    distribution.collect(selected.component, selected.template, proof), files
                )
                with self.assertRaisesRegex(ValueError, "independent selection"):
                    uninstall_program.select(proof, "f" * 64)
                public = native_members()
                public.update(files)
                archive_at(root / "platform.zip", public, version="3.0.0")
                imported = uninstall_program.import_platform(
                    (root / "platform.zip").read_bytes(), selected, root / "imported"
                )
                self.assertEqual(imported.review_sha256, review)
                self.assertEqual(imported.program_sha256, selected.program_sha256)
                self.assertFalse(
                    any(path.suffix == ".sb" for path in (root / "imported").rglob("*"))
                )
                (selected.template / "addon.bin").write_bytes(
                    files[distribution.TEMPLATE + "addon.bin"] + b"x"
                )
                with self.assertRaisesRegex(ValueError, "binaries differ"):
                    uninstall_program.select(proof, review)

    def test_missing_qualification_private_members_and_prior_transaction_data_are_refused(
        self,
    ) -> None:
        files, template, review = package(19148)
        with patch("finalizer.loader_template._sections", return_value=(template["symbols"], {})):
            for name in (
                "/private/input",
                "../input",
                "inputs/raw.sb",
                "finalizer/user.bin",
                "finalizer/tests/test.c",
            ):
                with self.subTest(name=name), self.assertRaises(ValueError):
                    distribution.source_name(name)
            absent = {**files, distribution.PROGRAM: canonical({"schema": "model-only"})}
            with self.assertRaises(ValueError):
                distribution.validate(absent.__getitem__, review)
            changed = bytearray(files[distribution.TEMPLATE + "addon.bin"])
            changed[72] = 1
            with self.assertRaises(ValueError):
                distribution.validate(
                    {**files, distribution.TEMPLATE + "addon.bin": bytes(changed)}.__getitem__,
                    review,
                )

    def test_cli_only_prefills_program_and_rejects_incomplete_or_inspection_mode(self) -> None:
        args = [
            "--finalizer-program",
            "program-qualification.json",
            "--finalizer-review-sha256",
            "a" * 64,
            "--no-browser",
        ]
        with patch("aspex_manager.web.serve", return_value=0) as serve:
            self.assertEqual(main(args), 0)
            self.assertEqual(
                serve.call_args.kwargs["finalizer_program"],
                (Path("program-qualification.json"), "a" * 64),
            )
        for extra in (
            ["--model", "model"],
            ["probe"],
            [
                "--inspection-kit",
                "permit",
                "--inspection-kit-sha256",
                "b" * 64,
                "--inspection-backup",
                "backup",
            ],
        ):
            with patch("aspex_manager.web.serve") as serve, redirect_stderr(io.StringIO()):
                self.assertEqual(main(args + extra), 1)
                serve.assert_not_called()
        with redirect_stderr(io.StringIO()):
            self.assertEqual(main(["--finalizer-program", "missing"]), 1)

    def test_rebuild_calls_existing_exact_target_verifier_with_this_base_and_anchor(self) -> None:
        selected = uninstall_program.Program(Path("program"), "a" * 64, "b" * 64, {})
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            output = root / "image"

            def reconstructed(*args: object) -> dict[str, object]:
                self.assertEqual(
                    args[:6],
                    (
                        root / "original.sb",
                        selected.component,
                        selected.template,
                        root / "admission.bin",
                        selected.path,
                        selected.review_sha256,
                    ),
                )
                output.mkdir()
                (output / "finalizer.sb").write_bytes(b"exact reconstructed target")
                (output / "candidate.json").write_bytes(b"candidate proof")
                (output / "admission.bin").write_bytes(b"this user's admission")
                return {"candidate_sha256": sha(b"exact reconstructed target")}

            with (
                patch.object(uninstall_program, "select", return_value=selected),
                patch("finalizer.template_qualification.build_image", side_effect=reconstructed),
                patch("firmware.compatibility.check", return_value={"revision": 17818}),
                patch.object(uninstall_program, "validate_target_proof") as verify,
                patch("subprocess.Popen", side_effect=AssertionError("no compiler or worker")),
            ):
                result = uninstall_program.build(
                    selected,
                    root / "original.sb",
                    root / "admission.bin",
                    b"this user's actual first stage",
                    output,
                )
                self.assertEqual(result["candidate_sha256"], sha(b"exact reconstructed target"))
                self.assertEqual(
                    verify.call_args.kwargs,
                    {
                        "base": b"this user's actual first stage",
                        "context": "windows",
                        "predeployment_review_sha256": selected.review_sha256,
                    },
                )
                self.assertEqual(
                    verify.call_args.args[2].bootstrap_receipt, b"this user's admission"
                )

    def test_config_projects_actual_transaction_without_creating_permission(self) -> None:
        files, _, review = package(19148)
        raw = transaction(19148, 2)
        admission = parse(raw)
        facts = json.loads(files[distribution.PROGRAM])["facts"]
        program = uninstall_program.Program(Path("program"), review, "a" * 64, facts)
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            image, archive = root / "image", root / "archive"
            image.mkdir()
            archive.mkdir()
            (image / "admission.bin").write_bytes(raw)
            (image / "finalizer.sb").write_bytes(b"exact new target")
            (root / "base.sb").write_bytes(b"this user's first-stage image")
            (archive / "receipt.json").write_bytes(admission.segments[Binding.BACKUP_RECEIPT])
            config = {
                "schema": "aspex.windows.deployment-input.v1",
                "endpoint": {
                    "path": ENDPOINT.path,
                    "instance_sha256": ENDPOINT.instance_sha256,
                    "port_sha256": ENDPOINT.port_sha256,
                },
                "bindings": {
                    "physical_port_sha256": ENDPOINT.port_sha256,
                    "physical_profile_sha256": facts["physical_profile_sha256"],
                    "backup_raw_sha256": "b" * 64,
                },
            }
            (root / "previous.json").write_bytes(canonical(config))
            result = uninstall_program.deployment_config(
                root / "previous.json",
                root / "base.sb",
                image,
                archive,
                ENDPOINT.port_sha256,
                program,
                root / "deployment.json",
            )
            self.assertEqual(result["schema"], config["schema"])
            bindings = result["bindings"]
            assert isinstance(bindings, dict)
            self.assertEqual(bindings["base_sha256"], sha(b"this user's first-stage image"))
            self.assertEqual(bindings["target_sha256"], sha(b"exact new target"))
            self.assertEqual(bindings["finalizer_admission_sha256"], admission.sha256)
            self.assertEqual(bindings["predeployment_review_sha256"], review)
            self.assertEqual(bindings["backup_raw_sha256"], "b" * 64)
            self.assertNotIn("operation", result)
            self.assertNotIn("firmware_writes_permitted", result)

            original_bytes = (root / "previous.json").read_bytes()
            with self.assertRaisesRegex(ValueError, "fixed connection"):
                uninstall_program.deployment_config(
                    root / "previous.json",
                    root / "base.sb",
                    image,
                    archive,
                    "f" * 64,
                    program,
                    root / "wrong-port.json",
                )
            source_bindings = config["bindings"]
            assert isinstance(source_bindings, dict)
            for key in CONNECTION_BINDINGS:
                source_bindings[key] = "d" * 64
            (root / "previous.json").write_bytes(canonical(config))
            pinned_bytes = (root / "previous.json").read_bytes()
            current = uninstall_program.deployment_config(
                root / "previous.json",
                root / "base.sb",
                image,
                archive,
                None,
                program,
                root / "current.json",
                connection_binding="current-loader-connection",
            )
            self.assertEqual(current["connection_binding"], "current-loader-connection")
            self.assertNotIn("endpoint", current)
            current_bindings = current["bindings"]
            assert isinstance(current_bindings, dict)
            self.assertFalse(CONNECTION_BINDINGS & current_bindings.keys())
            self.assertEqual(current_bindings["backup_raw_sha256"], "b" * 64)
            self.assertEqual((root / "previous.json").read_bytes(), pinned_bytes)
            projected = uninstall_program.deployment_config(
                root / "current.json",
                root / "base.sb",
                image,
                archive,
                None,
                program,
                root / "next-current.json",
            )
            self.assertEqual(projected, current)
            for key in CONNECTION_BINDINGS:
                foreign = {**current, "bindings": {**current_bindings, key: "d" * 64}}
                (root / "bad.json").write_bytes(canonical(foreign))
                with self.subTest(key=key), self.assertRaisesRegex(ValueError, "old session"):
                    uninstall_program.deployment_config(
                        root / "bad.json",
                        root / "base.sb",
                        image,
                        archive,
                        None,
                        program,
                        root / "rejected.json",
                    )
            for field, value in (
                ("endpoint", config["endpoint"]),
                ("connection_binding", "unknown"),
            ):
                (root / "bad.json").write_bytes(canonical({**current, field: value}))
                with self.subTest(field=field), self.assertRaises(ValueError):
                    uninstall_program.deployment_config(
                        root / "bad.json",
                        root / "base.sb",
                        image,
                        archive,
                        None,
                        program,
                        root / "rejected.json",
                    )
            self.assertNotEqual(pinned_bytes, original_bytes)


class ContinuationProductTests(unittest.TestCase):
    def test_this_users_usb_proof_builds_full_image_under_archive_ownership(self) -> None:
        self.check_continuation_connection(False)

    def test_current_continuation_defers_updater_connection_to_next_loader(self) -> None:
        self.check_continuation_connection(True)

    def check_continuation_connection(self, current: bool) -> None:
        package_raw = transaction(19148, 2)
        first, terminal = parse(package_raw), parse(continued(package_raw))
        proof = terminal.control_proof
        assert proof is not None
        program = uninstall_program.Program(Path("program"), "a" * 64, "b" * 64, {})
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            image = root / "first"
            image.mkdir()
            (image / "finalizer.sb").write_bytes(b"first-stage SB")
            backup = root / "original"
            backup.mkdir()
            (backup / "original.sb").write_bytes(b"stock SB")
            usb = root / "usb"
            usb.mkdir()
            (usb / "control-proof.bin").write_bytes(proof)
            kit = lifecycle.ReadKit(
                root / "kit",
                "c" * 64,
                image,
                "finalizer.sb",
                sha(b"first-stage SB"),
                None if current else ENDPOINT,
                first,
                connection_binding="current-loader-connection" if current else "fixed",
            )
            active: list[bool] = []

            class Archive:
                def __enter__(self) -> Self:
                    active.append(True)
                    return self

                def __exit__(self, *_: object) -> None:
                    active.clear()

                def verify(self, expected: str) -> None:
                    self_expected = first.ready_record.hashes[Binding.BACKUP_RECEIPT].hex()
                    assert expected == self_expected

                def check(self) -> None:
                    assert active

            class Directory:
                def __init__(self, path: Path, *, create: bool) -> None:
                    self.path = path
                    if create:
                        path.mkdir()

                def __enter__(self) -> Self:
                    return self

                def __exit__(self, *_: object) -> None:
                    pass

                def read(self, name: str) -> bytes:
                    return (self.path / name).read_bytes()

                def publish(self, name: str, data: bytes) -> None:
                    with (self.path / name).open("xb") as stream:
                        stream.write(data)

            def build(
                selected: uninstall_program.Program,
                original: Path,
                admission: Path,
                base: bytes,
                output: Path,
            ) -> dict[str, object]:
                self.assertTrue(active)
                self.assertEqual(selected, program)
                self.assertEqual(original.read_bytes(), b"stock SB")
                self.assertEqual(base, b"first-stage SB")
                self.assertEqual(parse(admission.read_bytes()), terminal)
                output.mkdir()
                (output / "finalizer.sb").write_bytes(b"qualified continuation")
                return {}

            with (
                patch.object(lifecycle, "load_kit", return_value=kit),
                patch.object(lifecycle, "describe", return_value={}),
                patch.object(lifecycle, "require_windows"),
                patch.object(lifecycle, "ArchiveOwner", return_value=Archive()),
                patch.object(lifecycle, "WindowsDirectory", side_effect=Directory),
                patch.object(
                    lifecycle,
                    "verify_owned_output",
                    return_value={"files": {"control-proof.bin": {"sha256": sha(proof)}}},
                ),
                patch.object(uninstall_program, "build", side_effect=build) as builder,
                patch.object(uninstall_program, "deployment_config", return_value={}) as config,
                patch.object(lifecycle, "WindowsFeatures") as usb_transport,
                patch("subprocess.Popen", side_effect=AssertionError("no worker/compiler")),
            ):
                result = lifecycle.continue_cleanup(
                    kit.path,
                    kit.digest,
                    root / "archive",
                    usb,
                    root / "prepared",
                    program=program,
                    original_backup=backup,
                    config=root / "previous.json",
                )
                self.assertTrue(Path(str(result["continuation_image"])).is_file())
                self.assertFalse(result["compiler_executed"])
                self.assertFalse(result["review_generated"])
                selected_inputs = result["deployment_inputs"]
                assert isinstance(selected_inputs, dict)
                self.assertEqual(selected_inputs["admission"], "")
                builder.assert_called_once()
                config.assert_called_once()
                self.assertEqual(
                    config.call_args.args[4], None if current else ENDPOINT.port_sha256
                )
                self.assertEqual(
                    config.call_args.kwargs["connection_binding"],
                    "current-loader-connection" if current else "fixed",
                )
                usb_transport.assert_not_called()
            self.assertEqual(active, [])
        with (
            patch.object(lifecycle, "load_kit") as load,
            self.assertRaisesRegex(ValueError, "reviewed uninstall program"),
        ):
            lifecycle.continue_cleanup(
                Path("kit"), "a" * 64, Path("backup"), Path("usb"), Path("output")
            )
        load.assert_not_called()


if __name__ == "__main__":
    unittest.main()
