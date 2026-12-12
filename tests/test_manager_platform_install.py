"""Public reconstruction stays local and preserves exact independent deployment bindings."""

from __future__ import annotations

import base64
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from aspex_manager import platform_install as install
from aspex_manager.web import Desktop
from tests.test_axrt import package
from tests.test_platform_bundle import archive_at, native_members
from tools.axrt import parse
from tools.model_deploy_journal import canonical, sha
from tools.platform_image import (
    RECIPE_BOOTSTRAP,
    RECIPE_RUNTIME,
    RECIPE_SOURCE,
    check_candidate_record,
    collect,
    validate,
)

ROOT = Path(__file__).resolve().parents[1]


def recipe(revision: int = 19148) -> tuple[dict[str, bytes], dict[str, object]]:
    module = bytes(package(revision=revision, module_version=0x30000))
    runtime: dict[str, object] = dict(parse(module))
    runtime.update(
        commands=[
            [
                "gcc",
                "-c",
                "-DASPEX_STOCK_REVISION=17818",
                "-DASPEX_STOCK_MODEL_NATIVE=1",
                "-DASPEX_STOCK_MODEL_ROLE=2",
            ]
        ]
    )
    if revision == 17818:
        runtime.update(native_admission="ordinary-model-only", physical_device_admission=False)
    runtime_raw = canonical(runtime)
    binary, elf = b"Bootstrap" + module, b"ELF only used as a bound recipe fixture"
    source = "firmware/layout.py"
    bootstrap: dict[str, object] = {
        "schema": "aspex.bootstrap.build.v1",
        "stock_revision": revision,
        "binary_sha256": sha(binary),
        "binary_bytes": len(binary),
        "elf_sha256": sha(elf),
        "runtime_linked": False,
        "applications_linked": [],
        "original_firmware_sha256": sha(b"stock original"),
        "abi": {"major": 1, "minor": 3, "bytes": 32},
        "minimum_runtime": 0x30000,
        "sources": {source: sha((ROOT / source).read_bytes())},
        "recovery_runtime": {
            "sha256": sha(module),
            "bytes": len(module),
            "immutable": True,
            "build_receipt_sha256": sha(runtime_raw),
        },
    }
    if revision == 17818:
        bootstrap.update(native_admission="ordinary-model-only", physical_device_admission=False)
    return {
        RECIPE_BOOTSTRAP: canonical(bootstrap),
        RECIPE_RUNTIME: runtime_raw,
        RECIPE_SOURCE + source: (ROOT / source).read_bytes(),
        "bootstrap/addon.bin": binary,
        "bootstrap/addon.elf": elf,
        "runtime/aspex-runtime.axrt": module,
    }, bootstrap


class PlatformRecipeTests(unittest.TestCase):
    def test_exact_recipes_keep_both_revisions_and_reject_substitution(self) -> None:
        for revision in (17818, 19148):
            entries, bootstrap = recipe(revision)
            with self.subTest(revision=revision):
                self.assertEqual(validate(entries.__getitem__), bootstrap)
                for name in (
                    RECIPE_RUNTIME,
                    RECIPE_SOURCE + "firmware/layout.py",
                    "bootstrap/addon.bin",
                    "bootstrap/addon.elf",
                ):
                    changed = {**entries, name: entries[name] + b"changed"}
                    with (
                        self.subTest(member=name),
                        self.assertRaises((ValueError, json.JSONDecodeError)),
                    ):
                        validate(changed.__getitem__)

    def test_collect_retains_exact_receipts_and_frozen_sources_without_commands(self) -> None:
        entries, _ = recipe(17818)
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            for name, raw in entries.items():
                mapped = {
                    RECIPE_BOOTSTRAP: "bootstrap/build.json",
                    RECIPE_RUNTIME: "bootstrap/recovery-runtime-build.json",
                }.get(name, name.replace(RECIPE_SOURCE, "bootstrap/source-snapshot/"))
                path = root / mapped
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(raw)
            with (
                patch("subprocess.run", side_effect=AssertionError("no compiler")),
                patch("subprocess.Popen", side_effect=AssertionError("no worker")),
            ):
                collected = collect(root, ROOT)
            self.assertEqual(collected[RECIPE_BOOTSTRAP], entries[RECIPE_BOOTSTRAP])
            self.assertEqual(collected[RECIPE_RUNTIME], entries[RECIPE_RUNTIME])
            self.assertEqual(
                validate({**entries, **collected}.__getitem__)["stock_revision"], 17818
            )
            (root / "bootstrap/source-snapshot/firmware/layout.py").write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError, "source changed"):
                collect(root, ROOT)

    def test_candidate_receipt_is_existing_exact_link_not_new_review(self) -> None:
        entries, bootstrap = recipe()
        candidate = {
            "schema": "aspex.runtime.stock-image.v1",
            "status": "built-and-verified",
            "stock_revision": 19148,
            "build_receipt_sha256": sha(entries[RECIPE_BOOTSTRAP]),
            "original_sha256": bootstrap["original_firmware_sha256"],
            "candidate_sha256": "a" * 64,
        }
        check_candidate_record(canonical(candidate), entries[RECIPE_BOOTSTRAP])
        with self.assertRaisesRegex(ValueError, "exact reconstruction"):
            check_candidate_record(
                canonical({**candidate, "stock_revision": 17818}), entries[RECIPE_BOOTSTRAP]
            )


class LocalPreparationTests(unittest.TestCase):
    def test_local_preparation_uses_portable_files_and_exact_review_before_handoff(self) -> None:
        for revision in (17818, 19148):
            entries, bootstrap = recipe(revision)
            original, target = b"stock original", b"exact reviewed target"
            candidate = {
                "schema": "aspex.runtime.qualified-image.v1"
                if revision == 17818
                else "aspex.runtime.stock-image.v1",
                "candidate_sha256": sha(target),
                "image_layout": "expanded-paged-image",
            }
            platform = native_members()
            platform.update(entries)
            platform["bootstrap/build.json"] = canonical(bootstrap)
            distribution = json.loads(platform["build.json"])
            distribution.update(
                runtime={"firmware_revision": revision},
                bootstrap_abi=bootstrap["abi"],
                recovery_runtime=bootstrap["recovery_runtime"],
            )
            platform["build.json"] = canonical(distribution)
            with tempfile.TemporaryDirectory() as temporary, self.subTest(revision=revision):
                root = Path(temporary)
                backup = root / "backup"
                backup.mkdir()
                (backup / "original.sb").write_bytes(original)
                receipt = root / "reviewed-candidate.json"
                receipt.write_bytes(canonical(candidate))
                archive = root / "platform.zip"
                archive_at(archive, platform, version="3.0.0")
                bindings = {
                    "base_sha256": sha(original),
                    "target_sha256": sha(target),
                    "predeployment_review_sha256": "a" * 64,
                }
                document = {
                    "schema": "aspex.windows.deployment-input.v1",
                    "image_receipt": str(receipt),
                    "base_image": "missing/internal/base.sb",
                    "bindings": bindings,
                }
                selected = {"operation": "inspect-system-replicas", "revision": revision}

                def build(
                    original_path: Path,
                    build_dir: Path,
                    out: Path,
                    *,
                    source_root: Path,
                    layout: str,
                    original: bytes = original,
                    entries: dict[str, bytes] = entries,
                    revision: int = revision,
                    target: bytes = target,
                ) -> dict[str, object]:
                    self.assertEqual(original_path.read_bytes(), original)
                    self.assertEqual(
                        (build_dir / "build.json").read_bytes(), entries[RECIPE_BOOTSTRAP]
                    )
                    self.assertEqual(
                        (build_dir / "recovery-runtime-build.json").read_bytes(),
                        entries[RECIPE_RUNTIME],
                    )
                    self.assertEqual(
                        (source_root / "firmware/layout.py").read_bytes(),
                        entries[RECIPE_SOURCE + "firmware/layout.py"],
                    )
                    self.assertEqual(layout, "expand")
                    out.mkdir()
                    (out / f"aspex-runtime-rev{revision}.sb").write_bytes(target)
                    return {"candidate_sha256": sha(target)}

                with (
                    patch.object(
                        install,
                        "reviewed_selection",
                        return_value=(document, None, bindings, None, selected),
                    ),
                    patch.object(install, "check", return_value={"exact_original_image": True}),
                    patch("firmware.build_image.build", side_effect=build),
                    patch.object(install, "validate_target_proof") as verify,
                    patch("subprocess.Popen", side_effect=AssertionError("no child process")),
                ):
                    result = install.prepare(
                        archive.read_bytes(),
                        root / "config.json",
                        root / "read.json",
                        "b" * 64,
                        backup,
                        root / "prepared",
                    )
                    self.assertEqual(verify.call_args.kwargs["context"], "windows")
                    self.assertEqual(
                        verify.call_args.kwargs["predeployment_review_sha256"], "a" * 64
                    )
                    self.assertFalse(result["device_opened"])
                    self.assertFalse(result["review_generated"])
                    config = json.loads((root / "prepared/deployment.json").read_text())
                    self.assertEqual(Path(config["target_image"]).read_bytes(), target)
                    self.assertEqual(config["bindings"], bindings)
                    self.assertNotIn("missing/internal", config["base_image"])
                    with (
                        patch.object(
                            install,
                            "validate_target_proof",
                            side_effect=ValueError("independent review rejected"),
                        ),
                        self.assertRaisesRegex(ValueError, "review rejected"),
                    ):
                        install.prepare(
                            archive.read_bytes(),
                            root / "config.json",
                            root / "read.json",
                            "b" * 64,
                            backup,
                            root / "rejected",
                        )
                    self.assertFalse((root / "rejected").exists())
                    (backup / "original.sb").unlink()
                    with (
                        patch.object(install, "saved_base", return_value=original) as saved,
                        patch.object(
                            install,
                            "load_profile",
                            return_value={"original_sb_sha256": sha(original)},
                        ),
                        patch("tools.windows_transaction_directory.WindowsDirectory") as retained,
                    ):
                        with (
                            patch.object(
                                install,
                                "validate_target_proof",
                                side_effect=ValueError("independent review rejected"),
                            ),
                            self.assertRaisesRegex(ValueError, "review rejected"),
                        ):
                            install.prepare(
                                archive.read_bytes(),
                                root / "config.json",
                                root / "read.json",
                                "b" * 64,
                                backup,
                                root / "rejected-saved",
                                inspection_result=b"saved inspection fixture",
                            )
                        retained.assert_not_called()
                        self.assertFalse((backup / "original.sb").exists())
                        publisher = retained.return_value.__enter__.return_value.publish

                        def publish(name: str, raw: bytes, backup: Path = backup) -> None:
                            with (backup / name).open("xb") as stream:
                                stream.write(raw)

                        publisher.side_effect = publish
                        install.prepare(
                            archive.read_bytes(),
                            root / "config.json",
                            root / "read.json",
                            "b" * 64,
                            backup,
                            root / "from-saved",
                            inspection_result=b"saved inspection fixture",
                        )
                        retained.assert_called_once_with(backup, create=False)
                        publisher.assert_called_once_with("original.sb", original)
                        self.assertEqual(saved.call_args.kwargs["expected_sha256"], sha(original))
                        self.assertEqual((backup / "original.sb").read_bytes(), original)
                    receipt.unlink()
                    with self.assertRaisesRegex(ValueError, "missing its reviewed"):
                        install.prepare(
                            archive.read_bytes(),
                            root / "config.json",
                            root / "read.json",
                            "b" * 64,
                            backup,
                            root / "missing-proof",
                        )
                    self.assertFalse((root / "missing-proof").exists())

    def test_saved_read_selects_exact_bound_image_and_rejects_foreign_identity(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            image = b"actual saved original"
            (root / "system-60.sb").write_bytes(image)
            bindings = {
                "base_sha256": sha(image),
                "device_instance_sha256": "a" * 64,
                "physical_port_sha256": "b" * 64,
                "storage_identity_sha256": "c" * 64,
                "backup_raw_sha256": "d" * 64,
            }
            result = {
                "schema": "aspex.windows.original-updater-inspection.v1",
                "revision": 17818,
                "endpoint": {"instance_sha256": "a" * 64, "port_sha256": "b" * 64},
                "storage_identity_sha256": "c" * 64,
                "backup_raw_sha256": "d" * 64,
                "output": str(root),
                "systems": [
                    {
                        "image_sha256": sha(image),
                        "image_bytes": len(image),
                        "complete": True,
                        "sb_file": "system-60.sb",
                    }
                ],
            }
            with patch.object(install, "check", return_value={"exact_original_image": True}):
                self.assertEqual(install.saved_base(canonical(result), bindings, 17818), image)
                with self.assertRaisesRegex(ValueError, "different device"):
                    install.saved_base(
                        canonical({**result, "storage_identity_sha256": "e" * 64}), bindings, 17818
                    )
                with self.assertRaisesRegex(ValueError, "No actual system"):
                    install.saved_base(
                        canonical(result), {**bindings, "base_sha256": "f" * 64}, 17818
                    )
                saved_raw = canonical(result)
                current = {
                    "base_sha256": bindings["base_sha256"],
                    "backup_raw_sha256": bindings["backup_raw_sha256"],
                    "saved_inspection_sha256": sha(saved_raw),
                }
                self.assertEqual(
                    install.saved_base(
                        saved_raw, current, 17818, connection_binding="current-loader-connection"
                    ),
                    image,
                )
                for altered in (
                    {**current, "saved_inspection_sha256": "f" * 64},
                    {
                        key: value
                        for key, value in current.items()
                        if key != "saved_inspection_sha256"
                    },
                ):
                    with self.assertRaises(ValueError):
                        install.saved_base(
                            saved_raw,
                            altered,
                            17818,
                            connection_binding="current-loader-connection",
                        )
                with self.assertRaises(ValueError):
                    install.saved_base(
                        canonical({**result, "storage_identity_sha256": "e" * 64}),
                        current,
                        17818,
                        connection_binding="current-loader-connection",
                    )
                (root / "system-60.sb").write_bytes(b"changed")
                with self.assertRaisesRegex(ValueError, "differs"):
                    install.saved_base(canonical(result), bindings, 17818)

    def test_web_only_selects_prepared_files_without_starting_updater(self) -> None:
        selected = {
            "config": "config.json",
            "admission": "read.json",
            "admission_sha256": "a" * 64,
            "backup": "backup",
        }
        desktop = Desktop(
            None,
            deployment_inputs=(Path("config.json"), Path("read.json"), "a" * 64, Path("backup")),
        )
        desktop.deployment = {"job_sha256": "b" * 64}
        with (
            patch.object(
                install,
                "prepare",
                return_value={"deployment_inputs": selected, "device_opened": False},
            ),
            patch("aspex_manager.web.run_deployment") as run,
        ):
            result = desktop.perform(
                {"action": "platform-prepare", "data": base64.b64encode(b"platform").decode()}
            )
            self.assertEqual(desktop.deployment_inputs, selected)
            self.assertIsNone(desktop.deployment)
            self.assertIsInstance(result, dict)
            run.assert_not_called()
        with self.assertRaisesRegex(ValueError, "maintenance selection"):
            Desktop(None).perform({"action": "platform-prepare", "data": "YQ=="})
        with self.assertRaisesRegex(ValueError, "only supports"):
            Desktop(None, inspection_kit=(Path("permit"), "a" * 64, Path("backup"))).perform(
                {"action": "platform-prepare", "data": "YQ=="}
            )


if __name__ == "__main__":
    unittest.main()
