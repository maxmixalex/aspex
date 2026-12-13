# Bounded Shell page reuse

The Shell keeps the visible directory page and, after the first page crossing,
one adjacent page. It still reads directory entries through the existing path
service and closes the directory before rendering or handing ownership to an
application or USB. No full-directory index, persistent cache, file-content
cache or change to AXF validation is involved.

## Evidence for the change

Read-only analysis of the completed `services-30113-run` selection command found
44 directory entries, 41 physical Down presses, 41 draw entries and eight page
crossings with native five-row text. Page starts were 0, 5, 10, 15, 20, 25, 30,
35 and 40. The command's completed-call delta was 2,057; 2,058 calls entered its
wire interval because a call crossed the observation boundary. Neither number
is a device-time measurement.

There were 443 `ax_stock_allocate` entries: 59 inside draws and 384 between
draws. The latter formed eight identical groups of 48 allocations, each with
one 12-byte request, one 56-byte request and forty-six 512-byte requests. Page
changes and the existing `scan_page()` implementation identify those groups as
the repeated directory scans. File-open boundaries were not instrumented in
this interval, so the trace does not establish a direct file-open count.

Selection within a loaded page already avoided directory scanning. Fifteen AXF
selections were all distinct in this monotonic traversal; a larger icon cache
would not remove their preview reads. The bounded preview path and the full
validator used when opening an application are unchanged.

## Operation counts and memory

The maintained host fixture uses 44 files and 41 Down presses with five visible
rows. Host `readdir` also returns the two dot entries; each complete scan makes
47 read calls including end-of-directory. The independent ARM fixture returns
only its 44 synthetic entries, making 45 read calls per scan.

| Metric, including initial scan | Baseline `ba7c0ec` | Page reuse |
| --- | ---: | ---: |
| Directory scans | 9 | 5 |
| Host directory-read calls | 423 | 235 |
| Synthetic ARM directory-read calls | 405 | 225 |
| Scans during the eight forward page crossings | 8 | 4 |
| Optional page allocation | 0 | 5,472 bytes |
| ARM Shell instance | 8,088 bytes | 8,092 bytes |

The 5,472-byte allocation contains seven unchanged 780-byte directory entries
and 12 bytes of bookkeeping. It is requested only on the first page crossing;
the initial page adds only the four-byte pointer to the ARM Shell instance. A
failed optional allocation uses the original one-page scan, so low memory does
not prevent browsing. Repeated movement between a cached pair needs no scan.
The bound is independent of directory length and includes complete UTF-8 names.

Removing four scans would avoid 192 scan-related native allocations for the
observed directory shape. There is one new optional cache allocation. This is
a projection from the earlier trace and the verified scan counts, not a claim
that the changed Runtime has already produced a new original-OS trace.

## ARM instruction comparison

The exact public baseline Shell and changed Shell were compiled with pinned
GCC 14.2.1, ARM926EJ-S Thumb, `-Os`, without LTO, and executed by the isolated
instruction fixture. Both use the same synthetic directory callbacks and loop
driver. Callback execution, including its own zeroing and number formatting,
is counted separately from Shell plus loop-driver instructions.

| Directory return order | Total, before | Total, after | Shell + driver, before | Shell + driver, after |
| --- | ---: | ---: | ---: | ---: |
| Ascending | 1,510,799 | 941,037 | 224,726 | 226,522 |
| Permuted (`i * 17 % 44`) | 1,644,910 | 1,095,640 | 333,574 | 367,090 |
| Descending | 2,000,728 | 1,426,525 | 715,051 | 712,230 |

The larger bounded sorting window slightly increases Shell work in ascending
order and increases it about 10% in the permuted case. The benefit is fewer
directory reads and their backend work; it is not a universal sorting CPU
improvement. Total synthetic instruction reductions must not be presented as
device speedups. These tests contain no original firmware, device model, USB,
actual filesystem backend, drawing or AXF preview execution. Real response and
allocator behavior require a later matched Runtime run.

## Invalidation and ownership

The optional buffer is freed, not merely marked invalid, at these boundaries:

| Boundary | Release point |
| --- | --- |
| Explicit refresh, path change, sort/font geometry refresh | `refresh()` before enumeration |
| Create, rename, copy, move, delete, migration, update and capacity-changing operations | Existing `invalidate_capacity()` boundary, now also dropping pages |
| Settings | Before loading and drawing settings |
| Storage menu or information | Before entering the page |
| AXF attempt, including inspect/load failure | `run_application()` before inspection |
| USB ownership | Storage-menu entry, before transfer callback; return refreshes again |
| Application return | `application_returned()` and resume's fresh directory scan |
| Directory open, read or close error | Error path before returning to the UI |
| Any Shell exit or deferred application handoff | Common `ax_shell_run()` cleanup |

The Shell has no cache of original-OS object pointers. Returning from an AXF
invalidates page state regardless of changes to FAT or original objects; the
resumed Shell rescans from the serialized path/name state. The optional page
buffer is absent from the pointer-free resume snapshot and cannot survive
module unloading. No directory handle is retained by a cached page. Transfers,
CRC checks, write/flush barriers and settings persistence are unchanged.

## Maintained checks

```sh
python -m unittest tests.test_shell tests.test_shell_localization tests.test_shell_paging_arm -v
```

The host checks cover forward/backward traversal, a partial last page, cached
back-and-forth movement, post-rename refresh, read/close failure, allocation
failure, path changes, copy/move targets, Settings/Storage/USB release and
deferred-launch cleanup. Existing 115-entry sorting, preview, UTF-8, keyboard
and snapshot tests remain active. The host build uses ASan/UBSan and counts all
live handles and allocations. The ARM check compares three enumeration orders
with and without the optional allocation, including its release and unchanged
selected item. `tests.test_shell_paging_arm.build_command(elf, source=None)` and
`measure(elf, flags)` also support exact-source before/after comparisons.
