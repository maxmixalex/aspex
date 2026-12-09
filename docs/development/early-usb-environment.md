# Early USB environment observation

The first-F observer records these fixed primary-RAM regions twice, while the
model CPU remains stopped. No F instruction, original service, MMIO write,
foreground key or device action is part of this observation. This supplements
the original binding gate; it does not admit the factory USB initializer.

| Region | Address | Bytes | Independent original source |
| --- | --- | ---: | --- |
| MSC task readiness | `0x193a8` | 4 | Media sequence setter `0xf4ae3`; task entry `0x3ab97d` |
| Worker 0 queue and TCB | `0x189fc` | 212 | Worker initializer `0xecde1`, queue constructor `0xe83d5`, TCB constructor `0xe861d` |
| Worker 0 message storage | `0x18ad0` | 64 | Eight two-word messages in the same initializer |
| Task globals | `0x1bb7c` | 28 | Created count, execute, current and created-head bindings from the TCB constructor/deleter |
| USB event state | `0x1fca0` | 52 | Original `0x100000` and event queue wrapper `0x24bcd` |
| Endpoint completion slots | `0x1fcd4` | 108 | Original slot register/get/dispatch `0x100129/0x10015d/0x100133` |
| IRQ 11/12 flags | `0x1c3c7` | 2 | Original registration `0x240c1` |
| IRQ 11/12 callback/argument pairs | `0x1c454` | 16 | Same registration, called by `0x100276` |
| MSC task object | `0x1afe0` | 156 | Original MSC creation `0x3ab7c5` and teardown `0x3ab863` |
| Published MSC task pointer | `0x1abd4` | 4 | Same creation/teardown |
| Secondary USB timer | `0x114e0` | 44 | Original OTG device-connect branch |
| Typed manager pointer | `0x91a4` | 4 | Foreground construction occurs after the F fence |
| USB power state | `0x1b0b8` | 8 | Original power wrappers `0x2e5d3/0x2e633` |
| Power driver pointers | `0x22494` | 8 | Original dispatcher `0x3b74db` |

The existing platform/lifecycle bytes, connection mode, complete 44-byte OTG
timer, worker count/queue pointer, 38-word SCSI table and MSC prefix remain in
the same capture. All original byte records include hashes and raw RSP sequence
references. The first frozen observation did not collect these additional
regions and is not assigned their values retrospectively.

Worker 0 is identified by its fixed queue pointer and original construction,
not by a task name. Its 56-byte queue precedes its 156-byte TCB. Queue magic,
message size, capacity, complementary counts, storage bounds and both cursor
positions must match before pending messages are decoded. TCB magic, original
entry/input, stack range/size and priority/threshold must also match. The queue
is bounded to eight messages; a wrapped queue is reported oldest first. Bytes
outside its live message count remain raw evidence and are not called pending
callbacks. Invalid structure never causes an indirect read or callback decode.

These checks do not establish membership in the created-object rings, queue
drain or callback retirement. A callback removed from a queue may still be
running or blocked. IRQ registration words and endpoint slots are observations
of the current binding, not a claim that those handlers are ready or exclusively
owned. Unknown power driver pointers are recorded without dereferencing them.
All controller-call and filesystem/journal authorization fields remain false.

The event boundary must be resolved before a direct factory-controller adapter
is accepted. The original boot path can directly call or queue event 11 to
`0x3ab919`; event 11/value zero invokes the factory initializer. Other event
branches reach original USB power wrappers, and ordinary shutdown can enqueue
another event. Therefore leaving OTG_DET unconstructed is insufficient to prove
that USB connection, disconnection or stop cannot reach another original owner.
The selected power-driver callbacks and queued-event retirement still need
source binding and an independent lifecycle contract.

Any later initializer experiment needs a new reviewed candidate and model
budget. It must retain the early fence before manager restoration, explicitly
own its resident BOT callbacks/DMA/stack, verify constructor outcomes separately
from the initialized byte, and retain uncertain owners after failure. This
observation does not implement that experiment or complete platform removal.
