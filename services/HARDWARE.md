# Read-only hardware service

Service 7 version 1 is a foreground observation interface. Its implementation
has no write callback, worker, allocation, register setter or clock-control call.
The target adapter checks the invocation scope and rejects an active child scope
before touching MMIO. The service is enabled only in the exact supported target
profile; successful discovery does not make it an arbitrary register API.

`snapshot` returns a 104-byte versioned record. It accepts a larger output buffer
without overwriting its tail, preserves the output on failure, and marks each
interpretable field separately. Unsupported modes and changing configurations
leave the affected frequency invalid. Two identical bounded configuration reads
are required, with at most three attempts. This detects an observed transition;
it does not make a multi-register read atomic or detect an entire ABA transition.

The CPU and bus figures describe nominal configured rates. The interface exposes
auto-slow and interrupt-wait flags so clients can explain why these differ from
instantaneous activity. Neither rate is CPU utilization. A 480 MHz PLL/PFD path
and the crystal bypass path are decoded without 64-bit runtime division. The
rational value is retained through the HBUS divider before rounding to whole Hz.
Reserved CPU/XBUS fractional settings and PLL test modes are not decoded.

The microsecond fast path reads the fixed-scale hardware counter and checks its
clock gate around the read. Its scale is the hardware's nominal 24 MHz crystal
divided by 24, independent of CPU frequency. It is not a physical calibration
against an external time reference. Unsigned elapsed subtraction requires less
than one 32-bit wrap and the same running timer lifetime; power transitions break
that assumption. The older `ax_api.time_now` keeps its existing firmware-unit
contract and is not silently reinterpreted.

RTC seconds are a raw counter with no asserted calendar epoch. RTC milliseconds
are independent and must not be combined with seconds as a fractional timestamp.
The snapshot checks the reset/gate, hardware presence, relevant shadow-copy
status, selected source and millisecond resolution. A bounded rollover retry
does not write FORCE_UPDATE or start an oscillator. No human date/time is shown
without a separately verified original-OS epoch mapping.

Battery voltage is deliberately not valid in this version. BATTMONITOR can be
software written, so an eight-millivolt unit alone does not prove a live battery
sample. A valid future provider needs board/profile routing and sample freshness
evidence; a charge percentage additionally needs a defensible battery model.
The raw monitor word is diagnostic data only.

Primary reference: SigmaTel, *STMP3770 Product Data Sheet*, v1.04, 2008-03-14,
[original document](https://device.report/m/d19868297f397fed514c029980b118e69f2a86df738eaa81af2a5468d62bd04c.pdf).
Register and formula provenance: sections 4.5 and 4.8, 7.3.4, 7.4.11, 7.4.34,
19.8.1–19.8.7, 28.4.20–28.4.21 and 29.11.14. In particular CPU_STABLE is a
toggle, PLLCTRL1 is reserved, and the CPU PFD range is 18 through 35.

Run `python services/tests/check_hardware.py` for the ASan/UBSan sampling and
decoder gate. It compares 20,460 clock cases against an independent 64-bit
rational oracle and checks reserved/busy/gated modes, output preservation,
timer wrap and RTC transitions. With the pinned ARM toolchain and Unicorn,
`python integration/tests/check_hardware.py --out build/hardware-contract`
executes the production provider instructions, enforces the MMIO read whitelist
and zero MMIO writes, and checks scope guards, callee registers and ARM returns.
These fixtures are not original-OS or physical-device acceptance.

For a real application call through service discovery, build
`sdk/examples/hardware`. It writes two snapshots and a bounded elapsed-time
record through ordinary app file APIs. This is independent of the original-OS
register observer; the two kinds of evidence must be identified separately.

System Information now shows configured CPU, HBUS, XBUS and slow-HBUS rates only
when their valid bits are set, with a separate auto-slow indicator. Its fifth
page holds raw counters. Benchmark selects nominal microseconds after successful
timer discovery and the initial read, keeping the explicit firmware-unit
fallback otherwise. If the final hardware read fails, it retains completed work
but reports no elapsed value; it never subtracts readings from different clocks.
Shell keeps clock and battery fields unavailable until calendar/battery evidence
exists. Raw RTC counts are diagnostics, not a wall-clock display.

The [closed original-OS model Benchmark record](../docs/development/performance-evidence-3.1.md)
binds eight observed measurements to one exact AXF and Runtime. It does not
calibrate the physical oscillator, establish a general application speedup, or
transfer acceptance to a later Runtime. For application timing, keep both reads
within the same running timer lifetime and less than one 32-bit wrap; include
polling and any observation overhead when interpreting the difference.

LCD controller revisions, the inspected ExistOS DMA path and the pinned model's
format-selection limitations are recorded separately in
[LCD format and ownership investigation](../docs/development/display-hardware-research.md).
Logical Gray4/Gray8 surfaces do not identify the panel or expose a hardware-mode
setter through this read-only service.
