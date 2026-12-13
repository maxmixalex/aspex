# On-demand USB/archive module

`integration/build_runtime.py --split-shell --split-maintenance` builds an
optional fixed private module. Core retains service scopes, FAT volumes,
update journals, checked allocation and original memory adapters. Maintenance
owns USB callbacks and their mutable USB/quiet state, the storage-session
renderer, and archive writing/validation. An immutable 136-byte Core host table
and 32-byte export table connect them; this is not a public SDK linker.

Core validates the exact build version and private table ABI 1. It bounds the
complete export table and every callback's four-byte instruction prefix to the
initialized module image, excluding BSS. The module checks all typed imports
before binding. Original USB adapters remain opaque ARM code in the independent
module; no fault-backed execution, original NAND pager path, scheduler hook or
second MMU is introduced.

## Existing bank format and recovery

The public package remains AXRT v2, containing one Core and one AXRT v1 Shell.
The Shell embeds a separately linked AXRT v1 maintenance package in read-only
data. Ordinary outer and Shell CRCs cover every resource byte. Existing v2
Bootstrap and old Core update inspection can stage this package without a new
format, bank or journal. Core reads through Bootstrap's selected, protected
bank source, borrowed for the entire invocation; it never retains a pointer
into a loaded Shell. All source reads and publication finish before USB or
quiet ownership starts.

An ARM branch at Shell image offset zero skips this private directory:

| Image offset | Field | Required value |
|---:|---|---|
| 4 | Magic | `AMR1`, `0x31524d41` |
| 8 | Directory bytes | 32 |
| 12 | Directory ABI | 2 |
| 16 | Version | Exact Core/Shell/maintenance version |
| 20 | Prefix length / resource-tail offset | Eight-byte-aligned integer offset |
| 24 | Embedded file bytes | One complete AXRT v1 package |
| 28 | Embedded CRC | Exact nested header and complete package CRC |
| 32 | Reserved | Zero |

The prefix length is a link-resolved integer expression, not an AXRT
relocation or live resource pointer. The resource must be the complete
initialized-image tail, with at most seven zero padding bytes. A link-time
assertion rejects initialized writable Shell data after it. The build receipt
separately records prefix, omitted tail, original BSS and resident BSS offsets.

An old Shell without this directory, a mismatched private ABI/version or a
corrupt resource is rejected with bounded reads. Pre-entry failures publish
no callback. Existing active/previous banks and explicit rollback remain
intact: rollback loads the previous complete pair, whose own Core interprets
its own Shell. This does not claim automatic rollback merely because a loaded
Core returns an error, and never mixes a new Core with a previous Shell. The
normal update and rollback paths still require exact original-model acceptance.

## Resident prefix and BSS

`ax_module_load_prefix` verifies the full Shell CRC, including the omitted
resource and relocation stream, while allocating only the prefix, BSS and
seven alignment bytes. It rejects relocation sites in the directory/tail and
targets inside the tail. Original BSS is exactly
`[header.image_bytes, header.image_bytes + header.bss_bytes)`; only references
in that range move down by `header.image_bytes - prefix_bytes`. BSS is zeroed
at the new prefix end and publication covers only the prefix. Descriptor
`image_bytes` continues to mean initialized callable bytes, excluding BSS.

The builder audits every ELF relocation too. It rejects relative references
to displaced BSS and references into the resource, except the directory's
single declared integer expression. Ordinary code/data references remain
unchanged. These integrity/lifetime checks apply to trusted private native
code; they are not authentication or a hostile-code sandbox.

## BUSY and source lifetime

Each ordinary storage operation acquires a distinct maintenance image. The
Shell presenter stays valid because that synchronous Shell call has not
returned. Existing DMA and guarded 16 KiB SCSI stack reservations are retained.
Retirement requires no active/busy USB call, callback-stack owner/pointer,
DMA owner or quiet lease. It also retries any outstanding original-monitor
restoration before allowing unload.

An archive context pins the image and Core scope through helper callbacks,
host transfer, receipt checking and quiet restoration. BUSY retains context,
imports, bank source, code, volume and stack owners. Only a terminal end which
clears its context can retire the module. Core scope cleanup cannot release a
scope still owned by maintenance, and Core cannot return its borrowed bank
source while an image survives. No timeout authorizes unload. Unknown
retirement status keeps ownership and the existing foreground yield/retry.

After successful retirement Core clears exports, erases/frees the independent
image and clears its bounded source view. Ordinary application execution then
retains neither Shell nor maintenance code. Allocation failure before entry
leaves the original USB binding untouched.

## Verification and original-model gates

Host ASan/UBSan fixtures cover old/malformed directories, CRC/extents, every
short read, forbidden relocation sites/targets, BSS rebasing, allocation
refusal, exact erase/release, invalid exports, nested admission, BUSY pinning,
terminal archive failure, source lifetime and reuse.

`integration/tests/check_shell_module.py` runs the exact Core loader and actual
Shell at two bases, independently compares every relocation, executes entry,
host binding and migration-range checks, and rejects eight sealed corruptions.
`integration/tests/check_maintenance_module.py` loads the exact independent
module at two bases and executes entry/export validation, archive writer
allocation/release and quiet/stack owner retention. These use explicit source,
allocator and owner-state fixtures, not original USB execution. Paired C-quality
builds include these tests and the actual additional compile configurations.

Before promotion, bind observers to the exact three ELFs and live relocated
bytes. Record ordinary Shell, Shell cold/hot USB, cold archive and CAS phases
using `emulator.memory_snapshot`. Track the Shell `ax_module_load_prefix` owner
separately from maintenance's `ax_module_load`. USB/quiet symbols now belong
to the maintenance ELF, so old Core addresses cannot be reused. Require actual
callback detach, monitor/quiet restoration, module erasure/release, Core
return, original HID and normal saved OFF. Include allocation refusal/recovery
and keep physical free/not-locked/locked distinct from requested-byte budgets.

The initial whole-Shell prototype saved four Core pages but increased combined
Shell USB image requests by six pages. The prefix path supersedes it: Shell
still requests fourteen pages, Core fifteen and maintenance five. Therefore
ordinary application residency drops four computed pages, while cold archive
and Shell USB's combined image requests still increase one page relative to
the previous nineteen-page Core. That increase remains a promotion risk; it
is not a measured physical peak or a heap quota.

The exact `0x30124` candidate uses the pinned GCC 14.2.1 ARM926 soft-float
profile, `--instruction-set arm-thumb-v5tej --optimize-size z --lto`, both split
flags, and the hardware/Home/objects/threads/services experimental flags.
Its package SHA-256 is
`a05870573da5e9efce36681883bc5c48e8a7c548dc2d09e3e6362011980c36a6`.

| Owner | Initialized bytes | BSS | Header/alignment | Requested bytes | Computed 4 KiB pages |
|---|---:|---:|---:|---:|---:|
| Core | 59,832 | 144 | 71 | 60,047 | 15 |
| Shell resident prefix | 55,136 | 8 | 7 | 55,151 | 14 |
| Maintenance | 18,248 | 272 | 7 | 18,527 | 5 |

The full Shell image is 73,888 bytes on disk; the 18,752-byte resource tail
is verified and omitted from its resident allocation. Its two BSS symbols
originally at image offsets `0x120a0` and `0x120a4` execute at prefix-relative
offsets `0xd760` and `0xd764`. Core plus maintenance requests 78,574 bytes,
3,743 bytes above the 74,831-byte Core30123 request. The shared original
worker-entry alignment gate is retained in this mixed/LTO Core.

The phase observer must also record source-read count, total bytes and elapsed
original execution at the first Shell load: resource selection scans the
parent CRC, and prefix loading verifies it again. Each maintenance acquisition
verifies the parent and then its child CRC. These repeated validations remain
enabled; their actual file I/O and latency have not been measured by the
synthetic ARM fixture.
