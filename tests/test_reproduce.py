"""Reproduction records independent builds and does not promote failed checks."""

from __future__ import annotations

import contextlib
import io
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import reproduce
from firmware.compatibility import load_profile, profile_path
from tests.test_axrt import package
from tools.axrt import parse
from tools.json_data import list_value, load_object, object_value


class Reproduction(unittest.TestCase):
    def test_native_budget_uses_actual_package_and_rejects_unmatched_recipe(self) -> None:
        version = 0x30131
        child = package(module_version=version)
        data = bytes(package(image=bytes(60832), bss=144, module_version=version, shell=child))
        core: dict[str, object] = dict(parse(data))
        core.update(
            instruction_set="arm-thumb-v5tej",
            optimization="-Oz",
            lto=True,
            split_shell=True,
            split_maintenance=True,
            experimental_system_services=True,
            experimental_threads=True,
            experimental_objects=True,
            experimental_hardware=True,
            experimental_home_input=True,
            experimental_memory_reserve_pages=0,
        )
        budget = reproduce.native_profile_budget(core, data, version)
        self.assertEqual(budget["core_bootstrap_request_bytes"], 61047)
        self.assertEqual(budget["core_pages"], 15)
        for key, wrong in (
            ("split_shell", False),
            ("experimental_home_input", False),
            ("experimental_memory_reserve_pages", 2),
            ("sha256", "0" * 64),
        ):
            with self.subTest(key=key), self.assertRaises(ValueError):
                reproduce.native_profile_budget(dict(core, **{key: wrong}), data, version)
        with self.assertRaisesRegex(ValueError, "layout or version"):
            reproduce.native_profile_budget(core, data, version + 1)
        with self.assertRaisesRegex(ValueError, "firmware revision"):
            reproduce.native_profile_budget(core, data, version, revision=17818)
        oversized = bytes(package(image=bytes(61440), bss=144, module_version=version, shell=child))
        large = dict(core)
        large.update(parse(oversized))
        with self.assertRaisesRegex(ValueError, "15-page"):
            reproduce.native_profile_budget(large, oversized, version)

    def test_native_candidate_requires_explicit_version_before_creating_output(self) -> None:
        for extra in (
            ("--profile", "native-qualification"),
            ("--profile", "native-qualification", "--runtime-version", "0x30000"),
            ("--runtime-version", "0x30131"),
        ):
            with tempfile.TemporaryDirectory() as directory:
                output = Path(directory) / "must-not-exist"
                with (
                    patch("sys.argv", ["reproduce.py", "--out", str(output), *extra]),
                    contextlib.redirect_stderr(io.StringIO()),
                    self.assertRaises(SystemExit),
                ):
                    reproduce.main()
                self.assertFalse(output.exists())

    def run_fixture(
        self,
        output: Path,
        failure: str | None = None,
        *,
        revision: int = 19148,
        mixed: str = "",
    ) -> tuple[int, list[list[str]]]:
        commands: list[list[str]] = []

        def write(relative: str, value: object) -> None:
            path = output / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(value))

        def artifact(relative: str) -> None:
            path = output / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(relative.encode())

        def run(command: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
            del kwargs
            commands.append(command)
            script = command[1]
            is_archive = command[1:4] == ["-m", "migration", "build-helper"]
            component = "archive" if is_archive else Path(script).parent.name
            observed_revision = (
                (17818 if revision == 19148 else 19148) if mixed == component else revision
            )
            if failure == "archive-helper" and is_archive:
                return subprocess.CompletedProcess(command, 9)
            if failure and script.endswith(failure):
                return subprocess.CompletedProcess(command, 9)
            if script.endswith("integration/build_runtime.py"):
                object_path = str(output / "runtime-build/core.o")
                write(
                    "runtime-build/build.json",
                    {
                        "firmware_revision": observed_revision,
                        "applications_linked": [],
                        "symbols": {},
                        "sha256": "runtime fixture hash",
                        "elf_sha256": "elf fixture hash",
                        "commands": [
                            ["gcc", "-c", "runtime/src/loader.c", "-o", object_path],
                            ["gcc", "-nostdlib", object_path],
                        ],
                    },
                )
                artifact("runtime-build/aspex-runtime.elf")
                artifact("runtime/aspex-runtime.axrt")
            elif script.endswith("bootstrap/build.py"):
                recovery = Path(command[command.index("--recovery-runtime") + 1])
                self.assertTrue(recovery.is_file(), "Bootstrap must consume a completed Runtime")
                artifact("bootstrap/addon.bin")
                artifact("bootstrap/addon.elf")
                write(
                    "bootstrap/build.json",
                    {
                        "stock_revision": observed_revision,
                        "original_firmware_sha256": load_profile(observed_revision)[
                            "original_sb_sha256"
                        ],
                    },
                )
            elif script.endswith("apps/build.py"):
                records = [
                    {
                        "artifact": name,
                        "app_id": identity,
                        "app_version": 0x30000,
                        "sha256": name + " hash",
                        "file_bytes": 8,
                        "core_link_inputs": [],
                        "test_only": fixture,
                    }
                    for name, identity, fixture in (("normal", 8, False), ("fixture", 1, True))
                ]
                write(
                    "app-build/build-report.json",
                    {"core_link_inputs": [], "applications": records},
                )
                artifact("apps/normal.axf")
                artifact("apps/fixture.axf")
            elif script.endswith("runtime/build.py"):
                write(
                    "loader-checks/build.json",
                    {
                        "firmware_revision": observed_revision,
                        "host_contracts": {"result": "pass"},
                    },
                )
            elif script.endswith("sdk/check.py"):
                write(
                    "sdk-checks/verification.json",
                    {
                        "schema": "aspex.sdk.contract-checks.v2",
                        "result": "pass",
                        "original_os_execution": False,
                        "arm_execution": True,
                        "target_newlib_execution": True,
                        "host_contracts": {"result": "pass", "arm_execution": False},
                        "target_stdio_contract": {
                            "status": "PASS",
                            "arm_newlib_execution": True,
                            "original_os_execution": False,
                        },
                    },
                )
            elif is_archive:
                self.assertEqual(command[command.index("--mode") + 1], "archive-v4")
                artifact("archive-helper/aspex-original-archive-v4.axf")
                artifact("archive-helper/aspex-original-archive-v4.elf")
                write(
                    "archive-helper/build.json",
                    {
                        "firmware_revision": observed_revision,
                        "artifact_sha256": "archive fixture hash",
                        "mode": "archive-v4",
                    },
                )
            else:
                self.assertEqual(command[1:], ["-m", "unittest", "tests.test_shell", "-v"])
            return subprocess.CompletedProcess(command, 0)

        with (
            patch("sys.argv", ["reproduce.py", "--out", str(output), "--revision", str(revision)]),
            patch("reproduce.shutil.which", return_value="/fixture/compiler"),
            patch("reproduce.subprocess.run", side_effect=run),
            contextlib.redirect_stdout(io.StringIO()),
            contextlib.redirect_stderr(io.StringIO()),
        ):
            status = reproduce.main()
        return status, commands

    def test_explicit_revision_reaches_every_native_component_and_rejects_mixed_builds(
        self,
    ) -> None:
        for revision in (19148, 17818):
            with tempfile.TemporaryDirectory() as directory:
                output = Path(directory) / "build"
                status, commands = self.run_fixture(output, revision=revision)
                self.assertEqual(status, 0)
                selected = [command for command in commands if "--revision" in command]
                self.assertEqual(len(selected), 4)
                self.assertTrue(
                    all(
                        command[command.index("--revision") + 1] == str(revision)
                        for command in selected
                    )
                )
                receipt = load_object(output / "reproduce.json")
                self.assertEqual(receipt["firmware_revision"], revision)
                self.assertEqual(
                    receipt["firmware_profile_sha256"],
                    reproduce.digest(profile_path(revision)),
                )
        for component in ("integration", "bootstrap", "archive", "runtime"):
            with self.subTest(component=component), tempfile.TemporaryDirectory() as directory:
                output = Path(directory) / "build"
                status, _ = self.run_fixture(output, revision=17818, mixed=component)
                self.assertEqual(status, 1)
                receipt = load_object(output / "reproduce.json")
                self.assertEqual(receipt["status"], "failed")
                self.assertNotIn("deliverable_sha256", receipt)

    def test_original_image_must_match_explicit_revision_before_any_build(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            stock = root / "fixture.sb"
            stock.write_bytes(b"original firmware fixture")
            output = root / "not-created"
            with (
                patch(
                    "sys.argv",
                    [
                        "reproduce.py",
                        "--out",
                        str(output),
                        "--stock",
                        str(stock),
                        "--revision",
                        "17818",
                    ],
                ),
                patch(
                    "reproduce.digest",
                    return_value=load_profile(19148)["original_sb_sha256"],
                ),
                patch("reproduce.subprocess.run") as run,
                contextlib.redirect_stderr(io.StringIO()),
                self.assertRaises(SystemExit),
            ):
                reproduce.main()
            run.assert_not_called()
            self.assertFalse(output.exists())

    def test_runtime_first_build_keeps_fixtures_out_of_normal_receipt(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "build"
            status, commands = self.run_fixture(output)
            self.assertEqual(status, 0)
            scripts = [Path(command[1]).as_posix() for command in commands]
            self.assertTrue(scripts[0].endswith("integration/build_runtime.py"))
            self.assertTrue(scripts[1].endswith("bootstrap/build.py"))
            self.assertIn("--include-test-fixtures", commands[2])
            self.assertFalse(any("ppl" in script or "hpapp" in script for script in scripts))
            receipt = load_object(output / "reproduce.json")
            self.assertEqual(receipt["status"], "built-and-host-contracts-passed")
            self.assertFalse(receipt["original_os_execution_performed"])
            self.assertFalse(receipt["physical_device_write"])
            self.assertEqual(receipt["test_fixture_applications"], ["fixture"])
            rows = [object_value(row) for row in list_value(receipt["applications"])]
            self.assertEqual([row["artifact"] for row in rows], ["normal"])
            archive = object_value(receipt["archive_helper"])
            self.assertEqual(archive["mode"], "archive-v4")
            self.assertEqual(archive["protocol_format"], 4)
            self.assertFalse(archive["original_os_execution_in_this_build"])
            self.assertIn(
                "archive-helper/aspex-original-archive-v4.axf",
                object_value(receipt["deliverable_sha256"]),
            )
            shell = load_object(output / "shell-checks.json")
            self.assertFalse(shell["arm_execution"])
            self.assertFalse(shell["original_os_execution"])
            hashes = object_value(shell["source_sha256"])
            self.assertEqual(
                hashes["runtime/src/shell.c"],
                reproduce.digest(reproduce.ROOT / "runtime/src/shell.c"),
            )

    def test_failed_contract_retains_log_and_cannot_issue_passing_shell_receipt(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "build"
            status, _ = self.run_fixture(output, "sdk/check.py")
            self.assertEqual(status, 1)
            receipt = load_object(output / "reproduce.json")
            self.assertEqual(receipt["status"], "failed")
            self.assertNotIn("host_shell_contracts", receipt)
            self.assertNotIn("deliverable_sha256", receipt)
            steps = [object_value(step) for step in list_value(receipt["steps"])]
            self.assertEqual(steps[-1]["exit_code"], 9)
            self.assertTrue((output / "logs/sdk-contracts.log").is_file())

    def test_runtime_link_cannot_include_app_objects_or_hide_missing_compile_inputs(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            core: dict[str, object] = {
                "applications_linked": [],
                "symbols": {},
                "commands": [
                    ["gcc", "-c", "apps/src/hello.c", "-o", str(output / "hello.o")],
                    ["gcc", "-nostdlib", str(output / "hello.o")],
                ],
            }
            apps: dict[str, object] = {"core_link_inputs": [], "applications": []}
            with self.assertRaisesRegex(ValueError, "application source"):
                reproduce.check_independent_links(core, apps, output)
            core["commands"] = [["gcc", "-nostdlib", str(output / "unrecorded.o")]]
            with self.assertRaisesRegex(ValueError, "independently compiled"):
                reproduce.check_independent_links(core, apps, output)

    def test_failed_archive_build_cannot_publish_platform_artifact_receipt(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "build"
            status, _commands = self.run_fixture(output, "archive-helper")
            self.assertEqual(status, 1)
            receipt = load_object(output / "reproduce.json")
            self.assertEqual(receipt["status"], "failed")
            self.assertNotIn("archive_helper", receipt)
            self.assertNotIn("deliverable_sha256", receipt)
            self.assertTrue((output / "logs/archive-helper.log").is_file())

    def test_split_links_keep_all_module_inputs_accounted_for(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            modules = ("runtime", "shell", "maintenance")
            commands = [
                ["gcc", "-c", "runtime/src/" + name + ".c", "-o", str(output / (name + ".o"))]
                for name in modules
            ] + [
                [
                    "gcc",
                    "-nostdlib",
                    str(output / (name + ".o")),
                    "-o",
                    str(output / ("aspex-" + name + ".elf")),
                ]
                for name in modules
            ]
            core: dict[str, object] = {
                "applications_linked": [],
                "commands": commands,
                "split_shell": True,
                "split_maintenance": True,
            }
            apps: dict[str, object] = {"core_link_inputs": [], "applications": []}
            receipt = reproduce.check_independent_links(core, apps, output)
            self.assertEqual(len(list_value(receipt["runtime_modules"])), 3)
            for broken in (
                commands[:-1],
                [*commands, commands[-1]],
                [
                    *commands[:-1],
                    [
                        "gcc",
                        "-nostdlib",
                        str(output / "foreign.o"),
                        "-o",
                        str(output / "aspex-maintenance.elf"),
                    ],
                ],
            ):
                with self.subTest(commands=broken), self.assertRaises(ValueError):
                    reproduce.check_independent_links(dict(core, commands=broken), apps, output)


if __name__ == "__main__":
    unittest.main()
