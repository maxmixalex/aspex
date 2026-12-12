"""Observe the separate journal I/O trial during natural original-OS model boot.

No post-boot guest writes, service injection or synthesized return values are
permitted. Only normal SB boot writes precede the sealed observer. All media
and wire evidence remains private. This never accepts a physical uninstall.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import struct
import time
from pathlib import Path
from typing import Any

from emulator import ui
from emulator.contracts import ObserverRSP
from tools.arm_image import read_arm_image
from tools.model_checkpoint import NAND_BYTES, source_stream
from tools.model_identity import check_model
from tools.model_protocol import RunStop, port


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def step_past_stop(reader: ObserverRSP, pc: int, stalls: list[dict[str, Any]]) -> None:
    """Advance one observed boundary without counting a no-progress stop twice.

    Some original paging stops report the same pre-instruction PC again. Only
    an unchanged register set, task owner and stack may be retried. A real
    same-PC instruction, changed owner or exhausted bound remains a failure.
    Every read and step also remains in the complete RSP wire journal.
    """
    before = reader.regs()
    if before["r15"] != pc:
        raise ValueError("Journal single-step boundary moved before resume")
    thread = reader.word(0x1BB90)
    stack = reader.read(before["r13"], 32)
    reader.bp(pc, False)
    for attempt in range(1, 9):
        response = reader.command("s")
        if not response.startswith(("T", "S")):
            raise ValueError("Journal single step did not stop")
        if reader.reg(15) != pc:
            return
        after = reader.regs()
        after_thread = reader.word(0x1BB90)
        after_stack = reader.read(before["r13"], 32)
        stalls.append(
            {
                "pc": pc,
                "attempt": attempt,
                "response": response,
                "before": before,
                "after": after,
                "thread": thread,
                "after_thread": after_thread,
                "stack_hex": stack.hex(),
                "after_stack_hex": after_stack.hex(),
                "wire_seq": reader.seq,
            }
        )
        if after != before or after_thread != thread or after_stack != stack:
            raise ValueError("Same-PC journal step changed registers, task or stack")
    raise ValueError("Journal single step made no progress")


def seed_identity(seed: Path, provenance: Path, candidate_sha: str) -> dict[str, Any]:
    prior = json.loads(provenance.read_text())
    if (
        prior["schema"] != "aspex.model-replica-install-source.v1"
        and prior["candidate_sha256"] != candidate_sha
    ):
        raise ValueError("Seed was produced by a different candidate")
    if prior["schema"] == "aspex.model-replica-install-source.v1":
        from tools.model_replica_source import validate_source

        verified = validate_source(provenance, candidate_sha256=candidate_sha, stopped_nand=seed)
        expected = verified["final_nand_sha256"]
    elif prior["schema"] == "aspex.runtime.model-install.v1":
        copies = prior["usb_session"]["firmware_transfers"]
        if (
            prior["status"] != "installed-and-readback-verified"
            or prior.get("error")
            or prior["exit_code"] != 0
            or not prior["seed_unchanged"]
            or {c["tag"] for c in copies} != {"0x50", "0x60", "0x70"}
            or len(copies) != 3
            or not all(
                c["matches_input"] and c["original_bytes_sha256"] == candidate_sha for c in copies
            )
        ):
            raise ValueError("Incomplete original-updater replica proof")
        expected = prior["nand"]["after_sha256"]
    elif prior["schema"] == "aspex.finalizer.journal-model-observation.v1":
        panel = prior["panel"]
        if (
            prior["status"] != "journal-component-completed"
            or prior.get("error")
            or not panel["closed"]
            or panel["exit_code"] != 0
            or not panel["seed_unchanged"]
        ):
            raise ValueError("Prior journal boot did not close successfully")
        expected = panel["final_nand_sha256"]
    else:
        raise ValueError("Unsupported stopped-seed provenance")
    sha = hashlib.sha256()
    count = 0
    with source_stream(seed) as stream:
        while block := stream.read(1024 * 1024):
            sha.update(block)
            count += len(block)
    if count != NAND_BYTES or sha.hexdigest() != expected:
        raise ValueError("Seed differs from stopped, verified predecessor")
    return {"receipt_sha256": digest(provenance), "raw_sha256": expected, "raw_bytes": count}


def observe(
    candidate: Path,
    seed: Path,
    binary: Path,
    receipt: Path,
    seed_receipt: Path,
    libraries: Path,
    output: Path,
    seconds: float,
    *,
    stock_chain: bool = False,
) -> dict[str, Any]:
    image = json.loads((candidate / "candidate.json").read_text())
    expected_schema = (
        "aspex.finalizer.chain-model-image.v1"
        if stock_chain
        else "aspex.finalizer.journal-model-image.v1"
    )
    if image["schema"] != expected_schema or not image["model_only"]:
        raise ValueError("Expected the separate model journal image")
    sb = candidate / (
        "aspex-chain-model-only-rev19148.sb"
        if stock_chain
        else "aspex-journal-model-only-rev19148.sb"
    )
    if digest(sb) != image["candidate_sha256"]:
        raise ValueError("Candidate changed")
    component = Path(image["component_directory"])
    if digest(component / "build.json") != image["component_receipt_sha256"]:
        raise ValueError("Component receipt changed")
    build = json.loads((component / "build.json").read_text())
    if build["entry_target"] != (
        "ax_stock_chain_trial" if stock_chain else "ax_stock_journal_trial"
    ):
        raise ValueError("Component entry differs from selected trial")
    if digest(component / "purge-core.elf") != build["elf_sha256"]:
        raise ValueError("Component ELF changed")
    if digest(component / "symbols.txt") != build["symbols_sha256"]:
        raise ValueError("Component symbols changed")
    symbols = {
        parts[2]: int(parts[0], 16)
        for line in (component / "symbols.txt").read_text().splitlines()
        if len(parts := line.split()) == 3
    }
    linked = read_arm_image(component / "purge-core.elf", entry_symbol="ax_runtime_dispatch")
    identity = check_model(binary, receipt)
    holders: list[Any] = []
    stages: list[dict[str, Any]] = []
    events: list[dict[str, Any]] = []
    step_stalls: list[dict[str, Any]] = []
    result: dict[str, Any] = {
        "schema": "aspex.finalizer.chain-model-observation.v1"
        if stock_chain
        else "aspex.finalizer.journal-model-observation.v1",
        "status": "started",
        "candidate_sha256": image["candidate_sha256"],
        "seed_sha256": digest(seed),
        "model_identity": identity,
        "physical_device_test": False,
        "uninstall_accepted": False,
        "observer_sha256": digest(Path(__file__)),
        "seed_provenance": seed_identity(seed, seed_receipt, image["candidate_sha256"]),
        "stages": stages,
        "single_step_stalls": step_stalls,
    }
    ready = image["symbols"]["ax_journal_trial_ready"] & ~1
    park = image["symbols"]["ax_journal_trial_park"] & ~1
    entry = image["symbols"]["ax_fence_entry"] & ~1
    original = ui.BootRSP

    class JournalRSP(ui.BootRSP):
        def __init__(self, tcp_port: int, out: Path) -> None:
            super().__init__(tcp_port, out)
            holders.append(self)
            self.active = {entry, ready, park, 0x13B168}
            self.pending: dict[int, list[dict[str, Any]]] = {}
            self.module = 0
            self.done = False
            self.mark = 0
            self.apis = {
                0x3B0944: "open",
                0x28F76: "write",
                0x29000: "read",
                0x28F58: "close",
                0x108408: "cache",
                0x3B5A80: "media",
            }
            self.forbidden = {0x3B0944, 0x28F76, 0x3B0828} if stock_chain else set()
            if stock_chain:
                self.apis = {
                    0x3B0D58: "first",
                    0x108720: "chain_next",
                    0x108D34: "raw_slot",
                    0x28F58: "close",
                    0x108408: "cache",
                    0x3B5A80: "media",
                }
            for address in self.active:
                self.bp(address)

        def process(self, pc: int) -> None:
            pc_sequence = self.seq
            if pc == 0x13B168:
                raise ValueError("Original manager restoration became reachable")
            if pc in self.forbidden:
                raise ValueError("Read-only chain census reached a file mutation/open boundary")
            if pc in self.pending:
                for completed in self.pending.pop(pc):
                    completed["return_pc_seq"] = pc_sequence
                    completed["returned"] = self.reg(0)
                    completed["returned_seq"] = self.seq
                    completed["return_sp"] = self.reg(13)
                    completed["return_sp_seq"] = self.seq
                    if completed["api"] == "read" and completed["returned"] <= 512:
                        completed["output_hex"] = self.read(
                            completed["registers"]["r1"], completed["returned"]
                        ).hex()
                        completed["output_seq"] = self.seq
                    if completed["api"] == "open" and self.reg(0) < 0x80000000:
                        table = self.word(0x1F87C)
                        completed["handle_hex"] = self.read(table + 44 * self.reg(0), 44).hex()
                        completed["handle_address"] = table + 44 * completed["returned"]
                        completed["handle_seq"] = self.seq
                        if bytes.fromhex(completed["mode_hex"]).startswith(b"w\0"):
                            for address, name in ((0x108D34, "raw_slot"), (0x3B0728, "long_name")):
                                self.apis[address] = name
                                self.active.add(address)
                                self.bp(address)
                    elif completed["api"] in ("raw_slot", "long_name"):
                        count = 32 if completed["api"] == "raw_slot" else 520
                        completed["returned_r1"] = self.reg(1)
                        completed["returned_r1_seq"] = self.seq
                        completed["output_hex"] = self.read(
                            completed["registers"]["r2"], count
                        ).hex()
                        completed["output_seq"] = self.seq
                    elif completed["api"] == "first":
                        completed["output_hex"] = self.read(completed["registers"]["r0"], 40).hex()
                        completed["output_seq"] = self.seq
            if pc == entry:
                self.sealed = True
                result["entry"] = self.regs()
                result["entry_seq"] = self.seq
                result["entry_manager"] = self.word(0x91A4)
            elif pc == ready:
                self.module = self.reg(0)
                total = self.reg(1)
                expected = bytearray(linked["payload"])
                for off in linked["relocations"]:
                    value = struct.unpack_from("<I", expected, off)[0]
                    struct.pack_into("<I", expected, off, value + self.module)
                if total != len(expected) + linked["bss"]:
                    raise ValueError("Resident extent mismatch")
                actual = self.read(self.module, total)
                resident_seq = self.seq
                if actual != bytes(expected) + bytes(linked["bss"]):
                    raise ValueError("Resident copy/relocations/BSS differ from the exact ELF")
                result["resident"] = {
                    "base": self.module,
                    "bytes": total,
                    "sha256": hashlib.sha256(actual).hexdigest(),
                    "wire_seq": resident_seq,
                }
                self.mark = (
                    self.module
                    + symbols[
                        "ax_stock_chain_trial_record"
                        if stock_chain
                        else "ax_stock_journal_trial_record"
                    ]
                )
                self.active.update({self.mark, *self.apis, *self.forbidden})
                for address in {self.mark, *self.apis, *self.forbidden}:
                    self.bp(address)
            elif pc == self.mark:
                state = self.reg(0)
                stage, status = struct.unpack("<Ii", self.read(state, 8))
                stages.append(
                    {"stage": stage, "status": status, "state": state, "wire_seq": self.seq}
                )
                if stock_chain:
                    raw = self.read(state, 92)
                    row = stages[-1]
                    row.update(header_hex=raw.hex(), header_seq=self.seq)
                    count = struct.unpack_from("<I", raw, 20)[0]
                    if count > 8192:
                        raise ValueError("Guest allocation census exceeds resident link bound")
                    if stage == 4 and count:
                        address = self.module + symbols["ax_stock_chain_trial_links"]
                        links = self.read(address, count * 8)
                        row.update(links_hex=links.hex(), links_address=address, links_seq=self.seq)
                    if stage == 2:
                        row["volume_hex"] = self.read(0x1A6B4, 80).hex()
                        row["volume_seq"] = self.seq
                        row["volume_pointer"] = self.word(0x1F884)
                        row["volume_pointer_seq"] = self.seq
                        row["volume_count"] = self.word(0x24064)
                        row["volume_count_seq"] = self.seq
                else:
                    # Preserve the complete resident owner only in private evidence.
                    (output / f"stage-{len(stages):02d}-resident.bin").write_bytes(
                        self.read(self.module, len(linked["payload"]) + linked["bss"])
                    )
            elif pc == park:
                result["park"] = self.regs()
                result["park_seq"] = self.seq
                result["park_manager"] = self.word(0x91A4)
                result["park_manager_seq"] = self.seq
                result["park_fs_mutex"] = self.read(0x1F84C, 16).hex()
                result["park_fs_mutex_seq"] = self.seq
                if self.module:
                    result["stack_guards"] = {}
                    result["stack_guard_sequences"] = {}
                    for side in ("low", "high"):
                        result["stack_guards"][side] = self.read(
                            self.module + symbols["ax_purge_stack_guard_" + side], 16
                        ).hex()
                        result["stack_guard_sequences"][side] = self.seq
                self.done = True
                return
            elif pc in self.apis:
                # The original raw-directory implementation can itself call
                # the FAT reader. The census records its fixed component's
                # own ABI invocations; nested original implementation calls
                # remain in the complete wire but are not separate census
                # links or new externally owned directory acquisitions.
                caller = self.reg(14) & ~1
                if stock_chain and not self.module <= caller < self.module + len(linked["payload"]):
                    step_past_stop(self, pc, step_stalls)
                    self.bp(pc)
                    return
                event: dict[str, Any] = {"api": self.apis[pc], "pc": pc, "registers": self.regs()}
                event["registers_seq"] = self.seq
                event["instruction_hex"] = self.read(pc, 8).hex()
                event["instruction_seq"] = self.seq
                if event["api"] == "open":
                    event["name_hex"] = self.read(self.reg(0), 20).hex()
                    event["name_seq"] = self.seq
                    event["mode_hex"] = self.read(self.reg(1), 3).hex()
                    event["mode_seq"] = self.seq
                elif event["api"] == "first":
                    event["pattern_hex"] = self.read(self.reg(1), 4).hex()
                    event["pattern_seq"] = self.seq
                elif event["api"] == "write":
                    count = self.reg(2)
                    if count != 512:
                        raise ValueError("Journal trial attempted an unbounded or non-record write")
                    event["wire_hex"] = self.read(self.reg(1), count).hex()
                    event["wire_seq"] = self.seq
                events.append(event)
                return_pc = self.reg(14) & ~1
                self.pending.setdefault(return_pc, []).append(event)
                self.bp(return_pc)
                self.active.add(return_pc)
            step_past_stop(self, pc, step_stalls)
            if (
                pc in {entry, ready, park, self.mark, *self.apis, *self.forbidden, 0x13B168}
                or pc in self.pending
            ):
                self.bp(pc)
            else:
                self.active.discard(pc)

        def run(self, seconds: float) -> RunStop:
            deadline = time.monotonic() + seconds
            while time.monotonic() < deadline:
                pc = self.reg(15)
                if pc in self.active:
                    self.process(pc)
                    if self.done:
                        return {"timeout": False, "reason": "journal trial park"}
                    continue
                stopped = super().run(max(0.001, min(0.1, deadline - time.monotonic())))
                if not stopped["timeout"] and self.reg(15) not in self.active:
                    return stopped
            return {"timeout": True, "reason": "journal trial bounded observation"}

    ui.BootRSP = JournalRSP  # type: ignore[misc,assignment]
    panel = None
    try:
        args = ui.PanelArguments(
            binary=binary,
            candidate=sb,
            seed=seed,
            out=output,
            library_path=libraries,
            port=0,
            boot_seconds=seconds,
            hold_ms=200,
            release_ms=100,
            qtest_port=port(),
        )
        panel = ui.Panel(args)
        (output / "observer.py").write_bytes(Path(__file__).read_bytes())
        panel.boot()
        if not holders or not holders[0].done:
            raise ValueError("Journal trial did not reach its natural park")
        stage_ids = [s["stage"] for s in stages]
        lifecycle = (
            stage_ids[:2] == [1, 2]
            and len(stage_ids) > 3
            and stage_ids[2:-1] == [4] * (len(stage_ids) - 3)
            and stage_ids[-1] == 6
            if stock_chain
            else stage_ids in ([1, 2, 3, 4, 5], [1, 2, 6, 5])
        )
        good = (
            lifecycle
            and all(s["status"] == 0 for s in stages)
            and result["park"]["r0"] == 0
            and result["park_manager"] == 0
            and all(v == "53505841" * 4 for v in result["stack_guards"].values())
            and not holders[0].pending
        )
        prefix = "chain" if stock_chain else "journal"
        result["status"] = prefix + ("-component-completed" if good else "-component-failed")
    except BaseException as error:
        result["error"] = repr(error)
        result["status"] = "chain-component-failed" if stock_chain else "journal-component-failed"
        raise
    finally:
        if panel:
            panel.close()
            result["panel"] = panel.report
        ui.BootRSP = original  # type: ignore[misc]
        output.mkdir(parents=True, exist_ok=True)
        with gzip.open(output / "original-io.json.gz", "wt") as log:
            json.dump(events, log)
        result["original_io_calls"] = {
            name: sum(e["api"] == name for e in events) for name in {e["api"] for e in events}
        }
        (output / ("chain-run.json" if stock_chain else "journal-run.json")).write_text(
            json.dumps(result, indent=2) + "\n"
        )
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("candidate", "seed", "binary", "receipt", "seed-receipt", "libraries", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--seconds", type=float, default=180)
    parser.add_argument("--stock-chain", action="store_true")
    args = parser.parse_args()
    result = observe(
        args.candidate,
        args.seed,
        args.binary,
        args.receipt,
        args.seed_receipt,
        args.libraries,
        args.output,
        args.seconds,
        stock_chain=args.stock_chain,
    )
    print(
        json.dumps(
            {key: result[key] for key in ("status", "original_io_calls")}
            | {"stages": len(result["stages"])}
        )
    )


if __name__ == "__main__":
    main()
