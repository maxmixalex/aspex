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

A current original allocator page-map capture and a safe writable original-VM
mapping API remain unverified here. The source model layout above is separate
from physical-device acceptance. No claim is made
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
