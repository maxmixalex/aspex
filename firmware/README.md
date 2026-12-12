# Bootstrap deployment and Runtime lifecycle

For the Aspex 3.0 resident Shell and ordinary FAT applications, start with the
[current architecture](../docs/architecture.md). The Program-carrier workflows
below also preserve historical 2.x deployment and migration reproduction; they
are not a requirement for copying and running ordinary 3.0 AXF files.

Aspex has three separately built layers:

| Layer | Artifact | Deployment |
|---|---|---|
| Permanent bootstrap and compatibility class | A small addition to a locally built Rev 19148 SB image | Initial system installation, or an explicit bootstrap update |
| Runtime | `aspex-runtime.axrt` | Sequential ordinary Program/USB carriers and `ASPEXRT`; no firmware rebuild |
| Applications | Independent `.axf` packages | Runtime package manager; no firmware rebuild |

The bootstrap keeps the `ASPEX`, `ASPEXCTL`, `ASPEXPUT` and `ASPEXRT` names available even when no Runtime is installed. Persistent native App class callbacks also remain in the bootstrap. The external Runtime is loaded into original OS heap memory, validated, relocated, published to the instruction cache and called synchronously. Its owned allocation is cleared and released after return. See [bootstrap format and API](../bootstrap/README.md) and [hardware compatibility](../docs/compatibility.md).

## Supported inputs

`inputs.lock.json` identifies the separately acquired HP package. Original firmware, updater binaries, disassemblies and calculator snapshots are not repository contents. The preferred installer source is [HP’s November 2013 Connectivity Kit](https://ftp.hp.com/pub/calculators/39gII/HP_Connectivity_Kit_2013_11_11.exe); the lock records its URL, byte count and complete SHA-256. `tools/extract_hp_kit.py` decodes this installer and uses 7-Zip to extract its MSI/CAB payload without executing HP software. The historical ZIP mirror remains an alternative acquisition reference, not a required step.

| Input | SHA-256 |
|---|---|
| Rev 19148 ARM `firmware.sb` | `1eed3bed373d8721d7ba79aa9d217a18fe40e475dff5395ccf532e0d15b26cc5` |
| Corresponding ARM `updater.sb` | `471915a767d1cbe4f9c1f0f919fef84984862eeb3568094c3173d09280c062b2` |
| Current source-built RTC v2 model ELF | `65555b7ae6918da8a6da3472cbccbfdb52e858716ffed903b24027689dc7c248` |
| Historical retained USB input model ELF | `0a375a1bae7f00d076c39489b2dd314e18f38ec7e6922c54d15be0c24201a7f6` |

Use the current RTC v2 model for storage acceptance. Model launchers accept an explicit `--binary-receipt` bound to the source lock and actual rebuilt ELF; the retained earlier hash remains recognized for historical reproduction. A rebuild receipt records provenance; it does not replace dynamic acceptance. When `--library-path` contains `ld-linux-x86-64.so.2`, the launcher explicitly uses that loader with its matching libraries. All managed model instances use a 64 MiB TCG translation cache.

## Build the bootstrap image

Run from the repository root with the compiler on `PATH` and the documented Python dependencies installed:

```sh
python bootstrap/build.py --out build/bootstrap
python firmware/build_image.py \
  --original inputs/firmware.sb \
  --build-dir build/bootstrap --out build/firmware
python firmware/compatibility.py --image build/firmware/aspex-runtime-rev19148.sb
```

The historical output filename `aspex-runtime-rev19148.sb` now contains the permanent bootstrap, not the external Runtime or any application. `candidate.json` binds the complete SB to its bootstrap ELF/BIN, source hashes, original firmware and exact original-OS patches. `--source-root` can point to a build's `source-snapshot` when later workspace edits differ from the binary actually built.

The linked addition starts at `0x006B85B0`. The original image has `0xA40` usable padding bytes before the next section's 16-byte tag. `--layout auto` uses that space only if the complete bootstrap fits; larger bootstraps extend the paged image while keeping the existing six coarse page tables. The current bootstrap exceeds the small gap. The builder checks the upper limit, both original pager-bound copies, host LOAD integrity, resource identity and the full original descriptor table. It rejects writable static sections and unresolved ELF relocations.

The image also contains one exact two-byte repair to the original empty zone-map constructor. It starts the scan from the mapper's already computed data/hidden-region reserve, rather than unused space in the first system region. All original scan bounds, metadata handling and erase/write/error paths remain. The profile verifies the original selector and surrounding instructions before the builder substitutes it. This repair changes neither partitions nor data-volume formatting. The current streamed installer requires the repaired image; an AXRT update alone cannot install it. See [storage compatibility](../docs/compatibility.md#storage-layout-and-rtc-state).

The 3.0 builder additionally keeps one NAND metadata byte store in resident code.
It replaces the exact `0x26824` helper call with the equivalent ARMv5 Thumb store
and NOP, removing an observed NAND-lock-held instruction-page dependency. The
profile fingerprints the caller and helper, resolves its unique host LOAD, and
the builder recomputes that LOAD's CRC and command checksum. The first controlled
original-OS model run completed four Standard C workloads and normal OFF. A
subsequent original-updater deployment verified all three complete replicas;
an independent restart retained the files and completed eight more workloads,
four application entries and normal OFF. Physical acceptance remains separate.
See the [bilingual contract and evidence](../docs/development/nand-resident-call.md).

## Initial model installation

Start from a stopped, initialized original-system NAND and keep a checkpoint. The tools create new working copies and never overwrite the input seed.

```sh
python tools/model_checkpoint.py snapshot \
  --input inputs/stock-nand.bin.gz --out checkpoints/before-aspex
python tools/model_install.py \
  --firmware build/firmware/aspex-runtime-rev19148.sb \
  --updater inputs/updater.sb \
  --binary build/emulator/qemu-system-arm \
  --binary-receipt build/emulator/build-receipt.json \
  --seed checkpoints/before-aspex/nand.bin.gz --out runs/install
python tools/audit_model_update.py runs/install --out runs/install/audit.json
python tools/model_checkpoint.py snapshot \
  --input runs/install/nand-working.bin --out runs/install/checkpoint
```

This runs the original ARM updater and writes its three system drives with ordinary USB BOT/SCSI requests. It reads each complete image back. No data-volume format, media erase or user-data-drive write command is sent. This is a host-protocol statement, not a claim that the original flash translation layer performs no internal erase. A new-process `model_install.py` invocation with `--verify-only` checks all three images again without system writes.

The snapshot command runs after the stopped installation and creates the compressed checkpoint used below. `model_install.py` itself leaves `nand-working.bin`; it does not create a `checkpoint` directory automatically.

If the source NAND has never completed the original first-run setup, boot it, select a language, enter Home, then use **Shift → ON/C** to save and turn off before importing Programs. A USB source readback made before initialization is not proof of persistence after first-run setup.

## Differential system deployment

`delta_image.py` compares actual complete SB bytes, including encrypted host data, headers, tags and moved resources. It does not estimate changed sectors from source-code size.

```sh
python firmware/delta_image.py \
  --base inputs/firmware.sb \
  --target build/firmware/aspex-runtime-rev19148.sb \
  --out build/bootstrap-delta.json
python tools/model_deploy.py \
  --base inputs/firmware.sb \
  --target build/firmware/aspex-runtime-rev19148.sb \
  --updater inputs/updater.sb \
  --binary build/emulator/qemu-system-arm \
  --binary-receipt build/emulator/build-receipt.json \
  --seed checkpoints/before-aspex/nand.bin.gz --out runs/delta
python tools/audit_model_delta.py runs/delta \
  --base inputs/firmware.sb \
  --target build/firmware/aspex-runtime-rev19148.sb \
  --out runs/delta/audit.json
python tools/model_checkpoint.py snapshot \
  --input runs/delta/nand-working.bin --out runs/delta/checkpoint
```

Before any write, the deployment tool reads all three complete base replicas and requires an exact match to `--base`. It recomputes changed sectors from the actual media, including its observed tail. It then writes only differing 2,048-byte sectors through the original `C123` handler, in tag order `0x70`, `0x60`, `0x50`. Each replica receives a complete target readback before the next is updated. The independent auditor checks read-response hashes and every transfer range, and currently requires the supported erased-padding profile.

An earlier measured bootstrap candidate changed 148 of 3,118 sectors per replica: 303,104 bytes instead of a complete 6,384,672-byte SB transfer. Actual full-write and delta runs produced the same complete 138,412,032-byte NAND SHA-256. The 6,172-byte bootstrap used with Runtime 2.0.2 was subsequently deployed from a newer, normally stopped state containing installed Runtime, GraphPad and user data: the actual update from candidate `e9aa2d1d…` to `a5fe5054…` changed ten sectors per replica, with complete base preflight and target readback. No user-data-drive write, media erase or format command was sent. Subsequent original-OS execution verifies application and user-data retention; the transfer audit alone does not replace it. These counts belong to those candidate pairs, and each later build must compute its own plan. See [acceptance boundaries](../docs/history/2.x/acceptance/2.0.3.md#original-updater-and-storage-integration); physical flash endurance and power-loss tolerance remain separate.

For a later bootstrap update, use the previous complete candidate SB as `--base` and the most recent stopped NAND as `--seed`. Do not use an old NAND checkpoint when the goal is to preserve newly created user data. The delta tool rejects automatic replacement of an installed compatibility shim by a pure stock SB.

## Install or update the external Runtime

Build the module and an explicit stream of bounded ordinary Program carriers:

```sh
python integration/build_runtime.py --out build/runtime --dist dist/runtime
python apps/tools/make_installer.py dist/runtime/aspex-runtime.axrt \
  --name AXRTNEW --stream --out dist/installers
python emulator/usb_import.py \
  --seed runs/install/checkpoint/nand.bin.gz \
  --firmware build/firmware/aspex-runtime-rev19148.sb \
  --build-dir build/bootstrap \
  --binary build/emulator/qemu-system-arm \
  --binary-receipt build/emulator/build-receipt.json \
  --imports dist/installers/aspex-runtime.stream.json \
  --execute-stream --out runs/runtime-install
```

The seed must have completed first-run setup, and `--build-dir` must identify the bootstrap actually installed in its system image. For an update, use the most recent stopped NAND and a module with an increased `--version`; rebuilding the same version does not authorize replacing an active module.

The stream manifest binds the complete AXRT bytes, each carrier source and its expected command returns. The default carrier contains up to 2,048 package bytes, passed as individual hexadecimal String arguments of at most 256 decoded bytes. This bounds each source file without imposing that bound on the module. Every part uses the same disposable Program name, here `AXRTNEW`; choose a name reserved for this transport because the original USB receiver replaces its source repeatedly.

With `--execute-stream`, the runner uploads one source through the original F7 receiver, verifies its F8 readback, then disconnects USB. Normal front-panel keys open the original Program Catalog and select `AXRTNEW`. Read-only observations verify the selected row, the original Catalog widget and the complete UTF-16 source before the runner presses **F6 RUN**. It observes the original Program RUN/evaluation path and the real bootstrap command returns, and advances only when every expected result matches. The first part begins staging; only the last part seals and publishes the module. Missing or unexpected returns stop the stream. The runner then replaces the last carrier with a small completion-receipt Program, executes its `ASPEXRT(7,0,0)` storage barrier through the original Program Catalog, and requires the actual zero result. It then requests normal **Shift → ON/C** OFF and observes the original save boundary before saving a new checkpoint.

Default USB import only transfers source; it does not execute an installer. A stream manifest therefore requires explicit `--execute-stream`, and importing all same-name parts without running them in sequence is insufficient. The stream path relies on the original F7 parser and actual Program Catalog RUN execution. Opening EDIT/CHECK is an optional way to diagnose a source-parser error, not a required step for each carrier. Large helper-call entry Programs and their conditional syntax are not prerequisites for this path.

The combined final-bootstrap stream completed 39 carriers for Runtime 2.0.1 and five AXF packages, checked all 301 actual native returns and 78 original RUN/evaluation returns, and stopped through normal OFF. A subsequent new-process cold boot launched the Standard C AXF through the original Apps Catalog, executed its real newlib entry and returned normally. GraphPad separately reopened its previously saved file before any new write. These are version-bound original-OS results, recorded in [Acceptance](../docs/history/2.x/acceptance/2.0.3.md). A successful F8 readback alone proves only current-session source bytes; it does not replace actual SEAL, normal OFF or cold execution evidence.

Applications use the same `--stream` generator with an independent `.axf` input. An AXF stream additionally requires `--runtime` and `--runtime-build` pointing to the installed module and its exact build receipt, so observations can verify the independently loaded Runtime. Application installation then updates the original Apps catalog through Runtime services. See the installation guide for the complete application workflow.

The active module is stored in one of two Aspex-owned bank files. A replacement is staged, fully checked, copied into the inactive bank and read back before a new checksummed journal record publishes it. A corrupt latest bank can fall back to an older valid bank. Updating while in that state preserves the bank and journal that actually remain loadable. The current published version is the normal update floor; an explicit rollback changes that baseline. This is version management, not a security anti-rollback counter.

Staging itself is replace-in-place. After an interrupted transfer, restart with BEGIN and resend the module; do not assume a partially written stage can resume. This does not publish partial code or overwrite the protected active bank.

## Disable, remove and recover Runtime without rolling back user data

These commands run in the original Home interpreter even when the Runtime is absent:

| Command | Effect |
|---|---|
| `ASPEXRT(0,0,0)` | Active module version, or zero |
| `ASPEXRT(0,1,0)` | State: 0 absent, 1 active, 2 disabled, 3 invalid |
| `ASPEXRT(0,2,0)` | Highest committed journal sequence |
| `ASPEXRT(0,7,0)` | Positive diagnostic error number from module selection, or zero |
| `ASPEXRT(4,0,0)` | Disable Runtime; retain its recovery banks. Repeating this is idempotent. |
| `ASPEXRT(5,0,0)` | Validate and republish the retained previous Runtime |
| `ASPEXRT(6,0,0)` | Publish both disabled journals, then truncate Runtime banks and staging |
| `ASPEXRT(7,0,0)` | Flush original filesystem/cache and NAND mappings; return zero on success |

PURGE removes the external Runtime payload while preserving user Programs, Function data, installed application packages and their data. The small compatibility shim and disabled journals remain. A subsequent installation can restore Runtime services without replacing firmware. The stream's completion-receipt Program is an ordinary user Program and can be removed through the original Program Catalog when no longer needed.

Returning all the way to unmodified stock requires migrating or deleting persistent references to extension names and native App types first. Merely flashing stock over those objects is not implemented as a data-preserving uninstall. Full NAND checkpoint restoration is available for disaster recovery, but intentionally restores **both** firmware and user data to the checkpoint timestamp:

```sh
python tools/model_checkpoint.py verify checkpoints/before-aspex
python tools/model_checkpoint.py restore checkpoints/before-aspex \
  --out runs/restored-original/nand.bin
```

The restore target must be new. These model tools never open a physical calculator. Real-device acceptance requirements are listed in [Compatibility](../docs/compatibility.md).
