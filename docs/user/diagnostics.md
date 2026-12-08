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
| Overview | Calculator, original firmware revision, application interface version, drawable screen size and font availability |
| Storage | Aspex FAT logical capacity/free space and a separate original-data free-space reading; the original volume already includes Aspex |
| App access | Features advertised for this invocation; a flag alone does not certify an optional provider or every operation |
| Configured clocks | Nominal configured CPU, HBUS, XBUS and slow-HBUS rates in Hz, with an auto-slow indicator when available |
| Raw counters | Timer frequency, independent raw RTC counts and chip identity when available; battery remains unavailable |

The Aspex container already occupies original storage. Do not add the two
capacity readings or treat them as physical NAND size or free RAM. Unknown
readings stay unknown. No estimated hardware values replace missing services.
Configured CPU frequency is neither current CPU load nor a measurement of the
instantaneous execution rate. Raw RTC seconds and milliseconds do not supply a
calendar date or a wall clock. Unsupported readings display `--`.

## Benchmark

Choose a workload with **F1 / Right** or **Left**, then press **F3** to start.
It runs a fixed, bounded amount of arithmetic, memory copy, allocation/free,
basic pixels, optional batch graphics, basic ASCII text or optional font drawing.
**F6 / ON** cancels between bounded chunks; on the result/menu screen it exits.
An absent optional service reports **Unavailable** without pretending to run it.

The result includes completed work and elapsed time. **F2 / Info** shows the
start/end readings, unsigned difference and checksum. On a supported Runtime,
successful hardware-timer discovery selects the nominal **1 MHz counter** and
the screen labels these values **us**. This clock scale is independent of CPU
frequency; it has not been calibrated against an external time reference.
Older or unsupported Runtimes retain explicit **ticks**, whose physical unit
must not be inferred. A failed final timer read makes elapsed time unavailable
without discarding the completed work.

Polling is part of the workload. A cancelled run reports partial work. Compare
the same workload, application and Runtime under the same conditions. Original-OS
model readings and host execution time do not establish physical-calculator
speed, CPU MHz or FPS. The [measured results and their limits](../development/performance-evidence-3.1.md)
separate this counter from instruction counts used to assess SDK drawing changes.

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

The [earlier audited LCD gallery](../media/3.1-diagnostics/README.md) preserves
its original four-page System Information and raw-tick Benchmark builds, as
well as the two paging sizes. The [later counter-based Benchmark record](../development/performance-evidence-3.1.md)
identifies its separate application and Runtime. Both come from the original-OS
model; slideshow timing is fixed and neither record is a physical-device
performance calibration.

[Shell manual](manual.md) · [Storage](files.md) · [简体中文](../zh-CN/diagnostics.md)
