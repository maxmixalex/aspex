# System information and bounded benchmarks

The current application manifest includes two ordinary diagnostic AXFs:
`system-information-0.1.0.axf` and `bounded-benchmark-0.1.0.axf`. Copy them through
USB like other applications, safely eject, then select **Run** in Shell. They
return to the same Shell session; they do not install a background monitor or
change the calculator's CPU frequency.

## System Information

Press **F1 / Right** for the next page, **Left** for the previous page,
**F2** to refresh readings, and **F6 / ON** to exit.

| Page | What the reading means |
|---|---|
| API and firmware | Actual public API version, original firmware revision, capability mask and optional text/batch query results |
| Storage | Aspex FAT logical capacity and ownership/dirty state; a separate original-data allocator total/free reading |
| Capabilities | Features advertised by this invocation's API; a flag alone does not certify an optional provider or every operation |
| Hardware limits | CPU frequency, RTC date/time and battery remain unavailable; physical gray-level precision is unverified |

The Aspex container already occupies original storage. Do not add the two
capacity readings or treat them as physical NAND size or free RAM. Unknown
readings stay unknown. No estimated hardware values replace missing services.

## Benchmark

Choose a workload with **F1 / Right** or **Left**, then press **F3** to start.
It runs a fixed, bounded amount of arithmetic, memory copy, allocation/free,
basic pixels, optional batch graphics, basic ASCII text or optional font drawing.
**F6 / ON** cancels between bounded chunks; on the result/menu screen it exits.
An absent optional service reports **Unavailable** without pretending to run it.

The result includes completed work, a checksum, raw start/end timer readings
and their unsigned difference. The timer's physical unit has not been certified
for this interface: these values are **not milliseconds, CPU MHz or FPS**.
Polling is part of the workload. A cancelled run reports partial work. Compare
like-for-like builds and workloads; host/model delays are not calculator speed.

## Optional Memory Benchmark

The separately built [Memory Benchmark](../../sdk/examples/memory-benchmark/README.md)
is an SDK example rather than one of the six default AXFs. It exercises explicit
temporary paged storage, with **F1** to run and **F2** initially choosing 256 KiB
or 1 MiB. Both use two 4 KiB cache pages. **F4** performs a bounded ordinary
allocation ladder; **F5** returns from those results to the menu.

Paging works through an application-owned store and explicit read/write or
pin/unpin operations. It does not extend ordinary C/C++ pointers, `malloc` or
`new`. The 1 MiB tested configuration uses **9,408 bytes for the library block**,
including **8,192 cache bytes**. Runtime, AXF, stack, file-layer and original-OS
allocations are additional. The allocation ladder reports the largest tested
successful request and first failure, not total free RAM or an exact maximum.

The store is temporary. Check both workload and cleanup results. A permanently
damaged volume can leave an explicitly reported temporary-file orphan; a green
workload result alone is not a cleanup or durability guarantee. Read the SDK
example for controls, errors and accepted scope.

See the [actual audited LCD states](../media/3.1-diagnostics/README.md) for System
Information, all eight workloads and the two paging sizes. These selected states
come from the original OS model, with fixed slideshow timing and exact artifact
identities; they are not physical-device or calibrated performance measurements.

[Shell manual](manual.md) · [Storage](files.md) · [简体中文](../zh-CN/diagnostics.md)
