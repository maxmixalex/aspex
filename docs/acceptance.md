# Aspex 2.0.3 acceptance (historical)

This page preserves the 2.0.3 build identities and observations. The current
integration is tracked in [Aspex 3.0.0 acceptance](acceptance/3.0.0.md).
[Aspex 2.2.5 acceptance](history/2.x/acceptance/2.2.5.md) retains the former Files/App architecture.
[Aspex 2.1.0 acceptance](history/2.x/acceptance/2.1.0.md) retains the preceding native
baseline and the 2.1.1 host-distribution history. The versions, package hashes
and model results below describe the historical 2.0.3 environment.

Aspex's execution target is the **original Rev 19148 ARM operating system in
the maintained EmuGII model**. Host loader checks and peripheral tests are
separate from original-OS execution. Physical calculator acceptance and a
Rev 17818 port are not claimed. Raw traces, HP inputs, build receipts and stopped
NAND states are retained in the separate reproduction evidence, not in Git.

## Recorded 2.0.3 release identities

| Product | Bytes | SHA-256 |
|---|---:|---|
| Permanent bootstrap | 6,252 | `a44e3993c44fdab1c5190a0393b56dca60b9545cacfe20ac70bd82ec5fc18497` |
| Runtime 2.0.3 AXRT | 23,972 | `f5d73ae50c1abcb77ef2041251f41239d6c374dec8dc5fc45c4f215d663a6723` |
| GraphPad 1.0.0 AXF | 3,344 | `de77fcbbd44ba8357f75e6a64066ce3bc253b11322ea840ca48598c7134fb929` |
| Standard C 1.0.0 AXF | 46,636 | `b5b4f38bb2d23f3e0087b0b78b3e49f930e53eb89343c9925aaf75ea0c237805` |
| RTC v2 model ELF | 34,848,608 | `65555b7ae6918da8a6da3472cbccbfdb52e858716ffed903b24027689dc7c248` |

The recorded local integration SB has SHA-256
`ee1c6c807985523f50ecbc0392a1443268226f1465b7372782670e10e7d401f9`.
It contains the bootstrap and original-system integration repairs, with no
external Runtime or application linked into firmware. The proprietary SB is
not a repository file. [Building](building.md) describes its checked original
input and reproducible construction.

The GraphPad update example is version 1.0.1, SHA-256
`d605fc75b727f19d95477d96f072c2ec628859751d1a09936f37a4dfe3535e5d`.
It keeps the same ARM code and changes metadata. The unchanged seven default
AXF packages demonstrate that the 2.0.3 storage correction needs no application
ABI or package-format change.

## Original updater and storage integration

Full system installation and differential deployment execute HP's original ARM
updater. The tools read all three complete base replicas before any delta
write, then update in tag order `0x70`, `0x60`, `0x50` and read back each complete
target. The audited host requests contain no data-drive write, media erase or
format. This does not assert that the original flash translation layer never
performs an internal erase.

The current mapper repair changed only sectors 1505 and 3117 in each 3,118-sector
system replica, relative to the same bootstrap without that repair. All three
base comparisons and target readbacks passed in a normally closed run on the
RTC v2 model. The input checkpoint was preserved. Later original-OS checks,
rather than the transfer audit alone, establish logical user-data retention.

### Why the storage path changed

A Runtime 2.0.2 reinstall exposed a real persistence failure: SEAL and original
OFF returned successfully, and new CRC-valid records existed in physical NAND,
but a cold original file lookup still selected old records. The original
data-drive flush handler at `0x003b5ab2` checks initialization and returns;
it does not commit NAND mappings. The non-destructive media path at
`0x003b5a80` calls NSSM and mapper flush under the original lock.

Bootstrap and Runtime 2.0.3 flush the original filesystem/cache and media after
validating an inactive bank, before publishing its journal, and again after
publication and Catalog reconciliation. Write-mode SDK close and cleanup use
the same adapter. The final ordinary Program receipt invokes `ASPEXRT(7,0,0)`
to include the last USB source transfer. Neither filesystem shutdown nor
artificial guest execution is used for this operation.

The first explicit barrier revealed status `0xf0220076`: the original empty
zone-map constructor had selected padding block 63 in a system region. The
integration's guarded two-byte Thumb repair uses the data-map reserve already
computed by the original initializer. A new natural boot selected block 182;
ordinary Home execution of `ASPEXRT(7,0,0)` then returned zero after the original
cache, media and mapper returned zero. Allocation of block 183 and retirement
of block 182 both passed the original region lookup; the mapper became clean
and RTC PERSISTENT1 bit 16 was set. These observations establish the repair and
barrier execution; cold application reads are a separate acceptance boundary.

The RTC v2 model corrects PERSISTENT1's write mask to the documented 32-bit
GENERAL field. Its four device checks passed without HP guest execution. A
fresh process still starts with default RTC state, so NAND-only cold recovery
exercises map reconstruction. See [Compatibility](compatibility.md#storage-layout-and-rtc-state)
for the primary chip reference and the distinction from physical reset.

The adapter preserves exposed errors. A failure after publication is not an
automatic rollback. NSSM does not propagate every inner merge error; a zero
status is not a universal media-failure or power-loss guarantee.

## Recorded original-OS acceptance

### Reinstall through the original USB receiver and Program Catalog

Starting from the closed state after deletion of the last GraphPad workspace,
fourteen sequential carriers installed Runtime 2.0.3 and GraphPad 1.0.1. Each
source was transferred through the original F7 receiver, checked through F8,
and run by normal Program Catalog input. Runtime SEAL returned version 131075;
application SEAL returned package ID 5. The small final storage-sync receipt was
also run normally. All 113 expected native returns and 30 original RUN/evaluation
returns matched. The five observed storage helpers and their original cache,
media and mapper calls returned zero. The original full-state save completed
successfully, the process exited normally, and no observed call remained pending.

A transfer or SEAL result alone does not prove persistence. The following
separate cold-process checks cover package activation and file bytes.

### Catalog launch, retained data and a new saved page

A new process restored **GraphPad Studio** in the original Apps Catalog.
Ordinary selection and START reached the permanent class, Runtime 2.0.3 and the
independent GraphPad 1.0.1 ARM entry. Before any application write, it read the
old 752-byte `page1.dat`, SHA-256
`752a5f306741b341257caa790616e3706a17dfd62ae7c188b79f79cbef030896`.
This establishes recovery of data from before package deletion and reinstall.

Normal DRAW and Right input added one pixel at (65, 26). SAVE wrote the other
bank, `page0.dat`, with sequence 2, cursor (65, 26) and eight marked pixels.
Its 752 bytes have SHA-256
`87f21a5efa2ce02edcf064d4b3d6a0f584e6273105c65644c15f42e34d4cf446`.
The write-mode close enclosed a successful original cache/media/mapper barrier;
reopening, byte readback, EOF and close also succeeded. F6 returned to original
Home and a fresh `2+3` returned 5. The run used ordinary OFF input and the
process exited normally.

A further new process started the same original Catalog App and read that
sequence-2 file before any write. Its bytes matched the saved hash; the old bank
also remained readable. There were no application writes in this cold run.
GraphPad used its private 8 KiB stack and all 17 expected relocations; callee
registers were preserved and no owned memory, file or surface remained after
exit. An ordinary Program Catalog RUN of `AXNUM` then reached package 1's
independent ARM entry through the PPL interface and returned 5. The run ended
with normal original-system operation, ordinary OFF input and process exit
status zero. The cold runs do not repeat the stream runner's fingerprinted
full-save observation; the subsequent independent file read is the durability
evidence here.

### Runtime-only update with two retained workspaces

A separate branch retained the original GraphPad and XFunction workspaces,
their notes and associated Programs. After the guarded system delta, twelve
ordinary carriers updated only Runtime to 2.0.3; no AXF was reinstalled. All 97
native and 26 original RUN/evaluation returns matched. The three observed
storage barriers returned zero, and the fingerprinted original full-state save
completed successfully before normal exit.

A new process then showed both original workspace names in the 18-entry Apps
Catalog. START on each reached its own independent GraphPad 1.0.1 load and
returned normally, with correct relocations, private stack and empty resource
scope. Both read the old 752-byte page before any write; the whole application
session performed no file writes. The two App bodies remained separate.
Each note and associated Program matched its own original pre-update bytes,
including the XFunction `KEEP42` note and `KEEP()` source. Default numeric App
settings also matched; execution of that associated Program is not claimed.

The original Home still used DEG, a new read of A returned 42, and a new `2+3`
returned 5. Original Function retained `F1(X)=X*X` and plotted its parabola.
The run used ordinary OFF input and exited normally; it does not repeat the
stream's full-save observation. The delivered demonstration checkpoint is this
two-workspace state, with the old seven-pixel page. The separate recovery branch
above establishes persistence of the newly saved eight-pixel page.

### Standard C application on Runtime 2.0.3

On a separate copy of that final demonstration checkpoint, ordinary original
Apps selection and START launched **Standard C example**. The loaded 45,024-byte
image had all 344 relocations checked, initially zero 912-byte BSS and a private
16 KiB stack. The actual linked newlib sorting, formatting, stdio and `exit(21)`
path returned `AX_OK` with U32 result 21.

The application wrote and read the exact 23-byte `Aspex C: sorted sum=21\n`
file. Its write-mode close enclosed a matched Runtime storage helper and original
cache, media and mapper calls, all returning zero. The read-only close did not
request a storage barrier. Exit cleanup released the remaining 447 bytes owned
by the SDK scope; memory, file and surface counts were all zero. Callee registers
and SP were preserved. A fresh original Home `2+3` returned 5, ordinary OFF input
was sent, and the process exited normally with no pending observed call.
The demonstration checkpoint remained byte-identical; this check used its own
fork and does not claim a subsequent cold read of the Standard C file.

## Existing behavior retained across the storage change

The following evidence remains bound to the versions that actually ran. The
current release reuses that architecture and adds the storage barriers above;
older observations are not relabeled as Runtime 2.0.3 execution.

| Boundary | Observed original-OS result |
|---|---|
| Independent USB/Program installation, Runtime 2.0.1 | Thirty-nine sequential carriers installed one Runtime and five AXFs; all native and original RUN/evaluation returns matched. Six distinct application IDs were then installed. |
| App update with Runtime 2.0.2 | GraphPad 1.0.1 metadata reached both original SAVE workspaces, GraphPad and XFunction. Their names, independent notes and associated Programs survived a cold boot. Each icon matched all 256 package pixels. Both START actions reached the independent AXF and returned with no owned resources. |
| Disable, enable and Delete, Runtime 2.0.2 | Both workspaces displayed OFF when disabled; START showed the original disabled dialog without entering Runtime/application code. Enable restored launch. Delete cancellation retained all objects; deleting one copy kept the package usable; deleting the last copy removed it and selected original Function. |
| Original Clear All, Runtime 2.0.2 | On the earlier source-built model, confirmation removed all three native GUI objects. Actual queries found the four function packages still installed and both GUI packages absent. This intentional reset used a separate fork from the preserved user state. |
| Runtime rollback and recovery, 2.0.0/2.0.1 | Original Programs selected 2.0.1, rolled back to 2.0.0 and forward to 2.0.1, disabled, recovered and purged Runtime. A native function returned 5 with each selected version. After purge, ordinary calculations, A=42 and Function X*X remained usable. |
| Runtime reinstall, 2.0.1 | Twelve ordinary carriers reinstalled the purged payload without a system update. A new-process original Apps START read the saved GraphPad page before any write; user data and original calculations remained available. |

Original App notes and associated Program source were compared byte for byte,
including `KEEP42` and a `KEEP()` source that passed original CHECK. Execution
of that associated Program is not claimed. App numeric fields in those original
UI runs remained at their defaults; nondefault field preservation is covered
by compiled ARM adapter checks with stubbed stock APIs. Home's DEG preference
is distinct from an App's own angle setting.

Historical Runtime 2.0.0 retains exact ELF, AXRT and symbol identities but has
some unavailable build-source bytes. The reproduction index records that gap.
Current builds retain complete source snapshots. Interrupted or failed
persistence runs remain diagnostics and are excluded from successful acceptance.

## Build and evidence checks

The complete build produces independent bootstrap, Runtime and application
links and checks their separation. Host ownership, allocator, stdio, container
and transaction checks run with ASan/UBSan. Bounded ARM Catalog checks exercise
copy/update/delete and failure handling with stubbed original service boundaries.
These checks establish their stated contracts, not original-OS execution.

[CI](https://github.com/maxmixalex/aspex/actions/workflows/ci.yml) runs formatting,
lint, host checks, ARM Catalog checks and the complete independent build, without
proprietary firmware or NAND. [Building](building.md) documents fresh-checkout
dependency installation. Delivery receipts bind the exact remote source commit,
independently extracted checked compiler packages, build logs and output hashes;
the optional SB check additionally requires the declared HP input.

Original-OS receipts bind the actual model ELF, SB, source snapshots, closed
NAND, native arguments/returns, application relocations, register/stack handoff,
resource cleanup, original UI operations and cold file bytes. The post-boot
observers reject guest CPU/register/code writes. Declared functional ROM boot,
peripheral USB transactions and front-panel input are recorded separately.

## Hardware and recovery limits

No physical modified-image boot, USB deployment or native application execution
is claimed. Actual ROM/OTP acceptance, NAND behavior, cache publication, input,
timing and interrupted-write recovery require device evidence. Rev 17818 still
lacks a verified ARM image; the acquisition findings and port conditions are
documented in [Compatibility](compatibility.md).

Runtime payload removal preserves user data and the permanent compatibility
shim. Removing that shim requires migration of saved command and App-class
references; a pure-stock migration tool is not implemented. Native applications
share the original address space, without protected-process fault isolation.
