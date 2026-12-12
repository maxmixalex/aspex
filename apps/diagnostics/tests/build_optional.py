"""Build the same ABI 1.7 manifests with a supplied optional public service SDK.

Only an ignored compiler-wrapper/include directory is created. Baseline public
headers and the ordinary application build remain unchanged.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--service-root", type=Path, required=True)
    parser.add_argument("--compiler", type=Path, required=True)
    parser.add_argument("--out", type=Path, default=ROOT / "build/diagnostics-v18")
    parser.add_argument("--dist", type=Path, default=ROOT / "dist/diagnostics-v18")
    args = parser.parse_args()
    compiler = args.compiler.resolve()
    include = args.out.resolve() / "public-sdk"
    include.mkdir(parents=True, exist_ok=True)
    headers = (
        "services/include/aspex.h",
        "sdk/include/aspex_services.h",
        "sdk/include/aspex_display.h",
        "sdk/include/aspex_graphics_service.h",
        "sdk/include/aspex_text_service.h",
        "sdk/include/aspex_system_information_service.h",
        "sdk/include/aspex_hardware_service.h",
    )
    hashes = {}
    for name in headers:
        source = args.service_root / name
        destination = include / source.name
        shutil.copyfile(source, destination)
        hashes[name] = hashlib.sha256(destination.read_bytes()).hexdigest()
    commands = args.out.resolve() / "compiler"
    commands.mkdir(exist_ok=True)
    prefix = commands / "arm-none-eabi-"
    wrapper = commands / "arm-none-eabi-gcc"
    wrapper.write_text(
        "#!/bin/sh\nexec "
        + shlex.quote(str(compiler))
        + " "
        + shlex.quote("-I" + str(include))
        + ' "$@"\n'
    )
    wrapper.chmod(0o755)
    for tool in ("readelf", "objdump", "size"):
        link = commands / ("arm-none-eabi-" + tool)
        if link.is_symlink():
            link.unlink()
        link.symlink_to(compiler.with_name(compiler.name.removesuffix("gcc") + tool))
    compiler_root = compiler.parents[1]
    command = [
        sys.executable,
        str(ROOT / "apps/build.py"),
        "--manifest",
        str(ROOT / "apps/diagnostics/manifest.json"),
        "--out",
        str(args.out),
        "--dist",
        str(args.dist),
        "--toolchain-prefix",
        str(prefix),
        "--newlib-dir",
        str(compiler_root / "lib/arm-none-eabi/newlib"),
        "--newlib-include",
        str(compiler_root / "include/newlib"),
    ]
    subprocess.run(command, cwd=ROOT, check=True)
    receipt = {
        "public_header_sha256": hashes,
        "source_sha256": {
            str(path.relative_to(ROOT)): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sorted((ROOT / "apps/diagnostics").rglob("*"))
            if path.is_file() and path.suffix in (".c", ".h", ".py", ".json", ".md")
        },
        "artifact_sha256": {
            path.name: hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sorted(args.dist.glob("*.axf"))
        },
        "real_compiler": str(compiler),
        "real_compiler_sha256": hashlib.sha256(compiler.read_bytes()).hexdigest(),
        "minimum_manifest_abi": 65543,
        "baseline_headers_modified": False,
        "command": command,
    }
    (args.out / "optional-build-receipt.json").write_text(json.dumps(receipt, indent=2) + "\n")


if __name__ == "__main__":
    main()
