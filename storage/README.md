# Primary FAT storage

This component provides the main Aspex FAT filesystem inside an ordinary original-OS
file, initially `ASPEXUSB.DAT`. The original OS remains responsible for its data volume,
NAND mapper, bad-block handling, and physical flash allocation. USB hosts see only
the exchange file's FAT sectors. They cannot address the original filesystem,
system drives, recovery regions, or the exchange integrity headers.

The public application API is the Runtime's versioned storage/path service.
`ax_exchange.h` and `ax_usb_msc.h` are internal Runtime integration contracts;
applications must not call original firmware addresses or borrow these handles.

## Dependencies and builds

Fetch the pinned dependency and run the host ownership/persistence contracts:

```sh
poetry run python storage/fetch_fatfs.py
poetry run python storage/check.py
```

`fatfs.lock.json` pins ChaN FatFs R0.16 patch 2 using file lengths and SHA-256
hashes. The source mirror is
[`abbrev/fatfs`](https://github.com/abbrev/fatfs/tree/ab992fcf2926b8a1ee3f0a8f9cefb6584174100d),
and the authoritative project and errata are
[elm-chan.org/fsw/ff](https://elm-chan.org/fsw/ff/) and its
[patch page](https://elm-chan.org/fsw/ff/patches.html).
The dependency cache is ignored by Git. Existing cache files are verified before
use; mismatches fail the build. Keep FatFs's original notices in source packages
and `LICENSE.FatFs` with binary distributions.

The maintained configuration enables UTF-8 long filenames, 512-byte sectors,
FAT12/16/32 reading, FAT12/16 formatting, directories, and random access. It does
not enable exFAT. The long-name buffers cover the maximum 255 UTF-16 filename
units. Open files consume heap memory rather than entries in a fixed stream
array. One Runtime session owns the mounted volume and serializes operations. Child
application scopes borrow that mount, close their own handles, and share the
session token sequence; a parent cannot end while a child remains live. The
second FatFs logical drive exists only while copying a legacy volume. The
calculator's unverified RTC binding is not used: calculator-side modifications
currently carry the explicit fixed FAT date configured in `ffconf.h`; timestamps
written by a PC remain readable.

## Capacity and allocation

The default primary payload is 32 MiB (65,536 sectors). Explicit 16 MiB, 64 MiB
and custom sector counts are supported after checking the actual original
allocator. On a genuine first launch, Shell offers 32 MiB by default, 16 MiB,
64 MiB or a custom whole MiB size before creating anything. Cancelling leaves
file/disk tools available and keeps application RUN blocked until creation and
migration succeed. Existing volumes do not show this prompt. Both migration and
the CREATE service require exact absence of `ASPEXUSB.DAT`, `ASPEXALT.DAT`,
`AX3MIG0.DAT`, `AX3MIG1.DAT`, `AX3RET0.DAT` and `AX3RET1.DAT`; an empty, damaged
or unreadable record is recovery evidence, never permission to create a replacement.
Restoring a missing READY/DONE volume and retrying migration preserves its journal.
Apps are ordinary AXF files anywhere in FAT; `/Apps` is the suggested
location. The initial layout also includes `/Data`, `/Resources`, `/Documents`,
`/System`, and `/System/Updates`. Shell startup checks this layout on existing
volumes as well, including completed migrations. It creates only missing
directories, preserves their contents and any historical `/Updates` directory,
and reports a conflicting ordinary file without replacing it. Directory checks
never clear recovery ownership or format an existing volume. Stable private files
use `/Data/<8-digit-app-id>/`; the legacy workspace file API aliases this FAT namespace.

新卷与旧卷进入 Shell 时都检查默认目录：`Apps`、`Data`、`Resources`、
`Documents`、`System/Updates`。此检查只创建缺少的目录，保留已有文件内容及
历史根目录下的 `Updates`；同名普通文件会明确报错，不会被覆盖。应用仍可放在
任何目录运行，目录初始化也不会把需要恢复的卷变为可写或重新格式化。

真正首次缺盘时，Shell 提供默认 32 MiB、16 MiB、64 MiB 与自定义整数 MiB，
显示原厂剩余空间，确认后才创建。取消后仍能使用文件／磁盘工具，但 RUN 保持
禁用。主副容器或任何迁移／清理记录尚存、损坏或读取失败时，首次提示与 CREATE
均不能创建空卷替代原数据；应恢复原卷并重试迁移。已有卷不弹容量选择。

This default is an allocation size, not an
application-size or physical-device-capacity limit. Creating a different size
requires complete successful allocation in the original filesystem. The backing
file contains an additional 4096-byte integrity area. The signed 32-bit original
seek interface is checked before every offset calculation.

Creation first snapshots the original free-cluster count and checks the entire
requested container, including 4096 integrity bytes and cluster rounding. It
uses stock `a+`, confirms that the file is empty, zero-allocates every byte,
closes and commits, and reopens with `r+`. An existing nonempty or damaged file
never authorizes truncation. Allocation/write/flush failure leaves it available
for explicit recovery; creation does not silently format a partial file.

New 16–128 MiB volumes reserve FAT16 table entries for 128 MiB while allocating
only their requested capacity. FatFs creates the metadata with fixed four-sector
clusters; the committed BPB exposes the requested sectors. Growing 32 to 64 MiB
therefore needs only another 32 MiB of original free space, plus any allocation
rounding, rather than a second 64 MiB container. No data cluster moves.

An in-place grow first stores two CRC-checked copies of the old BPB and commits
an intent in both integrity headers. It appends backing storage with a 4096-byte
buffer, clears newly addressable FAT entries, flushes, updates the BPB, flushes,
and publishes the new capacity. A pending transaction found on cold open
restores the old BPB before mounting. Partly allocated tail bytes remain outside
the old filesystem and can be reused by a later equal-or-larger retry. A flush
failure may leave either complete capacity committed; the caller remounts to
resolve that durable state and never assumes failure means no bytes changed.

A legacy 4 MiB FAT12 or incompatible FAT geometry instead uses a complete,
streamed and byte-verified copy to `ASPEXALT.DAT`. Two CRC/generation records in
the original container's integrity area select it only after successful flush.
The original container remains the selector anchor and a backup. Copy preserves
FAT filenames, file contents, directories, attributes and FAT modification times;
working allocations stay below 16 KiB independently of volume/file size. This
path requires the complete new container in addition to the old one. A prior
alternate or uncertain failed stage is never silently overwritten: the operation
returns an error and retains both original files for explicit recovery. Only one
copied transition is currently automated; normal subsequent 16/32/64 MiB growth
uses the in-place path. Incompatible further geometry needs an explicit verified
backup/restore workflow rather than reclamation of a potentially needed backup.

The 128 MiB physical NAND specification is not a free-space measurement. In the
Rev19148 model, the original filesystem reported 98,500,608 free bytes before
creating a 4 MiB exchange, and 94,289,920 afterward. The backing file consumed
257 original clusters (4,210,688 bytes), including headers and cluster rounding.
The measured original geometry was 2048 bytes per sector, 8 sectors per cluster,
and 49,632 partition sectors. These values describe that saved model fixture;
each calculator's original free space is queried separately. Free space inside
an opened exchange is obtained from its FAT and is a separate quantity.

A successful partial write returns its exact committed count. A subsequent
nonempty write making zero progress reports `AX_EXCHANGE_E_NO_SPACE`, which the
SDK maps to `ENOSPC`. Allocation failures remain distinct from filesystem I/O or
flush failures. The full-volume contract checks both the partial count and
existing file contents after exhaustion.

## Ownership and durable state

Two CRC32-protected, generation-numbered headers live at original-file offsets
0 and 2048. Version 1 retains its exact-length contract. Version 2 records the
committed capacity and a bounded allocation tail for interrupted growth.
Rollback BPBs occupy offsets 512 and 2560; copied-volume selectors occupy
offsets 1024 and 3072. The
USB sector range starts at offset 4096. Header CRCs detect damaged records; they
are not cryptographic authentication or a substitute for filesystem repair.

| State | Calculator access | USB access | Transition |
| --- | --- | --- | --- |
| Device | Normal file/directory operations | None | Host entry requires all handles closed. |
| Host | Rejected as busy | Sector I/O within the exchange payload | Safe SCSI eject commits data and a clean header. |
| Ejected | Still withheld | Rejected | Finish class teardown before remounting on the calculator. |
| Recovery | Read-only where FAT is readable | May be re-exported for host repair | Repair/check on the host and safely eject. |

Before host access, the Runtime unmounts FatFs and durably marks the volume dirty.
Before calculator-side mutations, it similarly commits a dirty marker; successful
operations flush their file/FAT changes and then commit a clean header. Stream
close releases the opaque handle even when a flush fails, leaving the volume in
recovery state. An interrupted host session remains dirty across a cold reopen.

The original storage cache and NAND mapper flush barriers are part of each
commit. They provide a tested persistence boundary in the model; they do not
make a multi-sector FAT update atomic against arbitrary power loss. FatFs is
not a filesystem checker. A successful remount alone never clears the dirty
marker, and recovery never means formatting the original user-data volume.

## Original USB integration

`usb_msc19148.c` reuses the original main OS's USB controller, descriptors,
Bulk-Only Transport task, completion callbacks, and class teardown. While the
Runtime remains resident it selects a single MSC interface and replaces the
original RAM SCSI dispatch table with bounded exchange-volume callbacks.

The full original table and platform pointer are checked before modification and
restored before returning to normal HID communication. Vendor SCSI commands C0
and C1 explicitly fail: the original fallback for these commands can reach raw
NAND/updater operations and must never be inherited by the exchange mode.

The original MSC task has a 1 KiB stack. Its native filesystem callback uses a
guarded 16 KiB stack through the same ARM stack-switch convention as the AXF
loader. Each MSC session allocates its own 16,400-byte guarded area plus seven
bytes of alignment allowance through the audited non-throwing original allocator.
The stack remains eight-byte aligned, with the original SP at base + 16,384 and
guards at word 0 and word 4,099. It is initialized before publishing any SCSI
callback. Failed allocation or pre-publication setup releases the provisional
stack and DMA allocations without installing callbacks. A null stack pointer at
the assembly entry returns an error on the caller's original stack.

No callback or task may outlive the Runtime. A busy stop result requires
the caller to yield and retry; it is not permission to free the Runtime image.
It also retains the private stack and DMA owners. Successful worker handoff
shuts down the original BOT task, restores its callback table, and returns to
the foreground before either allocation is released. Foreground clears the
stack pointer before releasing its original allocation. Terminal filesystem or
monitor errors after detachment still release the stack; they do not leave a
callback pointing into a retired Runtime. Quiet archive leases allocate no MSC
stack until an actual host session starts.

Normal stop waits for eject and the original BOT worker's command phase byte
(`MSC_STATE + 30`) to clear after its synchronous CSW sender returns. Callback
return and idle endpoints alone are insufficient: they can precede queuing that
final status packet. Forced interruption retains the dirty marker and cancels
pending original BOT waits before teardown.

This moves stack memory out of the ordinary Runtime footprint; it does not
reduce the peak of a USB session. In the pinned comparison build, BSS falls by
16,400 bytes but Bootstrap's allocation falls from 44 to 41 pages, because the
AXRT file including relocations is larger than its loaded image plus BSS.
The new 16,407-byte allocation rounds to five pages. Runtime plus stack therefore
uses two more pages during USB than the former static layout, while ordinary
application execution gains three pages. The two-page DMA allocation is unchanged.
These are build and page-rounding calculations; actual original-OS allocation
and reconnect acceptance are separate checks. `storage/tests/check_usb_dma.py`
executes the exact ARM trampoline and adapter with explicit original-service
fixtures, including both guards, all eight owner alignments, OOM and allocator
rejection, late setup failure, busy stop, deferred worker return, and repeated
sessions. It does not emulate the original USB hardware or page allocator.

The original `OTG_DET` timer owns first VBUS initialization. Cold entry publishes
the exchange bindings before allowing that original reset and initialization;
starting descriptors early would let the monitor reset an already active BOT
session. After configuration, the adapter leases the original timer using its
normal deactivate/activate services, preserving its activity and timing state.
This prevents the monitor from terminating a filesystem callback during unplug.
The timer is restored after the stock platform and table are restored.

Cable status and the normal-stop guard use `POWER_STS.VBUSVALID`, the same
physical input read by the original OTG monitor. Device-mode `PORTSC1.CCS`
records successful attachment; it does not indicate physical disconnection.
Using VBUS lets the transfer screen request confirmation after unplugging even
when the controller retains its attachment state.

A short original IRQ guard protects final identity checks and pointer/table
publication. Allocation, filesystem operations, waits and hardware shutdown run
with interrupts enabled. Shutdown and publication are submitted to the original
work queue 0, which also runs the OS's deferred shutdown, so task deletion cannot
nest between those owners. Queue failure retains ownership for retry. Once a
callback is queued, the foreground keeps the Runtime resident until it returns.

Both DMA directions use the original asynchronous queue/completion contract.
The adapter checks original cancellation and sleeps one original tick while
waiting, allowing the foreground to process an exit request. The original
synchronous IN helper can terminate its calling task during disconnect and is
therefore unsuitable inside the exchange filesystem callback. A failed wait
keeps DMA ownership until original shutdown has flushed the endpoints.

DMA uses the audited original status-returning allocator. The adapter retains an
8192-byte owner and chooses one aligned 4096-byte CPU window inside it, verifies
its physical mapping at every possible ARM926 1-KiB page boundary and its last
byte, and fails closed on noncontiguous or misaligned mappings. CPU and original
cache routines receive the virtual address; the controller queue receives its
physical address. IN data is cleaned before queuing. OUT data is cleaned and
invalidated before queuing and again after completion, before filesystem access.
The original shutdown flushes endpoints and terminates the MSC task before the
owner is released. The stock DMA pool uses the same underlying allocator, but
its normal failure path invokes the UI error unwinder, so it is not called.

`storage/tests/check_usb_dma.py` compiles the production ARM adapter unchanged
and exercises original-service boundaries for allocation failure, mapping and
length checks, directional cache order, callback/CSW drain, cold cancellation,
VBUS transitions with an independently stale attachment bit,
original queue failure, timer ownership, sleeping-wait errors and single release.
These boundary tests run as part of `storage/check.py`; they do not substitute
for Linux driver or physical-device acceptance.

This adapter is specific to the checked Rev19148 original OS. Rev17818 and
physical HP 39gII behavior require separate validation. Host contracts establish
parser, ownership and error-path behavior only. Original-OS transport tests,
standard host-driver file-copy tests, and physical-device tests are separate
acceptance layers and must be reported separately.

## Architecture choice

Exposing the original data FAT would let a PC mutate files and allocation data
while the running original OS still holds objects and cache state. Replacing its
FTL with Dhara would additionally conflict with the original NAND mapper's
ownership. A separately allocated raw partition would require proven layout,
allocation, installation and recovery semantics on each supported firmware.

The file-backed exchange volume avoids those dependencies and permits ordinary
file-level backup and migration. ExistOS's STMP USB/FAT/FTL examples are
useful controller and architecture references, but ExistOS owns the entire
storage stack as a replacement OS. This component does not import its GPL system
sources, its NAND map, or a second USB-controller driver. The current production
code dependency is the independently licensed FatFs module described above.

## Verification limits

`storage/check.py` exercises the production FatFs implementation at 16/32/64 MiB
and a custom 20 MiB capacity, in-place growth through 64 MiB, rollback after a
partial-sector allocation, every tested growth write/flush boundary, byte-verified
legacy copy, stable private data, parent/child lifetime and USB ownership. These
are deterministic host and ARM service-boundary tests. They do not establish
physical NAND power-loss atomicity, prove an original-OS allocator write cannot
fail internally, or substitute for cold-restart and standard USB-driver tests on
the exact firmware/device. Source code retains the original mapper and flush
barriers; no second FTL or arbitrary raw NAND allocation is introduced.
