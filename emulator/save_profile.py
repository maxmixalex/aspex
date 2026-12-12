"""Read-only revision-bound original-OS save observation and assessment.

The hashes identify unchanged original instructions in the supported research
image. No proprietary instruction bytes are distributed here. Reaching the
pre-power-reset point proves a control-flow boundary, not cold persistence.
"""

import hashlib
import struct
from collections.abc import Mapping
from dataclasses import dataclass

from emulator.contracts import (
    Call,
    Fingerprint,
    MemoryReader,
    PersistenceStatus,
    SaveAssessment,
    SaveProfile,
)

PROFILE = "hp39gii-rev19148-original-save-v2"
SOURCE_STOCK_SB_SHA256 = "1eed3bed373d8721d7ba79aa9d217a18fe40e475dff5395ccf532e0d15b26cc5"
SOURCE_HVMI_SHA256 = "7ffc5ddfa8990b8e282c660f5dd42f14eb00a956493e29a99a7d8493e0d0d602"

FUNCTIONS = {
    0x108408: "global_cache_flush",
    0x3B45C2: "cache_flush_request",
    0x2ED7C: "drive_flush",
    0x3B1328: "close_and_flush_all",
}
CHECKPOINTS = {
    0x10B3EA: "full_state_save",
    0x13B098: "shutdown_tail",
    0x13B0AE: "pre_power_reset_save_completion",
}

# Address, complete-instruction span length, SHA256, purpose. The tail span
# includes both flush calls, their return boundary and the first reset write.
SPANS = (
    (
        0x3E433C,
        4,
        "a04110ca93c6b6be56f839529658ca235d556e0d5f20b71692618ee24addcfee",
        "firmware_revision",
    ),
    (
        0x109F06,
        12,
        "8c07b53b85198cb2db8a2e8a1fb14460c326d8717ef7f3bd8d2f7082466a1d76",
        "normalized_off_key",
    ),
    (
        0x10B3EA,
        12,
        "75d001dc9f0ef3e9d08847625aba4f94a20849fa029d667d81a645aaefd07a51",
        "full_state_save",
    ),
    (
        0x108408,
        28,
        "ce8d6690bcb51ead50f8fad42d6cfe552f510ffafd83012f1bc6151c5003c4b9",
        "global_cache_flush",
    ),
    (
        0x3B45C2,
        204,
        "5b6618e6351e101485dbc177fa7381b900f0bfc0c0512600e8d30dbac8c86971",
        "cache_flush_request",
    ),
    (
        0x2ED7C,
        118,
        "9345645ea8a9ddb64812ae0d7987431c914f471bd5e5de00732acd0a837034f6",
        "drive_flush",
    ),
    (
        0x13B098,
        36,
        "b7e123561f83bd0811fc00ee0cf1e544f659c599b3dff45fc020894e3ed43811",
        "shutdown_tail",
    ),
    (
        0x3B1328,
        68,
        "36f19ff30709303338e5e530d14e4a02bf7188020d8714033a1f934fcd87b507",
        "close_and_flush_all",
    ),
    (
        0x13B0AE,
        12,
        "63e604a2bf2ebb463132c8668de9294307e36fe3c3c6fff87b2ddad403428a3c",
        "pre_power_reset_save_completion",
    ),
)


# Independently mapped from the validated original Rev17818 SB. The original
# OFF caller and full-save entry are unchanged; the shutdown tail, resident
# drive-flush entry and paged close/cache functions have different relocations.
# These are exact instruction windows, never a uniform revision offset.
REV17818_SPANS = (
    (
        0x3E42F4,
        4,
        "83200e76d35748eaec015b449f8e297ac4b4b9b791cfb36c91b7df209870d536",
        "firmware_revision",
    ),
    (
        0x109F06,
        12,
        "8c07b53b85198cb2db8a2e8a1fb14460c326d8717ef7f3bd8d2f7082466a1d76",
        "normalized_off_key",
    ),
    (
        0x10B3EA,
        12,
        "75d001dc9f0ef3e9d08847625aba4f94a20849fa029d667d81a645aaefd07a51",
        "full_state_save",
    ),
    (
        0x108408,
        28,
        "db11b8b707cc61ac1b1704f96a071301ac155ee8e9a80a688c090f4132fe948c",
        "global_cache_flush",
    ),
    (
        0x3B4592,
        204,
        "b96c5f422aae7245576356962ee2d4d41fe650eb2fc7beaf3ae7bf62d0818d9e",
        "cache_flush_request",
    ),
    (
        0x2ED78,
        118,
        "e211ead94e52cf429cb26059608616a6d00b823f34b2308961d16acdb29d8bca",
        "drive_flush",
    ),
    (
        0x13B060,
        36,
        "2a59f93360da0237b131ddc24d2cff6c2d5d6467cb3e9fac2cbec9059629bed2",
        "shutdown_tail",
    ),
    (
        0x3B12F8,
        68,
        "eb9b21fc0ca9533a40c4b7213e9ee8edbecdcf66bc7b4f36a54acb31d174a131",
        "close_and_flush_all",
    ),
    (
        0x13B076,
        12,
        "63e604a2bf2ebb463132c8668de9294307e36fe3c3c6fff87b2ddad403428a3c",
        "pre_power_reset_save_completion",
    ),
)


@dataclass(frozen=True)
class Binding:
    revision: int
    profile: str
    source_sb_sha256: str
    source_hvmi_sha256: str
    functions: Mapping[int, str]
    checkpoints: Mapping[int, str]
    spans: tuple[tuple[int, int, str, str], ...]
    direct_global_return: int
    nested_global_return: int
    drive_returns: tuple[int, int]


def binding(revision: int = 19148) -> Binding:
    if revision == 19148:
        return Binding(
            revision,
            PROFILE,
            SOURCE_STOCK_SB_SHA256,
            SOURCE_HVMI_SHA256,
            FUNCTIONS,
            CHECKPOINTS,
            SPANS,
            0x13B0AA,
            0x3B134C,
            (0x3B461C, 0x3B4676),
        )
    if revision == 17818:
        return Binding(
            revision,
            "hp39gii-rev17818-original-save-v1",
            "a4173914004ca01b8104bda81a83042d4a3e4f8b036bc9384e23e040763bd934",
            "7df6c6b1950b023650303477d18c926087a09a7545a404587ad96056970c7390",
            {a: name for a, _, _, name in REV17818_SPANS if name in FUNCTIONS.values()},
            {a: name for a, _, _, name in REV17818_SPANS if name in CHECKPOINTS.values()},
            REV17818_SPANS,
            0x13B072,
            0x3B131C,
            (0x3B45EC, 0x3B4646),
        )
    raise ValueError(f"Unsupported original save revision: {revision}")


def _fingerprint(
    data: bytes, span: tuple[int, int, str, str], origin: str, profile: str = PROFILE
) -> Fingerprint:
    address, size, expected, name = span
    actual = hashlib.sha256(data).hexdigest()
    if len(data) != size or actual != expected:
        raise RuntimeError(
            f"{profile}: {origin} {name} fingerprint mismatch at {address:#x} "
            f"({len(data)}/{size} bytes, SHA256 {actual})"
        )
    return {"address": address, "bytes": size, "sha256": actual, "name": name}


def _mapped_span(sections: Mapping[str, bytes], address: int, size: int) -> bytes:
    """Map a span from sb_gate.inspect's already validated, decoded sections.

    HVMI is linked at 0xe8000. The original first CALL initializes memory;
    subsequent host LOAD/FILL commands supply the resident low-address code.
    Only the requested small span is materialized, including later overlays.
    """
    hvmi, host = sections["hvmi"], sections["host"]
    result, covered = bytearray(size), bytearray(size)

    def overlay(
        start: int, length: int, payload: bytes | None = None, fill: bytes | None = None
    ) -> None:
        lo, hi = max(address, start), min(address + size, start + length)
        if lo >= hi:
            return
        for target in range(lo, hi):
            source = target - start
            if payload is None and fill is None:
                raise ValueError("overlay requires LOAD bytes or a FILL word")
            if payload is not None:
                result[target - address] = payload[source]
            elif fill is not None:
                result[target - address] = fill[source % 4]
            covered[target - address] = 1

    overlay(0xE8000, len(hvmi), payload=hvmi)
    pos, after_call = 0, False
    while pos < len(host):
        if pos + 16 > len(host):
            raise ValueError("truncated validated host command")
        op = host[pos + 1]
        start, length, argument = struct.unpack_from("<III", host, pos + 4)
        pos += 16
        if op == 2:
            padded = (length + 15) & ~15
            if pos + padded > len(host) or start + length > 2**32:
                raise ValueError("validated host LOAD bounds")
            if after_call:
                overlay(start, length, payload=host[pos : pos + length])
            pos += padded
        elif op == 3:
            if start + length > 2**32:
                raise ValueError("validated host FILL bounds")
            if after_call:
                overlay(start, length, fill=struct.pack("<I", argument))
        elif op == 5:
            after_call = True
        elif op == 4:
            break
        elif op not in (0, 6):
            raise ValueError("unknown validated host command")
    if not all(covered):
        raise ValueError(f"candidate does not map save span at {address:#x}")
    return bytes(result)


def select_revision(sections: Mapping[str, bytes]) -> int:
    """Select one exact original revision word, then require all code in verify."""
    matches = []
    for revision in (19148, 17818):
        selected = binding(revision)
        span = next(item for item in selected.spans if item[3] == "firmware_revision")
        address, size, expected, _ = span
        try:
            data = _mapped_span(sections, address, size)
        except ValueError:
            continue
        if data == struct.pack("<I", revision) and hashlib.sha256(data).hexdigest() == expected:
            matches.append(revision)
    if len(matches) != 1:
        raise ValueError("The original save profile does not match one supported revision")
    return matches[0]


def verify(
    rsp: MemoryReader, sections: Mapping[str, bytes], *, revision: int = 19148
) -> SaveProfile:
    """Verify candidate bytes before USB transfer, then preflight mapped pages.

    Original demand-paged code can return E14 to a debugger read. Record that
    precise outcome without causing a guest page-in; live_entry_guard must
    verify watched code when normal execution naturally reaches each entry.
    Static provenance hashes below describe the original reference, while
    candidate section hashes bind the actual supplied image.
    """
    selected = binding(revision)
    static = [
        _fingerprint(_mapped_span(sections, a, n), span, "candidate", selected.profile)
        for span in selected.spans
        for a, n in [span[:2]]
    ]
    spans: list[Fingerprint] = []
    deferred: list[Fingerprint] = []
    for span in selected.spans:
        address, size, _, _ = span
        try:
            data = rsp.read(address, size)
        except RuntimeError as error:
            if error.args != (("memory read", hex(address), size, "E14"),):
                raise
            deferred.append({**static[len(spans) + len(deferred)], "read_error": "E14"})
            continue
        spans.append(_fingerprint(data, span, "live preflight", selected.profile))
    return {
        "schema": "aspex.stock-save-profile.v2",
        "profile": selected.profile,
        "firmware_revision": selected.revision,
        "source_stock_sb_sha256": selected.source_sb_sha256,
        "source_hvmi_sha256": selected.source_hvmi_sha256,
        "candidate_section_sha256": {
            name: hashlib.sha256(sections[name]).hexdigest() for name in ("hvmi", "host")
        },
        "static_verified_spans": static,
        "verified_spans": spans,
        "deferred_live_spans": deferred,
        "live_entry_verification_required": True,
        "read_only": True,
    }


def live_entry_guard(rsp: MemoryReader, address: int, *, revision: int = 19148) -> Fingerprint:
    """Verify code at a natural stop, or explicitly defer a prefetch-unmapped page.

    A deferred result is not a verified entry. The observer may let the CPU
    take its own prefetch abort, then must verify the re-entered address before
    recording a call/checkpoint or stepping the original instruction.
    """
    selected = binding(revision)
    if address not in selected.functions and address not in selected.checkpoints:
        raise ValueError("address is not a watched save-code entry")
    span = next(span for span in selected.spans if span[0] == address)
    try:
        data = rsp.read(address, span[1])
    except RuntimeError as error:
        if error.args != (("memory read", hex(address), span[1], "E14"),):
            raise
        return {
            "profile": selected.profile,
            "address": address,
            "bytes": span[1],
            "expected_sha256": span[2],
            "name": span[3],
            "deferred": True,
            "reason": "unmapped_instruction",
            "read_error": "E14",
        }
    return {
        "profile": selected.profile,
        **_fingerprint(data, span, "natural entry", selected.profile),
    }


def assess(status: PersistenceStatus, *, revision: int = 19148) -> SaveAssessment:
    """Assess recorded save control flow; never assert cold-data durability.

    The cache layer ignores individual drive errors, so retain and reject observed
    nonzero drive returns rather than treating a zero outer return as sufficient.
    No unsupported-drive exception has been established for this profile.
    """
    selected = binding(revision)
    expected_functions, expected_checkpoints = selected.functions, selected.checkpoints
    completion_address = next(
        a for a, name in expected_checkpoints.items() if name == "pre_power_reset_save_completion"
    )
    checks: dict[str, bool] = {}
    issues: list[str] = []
    drive_results: list[dict[str, int]] = []
    result: SaveAssessment = {
        "schema": "aspex.stock-save-assessment.v1",
        "profile": selected.profile,
        "completed": False,
        "successful": False,
        "cold_persistence_verified": False,
        "checks": checks,
        "issues": issues,
        "drive_results": drive_results,
        "scope": "Observed original save path and flush returns; requires a separate cold-data check.",
    }

    def check(name: str, value: object) -> None:
        checks[name] = bool(value)
        if not value:
            issues.append(name)

    try:
        check("observation_schema", status["schema"] == "aspex.stock-persistence-observation.v1")
        functions, checkpoints = status["functions"], status["checkpoints"]
        check(
            "profile_addresses",
            all(functions[n]["address"] == a for a, n in expected_functions.items())
            and all(checkpoints[n]["address"] == a for a, n in expected_checkpoints.items()),
        )
        points = checkpoints["pre_power_reset_save_completion"]["observations"]
        complete = next(
            (
                p
                for p in reversed(points)
                if p["address"] == completion_address
                and p["registers"]["r15"] == completion_address
            ),
            None,
        )
        result["completed"] = complete is not None
        if complete is None:
            check("completion_observed", False)
            return result

        end, thread = complete["wire_seq"], complete["thread"]
        full = next(
            (
                p
                for p in reversed(checkpoints["full_state_save"]["observations"])
                if p["wire_seq"] < end and p["thread"] == thread
            ),
            None,
        )
        tail = next(
            (
                p
                for p in reversed(checkpoints["shutdown_tail"]["observations"])
                if p["wire_seq"] < end and p["thread"] == thread
            ),
            None,
        )
        check(
            "full_save_tail_completion_order",
            full is not None and tail is not None and full["wire_seq"] < tail["wire_seq"] < end,
        )
        if full is None or tail is None:
            return result
        verification = status["entry_verification"]
        check("live_entry_guard_enabled", verification["enabled"] is True)
        check("no_live_entry_guard_failures", not verification["failures"])
        expected: dict[int, Fingerprint] = {
            a: {
                "profile": selected.profile,
                "address": a,
                "bytes": n,
                "sha256": digest,
                "name": name,
            }
            for a, n, digest, name in selected.spans
            if a in expected_functions or a in expected_checkpoints
        }
        guards = verification["results"]
        check(
            "live_entry_fingerprints",
            bool(guards)
            and all(
                g["address"] in expected
                and g["result"] == expected[g["address"]]
                and g["name"] == expected[g["address"]]["name"]
                and g["wire_seq_before"] < g["wire_seq"]
                for g in guards
            ),
        )
        entries = [
            (a, c["entry"])
            for a, name in expected_functions.items()
            for c in functions[name]["completed"] + functions[name]["pending"]
        ]
        entries.extend(
            (a, p)
            for a, name in expected_checkpoints.items()
            for p in checkpoints[name]["observations"]
        )
        previous, guarded = -1, True
        for address, entry in sorted(entries, key=lambda item: item[1]["wire_seq"]):
            guarded = guarded and any(
                g["address"] == address and previous < g["wire_seq"] < entry["wire_seq"]
                for g in guards
            )
            previous = entry["wire_seq"]
        check("every_entry_live_verified", guarded)
        deferrals = verification["deferrals"]
        valid_deferrals, resolved_deferrals = True, True
        for deferred in deferrals:
            address = deferred["address"]
            wanted = expected.get(address, {})
            expected_deferred: dict[str, object] = {
                k: v for k, v in wanted.items() if k != "sha256"
            }
            expected_deferred.update(
                {
                    "expected_sha256": wanted.get("sha256"),
                    "deferred": True,
                    "reason": "unmapped_instruction",
                    "read_error": "E14",
                }
            )
            before, after = deferred["before_registers"], deferred["after_registers"]
            valid_deferrals = valid_deferrals and (
                address in expected
                and deferred["result"] == expected_deferred
                and before["r15"] == address
                and bool(before["cpsr"] & 0x20)
                and after["r15"] in (0xC, 0xFFFF000C)
                and after["cpsr"] & 0x3F == 0x17
                and after["r14"] == (address + 4) & 0xFFFFFFFF
                and deferred["prefetch_abort_observed"] is True
                and deferred["breakpoint_rearmed"] is True
                and deferred["wire_seq_before"] < deferred["step_wire_seq"] < deferred["wire_seq"]
                and not any(
                    deferred["wire_seq_before"] < entry["wire_seq"] <= deferred["wire_seq"]
                    for _, entry in entries
                )
            )
            resolved_deferrals = resolved_deferrals and any(
                g["address"] == address and g["wire_seq_before"] > deferred["wire_seq"]
                for g in guards
            )
        check("only_architectural_prefetch_deferrals", valid_deferrals)
        check("all_prefetch_deferrals_reverified", resolved_deferrals)
        result["prefetch_deferrals"] = len(deferrals)
        check(
            "ordinary_off_caller",
            full["registers"]["r1"] == 0 and full["registers"]["r14"] == 0x109F13,
        )

        def records(name: str) -> list[Call]:
            return [
                c
                for c in functions[name]["completed"]
                if tail["wire_seq"] < c["entry"]["wire_seq"] < end
                and c["entry"]["thread"] == thread
            ]

        closes = [
            c for c in records("close_and_flush_all") if c["return_address"] == completion_address
        ]
        check("close_and_flush_return", len(closes) == 1)
        if len(closes) != 1:
            return result
        close = closes[0]
        # The observer takes the point snapshot before matching this return.
        # Both snapshots describe the same stopped CPU; their read sequences
        # differ. Do not require the return's wire sequence to precede the point.
        stop_end = max(end, close["return"]["wire_seq"])
        check(
            "completion_return_matches",
            close["return"]["registers"]["r15"] == completion_address
            and close["return"]["thread"] == thread
            and close["return_u32"] == complete["registers"]["r0"],
        )
        globals_ = records("global_cache_flush")
        direct = [
            c
            for c in globals_
            if c["return_address"] == selected.direct_global_return
            and c["return"]["wire_seq"] < close["entry"]["wire_seq"]
        ]
        nested = [
            c
            for c in globals_
            if c["return_address"] == selected.nested_global_return
            and close["entry"]["wire_seq"] < c["entry"]["wire_seq"]
            and c["return"]["wire_seq"] < close["return"]["wire_seq"]
        ]
        check("both_shutdown_global_flushes", len(direct) == 1 and len(nested) == 1)
        caches = records("cache_flush_request")
        for index, outer in enumerate(direct + nested):
            children = [
                c
                for c in caches
                if c["return_address"] == 0x108420
                and outer["entry"]["wire_seq"] < c["entry"]["wire_seq"]
                and c["return"]["wire_seq"] < outer["return"]["wire_seq"]
            ]
            check(f"global_flush_{index}_cache_return", len(children) == 1)

        # Preserve the tail's exact nesting checks, but also reject an earlier
        # flush error during object serialization in this same full-save call.
        observed = [
            c
            for name in expected_functions.values()
            for c in functions[name]["completed"]
            if full["wire_seq"] < c["entry"]["wire_seq"] < end and c["entry"]["thread"] == thread
        ]
        check(
            "matched_returns",
            all(
                c["return"]["thread"] == thread
                and c["return"]["registers"]["r15"] == c["return_address"]
                and c["entry"]["wire_seq"] < c["return"]["wire_seq"] <= stop_end
                for c in observed
            ),
        )
        check(
            "preserved_registers",
            all(
                all(c["preserved"].get(f"r{i}") is True for i in (*range(4, 12), 13))
                for c in observed
            ),
        )
        check("zero_flush_returns", all(c["return_u32"] == 0 for c in observed))
        full_caches = [c for c in observed if c["name"] == "cache_flush_request"]
        for c in [c for c in observed if c["name"] == "drive_flush"]:
            drive_results.append(
                {
                    "call_id": c["id"],
                    "drive_id": c["entry"]["registers"]["r0"],
                    "return_u32": c["return_u32"],
                    "return_signed": c["return_signed"],
                }
            )
            # Other original routines legitimately invoke drive_flush directly.
            # Only the known tail-cache call sites imply this nested contract.
            if (
                c["entry"]["wire_seq"] > tail["wire_seq"]
                and c["return_address"] in selected.drive_returns
            ):
                check(
                    f"drive_{c['id']}_nested_in_cache",
                    any(
                        p["entry"]["wire_seq"] < c["entry"]["wire_seq"]
                        and c["return"]["wire_seq"] < p["return"]["wire_seq"]
                        for p in full_caches
                    ),
                )
        check("drive_flush_observed", bool(drive_results))
        check(
            "no_pending_returns",
            not status["pending"] and all(not f["pending"] for f in functions.values()),
        )
        check("within_observation_budget", not status["budget_exhausted"])
        result["boundaries"] = {
            "full_save_wire_seq": full["wire_seq"],
            "tail_wire_seq": tail["wire_seq"],
            "completion_wire_seq": end,
            "thread": thread,
            "close_return_u32": close["return_u32"],
        }
        result["successful"] = all(checks.values())
    except (KeyError, TypeError, ValueError, IndexError) as error:
        issues.append(f"invalid_observation: {error}")
    return result
