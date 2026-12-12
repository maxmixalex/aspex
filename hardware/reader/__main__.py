"""Development reader CLI. A device is opened only by an explicit subcommand."""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path

from hardware.reader.host import READER_ID, ROM_ID, USB, Reader, acquire, download
from hardware.reader.image import load_checked
from tools.json_data import str_value


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="operation", required=True)
    make = commands.add_parser("build", help="Build the RAM payload; does not access USB")
    make.add_argument("--out", type=Path, required=True)
    make.add_argument("--compiler")
    verify = commands.add_parser("verify", help="Check the adjacent image without opening USB")
    verify.add_argument("--manifest", type=Path, required=True)
    for name in ("download", "info", "acquire", "stop"):
        command = commands.add_parser(name)
        command.add_argument("--manifest", type=Path, required=True)
        command.add_argument("--bus", type=int, required=True)
        command.add_argument("--address", type=int, required=True)
        command.add_argument("--libusb")
        if name in ("download", "acquire"):
            command.add_argument("--out", type=Path, required=True)
    options = parser.parse_args()
    if options.operation == "build":
        from hardware.reader.build import build

        print(json.dumps(build(options.out, options.compiler), indent=2))
        return
    image, record = load_checked(options.manifest)
    if options.operation == "verify":
        print(json.dumps({"status": "valid-canonical-image", "build": record}, indent=2))
        return
    # Output collisions are rejected before a ROM transfer starts.
    if options.operation == "download" and options.out.exists():
        parser.error("Download receipt already exists")
    profile = ROM_ID if options.operation == "download" else READER_ID
    transport = USB(options.bus, options.address, profile, options.libusb)
    try:
        if options.operation == "download":
            receipt = download(transport, image, record)
            with options.out.open("x", encoding="utf-8") as stream:
                json.dump(receipt, stream, indent=2)
                stream.write("\n")
        else:
            reader = Reader(transport)
            if options.operation in ("info", "stop"):
                identity = reader.info()
                if identity.build_id != str_value(record["build_id"]):
                    raise ValueError("Connected reader build differs from this manifest")
                receipt = asdict(identity)
                if options.operation == "stop":
                    reader.stop()
                    receipt["stop_confirmed"] = True
            else:

                def progress(done: int, total: int) -> None:
                    print(f"Read {done}/{total} pages in this pass", file=sys.stderr)

                receipt = acquire(reader, options.out, str_value(record["build_id"]), progress)
        print(json.dumps(receipt, indent=2))
    finally:
        transport.close()


if __name__ == "__main__":
    main()
