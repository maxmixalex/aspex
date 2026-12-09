# Fixed finalizer capsule input

`finalizer/transaction/capsule_channel.c` is an isolated RAM protocol for one
resource capsule within a fixed 4096-byte capacity and one 512-byte ACK. The
actual capsule contains the explicitly selected 1–12 actions (`256 + count *
320`). J0, hello, ACK and the capsule header must agree on the actual size and
action count. An absent resource does not require a fabricated twelfth action.
It contains
no filesystem or USB-hardware callback and cannot publish a journal, install
code, create a file, expose NAND, mount FAT or perform repair. The eventual
physical adapter reuses the original BOT ownership lifecycle, not a loader.

| Logical sector | Bytes | Direction and meaning |
|---|---:|---|
| 0 | 512 | Read-only `AXFHEL01`: exact boot nonce, actual J0 SHA and bindings |
| 1 | 512 | Read-only actual independently inspected DATA_VERIFIED J0 |
| 2 | 512 | Exactly one `AXFACK01` write |
| 3–10 | At most 4096 | Capsule writes in strictly ascending, non-overlapping sector order |

Capacity is exactly eleven sectors. The ACK is a standalone one-sector write;
the capsule arrives in its exact number of consecutive whole sectors, rounded
up from the actual byte size. All bytes after the capsule through the end of the
capacity must be zero. Its SHA-256 covers only actual capsule bytes, excluding
sector padding; a hash of padded bytes is rejected. Unused trailing sectors
remain readable as zero and cannot be written. Eleven actions use 3776 bytes
and eight sectors; one action uses 576 bytes and two sectors. The accepted RAM
view includes the actual capsule byte count. No duplicate, retry
overwrite or out-of-order write is accepted on the same channel. A failed
attempt retains its owner and requires a new independently boot-bound channel,
after the prior physical owner has been detached. Short input poisons the
channel even when omitted bytes would have been zero and the payload hash could
otherwise match. The interface takes both expected and actual completion byte
counts; the DMA adapter must supply independently established actual length and
success, not infer them from the CBW or completion flag.

The ACK layout is fixed: eight-byte magic, format/size/capsule size/sector count,
J0 generation and boot sequence, nonce at offset 32, exact J0 SHA at 48,
capsule SHA at 80, transaction at 112, then ten 32-byte bindings at 128:
plan, native capture, backup receipt, complete F image, original image,
terminal retained inventory, startup witness, original confirmation digest,
active identity and semantic header. Bytes 448–507 are zero and the final word
is the CRC32 of bytes 0–507. All integers are little endian. There is no mutable
authorization flag. The full F-image binding keeps its existing complete-image
meaning; no AXRT-only substitution or SB/capsule hash self-reference is allowed.

Receiving the complete input is insufficient. The capsule SHA, exact header and
all action identities/continuity/terminal inventory are checked against a pure
prospective READY record. This does not encode or publish J1. A sync after the
last payload write, explicit eject and actual physical detach are required.
Only then may a separate foreground verifier confirm the external durable
backup/ACK, unchanged J0, current inventory and fresh boot, returning an immutable
RAM view. Unconfirmed ACK or bytes changed during confirmation leave the view
unavailable. Nested requests during confirmation return busy without altering
the outer owner or invoking another confirmation. The real v2 journal must still publish READY intent
before an original-filesystem capsule is created, synced and independently
reopened. Source mutation requires the subsequent physical transaction adapter.

The host tests compile this protocol and the real C capsule/record validators
under ASan/UBSan. They reject old/mismatched nonce and bindings, recomputed-CRC
changes, wrong sizes/LBAs/order, repeated sectors, short data with a zero tail,
nonzero padding, absent/extra action counts, padded-length hashes, incomplete
sync/eject/detach, bad payload hashes, invalid action chains,
unconfirmed ACK and confirmation-time mutation. They do not establish USB,
original filesystem, original DMA or a physical device result.

The existing USB layer's early prerequisites are observed separately with
`python -m finalizer.observe --usb-admission-only ...`. This mode uses the exact
already installed read-only F candidate, verifies its normal source binding,
and reads the original platform/lifecycle bytes, all 38 SCSI callback words,
the complete 44-byte monitor timer, MSC task readiness word, worker count/queue
pointer and MSC state prefix twice while stopped at the first F instruction.
It also records the bounded queue, task and registration state described in
[Early USB environment](early-usb-environment.md). Every region is a fixed RAM
range; captured pointers are not followed or executed.
An explicit host stop escapes before `Panel.boot` can
continue. No F allocation, USB initialization or foreground key is performed.
A match is only a prerequisite: it does not prove the worker queue object's
created-list membership, controller initialization, DMA length, callback publication/detach or
global writer exclusion. Diagnostic capture is neither park nor normal OFF.

The original timer has a name pointer at +4, remaining ticks at +8, period at
+12, callback/input at +16/+20, active next/previous links at +24/+28,
an active-list head pointer at +32 and created-list next/previous links at
+36/+40. The +8 value is a tick count, not an owner pointer. The admission
report names these fields and records the complete object; it does not verify
created-list membership, the timer wheel or callback retirement from the object
alone. A nonzero +32 field proves only that the pointer is present in this
snapshot: the original timer dispatcher can temporarily point it to a list
head on the timer thread's stack while a callback runs. Pausing can clear this
field before that callback returns. A zero +32 value alone therefore does not
prove that an already started callback has retired. Frozen observations retain
their original field names; new observations use `active_list_head_pointer`.

The first frozen model observation on 2026-12-09 used the earlier 36-byte
capture. All nine captured timer words were zero and the prerequisite gate
rejected before the first F instruction executed. That raw run remains
unchanged: it did not read the last two created-list words, execute a USB
service or establish the complete timer lifecycle. Its old `owner` check label
was inaccurate and must not be used as an ownership claim. New observations
require 44 bytes and use the corrected field names.

The MSC task waits for the word at `0x193a8` before invoking its platform
callbacks. New observations capture that word directly and require the value
one written by the original boot sequence. Reaching the foreground/F entry
does not replace this read: the original media-sequence error path can still
proceed to foreground creation before that setter runs. Conversely, a value
one alone cannot establish successful current media initialization; a previous
value could survive an earlier failure. The report therefore keeps
`media_initialization_success_proven` false. The first frozen run did not
capture this word and must not be assigned a readiness value retrospectively.

The original timer constructor can leave a timer inactive, but activating the
original OTG callback early is a separate problem: connection transitions can
reach objects normally constructed after the F fence. Creating it active and
then pausing it leaves a callback window. Neither that sequence nor moving F
past object restoration is an accepted early initialization path.

The physical adapter is not linked yet. It must retain its 16 KiB SCSI callback
stack, DMA allocation, 38-word callback binding and six-word quiet owner in the
same fixed resident F allocation. The already tested later Core/maintenance
lifecycle cannot substitute for a new early F observation. Original rollback
and terminal control/capsule deletion, mixed F/O three-drive recovery and pure
stock cold Apps/Program/Note/objects/HID/SAVE/OFF remain separate acceptance gates.

The core-only ARM builder retains all eight channel entry points, so linked code
and relocation accounting include the RAM protocol. Its zeroed channel context
must still be allocated by the resident owner; it is not included in that
artifact's BSS. Neither USB adapter code nor its DMA/stack allocations are linked
by this measurement.
