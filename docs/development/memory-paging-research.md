# Memory allocation and paging evidence

This investigation reuses the maintained Rev19148 evidence in
[original-memory-adapter.md](original-memory-adapter.md) and
[nand-resident-call.md](nand-resident-call.md). It does not repeat their reverse
engineering or infer physical RAM from a host fixture's address space.

## Original firmware

The verified adapter uses the status-returning original allocator and release
path. Large allocations already reach the original page allocator and cache
reclaim. The 16-bit count of 4096-byte pages limits the representation of one
request to `0x0FFFF000`; it is neither free memory nor a maximum currently
available contiguous block. The existing instruction-page fault/NAND-mutex
trace proves original paging and a lock-order hazard. It does not establish an
application API for arbitrary writable buffers backed by NAND.

The original-model `presentation-run2` trace provides a concrete separate
resource failure. Before Standard C application entry, `axl_load` requested
71,583 bytes from `ax_stock_allocate` and received null; the original allocation
count stayed 185. The loader allocates `header.memory_bytes + 31` as one block,
covering image, BSS, declared stack and alignment/guard space. Earlier individual
AXF load requests in that trace succeeded at 23,959, 11,247 and 25,287 bytes.
They are observations at different moments, not a binary search for the largest
block. Resident Runtime, Shell and filesystem allocations and fragmentation can
all affect the next allocation; the trace alone does not separate them. No
application code ran in the failed load, and rollback completed.

Further bounded inspection follows that same large-allocation path rather than
changing allocator parameters. `0xEFAB2` selects `0xF025C` for the ordinary
`0xEF4C1` wrapper. `0xF025C` first requests a contiguous **virtual** range from
kernel class 2, then class 4 if needed. It then requests individual physical
pages from class 0 and maps each page (`0xF030C..0xF03B2`). This is not a request
for an equally large physically contiguous block.

The firmware's own `0xEE554` initialization and `0xEEB20` bitmap setup identify:

| Class | Original label | Initial address role | Page count |
| --- | --- | --- | ---: |
| 0 | `OCRAM_PHYS` | Physical pages at `0x35000..0x7FFFF` | 75 |
| 2 | `OCRAM_VIRT` | Ordinary virtual range at `0x35000..0x7FFFF` | 75 |
| 4 | `OCRAM_XTRA_VIRT` | Extra virtual range at `0x80000..0xBFFFF` | 64 |

The first class-4 page is reserved by `0xEE962`. These initialization constants
are not current free-page counts. Runtime, original OS objects and other active
owners consume pages. For a normal large block, `0xF0314` calls
`0x29E64(out, 1, 0, 1)`. Its last argument makes `0x29EDE` call `0x2B8D4`, setting
the second bitmap and decreasing the descriptor's counter at `+20`. The free
routine at `0x2B850` rejects a page while that second bit is set; normal release
at `0xF0504` first clears it through `0x2B962`, then frees the page. This is
evidence that ordinary large heap pages are locked against that reclaim/free
path. There is no demonstrated automatic data page-out backing for them.

After each physical-page acquisition, `0xF031E` reads class 0's `+20` counter
through `0x2BA6E`; a value below five triggers rollback of the new block. Thus
even a representable request can fail with some pages remaining. A roughly
374 KiB AXF would require more than the entire 75-page pool before accounting
for Runtime or the reserve. Splitting that image into separate ordinary heap
allocations cannot create additional physical pages. Lowering its actual
resident demand or verifying a different original mapping/lifetime mechanism
would be required; changing a quota is insufficient.

The exact static inputs for this follow-up were the original HVMI image loaded
at `0xE8000`, SHA-256
`7ffc5ddfa8990b8e282c660f5dd42f14eb00a956493e29a99a7d8493e0d0d602`,
and original kernel at `0x240C0`, SHA-256
`ab82f41ddb963389621fbd77154101fbaf9fb93707fbaf6b37fe4f6b7c6b688b`.
No firmware bytes or modified allocator policy are shipped with this document.

## Read-only model diagnostics

To distinguish virtual fragmentation from physical-page pressure, capture these
small existing structures before launch, at allocation failure and after exit:

| Address | Bytes | Interpretation and source |
| --- | ---: | --- |
| `0x1D0B4` | 56 | Two 28-byte address-region records used by `0xF025C`; literal at `0xF05D0`. |
| `0x57D8` | 20 | Five class descriptor pointers; kernel literal at `0x2B98C`. |
| Valid descriptor pointer | 28 | `+0` primary bitmap, `+4` second bitmap, `+16` u16 highest page index, `+18` u16 primary free count, `+20` u16 not-locked count, `+24` u16 search hint. |
| `0x1D1B4` | 80 | Fixed bitmap storage initialized by `0xEEB20`: class 0 at `+0/+16`, class 2 at `+32/+48` (16 bytes each), class 4 at `+64/+72` (8 bytes each). |
| `0x1F068` | 76 | Existing allocator counters; literal at `0xEF7EC`. |

Prefer the fixed bitmap range to following arbitrary pointers. A descriptor
pointer must be nonzero, four-byte aligned and its 28-byte extent must fit the
verified current model RAM map before reading. Reject unexpected pointers and
report unavailable. These are diagnostics at explicit stopped checkpoints,
not a concurrency-safe public free-memory API.

For the pinned model, the actual
[`stmp3770.h`](https://github.com/ExistOS-Team/EmuGII/blob/c1d2400d5bf5b6b5868792f61bdf2fe25be5dc99/src/include/hw/arm/stmp3770.h#L253)
defines SRAM at zero with size `0x80000`, and
[`stmp3770.c`](https://github.com/ExistOS-Team/EmuGII/blob/c1d2400d5bf5b6b5868792f61bdf2fe25be5dc99/src/hw/arm/stmp3770.c#L365)
creates that 512 KiB RAM region. It also creates address aliases; aliases do
not add memory. This establishes the source model's layout, not physical device
measurement or current available RAM. Keep descriptor reads within the primary
`[0, 0x80000)` region and use the actual model identity receipt.

An explicit file cache cannot transparently fix that loader failure: executable
code, ordinary pointers and the C stack still require the current loader's
ordinary contiguous allocation. A larger logical store is useful only after
the AXF has loaded. Memory Benchmark therefore has a separate bounded allocator
trial which releases each successful request before the next, touches its
storage, stops at the first failed request and tests 1 KiB recovery. The largest
successful tested request and first failure are reported with the current app
already resident. They are not total RAM, free heap or an exact maximum.

## Fixed-image pager ownership and reusable boundaries

The preserved bounded pager investigation was checked again against its pinned
kernel/HVMI identities and the maintained image builder. Its positive result is
an existing **fixed-image read-only pager**, already used by the appended
Bootstrap and by direct reads of original font tables. It is not appropriate to
exclude that existing mapping merely because a general application mapper has
not been established. The following ownership chain is the evidence boundary:

| Boundary | Established behavior | Consequence for an external AXRT/AXF |
| --- | --- | --- |
| Startup table construction `0xEBE40` / `0xEC462` | Creates fixed region records and advances a startup coarse-table cursor by 1 KiB per 1 MiB virtual span. | These are shared MMU initialization operations, not a per-file mapping constructor. |
| Pager setup `0xEE622` | Binds the firmware VA range, allocates 75 sixteen-byte cache records and initializes fixed rings of four and ten 28-byte requests. | The metadata and resident workers belong to the original OS lifetime and share the existing physical pool. |
| Backing bind `0xF4AAE → 0xEE83E → 0xEE864` | Selects device/tag `0x50` and SB section `hvmi`; `0xF6B60` discovers that section's sector offset. | The observed backing is a global system-image section, with no application pathname or file owner. |
| Fault construction `0x2B25A..0x2B264 → 0x2A418` | Derives relative sector from `((VA - begin) >> 12) * (4096 / sector_bytes)`. | The backing identity follows the global firmware region, not a separately owned file map. |
| Fill worker `0x2AB90`, device read at `0x2AE54` | Acquires an existing physical page, maps the shared read window and reads the selected device/section sectors. | Page-in runs through original scheduling and storage locks; it cannot call arbitrary FAT code safely from an unverified fault context. |
| Completion `0x2AEBE`, discard `0x2A212` | Installs/invalidates cached mappings, updates records/locks and wakes or advances existing requests. | These operations do not establish per-app cancellation, fault draining, file closure or mapping destruction. |

This is bounded control-flow evidence, not an exhaustive scan of all original
entry points. The 32-bit region/classification machinery and paths outside the
firmware range must not be promoted to file-backed user VM merely from their
names or argument shapes. Conversely, lack of a demonstrated ownership token
does not prove that no other original facility exists.

There is one concrete compatible reuse direction: statically link additional
immutable code or resources into the existing HVMI extension, with fixed
addresses and the same system-image lifetime as Bootstrap. The maintained
builder already checks both original upper-bound copies and requires the result
to remain below `0x700000`, preserving six coarse tables. This can reduce locked
Runtime code residency; it does not add physical RAM. A distributable extension
would still need a versioned Bootstrap/Runtime interface, separate writable
state, preserved update/fallback behavior, and a proof that every call site can
page fault without holding the original NAND lock. USB callbacks, interrupt
paths and lock-held code cannot be moved there just because they are rarely used.
Changing the global device, upper bound or secondary lock bits during an app is
not an implementation of that design.

### Static-extension delivery constraints

The existing build chain already places immutable Bootstrap code and its
recovery image in this region; this is an implemented reuse path. The linker
[`integration/layout.ld`](../../integration/layout.ld) starts at `0x6B85B0`,
rejects nonempty `.data`/`.bss`, and ends at or below `0x700000`.
[`firmware/build_image.py`](../../firmware/build_image.py) independently rejects
writable or `SHT_NOBITS` allocated ELF sections and residual relocations. It
preserves the original resource bytes and LOAD extents, updates both verified
upper-bound literals, and requires exactly the original six coarse tables.
This does not establish hardware write protection of every mapped address.

The total extension budget is 293,456 bytes, including Bootstrap and its complete
immutable recovery AXRT. As a concrete size check, the frozen Runtime31/r8 image
`10187b67c2b9b183eb377bd375fa4cca63ee15dfab65b8a5b3e639a9d070ccd6`
used 158,412 bytes: 13,352 code and 145,060 read-only data. Its end was
`0x6DF07C`, rounded to `0x6E0000`, leaving 135,044 bytes and 32 whole pages before
the existing ceiling. This is a historical matched capacity check, not the final
Runtime32/release budget and not extra physical RAM. Rebuilding recovery changes
the available amount; final packaging must recompute it from the actual ELF.

A pure leaf can use caller-owned mutable state. For example, the existing
Bootstrap SHA-256 code has immutable constants and receives its hash workspace
from the foreground maintenance caller; `verify_helper` invokes it after each
bounded stock read returns. The current SDK analyzer is not directly suitable:
its 512-byte record buffer and 12-byte digit buffer are mutable statics. Moving
it verbatim into HVMI fails the existing immutable-section gate. Moving only its
code would require explicit caller-owned workspace and an exact, versioned
Bootstrap/Runtime call boundary with no retained callbacks or locks.

| Mechanism | Backing and address lifetime | Writable state and update boundary |
| --- | --- | --- |
| Existing HVMI extension | Fixed firmware section and fixed VA; original pager owns cache, faults and mappings for the system-image lifetime | Caller RAM only in the supported build; changing a leaf changes the installed system image and its recovery/compatibility contract |
| SDK executable overlay | A pinned AXRT file is copied/relocated into one ordinary allocation; synchronous invoke ends before unload | BSS and phase workspace remain resident; ordinary file update with independently pinned identity, no implicit page-in |
| SDK explicit paged store | Scope-owned temporary file and logical offsets; bounded cache views expire on unpin | Explicit dirty transfer through ordinary foreground file calls; no C-pointer fault handling or hardware page-out |

Consequently the builder can support another immutable system leaf, but an
ordinary independently updated AXF cannot adopt that lifetime merely by using
its address. Every new caller must permit a NAND-dependent page fault, including
on return from a callback; USB, interrupt and NAND-lock paths require resident
code. A generic external-file mapper still needs the ownership chain below.
These constraints establish the currently provable choices, not that other
original mapping facilities are impossible.

An independent external-code mapping has additional unresolved requirements:
VA reservation, an owned backing descriptor, a fault-to-file-offset rule,
relocation reproduction, executable-cache publication, writable-data handling,
in-flight fault cancellation and teardown after every stack/callback/thread has
retired. Writable transparent `malloc/new` additionally needs a verified dirty
page-out and recovery contract. Ordinary large allocations do not acquire these
properties: they still lock pages through the existing allocator path described
above. The supported application alternatives remain the
[explicit overlay loader](../../sdk/overlays.md) and
[offset-based paged storage](../../sdk/paged-memory.md). Both retain explicit
ownership and ordinary-thread storage calls.

### Follow-up: mapping handles versus fixed pager internals

The next read-only audit used the exact original SB
`1eed3bed373d8721d7ba79aa9d217a18fe40e475dff5395ccf532e0d15b26cc5`.
The verified SB gate and unambiguous host LOAD resolver recovered the same
kernel and HVMI identities listed above. No patched model image was substituted
for that input. The bounded instruction fingerprints and arithmetic results are
recorded in [original-pager-contract.json](original-pager-contract.json); this
receipt contains no firmware bytes.

Several nearby entries could be mistaken for independent map creation or
destruction when viewed only through their argument shapes. Following their
state and callers gives a narrower result:

| Entry | Verified state/operation | Ownership consequence |
| --- | --- | --- |
| `0x2A014` | Reads the active translation-table base through the `0x242F0` CP15 **read**, indexes the first-level descriptor, and resolves a second-level entry when needed. | The returned pointer is an existing page-table entry, not an acquired file-map object or lease. This audit did not invoke this routine or write CP15. |
| `0x2A15C` | Scans exactly two 28-byte records starting at `0x1D0B4`; selects physical, virtual or alternate address fields according to its mode; computes a page index within the selected fixed record. | It classifies the startup regions initialized by `0xEE5EC`. It does not allocate a new virtual range, register file backing or return a new owner. |
| `0xEE832` | Stores its pointer at `0x1D1A4` and its byte length divided by four at `0x1D1AC`. The confirmed startup caller at `0xF4ABE` supplies `0x193AC` and 64 bytes. Worker code `0x2AD52..0x2AD98` writes a request address into this array, advances the index at `0x1D1A8`, and wraps/saturates it. | This is a 16-entry global request-address recording buffer in the observed caller. It is not a table of separately owned file mappings. |
| `0xEE83E` / `0xEE864` | Writes one device byte at `0x1C7E8` and one section tag at `0x1C7E4`; resolves that section and updates fixed initialization state. The confirmed call at `0xF4AC6` passes `0x50` and tag `0x68766D69` (`hvmi`). | A status result and global backing selection are established. There is no returned per-file identity, generation, refcount or destructor contract in this path. Rebinding it would affect the shared pager. |
| `0x2A388` | Called by the same startup sequence after the backing bind. Its range helpers `0xEE918` and `0xEE938` derive page bounds from constants `0xE8000..0xF82C8`, the original address alias mask and class-0 base. It operates on that startup-loaded range and class-0 ownership. | This is evidence of a fixed boot transition that releases initially resident pages. Its no-argument entry is not a per-application unmap operation and does not demonstrate draining faults for an application-owned file. |
| `0x2A212` | Selects one 16-byte record from the global cache table, performs existing cache/mapping maintenance, marks its old address invalid and clears flags. | It discards one cache entry. The inspected path has no file close, mapping-owner retirement or application fault cancellation. Cache eviction and mapping destruction are different boundaries. |

The pure arithmetic entry `0x2A418` independently executes in an isolated
ARM926 fixture for 28 combinations of in-range addresses and sector sizes
512, 1024, 2048 and 4096 bytes. Every result matches
`floor((VA - 0xE8000)/4096) * (4096/sector_bytes)`, including offsets within a
page; SP and its saved register are restored. A code hook rejects execution
outside the verified leaf. This fixture has no original OS tasks, filesystem,
NAND, MMU fault handler or peripheral model. It checks an address formula,
not page-in or ownership. Unsupported sector sizes encounter an original
assertion in static control flow; this entry is not a general checked file-map
API that can safely accept arbitrary parameters.

Reproduce the bounded receipt using the separately acquired original firmware:

```sh
python firmware/check_pager_mapping.py ORIGINAL_FIRMWARE.sb \
  --out pager-arithmetic-contract.json
```

The call-reference investigation was a bounded static audit, including direct
Thumb-call candidates and aligned pointer candidates in the verified kernel
and HVMI. Known startup and fault callers were checked in surrounding control
flow. It is not an exhaustive proof over computed calls, every instruction-set
transition or every original service. Unrelated diagnostic strings mentioning
pages are not evidence of a file mapping service.

The established read-only reuse remains **immutable backing with system-image
lifetime**. Here “read-only” describes the demonstrated backing/no-writeback
path; this audit does not newly certify hardware write protection for every
mapped VA. An independently owned external RO mapping still needs a constructor
that binds its own backing identity and offset/extent, an owned VA reservation,
fault lifetime/reference rules and a matching drain/unmap/close path. No such
complete chain was established by these additional candidates. The existing
AXRT overlay does have explicit ownership and teardown, but loads ordinary RAM
and therefore cannot be relabeled demand-paged VM. Writable transparent memory
also needs dirty eviction and recovery evidence, which this audit does not add.

## Stopped-checkpoint observer adapter

[`emulator.memory_snapshot.capture`](../../emulator/memory_snapshot.py) supplies
the bounded adapter for the existing read-only observer. It accepts only a read
callback, a stopped-state assertion and caller-verified identity from the exact
run receipt. It rejects another revision, source kernel/HVMI hashes, RAM layout
or malformed current image/Runtime identity before making a read. Those supplied
identities select and label the adapter; passing a matching string is not itself
proof of the running model identity.

The maximum requested bytes are 1,984 per checkpoint. Reads cover the known
low-RAM allocator/pager cells, fixed bitmaps, three validated class descriptors,
the validated 1,200-byte cache-record extent and fixed request rings. Every
followed descriptor/cache pointer is nonzero, four-byte aligned and bounded by
primary `[0,0x80000)` RAM. Bitmap ownership and page counts must match the pinned
layout; unknown pointers, short reads and inconsistent counts are unavailable
evidence. The helper never follows a request's VA/physical buffer or the shared
read-window address, so observation cannot make a paged code address resident.

Class 0 reports primary free count and not-locked count separately, plus the
physical pages represented by the second bitmap. It does not turn not-locked
pages into an allocation budget. Each request slot is explicitly active or
inactive according to the validated head and occupancy; a retained nonzero VA
in an empty ring is historical data. The decoded relative-sector consistency
check remains useful for historical slots, without claiming a live fault.

Capture around Bootstrap/Core load, Shell load/unload, app allocation/entry,
app cleanup, Shell restore and USB ownership transitions to separate owners.
Save the complete raw result in private run evidence. For a natural page fill,
the parent observer can separately observe the existing `0x2AE54` read and its
return, verify device/sector arithmetic, then compare the completed 4 KiB
physical buffer with the exact current image's HVMI. Such a run must be bounded,
must remove its observations afterward and must preserve normal OFF. No natural
fault within the budget means "not observed"; forcing invalidation or changing
page locks is not an observation.

The six synthetic adapter tests cover empty-ring history, active-ring wrap,
identity rejection before reads, invalid pointers, incompatible backing/rings,
short reads and contradictory lock counts. They test observer bounds and
decoding, not the original pager or physical RAM. Original-OS captures and
natural fill/refill evidence must retain their own exact run identities.

### One natural fixed-image fill in the original model

The private `natural-pager-run-r1` observation on 2026-12-09 followed a request
already issued by the original firmware during boot. The exact installed SB
was `c0746041067d809a6c9c3745c448adf0c63b59662501092da3f041988e3a958f`
(Bootstrap 30119). No application mapping, fault invalidation or page-lock
change was injected. The bounded observer watched the unchanged original sector
read, its return and the completion boundary, then removed its observations.

| Observed item | Result |
| --- | --- |
| Existing virtual page and backing offset | `0xF4000`, offset `0xC000` in that exact SB's HVMI section |
| Physical page and original cache record index | `0x38000`, index 3 in the 75-record cache |
| Original I/O | Two 2,048-byte sector reads, each returning zero |
| Completed physical bytes | Four bounded 1,024-byte physical-mode reads, equal to all 4,096 expected HVMI bytes |
| Completed page SHA256 | `063d04252095f491a90b666edc0d7851e46ac1a9a3ea24bd8cf875c76b743b62` |
| Cache flags | 13 before fill, 9 at completion |
| Class-0 primary free count | 71 before and 71 after |
| Class-0 not-locked count | 71 before and 72 after; physical page index 3 loses its lock |

The unchanged primary free count is direct evidence that this unlocked cached
page did not become an immediately free ordinary allocation page. The result
establishes a real fixed-HVMI page-in and unlock; it does not establish writable
application paging or a separate external-file mapping API.

An independent offline audit checked the 6,587-record RSP transcript, all five
pager event register snapshots, every bounded memory-helper read, exact firmware
bytes and the original kernel observation-point fingerprints. Initial model
boot performed its normal memory/register loads; after the final bootstrap
write at wire sequence 417 there were no guest memory/register writes, no
continue/step command with a substituted PC and no monitor commands. All 62
hardware-breakpoint insertions had matching removals, with no software
breakpoints. Physical mode contained only the four page reads and was restored.
Debugger pauses and single steps affect scheduling; this is not a timing or
physical-device measurement.

The later ordinary OFF path independently passed all 33 existing save-profile
checks: matched original save/tail/completion order, live entry fingerprints,
zero flush returns and no pending calls. Its 38 function entry/return register
snapshots also matched the wire transcript. This reaches the original
pre-power-reset save completion; separate cold reopening is still required to
prove persisted user data. The two retained UI images were byte-identical and
showed the original Aspex symbolic list, so historical `home` labels in that
run do not prove an actual Home view. The configured Runtime SHA labels the
source bank and must not be treated as an observed active Core allocation.
This run is not a Core/Shell/CAS phase budget.

## ExistOS comparison

The upstream implementation was read at commit
[`af6233575451e3a6420320223734e35674069d54`](https://github.com/ExistOS-Team/ExistOS-For-HP39GII/tree/af6233575451e3a6420320223734e35674069d54).
This is a replacement operating system, not a callable service of Rev19148.

| Upstream source | What it establishes |
| --- | --- |
| [`OSLoader/VmMgr/mmu.c`](https://github.com/ExistOS-Team/ExistOS-For-HP39GII/blob/af6233575451e3a6420320223734e35674069d54/OSLoader/VmMgr/mmu.c#L170) | `mmu_enable` writes CP15 translation-table and control state. `mmu_init` builds its own page-table configuration and enables it. |
| [`OSLoader/vectors.c`](https://github.com/ExistOS-Team/ExistOS-For-HP39GII/blob/af6233575451e3a6420320223734e35674069d54/OSLoader/vectors.c#L269) | Data and prefetch abort handlers send page-fault records from interrupt context to a FreeRTOS queue and arrange scheduling. |
| [`OSLoader/VmMgr/vmMgr.c`](https://github.com/ExistOS-Team/ExistOS-For-HP39GII/blob/af6233575451e3a6420320223734e35674069d54/OSLoader/VmMgr/vmMgr.c#L340) | Dirty-page handling combines an owned cache, compression/ZRAM and conditional FTL writes. The task consumes page faults, remaps pages and resumes the faulting task. Initialization creates the queue and maps raw-flash ROM and FTL RAM. |
| [`OSLoader/Config/SystemConfig.h`](https://github.com/ExistOS-Team/ExistOS-For-HP39GII/blob/af6233575451e3a6420320223734e35674069d54/OSLoader/Config/SystemConfig.h#L8) | Its build config declares 512 KiB memory, 292 cache-budget pages and a 3 MiB virtual RAM region. These are that implementation's configuration constants, not measurements of the current stock system or physical hardware. |

Reusing that mechanism inside a stock AXF would require taking over page tables,
exception delivery, scheduler cooperation and storage ownership. It cannot be
imported as an allocator wrapper while preserving the existing original OS.
No upstream implementation was copied. Aspex retains the original OS and offers
the optional [explicit paged storage library](../../sdk/paged-memory.md).

## Remaining evidence limits

The boot captures above establish original allocator and pager state around one
natural fill. A complete current Core/Shell/application phase budget and a safe
writable original-VM mapping API remain unverified here. The source model layout
and observations are separate from physical-device acceptance. No claim is made
that an internal facility does not exist. The SDK therefore does not advertise
transparent `malloc/new`, ordinary-pointer paging, POSIX `mmap`, a second MMU or
RTOS, swap/zram, inter-application processes, or logical bytes exceeding a
physical-device RAM measurement. Logical size can exceed the explicitly
measured library cache allocation; a 1 MiB logical case also exceeds the
verified 512 KiB source-model RAM layout, but successful execution in that
original-OS model must still be recorded independently.

Storage counters distinguish modified bytes, page transfers, FAT/container
backend traffic and physical NAND program/erase traffic. The first three can
be measured at their respective software boundaries; the last needs separate
hardware or verified storage-model instrumentation. Host or ARM API fixtures
cannot establish physical wear, calibrated latency or LCD completion.
