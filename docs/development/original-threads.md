# Original-OS computation tasks

The optional application-side [synchronization library](../../sdk/synchronization.md)
builds bounded semaphores, queues, event bits and an explicitly owned periodic
event worker on this unchanged service. It does not extend worker permissions
or introduce another scheduler. The original direct-table examples remain available.

`--experimental-threads` builds the optional service ID 6, version 1. The
36-byte table is declared in `sdk/include/aspex_threads.h`. It uses the existing
revision19148 scheduler; it does not install a second RTOS, interrupt handler,
page table or replacement allocator. Default builds do not advertise it.

This first contract permits computation on foreground-allocated buffers and
the table's sleep, stop query and mutex operations. Creation and joining belong
to the foreground. Ordinary scope allocation, files and scoped UI services
reject worker callers. The legacy context-free API is still foreground-only by
contract. Version 1 does not provide worker libc contexts, stdio, `malloc` or
`new`. The separately selected [C numeric worker profile](../../sdk/newlib-workers.md)
uses version 2 with a rebuilt dynamic-context newlib and prepaid private arenas;
it does not extend worker file/UI permissions. Neither contract is a general
pthread or C++ `std::thread` port.

The private original-code ARM926 fixture verified the original constructor,
resume, callback return, scheduler removal and delete chain, plus mutex
creation, recursion, foreign-owner rejection, release and deletion. That
fixture's selected entry stack was eight-byte aligned and both allocation
guards were checked. A later running original-OS task entered at four modulo
eight; the original return wrapper cannot be assumed to provide AAPCS alignment
for arbitrary C code. A boundary fixture alone is not original-OS acceptance.

| Boundary | Revision19148 entry | Observed contract |
|---|---:|---|
| Task create | `0xE861D` Thumb | Ten arguments; caller owns 156-byte control block and stack; starts suspended when final argument is zero |
| Task resume | `0x27A45` Thumb | Makes a suspended original task ready |
| Current task | `0x27885` Thumb | Returns original current task pointer |
| Sleep | `0x27891` Thumb | Original scheduler ticks; zero is not a yield |
| Original return wrapper | `0x27F34` ARM | Calls entry, publishes completed state and suspending flag, then enters scheduler removal |
| Task delete | `0xE8719` Thumb | Removes completed/terminated control block from created list; does not release caller storage |
| Mutex create/delete | `0xE82D1` / `0xE8321` Thumb | Caller owns 44 bytes; priority inheritance requested |
| Mutex lock/unlock | `0x28409` / `0x282B9` Thumb | Recursive ownership; finite waits; native 29 means unavailable, 30 means wrong owner |

These identities were established from the original constructors and call
sites, including the independent allocation/free wrapper at `0xF0899` and
`0xF0907`. Contemporary
[ThreadX source](https://github.com/eclipse-threadx/threadx/tree/master/common/src)
helped identify object semantics, but its structure sizes and extended fields
were not assumed to match this older firmware.

The original delete routine checks terminal state alone. Aspex additionally
requires the suspending flag to be clear and the object to be neither current
nor selected for execution. The worker callback returning is therefore
insufficient to free the task stack or AXF. A failed delete retains ownership.
The exit barrier runs before any file, managed block, display ticket or image
is released. It requests cooperative stop, releases foreground-held mutex
recursion, and returns BUSY until every original task is retired. It never
forcibly terminates a running application callback. A callback that refuses to
finish can keep the invocation resident indefinitely.

The scope grows by 20 bytes only in this experimental configuration. Each
worker separately requests its declared stack plus a small Runtime descriptor,
the original 156-byte control block and alignment. Its minimum stack is 4096
bytes; the application's declared foreground stack is unchanged. Mutex creation
and destruction are forbidden while worker handles remain, making the mutex
list immutable during callback execution. Tokens are invocation-owned and use
the existing session's monotonic sequence. Native mutexes serialize user data;
they do not make existing C library state reentrant.

The original-to-C worker gate runs in ARM state. It saves the original `r4`
and return address, keeps the saved stack pointer in `r4`, aligns SP down to
eight bytes, and calls the ordinary C worker body. On return it restores the
exact incoming SP, `r4`, and ARM/Thumb return state. It consumes at most twelve
bytes of the existing declared stack and changes no original control block,
stack allocation, priority or scheduler state. The body remains responsible
for mutex release and publishing its result; native retirement is still a
separate requirement.

The dynamic-newlib ARM fixture now starts every worker with either zero or
four modulo eight and independently exercises both return instruction states.
It checks aligned C entry plus exact original SP and `r4`–`r11` restoration,
while executing real `%lld`/double `snprintf`, conversions, isolated `mprec`
OOM, interleaved jobs and BUSY retirement. The old frozen fixture binary fails
its `snprintf` check with four-byte entry alignment; the gate passes all four
alignment/retirement combinations. This fixture uses a synthetic scheduler.
The separate original-OS model gate subsequently passed on exact Core
`0x30123`: two unchanged AXF invocations, sixteen original tasks and 256 correct
64-bit integer/double formatting calls, followed by complete resource release,
original HID and normal SAVE/OFF. An independent wire replay verifies the
incoming four-byte alignment, aligned C entry and exact return-stack restoration.
See [the exact C-worker evidence](c-workers-original-evidence.md); this is not
physical Rev 17818 acceptance.

Host ASan/UBSan tests model a callback that has returned but remains inside the
original scheduler transition. They verify retention of all resources across
that interval, execute-pointer retention, delete failure, foreground guards,
recursive-lock cleanup, finite join retry, foreign handles, and allocation,
create and resume failures. `sdk/examples/threads` builds an independent AXF
that runs two original workers plus foreground arithmetic under one mutex;
success returns 192 after both joins. Running that exact probe repeatedly in
the original system, observing every task and allocation retirement, is a
required promotion gate. No original-OS or hardware acceptance is implied by
the host or ARM boundary fixtures.

## Explicit task contexts and retirement before library finalization

An ID 6 query for version 2 returns `ax_threads_context_api`, a separate
44-byte ARM table. Version 1 queries still return the original 36-byte table.
The common prefix retains every existing operation. This does not change the
ordinary foreground-only allocator or file/UI permissions.

`current_argument` checks the actual current original task while holding the
existing original enter/leave guard. Foreground calls return a null argument.
Worker calls return their borrowed creation argument only when the recorded
entry equals the caller's expected wrapper. A stranger or a different wrapper
gets `AX_E_HANDLE` without changing the output. No new scheduler hook, task
field, scope field or shared fallback context is introduced. An SDK can use
this operation to locate an explicitly owned C-library context; failure must
not silently select the foreground's context.

`retire_workers` closes creation and requests cooperative stop before waiting.
It releases foreground-held mutex recursion, then uses the same native
retirement, execute-pointer and destroy checks as ordinary join. Its finite
sleep-tick budget covers the entire operation, not each worker separately.
BUSY leaves unfinished native owners pinned. On success the application still
owns its data and mutexes, so a library can reclaim worker contexts and execute
finalizers while its recursive lock remains usable. Only afterward should it
destroy that lock and release its backing arena. A refusing worker still
prevents retirement; no forced termination or unsafe finalization is added.

The host provider contract exercises wrapper mismatch, stranger lookup,
foreground lookup, a returned-but-not-retired worker, total wait exhaustion,
retained application allocation and a mutex used successfully after retirement.
The paired ARM loader/Shell contract and service discovery tests remain
separate from original-OS acceptance. The first exact Core build with this
addition, version `0x30122`, requests 74,783 bytes: 74,384 initialized bytes,
328 BSS bytes, a 64-byte header and seven alignment bytes. This is 208 bytes
more than `0x30121`, still 19 computed 4-KiB pages with 3,041 bytes of margin.
Neither that arithmetic nor the host contract is a new physical-pool sample.
