# Stopped phase budgets and owner lifetimes

The reproducible offline entry points are
[`tools/summarize_memory_phases.py`](../../tools/summarize_memory_phases.py) and
[`tools/plan_memory_phases.py`](../../tools/plan_memory_phases.py). They do not
start a model or alter guest state. Private raw observations and generated
reports remain outside this repository.

The original three-image reduction is recorded in
[the Core30124 maintenance-module evidence](maintenance-module-evidence.md).
It measures fifteen Core pages, four fewer than Core30123, while the USB
coexistence phase needs one additional page. Its application-entry baseline
difference is kept separate from the Core saving. The subsequent
[Core30125 loader comparison](module-load-performance.md) records the completed
read-batching optimization and its original-model measurements; the slower
Core30124 loading figures are the preserved comparison baseline.

Core30124 的三映像记录用于核对减少的实际锁页；后续装载优化及原厂模型对照见
[Core30125 装载性能记录](module-load-performance.zh-CN.md)。不要把旧版本的
装载开销当作当前实现，也不要把后续版本的结果反填到旧运行证据中。

```sh
python tools/summarize_memory_phases.py \
  --run /private/activation-run \
  --run /private/upgrade-run \
  --run /private/natural-pager-run \
  --out /private/phase-budget.json
python tools/plan_memory_phases.py \
  --build-dir /private/core30121-build \
  --out /private/phase-plan.json
```

The summary verifies completed gzip journal counts, exact uncompressed lengths
and SHA256 digests. It streams each journal once, with limits of 64 MiB per
journal, 2 MiB per record and 200,000 records. It replays every full checkpoint
through `emulator.memory_snapshot.capture`, checks each captured extent hash,
then independently checks both page bitmaps against their descriptor counts.
Older pool-only checkpoints remain pool-only; they acquire no invented pager
state. This is a journal/snapshot audit, not another execution or an independent
replay of every RSP packet. Normal OFF remains a separately checked save-profile
contract; the summary labels its completion claim as coming from the run report.

The counters describe different things:

| Quantity | Meaning and limit |
| --- | --- |
| Physical primary free pages | Clear bits in class 0's allocation bitmap at the stopped checkpoint |
| Physical not-locked pages | Pages outside class 0's lock bitmap; includes allocated cached pages |
| Allocated unlocked pages | Intersection of allocated and not locked; no promise that reclaim succeeds |
| Fixed-image cache candidates | Allocated unlocked pages with the observed completed state, a fixed-HVMI VA and consistent sector arithmetic; still not guaranteed reclaim |
| Class 2 / class 4 free runs | Contiguous virtual-address availability from each class's primary bitmap; not additional physical RAM |
| Stock requested bytes | Successful returned ownership through the observed Bootstrap/Core allocator wrappers; original OS allocations outside these wrappers are absent |
| API payload bytes | Scope-owned SDK requests, nested inside stock backing requests; do not add the two layers |
| Evaluator reported peak | The CAS implementation's own accounting; not the SDK or original allocator's request peak |
| Paged logical bytes | Logical object-store capacity; cache, metadata, backend files and original services have separate costs |

Small allocations can share original heap pages. The tool never rounds every
small block separately and calls their sum physical residency. Failed requests
acquire no ownership; failed API frees retain ownership. Original raw release is
void, so a returned register value is not interpreted as a status. Reuse of an
address starts a new generation only after the previous observed release.
Unmatched releases and owners still live at the end are reported explicitly.

## Existing original-model observations

The complete `cas-activation-run-r3` used Core 30119 AXRT
`ae7cc418a360b19410371696d343d0225613997967df392b58412fa4f8e8b5e7`
with SB
`c0746041067d809a6c9c3745c448adf0c63b59662501092da3f041988e3a958f`.
The original model executed one CAS evaluation, `1/3+1/6`, returning `1/2`,
followed by application cleanup, Shell restoration, Core release and normal
OFF. These samples are not a complete workload-capacity test.

| Stopped checkpoint | Physical free | Not locked | Locked | Class 2 free / largest run | Class 4 free / largest run |
| --- | ---: | ---: | ---: | ---: | ---: |
| Shell before the USB/application work | 0 | 32 | 43 | 32 / 30 | 63 / 63 |
| First CAS UI entry | 0 | 21 | 54 | 21 / 18 | 63 / 63 |
| First CAS UI return, before unloading UI | 0 | 21 | 54 | 21 / 18 | 63 / 63 |
| CAS engine entry | 0 | 11 | 64 | 11 / 8 | 63 / 63 |
| CAS engine return, before unloading engine | 2 | 11 | 64 | 11 / 8 | 63 / 63 |
| Second CAS UI entry | 7 | 21 | 54 | 21 / 18 | 63 / 63 |
| Result UI with notebook record available | 0 | 19 | 56 | 19 / 18 | 63 / 63 |
| Application returned, supervisor allocation still owned | 0 | 33 | 42 | 33 / 32 | 63 / 63 |
| Shell restored after CAS release | 0 | 33 | 42 | 33 / 30 | 63 / 63 |

The engine-entry snapshot contains eleven allocated unlocked fixed-image cache
candidates and no immediately free physical pages. The virtual ranges do not
turn those candidates into a writable heap quota. The engine return has nine
such candidates plus two free pages: total not-locked remains eleven.

The historical event `cas_supervisor_retired` retires observation watches at
`finish_image` entry. Its memory capture is **before image release**. The
summary corrects that phase label. The completed `finish_image` call separately
proves the 39,951-byte supervisor request was released; no physical checkpoint
was taken at its return in this run. Likewise, a command label containing
`home` is not evidence of the actual Home UI object or view.

Actual owner requests are also available, without converting them into a
second set of physical-page measurements:

| Owner or interval | Observed requested bytes |
| --- | ---: |
| Core 30119 Bootstrap allocation | 89,943 |
| Temporary Shell allocation | 38,623 |
| CAS AXF supervisor, including its 16 KiB stack and loader allowance | 39,951 |
| CAS UI module API payload / stock backing | 53,959 / 53,975 |
| CAS engine module API payload / stock backing | 96,831 / 96,847 |
| Extra engine API payload peak during `1/3+1/6` | 7,215 |
| Extra engine stock backing peak during that calculation | 7,263 |
| CAS evaluator's reported peak | 6,015 |
| Peak observed stock requests across the activation run | 235,221 |
| Peak observed API payloads, including engine module | 104,046 |
| Peak observed stock requests during USB start/stop | 162,387 |

The calculation's three temporary API allocations are 3,247, 1,984 and 1,984
bytes; their stock requests add sixteen bytes each. All three are released
before engine return. Across the complete run, all 24 observed API allocations
are released. The stock ledger ends with one 420-byte initial Bootstrap
allocation whose owner was not retired by these Core/application calls. It is
reported as remaining observed ownership, not silently removed or classified
as a whole-system leak.

The result notebook reports 78,336 logical bytes, 512 bytes of cache and 792
bytes of library metadata, for 1,304 allocated library bytes. One 512-byte page
write and no I/O errors were observed. The second UI phase's API increment is
exactly 1,304 bytes, while its stock-request increment peaks at 3,880 bytes
including observed file/backend work. The UI phase returns with only its module
payload owned; the notebook/cache/file owners do not survive into the engine.

The preceding `cas-upgrade-run-r3` executed the older Core selected from the
source bank, then installed the newer package. Its observed stock peak was
165,107 bytes and its API peak 8,129 bytes. It has no full physical checkpoints
for USB or CAS. The summary preserves that run's own identity and leaves those
physical phases unobserved; it does not assign 30119 or 30121 state to the older
upgrade session.

The separate `natural-pager-run-r1` establishes the original fixed-HVMI fill
described in [memory-paging-research.md](memory-paging-research.md). Its later
original-UI capture has two physical free pages, 67 not-locked pages and eight
locked pages. No active Core allocation was established by that run, and its
historical Home labels were corrected after reviewing the identical images.
These boot counts must not be substituted for an application's baseline.

## Core30121 capture plan and capacity acceptance

The plan generator accepts only the reviewed 30121 AXRT and both exact paired
ELF hashes. It emits symbol offsets, instruction-state bits, first-eight-byte
fingerprints and independently checked parameter contracts. A newly built LTO
clone requires another ABI review; its name is not enough. The module descriptor
is twenty bytes, with validated `image_bytes` at offset sixteen. Its observed
allocation includes BSS/alignment; its permitted migration callback range does
not. `axl_invoke` and `finish_image` retain their reviewed real signatures.

Required checkpoints cover original UI identity, Core load, Shell load/render
and unload, app admission, CAS UI/evaluator/paged backing, completed image
release, Shell restoration, USB ownership transitions and Core release. The
original UI needs a verified object/vtable plus coherent frame, not a key name.
USB captures distinguish live callbacks, BUSY/quiet lease, confirmed original
detach and stack release. Cold-archive USB and Shell USB are different runs or
intervals. The cap is 64 bounded captures, with at most four new-request-peak
captures and one first-failure capture per phase. Unobserved physical extrema
remain unknown.

Existing `phase_memory_entry`/`phase_memory_return` call fields are supported.
An additional checkpoint uses an event with `kind: "memory_phase"`, the usual
`wire_seq`, and `memory` containing the existing phase object: `phase`,
`wire_seq_before`, `wire_seq_after`, `snapshot`, optional `scope`, and optional
`expected_module_owned_bytes`. This reuses the stopped read-only adapter;
no new guest API, allocator probe or fault injection is needed.

CAS's 32/48 KiB selection is an evaluator ceiling, not a reservation or an
already verified increase in available memory. In the measured 30119 engine
entry, eleven pages were not locked. Core30121's three-page static reduction
does not prove that an identical run gains exactly three usable pages: original
objects, cache pressure, virtual fragmentation, block headers and auxiliary
math modules also matter. The original allocator rolls back when its required
five-page reserve is crossed. The separately observed storage-service need
also exceeds that reserve alone; it is not a general guarantee for all service
calls. A 48 KiB fixture with a roughly 42.7 KiB evaluator peak can therefore
still fail in the actual original environment.

Accept the larger selection only with a same-expression comparison in the
exact 30121 run: record 32 KiB exhaustion, the 48 KiB result or actual original
allocation refusal, actual API/stock request peaks, and a bounded checkpoint at
the first failure. Include math-module loading and ordinary file reads while
the evaluator is live. For both success and failure, require zero transient
owners at engine return, module erasure/release, UI reload, a subsequent simple
calculation, session save, Shell restoration and normal OFF. A clean memory
error is a supported result; a capacity claim requires the intended workload
to complete. Do not lower stack reservations, change page locks or derive an
admission quota from the not-locked counter to make that claim pass.

## Exact 30121 baseline and real release-return samples

The completed 25-command `aspex31-cas-activation30121-run-r1` uses the exact
`5ca7abd4…` Core and CAS r8. All journal hashes and bounded pool/pager reads
were replayed offline. The workload is again `1/3+1/6`, with a 32 KiB evaluator
ceiling and reported evaluator peak 6,015 bytes. This is an original source-model
run, not physical-device acceptance and not evidence for the 48 KiB workload.

| Stopped boundary | Physical free | Not locked | Locked | Class 2 virtual free / largest run | Class 4 virtual free / largest run |
|---|---:|---:|---:|---:|---:|
| Core loaded, before Shell | 0 | 48 | 27 | 48 / 45 | 63 / 63 |
| First Shell load returned | 0 | 34 | 41 | 34 / 31 | 63 / 63 |
| Shell unload returned | 16 | 48 | 27 | 48 / 45 | 63 / 63 |
| Application image loaded, before invoke | 0 | 38 | 37 | 38 / 18 | 63 / 63 |
| First CAS UI entry | 0 | 24 | 51 | 24 / 17 | 63 / 63 |
| CAS engine entry | 0 | 12 | 63 | 36 / 18 | 39 / 39 |
| First sampled engine allocation high | 0 | 11 | 64 | 35 / 18 | 39 / 39 |
| CAS engine returned | 2 | 12 | 63 | 36 / 18 | 39 / 39 |
| Invocation scope cleanup returned | 0 | 36 | 39 | 36 / 18 | 63 / 63 |
| Application image release returned | 10 | 46 | 29 | 46 / 43 | 63 / 63 |
| Launch returned after restoration | 10 | 46 | 29 | 46 / 43 | 63 / 63 |
| Core allocation release returned | 19 | 67 | 8 | 67 / 65 | 63 / 63 |

The engine allocation at `0x81010` uses the original extra virtual region.
Its 24 virtual pages still consume the same 75-page physical pool. The earlier
30119 baseline entered its engine with zero free, 11 not locked and 64 locked
physical pages; 30121 has only one more not-locked page at this particular
boundary. Original display/cache state and the changed virtual allocation
placement must not be replaced by a three-page arithmetic assumption.

The Core owner requests 74,575 bytes; Shell requests 55,111; the CAS supervisor
40,239; UI payload 54,831; engine payload 96,831. The engine's temporary peak
remains 7,215 API bytes and 7,263 stock-request bytes. Whole-run observed stock
requests peak at 220,126 bytes, compared with 235,221 in the 30119 baseline.
This 15,095-byte difference includes changed CAS supervisor/UI code and is not
solely a Core saving. API payloads peak at 104,046 bytes in both runs. All 25
observed API allocations are freed, and 374 observed stock allocations have
373 matched releases; the remaining 420-byte owner is the recorded Bootstrap
allocation. No other original-OS owners are inferred from that ledger.

The new observer captures a return before its base observer records the
completed call. Therefore a physical release can be sampled before the
journal's `call.return.wire_seq`. The summarizer validates the sample's exact
PC/SP/call identity and captured-read extent against the completed record, then
uses that same return's later journal sequence for ownership accounting. It
retains the original physical snapshot sequence, checks that no unrelated
ownership event intervened, and never edits the raw log. At Core release this
correctly reports 420 observed request bytes remaining, rather than retaining
the already-freed 74,575-byte Core just because its completion record follows
observer-only reads.

## Same-expression 32/48 KiB exhaustion, Core30121

The completed 55-command `aspex31-cas-capacity30121-run-r2` used the same exact
30121 Core and compared `mod(2^100000,97)` in one CAS session. **Both evaluator
ceilings encountered original allocation exhaustion.** The 48 KiB selection
did not complete the expression and is not a demonstrated capacity increase.
Both evaluations returned status 2, reported 14,044 peak evaluator bytes and
17,636 work polls, and returned with zero live evaluator bytes. Each was
followed by a successful `a+1 = 8`, preserving the previous variable value.

| Exact boundary | 32 KiB selection | 48 KiB selection |
|---|---:|---:|
| Evaluator call | 3397 | 5407 |
| First failed API call / request | 3708 / 8,263 B | 5717 / 8,263 B |
| Nested stock call / request / result | 3709 / 8,279 B / NULL | 5718 / 8,279 B / NULL |
| Physical free / not locked / locked | 2 / 6 / 69 | 2 / 6 / 69 |
| Allocated unlocked / fixed-image candidates | 4 / 4 | 4 / 4 |
| Class 2 virtual free / largest run | 27 / 15 | 24 / 9 |
| Class 4 virtual free / largest run | 39 / 38 | 39 / 36 |
| Live API payload in engine scope at failure | 112,588 B | 112,588 B |
| Temporary stock requests still live inside engine | 15,837 B | 15,837 B |

The five temporary stock owners at either failure requested 3,263, 2,000,
2,000, 4,183 and 4,391 bytes. Their API payload total is 15,757 bytes; adding
the 96,831-byte engine module gives the measured 112,588-byte scope total.
These payload/stock layers and the evaluator's own 14,044-byte counter describe
different ownership overheads and must not be added together.

The 8,279-byte request exceeds two 4 KiB pages, while the captured physical
not-locked count is only one above the researched five-page reserve. This is
consistent with reserve-limited refusal; the captured virtual runs are large
enough for three pages. The journal observes the checked adapter's NULL return,
not every internal original allocator branch or its raw status code, so it
does not prove a specific internal failure branch. It also does not assign
physical pages to individual small blocks: original slab packing and retained
pages require their own evidence. Raising an evaluator quota cannot create
physical pages, and rounding each live request up to a page would be misleading.

Whole-run tracked stock requests peak at 228,700 bytes. The 69 successful API
allocations all have matching releases; 570 stock allocations have 569 matching
releases, with the recorded 420-byte Bootstrap owner remaining. At the failed
32 KiB return the pool is 8 free / 12 not locked / 63 locked; the 48 KiB return
is 7 / 12 / 63, with all
temporary API owners gone. Final Core release is 19 / 67 / 8 and removes the
74,575-byte Core request. USB has no physical checkpoint in this run. Normal
OFF is reported by the completed run; full wire/save-profile acceptance remains
a separate audit.

The summarizer now emits `sampled_allocation_failures`. It binds a checkpoint
to the exact failed stock return, then finds the enclosing API call using both
sequence containment and original thread identity. It attaches the enclosing
evaluator's actual configured ceiling and returned result, current owner ledger
and decoded pool state. Different-thread, non-nested or ambiguous calls cannot
silently become a causal allocation pair. Missing physical samples, internal
allocator statuses and per-block page assignments remain explicitly unknown.

The subsequent 56-command Home r6 run independently balances all 795 tracked
stock allocations and releases. Its three observed Core release returns each
have 19 free / 67 not-locked / 8 locked physical pages and zero remaining
tracked request bytes. Its ordinary Shell returns retain no module allocation.
This is a release-boundary audit; command labels alone are still insufficient
to identify the original Home view or establish physical-device acceptance.

## Generic big-integer revision on the same Core30121

The completed 60-command `aspex31-cas-bigint30121-run-r1` keeps the exact
`5ca7abd4…` Core and baseline healthy seed, installs CAS r13 through ordinary
USB and repeats the same expression at both ceilings. Both still receive
original allocator NULL and return evaluation status 2. Each preserves the
variable snapshot and subsequently evaluates `a+1 = 8`. The later ordinary
calculation and explicit product Home confirmation complete separately.

| First-failure evidence | Earlier r8, 32 / 48 KiB | Generic big-integer r13, 32 / 48 KiB |
|---|---|---|
| Failed API request | 8,263 B / 8,263 B | 12,567 B / 12,567 B |
| Nested original request | 8,279 B / 8,279 B | 12,583 B / 12,583 B |
| Physical free / not locked / locked | 2 / 6 / 69, both | 3 / 8 / 67, both |
| Allocated unlocked / fixed-image candidates | 4 / 4, both | 5 / 5, both |
| Class 2 virtual free / largest run | 27 / 15; 24 / 9 | 32 / 15, both |
| Live temporary stock request bytes | 15,837 B, five blocks | 13,598 B, four blocks |
| Live API payload, including engine | 112,588 B | 110,381 B |
| Evaluator-reported peak | 14,044 B | 14,512 B |
| Evaluator work polls | 17,636 | 15,913 |

The r13 nested pairs are API 5284 → stock 5285 and API 7276 → stock 7277.
The four live temporary stock requests are 3,263, 2,000, 2,000 and 6,335 bytes;
their total is 2,239 bytes below the earlier failure checkpoint. The later
12,583-byte request exceeds three pages. Eight not-locked pages, including
five allocated cache candidates, is not an eight-page application heap.
These observations remain consistent with the researched reserve constraint,
but do not reveal the exact internal rejection branch or assign physical
pages to these individual blocks.

Both versions enter these evaluators with physical 0 / 12 / 63. R13 returns
from both failures at 7 / 12 / 63 with no temporary API owners. Its observed
whole-run stock-request peak is **230,052 bytes**, above r8's 228,700 bytes,
even though its first-failure checkpoint has fewer live request bytes
(226,845 versus 228,700). An earlier transient overlap explains why the
failure checkpoint must not substitute for the ledger peak. The larger
supervisor and engine requests also change the comparison: 40,607 / 96,863
stock bytes versus 40,239 / 96,847, while each image retains its prior page
class. The algorithm and 48 KiB selection do not yet demonstrate completion
of this workload in the original environment.

All 58 observed API allocations have matched releases. Of 450 stock
allocations, 449 are released and only the recorded 420-byte Bootstrap owner
remains. USB start/stop are physically sampled at 0 / 24 / 51 and
7 / 31 / 44. Final Core release adds its nineteen pages and is observed at
19 / 65 / 10; this run leaves the original `1/2` input present, so its final
original-object state differs from r8's empty UI state at 19 / 67 / 8.
Home identity, insertion and normal saved OFF use separate UI/wire evidence;
these pool/owner results alone do not prove those outcomes.
