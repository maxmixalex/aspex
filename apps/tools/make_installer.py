#!/usr/bin/env python3
"""Prepare an ordinary USB-transferable Program from AXF or AXRT; no guest I/O.

Run from any directory. The output .actions.json is for an already open empty
Program editor. It does not create, CHECK, RUN, save, or execute anything.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import struct
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import NotRequired, TypedDict

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from runtime.tools.axf import parse
from tools.axrt import parse as parse_runtime

PROJECT = Path(__file__).resolve().parents[2]


class ExpectedCall(TypedDict):
    command: str
    operation: NotRequired[int]
    offset: int
    result: int


class SourcePart(TypedDict):
    name: str
    text: str
    index: int
    count: int
    package_sha256: str
    expected_result: int
    expected_calls: list[ExpectedCall]


class DriverSource(TypedDict):
    name: str
    text: str
    helpers: list[str]
    expected_result: int
    expected_calls: list[ExpectedCall]


class ChainSources(TypedDict):
    parts: list[SourcePart]
    driver: DriverSource


RESERVED_PROGRAM_NAMES = frozenset({"ASPEX", "ASPEXRT", "ASPEXCTL", "ASPEXPUT"})


def program_name(name: str) -> str:
    if not re.fullmatch(r"[A-Z][A-Z0-9]{0,7}", name) or name in RESERVED_PROGRAM_NAMES:
        raise ValueError("use a 1..8 character uppercase Program name distinct from Aspex commands")
    return name


LETTERS = {
    "A": "click:vars",
    "B": "click:math",
    "C": "click:fraction",
    "D": "click:xtn",
    "E": "click:sin",
    "F": "click:cos",
    "G": "click:tan",
    "H": "click:ln",
    "I": "click:log",
    "J": "click:square",
    "K": "click:power",
    "L": "click:leftparen",
    "M": "click:rightparen",
    "N": "click:divide",
    "O": "click:comma",
    "P": "key:7",
    "Q": "key:8",
    "R": "key:9",
    "S": "key:asterisk",
    "T": "key:4",
    "U": "key:5",
    "V": "key:6",
    "W": "key:minus",
    "X": "key:1",
    "Y": "key:2",
    "Z": "key:3",
}
PLAIN = {
    "(": "click:leftparen",
    ")": "click:rightparen",
    ",": "click:comma",
    ".": "key:dot",
    "+": "key:kp_add",
    "-": "key:minus",
    "*": "key:asterisk",
    "/": "key:slash",
    "\n": "key:ret",
}
SPECIAL = {
    ";": ["key:a", "click:negative"],
    ":": ["key:a", "key:dot"],
    "=": ["key:shift", "key:dot"],
    "{": ["key:shift", "key:8"],
    "}": ["key:shift", "key:9"],
    '"': ["key:a", "key:0"],
    "[": ["key:shift", "key:5"],
    "]": ["key:shift", "key:6"],
}


def actions(text: str) -> list[str]:
    result = []
    for char in text:
        if char in LETTERS:
            result.extend(["key:a", LETTERS[char]])
        elif "0" <= char <= "9":
            result.append("key:" + char)
        elif char in PLAIN:
            result.append(PLAIN[char])
        elif char in SPECIAL:
            result.extend(SPECIAL[char])
        else:
            raise ValueError("Unsupported front-panel character " + repr(char))
    return result


def direct_punctuation(items: Sequence[str]) -> list[str]:
    """These qcodes resolve to the exact same front-panel matrix keys as clicks."""
    aliases = {
        "click:leftparen": "key:bracket_left",
        "click:rightparen": "key:bracket_right",
        "click:comma": "key:comma",
        "click:divide": "key:slash",
    }
    return [aliases.get(item, item) for item in items]


def digest(data: bytes | bytearray) -> str:
    return hashlib.sha256(data).hexdigest()


def make_source(
    blob: bytes | bytearray, name: str, words_per_line: int
) -> tuple[str, tuple[int, ...]]:
    if len(blob) < 128 or blob[:8] != b"AXF5APP\0" or len(blob) % 2:
        raise ValueError("Complete even-length AXF package required")
    words = struct.unpack("<" + "H" * (len(blob) // 2), blob)
    # Newlines are established whitespace in the ARM Program parser. Do not
    # assume an unproven space key or paste raw text into the emulator.
    literals = []
    for first in range(0, len(words), words_per_line):
        literals.append(",".join(str(w) for w in words[first : first + words_per_line]))
    list_text = ",\n".join(literals)
    source = (
        f"EXPORT\n{name}()\nBEGIN\nLOCAL\nI,L;\nASPEXCTL(1,0);\n"
        f"L:={{{list_text}}};\nFOR\nI\nFROM\n1\nTO\n{len(words)}\nDO\n"
        "ASPEXPUT(2*(I-1),L(I));\nEND;\nRETURN(ASPEXCTL(2,0));\nEND;\n"
    )
    # Verify the generated ordinary constants reproduce the entire package,
    # including metadata/CRC/relocations, not an isolated instruction stream.
    rendered = source.split("L:={", 1)[1].split("};", 1)[0]
    decoded = struct.pack("<" + "H" * len(words), *(int(w.strip()) for w in rendered.split(",")))
    if decoded != blob:
        raise AssertionError("source payload differs from AXF")
    return source, words


def make_chunk_source(
    blob: bytes | bytearray, name: str, runtime: bool = False, chunk_bytes: int = 256
) -> str:
    """Use bounded original String values, with a verified byte round trip."""
    pieces = [blob[i : i + chunk_bytes] for i in range(0, len(blob), chunk_bytes)]
    lines = ["EXPORT", name + "()", "BEGIN", "ASPEXRT(1,0,0);" if runtime else "ASPEXCTL(1,0);"]
    offset = 0
    for piece in pieces:
        encoded = piece.hex().upper()
        lines.append(
            f'ASPEXRT(2,{offset},"{encoded}");' if runtime else f'ASPEXPUT({offset},"{encoded}");'
        )
        offset += len(piece)
    lines.extend(["RETURN(ASPEXRT(3,0,0));" if runtime else "RETURN(ASPEXCTL(2,0));", "END;", ""])
    source = "\n".join(lines)
    decoded = b"".join(bytes.fromhex(value) for value in re.findall(r'"([0-9A-F]*)"', source))
    if decoded != blob:
        raise AssertionError("String constants differ from input container")
    return source


def make_stream_sources(
    blob: bytes | bytearray, name: str, runtime: bool = False, part_bytes: int = 2048
) -> list[SourcePart]:
    """Reuse one original Program name while streaming into native staging.

    The host must explicitly run and verify each part before importing the next.
    Ordinary import alone is insufficient: later parts replace earlier sources.
    """
    if part_bytes < 256 or part_bytes % 256:
        raise ValueError("stream part bytes must be a positive multiple of 256")
    final_result = (
        parse_runtime(blob)["module_version"] if runtime else parse(blob).metadata["app_id"]
    )
    count = (len(blob) + part_bytes - 1) // part_bytes
    sources: list[SourcePart] = []
    for index, first in enumerate(range(0, len(blob), part_bytes)):
        end = min(first + part_bytes, len(blob))
        lines = ["EXPORT", name + "()", "BEGIN"]
        calls: list[ExpectedCall] = []
        if not index:
            lines.append("ASPEXRT(1,0,0);" if runtime else "ASPEXCTL(1,0);")
            calls.append(
                {
                    "command": "ASPEXRT" if runtime else "ASPEXCTL",
                    "operation": 1,
                    "offset": 0,
                    "result": 1 if runtime else 0,
                }
            )
        for offset in range(first, end, 256):
            piece = blob[offset : min(offset + 256, end)]
            call = (
                f'ASPEXRT(2,{offset},"{piece.hex().upper()}")'
                if runtime
                else f'ASPEXPUT({offset},"{piece.hex().upper()}")'
            )
            last = offset + len(piece) == end and index != count - 1
            lines.append("RETURN(" + call + ");" if last else call + ";")
            step: ExpectedCall = {
                "command": "ASPEXRT" if runtime else "ASPEXPUT",
                "offset": offset,
                "result": offset + len(piece),
            }
            if runtime:
                step["operation"] = 2
            calls.append(step)
        if index == count - 1:
            lines.append("RETURN(ASPEXRT(3,0,0));" if runtime else "RETURN(ASPEXCTL(2,0));")
            calls.append(
                {
                    "command": "ASPEXRT" if runtime else "ASPEXCTL",
                    "operation": 3 if runtime else 2,
                    "offset": 0,
                    "result": final_result,
                }
            )
        lines.extend(["END;", ""])
        sources.append(
            {
                "name": name,
                "text": "\n".join(lines),
                "index": index,
                "count": count,
                "package_sha256": digest(blob),
                "expected_result": calls[-1]["result"],
                "expected_calls": calls,
            }
        )
    decoded = b"".join(
        bytes.fromhex(value)
        for row in sources
        for value in re.findall(r'"([0-9A-F]*)"', row["text"])
    )
    if decoded != blob:
        raise AssertionError("stream Program constants differ from input container")
    return sources


def make_chain_driver(name: str, parts: Sequence[SourcePart]) -> DriverSource:
    """Call already imported, distinct helper Programs in their package order.

    Each helper is an ordinary EXPORT function. This is source generation only;
    compilation, execution and persistence require the original OS runner.
    """
    program_name(name)
    if not parts:
        raise ValueError("a Program chain requires at least one helper")
    helpers = [program_name(part["name"]) for part in parts]
    if len(set(helpers)) != len(helpers) or name in helpers:
        raise ValueError("chain driver and helper Program names must be distinct")
    lines = ["EXPORT", name + "()", "BEGIN"]
    lines.extend(helper + "();" for helper in helpers[:-1])
    lines.extend(["RETURN(" + helpers[-1] + "());", "END;", ""])
    return {
        "name": name,
        "text": "\n".join(lines),
        "helpers": helpers,
        "expected_result": parts[-1]["expected_result"],
        "expected_calls": [call.copy() for part in parts for call in part["expected_calls"]],
    }


def make_chain_sources(
    blob: bytes | bytearray,
    name: str,
    runtime: bool = False,
    part_bytes: int = 2048,
    *,
    helper_prefix: str = "AXP",
    first_helper: int = 1,
) -> ChainSources:
    """Generate bounded, distinct helpers and one driver for a single RUN.

    A multi-package host may concatenate the returned parts, advance
    first_helper by their count, and call make_chain_driver once for the complete
    list. Upload every helper first and the driver last; source readback alone
    never establishes execution.
    """
    program_name(name)
    if not re.fullmatch(r"[A-Z][A-Z0-9]{0,2}", helper_prefix):
        raise ValueError("helper prefix must contain 1..3 uppercase letters/digits")
    if type(first_helper) is not int or first_helper < 1:
        raise ValueError("first helper number must be a positive integer")
    parts = make_stream_sources(blob, name, runtime, part_bytes)
    if first_helper + len(parts) - 1 > 99999:
        raise ValueError("helper numbers exceed the five-digit Program naming field")
    for number, part in enumerate(parts, first_helper):
        helper = helper_prefix + f"{number:05d}"
        part["name"] = helper
        part["text"] = part["text"].replace(
            "EXPORT\n" + name + "()\n", "EXPORT\n" + helper + "()\n", 1
        )
    return {"parts": parts, "driver": make_chain_driver(name, parts)}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("container", type=Path)
    parser.add_argument(
        "--name", required=True, help="owned Program name, uppercase letters/digits, max 8"
    )
    parser.add_argument("--out", type=Path, default=PROJECT / "dist/installers")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--stream", action="store_true", help="sequential same-name carrier manifest")
    mode.add_argument(
        "--chain",
        action="store_true",
        help="distinct bounded helpers and one original-OS driver RUN",
    )
    parser.add_argument(
        "--part-bytes", type=int, default=2048, help="container bytes per sequential carrier"
    )
    parser.add_argument(
        "--encoding",
        choices=("hex", "u16"),
        default="hex",
        help="hex Strings; u16 for older Runtime",
    )
    parser.add_argument("--words-per-line", type=int, default=16)
    parser.add_argument(
        "--front-panel-actions",
        action="store_true",
        help="also emit optional key-entry actions for a single Program",
    )
    parser.add_argument(
        "--seconds", type=float, default=0.4, help="requested front-panel pacing, in seconds"
    )
    parser.add_argument(
        "--direct-punctuation", action="store_true", help="use qcode aliases for punctuation"
    )
    args = parser.parse_args()
    if not re.fullmatch("[A-Z][A-Z0-9]{0,7}", args.name):
        parser.error("name must be 1..8 uppercase letters/digits")
    if not 1 <= args.words_per_line <= 64:
        parser.error("words per line must be 1..64")
    if args.part_bytes < 256 or args.part_bytes % 256:
        parser.error("part bytes must be a positive multiple of 256")
    blob = args.container.read_bytes()
    runtime = blob[:4] == b"AXRT"
    version = (
        parse_runtime(blob)["module_version"] if runtime else parse(blob).metadata["app_version"]
    )
    if (runtime or args.stream or args.chain) and args.encoding != "hex":
        parser.error("AXRT and sequential streams require hex transport")
    package = {
        "kind": "AXRT" if runtime else "AXF",
        "sha256": digest(blob),
        "file_bytes": len(blob),
        "app_id": None if runtime else struct.unpack_from("<I", blob, 28)[0],
        "version": version,
    }
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    stem = args.container.stem
    if args.stream or args.chain:
        if args.front_panel_actions:
            parser.error(
                "sequential streams are executed and verified by the explicit stream runner"
            )
        chain_sources = (
            make_chain_sources(blob, args.name, runtime, args.part_bytes) if args.chain else None
        )
        source_parts = (
            chain_sources["parts"]
            if chain_sources
            else make_stream_sources(blob, args.name, runtime, args.part_bytes)
        )
        mode_name = "chain" if chain_sources else "stream"
        parts: list[dict[str, object]] = []
        for row in source_parts:
            filename = f"{stem}.{mode_name}{row['index'] + 1:03d}.ppl"
            text = row["text"]
            part: dict[str, object] = {key: value for key, value in row.items() if key != "text"}
            (out / filename).write_text(text)
            part.update(
                source=filename,
                source_sha256=digest(text.encode()),
                source_utf16_bytes=len(text.encode("utf-16le")),
            )
            parts.append(part)
        manifest: dict[str, object] = {
            "schema": "aspex.program-chain.v1" if chain_sources else "aspex.program-stream.v1",
            "program_name": args.name,
            "packages": [package],
            "parts": parts,
        }
        if chain_sources:
            driver = chain_sources["driver"]
            driver_file = stem + ".driver.ppl"
            driver_text = driver["text"]
            (out / driver_file).write_text(driver_text)
            manifest["part_bytes"] = args.part_bytes
            manifest["driver"] = {
                "name": driver["name"],
                "helpers": driver["helpers"],
                "source": driver_file,
                "source_sha256": digest(driver_text.encode()),
                "source_utf16_bytes": len(driver_text.encode("utf-16le")),
                "expected_result": driver["expected_result"],
                "expected_calls": driver["expected_calls"],
            }
        target = out / (stem + "." + mode_name + ".json")
        target.write_text(json.dumps(manifest, indent=2) + "\n")
        print(
            json.dumps(
                {
                    "manifest": str(target),
                    "parts": len(parts),
                    "program_name": args.name,
                    "container_sha256": digest(blob),
                    "constant_roundtrip_equal": True,
                    "requires_sequential_execution": not bool(chain_sources),
                    "original_program_runs": 1 if chain_sources else len(parts),
                },
                indent=2,
            )
        )
        return
    source = (
        make_chunk_source(blob, args.name, runtime)
        if args.encoding == "hex"
        else make_source(blob, args.name, args.words_per_line)[0]
    )
    filename = stem + ".ppl"
    (out / filename).write_text(source)
    imports = [{"name": args.name, "source": filename}]
    (out / (stem + ".imports.json")).write_text(json.dumps(imports, indent=2) + "\n")
    action_file = None
    if args.front_panel_actions:
        convert = direct_punctuation if args.direct_punctuation else lambda x: x
        commands = [
            {
                "actions": convert(actions(line.replace(" ", "\n"))),
                "seconds": args.seconds,
                "label": args.name + " source line " + str(i + 1),
            }
            for i, line in enumerate(source.splitlines(keepends=True))
        ]
        action_file = stem + ".actions.json"
        (out / action_file).write_text(json.dumps(commands, indent=2) + "\n")
    report = {
        "schema": "aspex.program-installer.v1",
        "container": package["kind"],
        "container_sha256": package["sha256"],
        "container_bytes": package["file_bytes"],
        "app_id": package["app_id"],
        "version": package["version"],
        "encoding": args.encoding,
        "program_name": args.name,
        "source": filename,
        "source_sha256": digest(source.encode()),
        "source_utf16_bytes": len(source.encode("utf-16le")),
        "import_manifest": stem + ".imports.json",
        "action_file": action_file,
        "constant_roundtrip_equal": True,
        "execution_performed": False,
        "transport_note": "Single Program source and compiled objects consume original user memory; use --stream for bounded residency.",
    }
    (out / (stem + ".json")).write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
