# On-demand maintenance on the original system

The exact `0x30124` candidate completed a 29-step original-OS model run on
Rev19148. Core occupies fifteen ordinary physical pages while an application
runs. Shell and USB/storage maintenance are separate executable owners. This
is a measured development candidate, not physical Rev17818 or release
acceptance.

The existing Bootstrap/Home ABI 1.6 remains unchanged. An ordinary update from
`0x30123` accepted the public AXRT v2 package, returned to the original system,
and completed normal SAVE/OFF before the independent cold test. The package
retains the Core/Shell container format; a validated private resource in the
Shell file supplies the maintenance image.

## Exact inputs and resident allocations

| Owner | Initialized bytes | BSS | Original allocation request | 4 KiB request pages |
| --- | ---: | ---: | ---: | ---: |
| Core | 59,832 | 144 | 60,047 | 15 |
| Shell prefix | 55,136 | 8 | 55,151 | 14 |
| Maintenance | 18,248 | 272 | 18,527 | 5 |

The whole Runtime package SHA-256 is
`a05870573da5e9efce36681883bc5c48e8a7c548dc2d09e3e6362011980c36a6`.
Core ELF is
`82ace172fd530b0eaf3aaabdba3e0aa35ac38818dbf55524a9fb49585f9785b7`.
The private maintenance AXRT is
`807fe92fa8d18b0c587b067b620c40e8af0479b07d8c8b7afe3e2b98198422ff`.

The Shell omits an 18,752-byte resource tail from its resident allocation.
The independent oracle checks every initialized byte, relocation and fresh
BSS. It adjusts references to canonical BSS by the omitted extent and rejects
references into the omitted tail. It does not accept a smaller file size as
proof of a smaller physical allocation.

## Physical page comparison

The same C worker AXF was used for `0x30123` and `0x30124`. These are original
ordinary-pool **locked-page counts**, not an application heap quota:

| Actual stopped boundary | Core30123 | Core30124 | Interpretation |
| --- | ---: | ---: | --- |
| Core entered, before Shell | 27 | 23 | Four fewer locked pages |
| First Shell load returned | 41 | 37 | Four fewer locked pages |
| USB start returned | 51 | 52 | Maintenance coexistence costs one more page |
| First application invocation | 43 | 38 | Includes a one-page baseline difference |
| Final scope cleanup, before Core release | 28 | 23 | Core still resident |
| Actual Core allocation release returned | 9 | 8 | Original/session baseline differs by one |

The final release therefore removes nineteen pages from the old run and
fifteen from the new run. Only four pages, or 16 KiB, are attributed to the
Core reduction. The additional page at the application-entry comparison is
not attributed to this change. Unlocked pages include original pager resources
and are not automatically available to `malloc`. Cold archive operation and
larger application workloads require their own measured budgets.

## Completed lifecycle and independent replay

The cold test transferred and read back the unchanged C worker AXF through a
standard Linux USB storage host, ran it twice, reloaded Shell after each
return, exited Runtime, verified original HID, and completed normal SAVE/OFF.
Each application invocation ran eight original tasks, including numeric
formatting, cross-thread allocation/free, bounded newlib OOM, reuse and
cooperative finalization. The application bytes and C assertions remain those
documented in [the C worker acceptance](c-workers-original-evidence.md).

Independent replay checked 1,145,710 continuous raw RSP records and 9,206
register snapshots. It separately replayed 432 exact memory-read packets for
the executable owners and thirteen USB owner snapshots. This verified:

- Three Shell loads with the independently relocated prefix and fresh BSS.
- One maintenance load with its own imports, exports and exact code identity.
- All seventeen active SCSI callbacks pointing into that maintenance image.
- DMA, guarded worker stack, file/volume and callback ownership before host
  connection, and complete original table restoration before unloading.
- Real allocation-release returns followed by zero module descriptors.
- No Shell or maintenance image at either ordinary application entry.
- Erasure of 165,453 Shell allocation bytes across three lifetimes, 18,527
  maintenance bytes, 60,047 Core bytes, and 116,718 application bytes.

No original-system memory/register writes were supplied through RSP after the
test commands began. The model's physical USB host staging is a separate
documented channel. Its standard host file checks are retained with the raw
execution journals. These records do not establish physical-device timing.

## Readiness and measured loading cost

The first cold attempt stopped before maintenance loading completed: the old
host harness treated an initialized original USB controller as an MSC-ready
device. It received the original `03F0:D507` HID descriptor, with an interrupt
endpoint. No maintenance entry, MSC start or application invocation occurred.
The failed run and all outstanding owner records are preserved separately.

The successful harness first observes the actual `ax_usb_msc_start` return,
then verifies the current maintenance generation, callbacks, stack and DMA
owners before connecting the physical host. Publication and controller
readiness share the original forty-second deadline. The guest bytes were
unchanged; no timeout or expected result was relaxed.

Full verification has a visible cost. The three Shell loads each made 203
protected parent reads and took approximately 5.565, 6.285 and 6.449 seconds
of model Guest counter time. Their nested parent resource validation each
made 158 reads. Maintenance preparation separately made 158 parent reads
(about 4.181 Guest seconds), followed by three child-module reads (about
0.268 Guest seconds). Nested intervals must not be added. The observed
7.418 seconds before host connection includes observer overhead.

Bootstrap opens the selected bank, checks its exact parent header,
reads the requested extent and closes the original file for each source
callback. The subsequent `0x30125` candidate increased the bounded read batch
from 512 to 2,048 bytes while preserving full CRC verification, bounded bank
ownership and original handle cleanup. Its original-model comparison reduced
each Shell load from 203 to 56 parent reads. The measured loading intervals and
foreground-stack observations are recorded in
[the loader performance evidence](module-load-performance.md)
([中文](module-load-performance.zh-CN.md)). The numbers above remain the exact
`0x30124` baseline; they are not measurements of that later candidate.

## Remaining integration boundaries

This evidence covers ordinary Shell/USB/application/exit lifecycle. It does
not cover the cold archive helper on this candidate, complete uninstall,
final CAS capacity, or physical Rev17818. The same candidate must still be
combined with those separately audited workflows before release.

## Core29: complete English cold archive sequence

The subsequent exact `0x30129` candidate completed a separate 49-command
original-OS model sequence, including ordinary calculator keys, USB storage
transfer, two complete Core lifetimes, original Home/HID, and normal SAVE/OFF.
The [machine-readable receipt](core29-archive-en49-evidence.json) binds this run
to its Core, helper, frozen observer, complete wire stream, and saved medium.
It does not inherit the earlier Core24 results above.

Core29 requests 61,039 bytes, still fifteen physical pages. Its archive enumerated
89 original directory entries and copied 88 original-file payloads. The active
Aspex container is excluded from recursively archiving itself. A separate Linux
USB storage host mounted the exported filesystem read-only and independently
copied all 99 files in that volume, including the native archive. The original
content stream observed before USB exactly matched the stream read through USB;
root verification separately rehashed all 88 native and 99 volume payloads.

All 49 command starts have matching results. Independent review checked 3,998
completed calls, 2,921,949 continuous RSP records, seventeen coherent display
captures and both Core allocation releases. The original HID control exchange
completed after maintenance shutdown. Ordinary keys then launched the same Core
again, rearmed the same helper, selected original Chinese language 2, preserved
the complete existing Home edit (empty in this run), and completed original
SAVE/OFF. The healthy saved medium is the explicitly validated predecessor for
the separate Chinese cold sequence; it is not the original installation-stage
checkpoint and must not be represented as one.

The current backup receipt retains its `logical-tree` guarantee and
`raw-observed-open-binding-unproven` name-binding classification. Matching bytes
do not yet prove every opened original handle belongs to its captured raw slot.
That separate contract, full resource uninstall, pure-stock recovery, physical
Rev17818 deployment and qualification of newer CAS/SDK binaries are not established
by this English run. No proprietary firmware, NAND or raw execution log is
included in the public receipt.

## Rev 17818 ordinary Core35 use, 11 December 2026

The exact `0x30135` model candidate completed the original-updater installation
and all three system-copy readbacks, then used the normal update prompt to load
the newer bundled Runtime. The observed Core SHA-256 was
`65c77ae126f18600012aff71808d747531f5ae639375da59c25c8cd5782425a3`;
its 60,920-byte image and 144-byte BSS still require fifteen pages. This is
original-OS model evidence, not physical-device qualification.

Ordinary USB transferred and independently read back the Hello AXF and a
153-byte text file on the 32 MiB volume, followed by remount verification and
safe eject. A subsequent continuation copied Hello from Inbox to Apps through
the Shell, ran its exact relocated image, returned zero with F6, and read all
three paragraphs through Files. It then returned to the actual original Home,
completed two original HID handshakes, released the observed application and
Core owners, and completed normal SAVE/OFF. The closed medium has SHA-256
`e6a9735e6c483808bdd9658046792a429b72b5037e7e70eb520090f7bbc35970`.
The earlier interrupted observer and successful continuation remain separate
records; this is not represented as one uninterrupted run or a subsequent
cold-persistence test.

A separate copied medium displayed the new Chinese update prompt using the
original language setting and fonts. The displayed right-hand label exposed
clipping, so its Chinese/English positions were moved left. Those final two
coordinates have the 15-case actual ARM recovery/update fixture coverage;
their final LCD confirmation belongs to the unified candidate run. The earlier
Chinese screenshot is not relabelled as showing those final positions, and
this UI-only observation does not establish another normal-OFF cycle.
