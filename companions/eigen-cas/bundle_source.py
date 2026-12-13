#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Bundle matching GPL companion, pinned upstream, MIT SDK source and notices."""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import os
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

from prepare_upstream import verify_existing

ROOT = Path(__file__).resolve().parent
PROJECT = Path(
    os.getenv(
        "ASPEX_SOURCE",
        ROOT / "aspex-sdk-snapshot" if (ROOT / "aspex-sdk-snapshot").is_dir() else ROOT.parents[1],
    )
)


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT / "dist")
    args = parser.parse_args()
    verify_existing()
    build = json.loads((ROOT / "cas-axf-build.json").read_text())
    for name in ("host-contract.json", "arm-cas-contract.json", "cas-axf-ui-contract.json"):
        evidence = json.loads((ROOT / name).read_text())
        if evidence["status"] != "passed":
            raise ValueError(f"Unpassed contract: {name}")
        if name == "cas-axf-ui-contract.json" and evidence["axf_sha256"] != build["sha256"]:
            raise ValueError("GUI evidence is for a different AXF")
    for name, expected in build["companion_sources"].items():
        if digest(ROOT / name) != expected:
            raise ValueError(f"Companion source changed since AXF build: {name}")
    axf = ROOT / "eigenmath-port/build-arm/eigen-cas-3.1.0-preview.axf"
    if digest(axf) != build["sha256"]:
        raise ValueError("AXF changed since build metadata")
    members: dict[str, Path] = {}
    for pattern in (
        "*.py",
        "*.md",
        "SOURCE.json",
        "UPSTREAM.json",
        "*contract.json",
        "cas-axf-build.json",
    ):
        members.update({p.name: p for p in ROOT.glob(pattern) if p.is_file()})
    for p in (ROOT / "eigenmath-port").rglob("*"):
        if p.is_file() and (
            len(p.relative_to(ROOT / "eigenmath-port").parts) == 1 or p.parent.name == "include"
        ):
            members[str(p.relative_to(ROOT))] = p
    index = json.loads((ROOT / "SOURCE.json").read_text())
    members.update(
        {
            "eigenmath-upstream/" + item["path"]: ROOT / "eigenmath-upstream" / item["path"]
            for item in index["files"]
        }
    )
    sdk = set(build["sdk_snapshot"])
    sdk.update(
        "sdk/tests/" + name for name in ("graphics_test.c", "mathui_test.c", "mathdoc_test.c")
    )
    sdk.update(
        str(p.relative_to(PROJECT)) for p in (PROJECT / "sdk/licenses").rglob("*") if p.is_file()
    )
    for name in sdk:
        path = PROJECT / name
        expected = build["sdk_snapshot"].get(name)
        if expected and digest(path) != expected:
            raise ValueError(f"SDK source changed since AXF build: {name}")
        members["aspex-sdk-snapshot/" + name] = path
    args.out.mkdir(parents=True, exist_ok=True)
    archive = args.out / "eigen-cas-3.1.0-preview-source.tar.gz"
    with (
        archive.open("wb") as raw,
        gzip.GzipFile(fileobj=raw, mode="wb", mtime=0) as gz,
        tarfile.open(fileobj=gz, mode="w") as tar,
    ):
        for name, path in sorted(members.items()):
            info = tar.gettarinfo(str(path), arcname="eigen-cas-source/" + name)
            info.uid = info.gid = info.mtime = 0
            info.uname = info.gname = ""
            with path.open("rb") as stream:
                tar.addfile(info, stream)
    with tempfile.TemporaryDirectory(prefix="eigen-cas-source-") as temporary:
        folder = Path(temporary)
        with tarfile.open(archive) as tar:
            tar.extractall(folder, filter="data")
        restored = folder / "eigen-cas-source"
        subprocess.run(
            [sys.executable, str(restored / "prepare_port.py")], check=True, capture_output=True
        )
        original = {
            p.name: digest(p) for p in (ROOT / "eigenmath-port/src").iterdir() if p.is_file()
        }
        recreated = {
            p.name: digest(p) for p in (restored / "eigenmath-port/src").iterdir() if p.is_file()
        }
        if original != recreated:
            raise ValueError("Corresponding source did not regenerate the built engine")
    (args.out / "LICENSE-GPL-2.txt").write_bytes((ROOT / "eigenmath-port/LICENSE").read_bytes())
    (args.out / "LICENSE-Aspex-MIT.txt").write_bytes((PROJECT / "LICENSE").read_bytes())
    (args.out / "README.md").write_text(
        "# Independent Eigen CAS preview\n\nThis GPL-2.0-or-later companion is not gbl08ma's Prizm application. Keep its complete corresponding source archive, GPL and MIT notices, and runtime-notices/ with the binary. ARM/API-fixture checks passed; stock-OS and physical-device acceptance are separate. See the source README for capabilities, limits and reproduction.\n"
    )
    for notice in (PROJECT / "sdk/licenses").rglob("*"):
        if notice.is_file():
            target = args.out / "runtime-notices" / notice.relative_to(PROJECT / "sdk/licenses")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(notice.read_bytes())
    binary = args.out / axf.name
    binary.write_bytes(axf.read_bytes())
    report = {
        "schema": "aspex.eigen-cas.distribution.v1",
        "source_regeneration_verified": True,
        "source_file_count": len(members),
        "engine_generated_files": len(original),
        "upstream_commit": index["commit"],
        "license": "GPL-2.0-or-later",
        "original_os_execution": False,
        "physical_hardware_execution": False,
        "source_members": {name: digest(path) for name, path in sorted(members.items())},
        "artifacts": {
            p.name: {"bytes": p.stat().st_size, "sha256": digest(p)} for p in (archive, binary)
        },
    }
    (args.out / "manifest.json").write_text(json.dumps(report, indent=2) + "\n")
    print(
        json.dumps(
            {"source": str(archive), "binary": str(binary), "source_regeneration_verified": True}
        )
    )


if __name__ == "__main__":
    main()
