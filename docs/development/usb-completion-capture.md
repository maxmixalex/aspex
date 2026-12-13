# Original USB completion capture

The Rev19148 MSC adapter now checks the actual completed byte count and the
controller error state before accepting a transfer. The original asynchronous
completion flag alone cannot establish either property: the original callback
sets it for short transfers and DMA errors too. A failed OUT transfer must never
publish an incomplete buffer to the exchange volume or to a recovery capsule.

This change belongs to the optional maintenance module. It does not add USB
code to the application-time resident Core. It is internal to the existing MSC
adapter and does not change the public SDK ABI.

## Capturing the original completion

The adapter validates the existing original MSC endpoint assignments, the
callback slot and the empty request queue before publishing its wrapper. Its
own four-word completion record contains the asynchronous flag mode, original
MSC context, a monotonic session generation and its own completion-flag address.
It does not borrow the original shared completion factory or flag.

The original dispatcher's fifth callback argument carries that record. The
assembly entry preserves the caller's ARM/Thumb return state, original stack
and fifth argument, and aligns SP before calling C. It uses the original
completion caller's stack rather than the live private SCSI command stack.
The callback performs no allocation, file access or waiting.

Before calling the original MSC completion callback, the wrapper checks:

- The active endpoint, direction, physical DMA address and exact owned record.
- The record generation, original context and owned flag address.
- The requested count, reported actual count and dTD residual count.
- The original software request's pool membership, length, record, physical
  pointer, state and absence of a chained request.
- The controller's active and error bits before the original tail clears them.

Only a full, error-free transfer can succeed. The software pool contains 48
records of 20 bytes. A bounded lookup checks record identity without introducing
an implicit division runtime into the resident callback. Controller page-pointer
writeback is not assumed to preserve the originally submitted dTD page words;
the software request and callback physical address bind the DMA buffer instead.

A foreign or damaged completion record is not forwarded to the original
callback, which could otherwise dereference an unrelated flag or semaphore.
It poisons the owned session and wakes only its own failed wait. After any DMA
failure, subsequent commands cannot reuse or overwrite the pending DMA buffer.

## Completion and retirement are separate boundaries

The waiting MSC task requires the callback to return and the original request
queue to retire. An early flag cannot satisfy either requirement. It sleeps an
original tick while waiting, retaining the existing cancellation and physical
VBUS checks. Mere priority relinquishment would not allow the lower-priority
foreground to request cancellation.

A successful wait restores only its own exact callback slot. On failure, the
wrapper, completion record, private stack and DMA allocation remain owned until
the original shutdown and task deletion finish. Stop additionally checks that
the owned request queue and hardware endpoint-active bit are clear, including
when the original initialized byte is already zero. An unknown callback slot is
never overwritten. An interrupted stop retains the HID restart obligation for
the subsequent retry. The maintenance unload gate includes outstanding callback
depth, publication and armed ownership.

## Evidence and limits

The public ARM adapter checker executes the new assembly entry and C implementation
in 46 test groups. It preserves the previous allocation, physical-contiguity,
cache, BOT, monitor, quiet-lease and shutdown assertions. Additional cases cover
both stack alignments and ARM/Thumb returns, short/zero/error completions,
foreign identities, repeated or late callbacks, callback preemption, request-tail
delays, foreign queue/slot ownership and pending endpoint shutdown retries.
Original service bodies in this checker remain explicit test substitutes.

A separate private instruction check executes the unchanged original completion
dispatcher, MSC callbacks and request-retirement chain together with the linked
production wrapper. Its 160 cases cross IN3/OUT4, 512/4096 requested bytes, four
residual counts, five error-bit combinations and the first/last request-pool
slots. Each case verifies the original callback receives the expected actual
count, the original tail clears errors and frees the request, and the adapter
still rejects short/error completion after those original fields are cleared.
It also checks retained callback ownership through the synthetic shutdown
boundary. Allocation, initialization, shutdown and short IRQ primitives in this
check are substitutes; controller requests are synthetic. This is instruction
evidence, not an original-OS session or physical USB test.

The corresponding private contract digest is
`82d91e132dcfa534aed140584382a550f15d6c1f0fdc6d29beed438ccbdc1b77`.
Original firmware bytes remain outside this repository. The independently linked
adapter code digest is
`4037febc0df4e594a78e1b61061ec893bcb6ab383677395bb4edfb5801f10369`.

The earlier complete Core25 archive run predates this wrapper. The combined
Core28 original-OS USB/quiet-exit/archive lifecycle, whole maintenance-module
retirement and physical-device behavior require their own exact-build evidence;
these instruction contracts do not replace those gates.
