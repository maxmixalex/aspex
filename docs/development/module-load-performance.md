# Private module read batching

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

The existing original-OS evidence records a 28 KiB foreground task stack and
the actual module/source entry SPs. The final candidate still needs its own
observed complete load/USB/exit sequence and stack boundaries. No application's
declared stack has been reduced to make this optimization fit.

## Presentation and acceptance

Shell publishes a bilingual preparation view before entering the synchronous
USB loader. It clears the previous menu and offers no inactive exit softkey.
The cable prompt remains part of the active USB session, after MSC startup has
returned successfully. This prevents a several-second module verification
from appearing to leave the old menu active.

At this checkpoint, the new candidate has passed the loader/resource and
Shell host fault tests, twelve exact ARM loader cases, relocated maintenance
entry checks, and the existing busy-ownership and ARM/Thumb call-boundary
contracts. The counts above are executed ARM fixture measurements, not an
original-OS elapsed-time result or physical-device benchmark. The subsequent
original-OS comparison must retain the exact inputs, guest and host times,
source operation counts, lifecycle results and failed attempts separately.
