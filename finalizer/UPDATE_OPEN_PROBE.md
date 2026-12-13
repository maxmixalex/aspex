# Original existing-file update-open probe

The separate `existing-update-open-probe-fence-v6` candidate is model-only.
It uses the same early fence and guarded 20 KiB arena, including a 16 KiB
private stack. It enumerates the raw root twice and calls the original
`open(SFN, "r+")` and `close` once per selected file per pass. It never calls
a file-content read, write, truncate, remove, repair-open or manager restore.
F5 remains the separate complete-content capture candidate and verifier.

Build with `python -m finalizer.build --open-existing-update --output NEW`.
Use `finalizer.image` to produce a separately pinned SB and observation
binding. `finalizer.observe --observe-raw-directory --observe-file-identity`
requires the correct original I/O bindings automatically for this stage.
An exact three-replica updater receipt and an independent cold model copy
are mandatory. The raw source checkpoint must remain unchanged. The normal
F6 key can release the arena only after all known synchronous owners have
closed, then park on the recorded entry stack. This is not normal OFF or
an uninstall completion.

The original r+ path is not assumed to be media-neutral. It bypasses the
original `w`/`w+` truncate branch, but its close path enters the original
cache-flush routine and may invoke a logical-drive flush. The passive
observer records original file/directory writes, logical sector-write
entries and actual vtable dispatch, flush calls, FS/NAND mutex entries and
returns, and Data/Prefetch fault registers during the fenced interval.
Every instruction point has an exact original-source fingerprint in the
SB observation binding. It does not infer zero write calls from equal final
NAND hashes, nor global exclusion from a recursive FS mutex.

The derived F6 event journal uses lossless references to the immediately
preceding stopped-register snapshot. An adjacent unowned-call classification
may share its following single-step record. Expansion restores every event,
field, wire sequence and ordering before the independent RSP audit runs; stale,
forward, ambiguous and nested references are rejected. The raw RSP journal,
500,000-record bound and 128 MiB uncompressed event bound are unchanged. A
malformed QMP quit reply is retained as a shutdown error while the host still
terminates and joins its owned model process. Neither encoding nor cleanup
turns an incomplete observation into a successful guest result.

The update-open raw-slot copy has already advanced the temporary directory
handle when it returns. Its r0/r1 token identifies the copied slot. A later
original `seek(-32)` precedes the constructor, whose saved directory token,
first cluster, initial offset, length and final mode 3 must independently
match the selected raw SFN. Close observes all 32 slot bytes while the
original cache pin and FS mutex are still owned, then requires the actual
equal-length branch to take the original no-length-update successor. Raw
timestamps and other metadata are retained separately from identity fields;
the complete two raw directory streams must also remain stable.

A negative r+ open can follow an internal allocation whose descriptor was
not returned. The guest retains an unknown owner and its arena; it never
invents a descriptor to close. A failed close retains the returned descriptor
and arena. Host evidence also keeps pending owners on missing returns or
identity failures. No diagnostic result enables the v2 journal adapter.

Before release the host reads all 16 KiB of stack minus its separately
checked four-byte canary. The retained bytes and their A5 overwrite depth
provide actual input-specific stack evidence. They do not prove a bound for
a later transaction module, its indirect callbacks, or another input.

`python -m finalizer.verify_update_io --run RUN --candidate-dir IMAGE --out NEW`
independently replays the complete raw RSP journal. It checks source bytes,
registers, frames, raw slots, constructor/close identities, mutex snapshots,
actual fault-register numbers from target XML, sector dispatch, equal-length
steps, whole-stack readback and final release. It imports no live evidence
accumulator. This closes only the existing-file open/close contract; a fully
resident transaction module, global writer exclusion, durable v2 commit,
reversible object removal and a pure-stock cold boot remain separate gates.

The extended F6 observation binding adds both original exception families'
entry, first/nested SPSR, first/nested return and scheduler-defer points.
It retains exact `DFAR`, `DFSR` and `IFSR` replies and associates frames using
the observed thread, abort SP and adjusted LR. A step to `0xffff000c` is a
PrefetchAbort re-entry; `0xffff0010` is a separate DataAbort re-entry. Neither
is treated as an automatic guest-failure verdict.

One source-bound prefetch instruction, `0x1022a4`, was actually seen while
its thread held FS and did not hold NAND in the incomplete first F6 run.
The new binding requires its natural fault, fixed pager request, each actual
sector return and balanced NAND-wrapper frame, complete exact physical-page
readback, original pool unlock and natural return to that same instruction
with its FS owner retained. This is a new observation; the old incomplete
trace is never backfilled. The added guest bytes remain identical. Success
for this exact page and lock state does not establish arbitrary paging under
locks, or safe acquisition of an outer NAND lock around paged FS services.

At entry and before the actual raw-release call, the observer snapshots the
original created-task ring from its separately pinned head and count. It
retains every complete 156-byte TCB and checks magic, bounded extent, exact
count, forward/back links, return to the head and unchanged head/count. The
current and execute pointers are separate fields. Source fingerprints cover
the original constructor and delete paths. The independent verifier rebuilds
both rings from raw replies. Created tasks do not enumerate interrupts or
deferred callbacks and do not by themselves prove writer exclusion.
