# Paged numeric determinant

The retained-owner guard also rejects a second engine entry before changing the
host callbacks or evaluator configuration. The sanitizer fixture deliberately
attempts this entry with another API context after permanent close and release
failures. It checks that no API callback runs and the prior view, session, quota
statistics and pager owner remain unchanged. The application still exits after
the first resource error; this negative test does not authorize reusing the
failed engine. Successful calculations use the ordinary `OK` status text;
pager measurements remain in the diagnostic report.

The optional transient-file service lets `det` keep its working matrix in an
explicit SDK page store. This route applies to square matrices of side 12 or
larger whose entries are all finite `DOUBLE` values, for example
`det(float(2*unit(24)))`. Small matrices, exact rationals, mixed numeric types
and symbolic expressions keep the existing Eigenmath algorithm. If the optional
service is absent, the existing algorithm and its limits remain available.

The source tensor is constructed and evaluated normally. Every cell is copied
as an eight-byte binary64 value; no atom, symbol, tensor-element pointer or GC
root points into the cache. After the copy, the ordinary collector may reclaim
an unbound input tensor. Named variables and saved evaluator frames remain
ordinary roots. The page store contains the actual mutable mathematical matrix.

The elimination keeps the upstream order: inspect the diagonal, choose the
first later row with a nonzero entry, swap the remaining row suffix, negate the
determinant, multiply by the pivot, and update each lower row using
`-(cell/pivot)` followed by separately rounded multiplication and addition.
There is no magnitude-based pivoting or expression-specific shortcut. A
nonfinite intermediate reports an error; this optional numeric route does not
promise improved conditioning. Exact and symbolic arithmetic are unaffected.

The cache has two 512-byte frames. The SDK's backing-slot map, frame descriptors
and control structure share the same allocation as those frames. On ARM, a
24-by-24 working matrix has 4,608 logical bytes and requires 1,256 bytes of
directly allocated pager RAM. That full request is charged to the selected
32/48 KiB evaluator ceiling before calling the public allocator, and released
from the quota only after a successful public free. The Core's own allocation
headers, FAT objects and I/O buffers are additional system costs, measured by
the original-OS observer rather than hidden in the evaluator statistic.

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

Cleanup runs before the Eigen allocation list is reset. The page allocation is
registered directly with the same public Core scope; it is never placed in an
Eigen arena. `axp_destroy` gets one bounded retry. A transient close error may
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
row exchanges, singular and Hilbert matrices, proves the 24-by-24 input is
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
