# Adaptive numeric determinant

The retained-owner guard also rejects a second engine entry before changing the
host callbacks or evaluator configuration. The sanitizer fixture deliberately
attempts this entry with another API context after permanent close and release
failures. It checks that no API callback runs and the prior view, session, quota
statistics and pager owner remain unchanged. The application still exits after
the first resource error; this negative test does not authorize reusing the
failed engine. Successful calculations use the ordinary `OK` status text;
pager measurements remain in the diagnostic report.

`det` first tries to keep its binary64 working matrix in one independently
owned RAM allocation. The request is charged against the selected evaluator
ceiling while the source tensor is still live. An optional-request refusal
does not set the evaluator error status; it selects the smaller explicit SDK
page store when the transient-file service is available. No whole expression
is retried, no quota is enlarged and no current free-RAM estimate is assumed.
The RAM route needs no file service or writable storage. This route applies
to square matrices of side 12 or
larger whose entries are all finite `DOUBLE` values, for example
`det(float(2*unit(24)))`. Small matrices, exact rationals, mixed numeric types
and symbolic expressions keep the existing Eigenmath algorithm. If neither the
RAM request nor the optional page-store route is available, the existing
algorithm and its limits remain available.

The source tensor is constructed and evaluated normally. Every cell is copied
as an eight-byte binary64 value; no atom, symbol, tensor-element pointer or GC
root points into either numeric buffer. After the copy, the collector may reclaim
an unbound input tensor. Named variables and saved evaluator frames remain
ordinary roots. The page store contains the actual mutable mathematical matrix.

The elimination keeps the upstream order: inspect the diagonal, choose the
first later row with a nonzero entry, swap the remaining row suffix, negate the
determinant, multiply by the pivot, and update each lower row using
`-(cell/pivot)` followed by separately rounded multiplication and addition.
There is no magnitude-based pivoting or expression-specific shortcut. A
nonfinite intermediate reports an error; this optional numeric route does not
promise improved conditioning. Exact and symbolic arithmetic are unaffected.

The file cache has two 512-byte frames. The SDK's backing-slot map, frame descriptors
and control structure share the same allocation as those frames. On ARM, a
24-by-24 working matrix has 4,608 logical bytes and requires 1,256 bytes of
directly allocated pager RAM. A further 192 bytes optionally cache the pivot
row in the same owned allocation, for 1,448 bytes total. Each pivot suffix is
copied once through the SDK's cross-page read helper; the lower rows then scan
sequentially without rereading the pivot for every updated cell. If this
larger request is refused, the 1,256-byte scalar-access route remains available.
The RAM route requests the 4,608 working bytes without a page store.
Every successful request is charged to the selected
32/48 KiB evaluator ceiling before calling the public allocator, and released
from the quota only after a successful public free. The Core's own allocation
headers, FAT objects and I/O buffers are additional system costs, measured by
the original-OS observer rather than hidden in the evaluator statistic.

Both storage routes retain every multiplication and addition, including zero
multipliers. A page-backed cell is written only when the computed binary64
representation differs from its old representation. This preserves changes
between positive and negative zero while avoiding dirty pages for unchanged
data; it is not a diagonal-matrix shortcut. Exact/symbolic routing and the
first-nonzero pivot order are unchanged. The diagnostic report distinguishes
all numeric matrices, resident RAM matrices and pivot-row-cached matrices.

The first production candidate adds 3,416 bytes to the engine allocation:
96,847 to 100,263 bytes, increasing its static request from 24 to 25 4-KiB pages.
This cost is present during every calculation, even when paging is not used.
The supervisor remains ten pages and the UI fourteen. These request counts do
not describe available physical RAM or an original allocator guarantee.

Storage must be writable, clean, guest-owned and have a known free-space count
covering the backing matrix plus sixteen sectors of margin. Opening, seeking,
reading or writing can still fail. The pager's read/write helpers unpin all
views before returning; only then does the evaluator poll for cancellation.
No `longjmp` crosses an I/O or pinned-view frame. An interrupted or failed
calculation leaves the previous serialized session unchanged.

Cleanup runs before the Eigen allocation list is reset. Either numeric allocation is
registered directly with the same public Core scope; it is never placed in an
Eigen arena. `axp_destroy` or the RAM release gets one bounded retry. A transient close error may
leave a cleanup-only token after its underlying stream has already been
consumed. Retrying the token calls the public close API, whose Core owner knows
whether that stream is still live; it does not call the old stream directly.
Successful destruction clears the store and quota charge.

If destruction still fails, the nonnull owner and its charge remain recorded.
The engine returns `AX_E_RESOURCE`, clears borrowed callbacks and returns to
the supervisor. The supervisor may unload the returned engine, then immediately
exits the entire application: it does not load UI, save, send a Home result or
start another evaluation. The remaining allocation and transient token have
independent Core owners and no registered engine callback. Core's `finish_scope`
closes files before releasing blocks. A genuinely live/BUSY owner retains its
scope and application image until cleanup can finish. Permanent deletion
failure after the stream has closed is reported by Core and can leave an
orphan; the companion does not claim that failed media was repaired.

`check_paged_math.py` executes the real generated engine and SDK pager with host
ASan/UBSan. It compares floating determinants with the unchanged route, covers
row exchanges, signed zero, singular and Hilbert matrices, proves the 24-by-24 input is
constructible, and injects failure at every actual read/write/seek call. It
also checks creation failures, short transfers, cancellation, bounded cleanup
retry, retained owners and prior-session recovery. `check_paged_arm.py` runs the
exact production AXRT through the real ARM loader with synthetic API providers,
including the two product ceilings and a lower fixture-only boundary that
isolates the cache/metadata charge. A separate supervisor contract rejects UI
reentry after a terminal cleanup result. The SDK runtime gate covers actual Core
scope ownership, including BUSY and already-consumed stream behavior.

Host and synthetic-provider ARM success are not original-OS or physical-device
acceptance. The original-OS run must separately verify actual matrix backing
I/O, storage/owner retirement, result, cancellation, memory pressure and normal
exit on its exact application/Core pair.

## Adaptive-route validation

The [bounded evidence receipt](paged-performance-evidence.json) identifies the
production module tested for this change. It requests 101,127 bytes, 696 bytes
more than the r24 module, and still rounds to 25 requested 4 KiB pages. This
cost exists even when a calculation does not use a numeric working matrix.

For `det(float(2*unit(24)))`, the host sanitizer fixture reports 111 complete
512-byte reads and nine writes with the pivot cache, compared with the prior
algorithm's recorded 270 reads and 154 writes. That is 120 rather than 424
complete page transfers. Refusing the pivot cache retains 270 reads but only
nine writes, isolating the unchanged-value write suppression. The RAM route
returns the same answer and performs no file I/O. No guest-time or physical
calculator speedup is inferred from these counters.

The exact production ARM loader/module contract passes 26 cases. Both product
ceilings return `16777216` through the RAM route with zero I/O, while a separate
21,500-byte fixture ceiling naturally selects the smaller page store. Explicit
allocator refusals exercise the two file-cache variants at both product
ceilings. The synthetic provider deliberately returns at most 71 bytes per
call: its 888 read and 72 write returns correspond to 111 and nine complete
pages, independently matching the host SDK counters. All ordinary returns
release their owners; permanent cleanup failures retain the terminal owner
until the independent fixture scope retires it. RAM cancellation and subsequent
`a+1` recovery are also covered. The 1,268-byte ARM stack observation is only
for this matrix fixture, not a replacement for the broader engine stack gate.

The host ASan/UBSan contract passes 354 cases, comparing all four routes,
including exact 17-digit exported determinant bindings, Hilbert matrices and
signed zero. It injects every actual read/write/seek failure for its selected
pressure matrix, and covers optional-allocation refusal, storage failures,
cancellation, retryable cleanup and retained-owner reentry rejection. The full
engine sanitizer contract separately passes 3,128 checks and 355 allocation
failure positions. Host pointers are larger: its 24-by-24 file-cache allocations
are 1,496 and 1,304 bytes, distinct from the ARM sizes above. Charged peaks also
include temporarily reserved optional requests that the public allocator then
refuses; they must not be described as simultaneously live physical RAM.
