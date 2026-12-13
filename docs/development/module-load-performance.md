# Private module read batching

[简体中文](module-load-performance.zh-CN.md)

The `0x30125` candidate increases the private Core loader's CRC and relocation
read buffer from 512 bytes to 2 KiB. Bootstrap's protected-bank reader still
opens the selected bank, checks its complete header, seeks, reads and closes
for every source callback. Batching reduces those operations without retaining
another original file handle or changing the bank ownership contract.

## Validation and memory cost

The exact ARM926 loader fixture executes the previous and new Core images with
the same source and allocator boundary implementation. It independently checks
every relocated Shell word, zeroed BSS, publication and complete unload. For
the corresponding private Shell resource, callback counts are:

| Private load | `0x30124`, 512 B batches | `0x30125`, 2 KiB batches |
| --- | ---: | ---: |
| Parent resource validation | 158 | 42 |
| Prefix image and relocation load | 45 | 14 |
| Complete Shell load | 203 | 56 |

The source read stream still covers the entire parent CRC, all omitted tail
bytes and every relocation. Neither the parent header recheck nor the second
image validation pass has been removed. Tests include two full relocation
batches and a final partial batch, duplicate sites at both batch boundaries,
short reads at every source operation, corrupt bytes across the resource,
nonzero alignment padding, invalid targets and publication failure. Failed
loads retain the existing erasure and release behavior.

The new exact candidate has a 60,055-byte Core allocation request, still 15
4 KiB pages; its Shell prefix request is 55,247 bytes, still 14 pages. The
maintenance request remains 18,527 bytes, or five pages. There is no new heap
buffer or persistent cache. Candidate Runtime SHA-256 is
`4d6dd8a42b8e09466cfadc9dcafea75b39234b8e2025312703f380e324433e39`.

## Stack scope

The buffers use the existing synchronous foreground stack. Ordinary AXFs do
not have storage-management entry points, and the cold archive path acquires
its maintenance image before switching to the diagnostic application's stack.
The SDK overlay loader is separate and retains its existing stack budget.
Parent resource validation returns before the subsequent image-loading call.

Replaying both recorded build commands with GCC's stack and callgraph reports
produced byte-identical Core, Shell and maintenance ELFs. The linked Core's
`load` frame changes from 632 to 2,168 bytes, and
`ax_module_resource_open` from 672 to 2,208 bytes. In the exact ARM fixture,
the lowest written stack byte changes from 752 to 2,288 bytes below the entry
SP. This 1,536-byte increase matches the buffer change. These measurements do
not include the real original filesystem callees, Bootstrap's enclosing
frames, or a complete original-thread stack high-water measurement.

The candidate's independent cold original-OS run captured the actual current
foreground TCB, its 28 KiB stack, and live SP before executing the first loader
instruction. Existing observed call boundaries reached 3,832 bytes used during
Shell loading and 4,416 bytes during maintenance parent validation. The smallest
sampled remaining extent was 24,256 bytes. The corresponding old maintenance
sample used 2,872 bytes: the extra 1,544 bytes comprise the 1,536-byte buffer
change and the eight-byte Shell preparation call frame. These are sampled
boundaries, not an exhaustive stack high-water measurement. No application's
declared stack has been reduced.

## Presentation and acceptance

Shell publishes a bilingual preparation view before entering the synchronous
USB loader. It clears the previous menu and offers no inactive exit softkey.
The cable prompt remains part of the active USB session, after MSC startup has
returned successfully. This prevents a several-second module verification
from appearing to leave the old menu active.

The new candidate passed the loader/resource and Shell host fault tests,
twelve exact ARM loader cases, relocated maintenance entry checks, and the
existing busy-ownership and ARM/Thumb call-boundary contracts. The preparation
view was also captured on the original-OS model's actual LCD, before the USB
connection prompt. The source callback counts above were subsequently confirmed
by recounting completed original-OS calls.

## Original-OS elapsed-time comparison

The normal update completed 21 operations, original HID recovery and saved OFF.
A separate cold process then completed the same 29-operation plan as the
accepted `0x30124` run: normal USB with destination hash checks, two complete
C numeric worker launches, all private module and application releases,
original HID recovery and saved OFF. Both reports have no finalization error.
The model, Bootstrap, C worker bytes and operation plan were unchanged. Each
candidate used its own updated saved medium and a fresh cold process; these
are three load phases within one run per candidate, not three independent
repeated runs.

| Load phase | `0x30124` Guest seconds | `0x30125` Guest seconds | Previous host seconds | New host seconds |
| --- | ---: | ---: | ---: | ---: |
| First Shell load after cold boot | 5.564851 | 2.525420 | 10.572 | 4.177 |
| Shell reload after first worker launch | 6.284996 | 2.564953 | 12.237 | 4.657 |
| Shell reload after second worker launch | 6.448976 | 2.583661 | 12.852 | 4.667 |
| Maintenance parent validation | 4.180542 | 1.838603 | 7.905 | 3.141 |
| Maintenance image load after validation | 0.268431 | 0.248446 | 0.389 | 0.360 |

The complete Shell load improved by 54.6–59.9% in these measured phases.
Parent validation is already included in each complete Shell load and must not
be added again. Maintenance validation and its subsequent image load are
sequential, separate calls. Every complete Shell load made 56 parent-source
callbacks instead of 203; maintenance validation made 42 instead of 158.
There were no short or failed source reads. The new Shell package is slightly
larger because it also contains the bilingual preparation view; the requested
source bytes increased from 156,544 to 156,760 per complete load.

Guest times are differences between actual original microsecond-counter reads.
Host times include breakpoints, journal writes and read-only observation, and
are not physical-device timings. This is a measured optimization of these
load phases, not a claim that total application or system performance improved
by the same percentage.

The comparison independently parsed both complete gzip wire streams, checked
all 1,145,710 old and 880,798 new sequence numbers, reconstructed timer reads
and the new TCB/SP records, and recounted the completed source returns. The
new wire stream's uncompressed SHA-256 is
`acd782c4033a5c45936942f1535e15ae5a002dc52ae34a597a2f4c4bf4b0bc07`.
The private comparison receipt is
`853a4e3ebebc7fbfb55c82921b9522a3564c25790fc19b805888341fdd04ba37`.
It is retained with the frozen inputs and original records; neither raw device
data nor private run logs are part of the public source tree. This acceptance
does not establish a complete final release, physical Rev17818 support, or the
separate archive/uninstall lifecycle.
