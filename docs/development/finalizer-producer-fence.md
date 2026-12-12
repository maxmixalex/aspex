# Original producer fence candidate

`ax_stock_producer_fence` is an opt-in component for the original read-only chain trial. It adds continuous ownership of nonessential IRQ enable bits to the separately verified worker/collector lifecycle. It is not linked into an archive helper, a release entry or a resource-removal transaction, and its successful compilation or boundary tests do not establish a successful original-model run.

Acquisition starts with the same fresh worker owner that will subsequently acquire PMI and DPC. Inside a bounded original IRQ critical section, the component captures the complete worker state, timer wheel, IRQ routing and controller profile. It then disables each originally enabled nonessential source through the original IRQ API `int32_t enable(uint32_t source, uint32_t enabled)` at Thumb `0x2E8F5`. That API returns the exact previous enable bit, which must be one on acquisition and zero on restoration. The component never writes a TCB, queue, timer deadline, DMA descriptor, controller reset or pending-interrupt acknowledgement.

The initial `ready` flag means that the IRQ stage is held. It does not admit filesystem work: the caller must finish acquisition of the same worker owner and pass `ax_stock_producer_check()`, which rejects a still-fresh worker. That check combines the complete anchored worker/queue/stack assessment with a fresh hardware and timer capture. The delayed-suspension API remains unchanged; only the separately reviewed continuity API can admit its exact original direct-delivery transition.

The fence keeps its own monotonic `delivered_seen` latch because its pure worker assessment does not change the separate worker owner. Only a complete successful native sample with DPC ownership held can set it. During that ownership interval, a previously observed direct-delivery state 3 cannot return to waiting state 5. The existing run-count and stack anchors already reject an actual resume-and-run; the latch additionally preserves the cross-sample history even for a synthetic byte-identical return to the earlier waiting state. A failed capture, failed controller assessment or incomplete worker acquisition cannot set the latch. Read-only restoration uses the separate closed contract after the actual worker/collector release, so its final state 5 is allowed without clearing or disguising this history.

The profile covers all 64 original IRQ flag bytes and handler/argument pairs, all 16 priority registers, and both RAW registers. It permits only the original NAND source 13, ECC source 21 and tick source 28 to remain enabled, with their exact direct callbacks, arguments and priorities. It reads observational STAT and DEBUG, never VECTOR. An already latched foreign vector is rejected even when its enable and RAW bits are clear. Clearing an enable does not erase that ownership conflict. In-service/FIQ states, unexpected software-pending bits, foreign RAW sources, impossible pending priority levels and changed callback tables are also rejected.

The timer capture is 172 bytes, including all 32 wheel slots through `0x1BDC8`. It validates the three exact created ATIM records, their circular creation list and the inactive handoff/power timers. The sole permitted active wheel member is the original RAM-cache retirement timer; its complete record must also match the continuity snapshot's cache record. The original tick callback dispatches to ARM `0x27C70`; the original timer thread at Thumb `0x2814D` removes the current wheel list, calls its recorded callback and only suspends after its local pending list is empty. The candidate does not deactivate or reschedule that timer. Its verified callback grammar and disjoint retired allocations remain subject to the complete worker continuity checks.

Both APBH and APBX are covered, with all eight channels' NEXT, SEMA, DEBUG1 and DEBUG2 words plus controller interrupt state. Idle admission requires no next descriptor, semaphore or remaining transfer, and empty FIFOs. Both controller configurations must remain anchored in unfrozen normal state or the untouched reset state; a frozen channel can otherwise retain a deferred completion after GPMI clears BUSY. GPMI's BUSY view is checked in addition to RUN because a deferred wait-for-ready completion can survive a changed command register. The profile also checks ECC completion state, all four DCP semaphores and CSC RUN, the stopped original USB controller, all five endpoints, status/flush/port state and disabled OTG interrupt enables, and LCD RUN/DMA-request/busy state. It never reads LCD DATA, which can consume FIFO state. These predicates are tied to the pinned model implementation; they do not establish equivalent physical-controller timing or undocumented hardware behavior.

The USB model's autonomous 1 ms OTG status bit may toggle; it cannot enable an interrupt or transfer. The model's separate virtual-host injection register can write a SETUP buffer independently of the ordinary controller RUN bit. A model trial must therefore freeze a host harness with no virtual-host actions or USBIP injection. A firmware fence cannot constrain debugger/host injection, and this model condition must not be presented as physical-device exclusion.

The relevant model source is [EmuGII at `c1d2400d5bf5b6b5868792f61bdf2fe25be5dc99`](https://github.com/ExistOS-Team/EmuGII/tree/c1d2400d5bf5b6b5868792f61bdf2fe25be5dc99), together with this repository's [locked model patches](../../emulator/sources.lock.json), specifically the ICOLL, DMA, GPMI, LCDIF, DCP and USB implementations. The reconstructed nine relevant source/header files match every corresponding final patched digest in the source lock, which also matches the actual model build receipt. The original-call entry points and RAM layouts are checked against the verified Rev19148 firmware digest `1eed3bed373d8721d7ba79aa9d217a18fe40e475dff5395ccf532e0d15b26cc5`. Private extracted bytes and complete model wire remain outside the repository. Previously collected partial timer snapshots that omitted the final wheel slot cannot by themselves satisfy this new profile.

Attempted IRQ changes are recorded before each original call. A confirmed change becomes owned; an unexpected prior-bit result remains attempted and uncertain even if hardware already changed. Every confirmed mutation is followed by a complete fresh assessment before the next one. Any failure poisons the fence, keeps all outstanding responsibility and forbids retries or automatic partial restoration. Original IRQ masking is confined to these bounded native-memory snapshots and original enable calls; it never spans filesystem I/O, sleep or collector execution. The runtime duration of these critical sections still requires model observation.

The only restoration API is `ax_stock_producer_release_readonly()`. It requires a healthy quiescent journal with its native FS lease released, Main as the journal owner, both workers fully released, completed natural RAM collection, empty original queues and zero FS/NAND/heap mutex depths. It restores only the bits this component acquired, in reverse order, checking the full profile after each original call. A failure preserves the remaining and attempted restoration responsibilities. A future destructive transaction needs a separately reviewed durable intent and original handoff; this read-only rollback is not that handoff.

The optional build flag is `--stock-producer-fence`, together with `--stock-chain --stock-boot-quiet --stock-worker-continuity`. The immutable trial records new stages 15 (IRQ acquisition), 16 (combined ownership), 17 (post-FS-release check) and 18 (read-only IRQ restoration). It performs additional producer checks around directory/raw-slot/whole-file chain boundaries and before cleanup. These checks are not described as per-link controller snapshots. A producer failure returns to the retained model park without closing the directory or attempting worker/IRQ restoration. No file-write, unlink, transfer or manager-restoration path is added. The public observer's old stage grammar is deliberately not relaxed; a new exact observer must be frozen before a model run.

Host tests use the actual fence and worker state engines under AddressSanitizer and UndefinedBehaviorSanitizer. They cover each partial acquisition/restoration failure, each capture failure, stale or incomplete worker ownership, foreign latched pending vectors, hidden last-wheel entries, active cache retirement followed by a bounded drain, full controller rejection, reverse restoration, and blocked retries. A separate ARM926EJ-S instruction test executes the actual resident producer sampler. It checks every permitted RAM/MMIO address and all copied fields using the compiled structure's DWARF layout, verifies that no acknowledgement register is read and no original RAM/MMIO is written, and tests the exact bounded IRQ-enable ABI. Its continuity sampler and original enable entry are controlled substitutes; it does not execute the original OS, controller logic or a physical device.

## Evidence boundary by producer

None of the rows below is a physical-device acceptance claim. Rev19148 firmware bytes establish what that image would call and inspect; they do not establish that it has been executed on a device, and they do not cover the user's earlier Rev17818 firmware ABI. Actual controller timing, posted MMIO ordering and asynchronous physical inputs remain unverified.

| Boundary | Evidence actually available | Physical limitation |
| --- | --- | --- |
| IRQ enable API and critical-section entry/exit | Exact original Rev19148 instructions; controlled ARM call-boundary tests; the earlier worker model's original IRQ save/restore trace | No physical execution of the new enable-bit lifecycle; no measured critical-section duration or peripheral write-ordering proof |
| ICOLL source coverage and latched pending rejection | All 64 source words in the native sampler test; final patched ICOLL implementation; original firmware's enable-address calculation | STAT/DEBUG observability and hidden physical pending behavior are model-derived, not independently measured on silicon |
| Timer creation ring and complete wheel | Original timer-thread/activation/tick instructions establish the 32-slot wheel; previous natural model lifecycle and the new 172-byte ARM sampler test | The earlier model snapshot omitted the last slot; the new complete fence still needs a model run, and physical interrupt latency remains untested |
| PMI/DPC ownership and direct-delivery grammar | Original instruction analysis and the independently replayed successful worker-continuity model lifecycle | Physical scheduling/timing combinations have not been exercised; the legacy delayed-only API continues to reject the other state |
| Retired RAM buffers and collector | Exact original allocator/collector chain and successful independent model replay, including return, record cleanup and exclusion of the resident arena | No physical allocation-history or power-loss proof; unknown allocation shapes are rejected |
| APBH/APBX, GPMI and ECC | Final patched DMA/GPMI source, all 16 channels in the ARM sampler test, and prior original read-only NAND traces | FIFO, frozen-completion, BUSY and ECC predicates describe this model; physical hidden transactions and controller ordering are not proven |
| USB endpoints, port and OTG state | Patched five-endpoint model, prior inactive original controller captures, exact native read-address tests; only the autonomous 1 ms status bit may vary | Endpoint count/state and stop semantics are not a physical transfer-exclusion proof; virtual-host/USBIP injection is separately forbidden in the model harness |
| DCP and LCD | Patched controller source and native sampling of all four DCP semaphores, CSC state and LCD RUN/status without DATA reads | The absence of hidden bus-master activity follows the model implementation, not a measured physical-controller guarantee |
| External producers and final restoration | A sealed observer and fixed host-input policy can exclude model injection; the read-only return requires closed native FS and worker ownership | Power removal, physical reset and external/debug writes are not prevented. A destructive transaction still needs durable intent, recovery and an independently reviewed original handoff |

The next model observer must separately prove the actual IRQ, worker and FS stages, complete masked-source snapshots, natural collector completion, exact reverse restoration, and a bound measured from the model's original free-running counter. Even a successful run would remain model evidence under the frozen host-input policy.

## Original-model refusal and protection capture

The December 10 r5 observation reached the original boot-quiet stage successfully,
then refused producer acquisition at stage 15 with `AX_REMOVAL_E_CONFLICT`.
No original filesystem I/O, IRQ ownership or worker ownership had begun. The
closed model receipt retains the failure, the changed startup NAND copy and the
unchanged source seed; it is not an acceptance checkpoint.

An independent replay of the exact captured bytes through the frozen ARM
predicates isolates the refusal to the interrupt profile. The original
`ICOLL_CTRL` was `0x700f0`: its four brownout sources retain their original FIQ
routes. The tick flag was `0x30`, representing direct dispatch at priority three,
rather than the old profile's assumed zero flag. Original registration and
dispatcher instructions confirm that the high nibble stores the priority.
Masking away that nibble or disabling brownout protection would not establish a
valid producer fence.

The native sampler now additionally records SCTLR, the translation-table base,
domain access control and the actual banked FIQ stack pointer. It requires the
original ARM SVC critical scope with both interrupt masks set (`0xd3`) before
reading native state. Its bank inspection uses only shared registers, performs
no stack access in FIQ mode and restores the original mode before returning.
Controlled ARM execution checks distinct banked stacks, preserved FIQ LR,
unchanged CP15 state and refusal of partial masks or other modes before any
original-state read or output write.

These new fields are observational. The current assessor still refuses FIQ
routes. Its replacement requires a fresh model capture binding the active
vector alias and table, exact original handler code, power globals, PMI stack
and ring, scheduler state, and the original power-event subscriber tables.
Offline original-instruction tests show that an owned, delayed-suspended PMI
can receive an event without running, but the later state-three resume can
schedule it and publish event `0x415`. Callback acceptance can leave an event
pending; a return code alone does not prove completion. None of those results
authorizes a destructive removal or a physical-device operation.

## Power-live original lifecycle

The separate power-live entry now preserves the original four FIQ routes and
keeps PMI schedulable. It binds the actual CPU/vector, event-subscriber, mutex
and power snapshots while owning only the deferred cache worker. The original
`0x415` event dispatch has no subscribers in this exact early-boot profile.

Source 30 is the original periodic LCD callback (`0x2d3dd`, argument `0x1c630`,
flag `0x30`). Its RAW request can remain asserted after the fence changes its
priority byte from seven to three. The pinned ICOLL implementation exposes RAW
independently of enable, and selects an interrupt only when enabled. The fence
therefore permits this one owned, disabled RAW line, while still rejecting a
previously selected source-30 vector. It never clears or acknowledges the line.
After healthy read-only worker/FS release, successful reverse restoration may
select that exact original callback before the critical section returns.

The December 11 bound ARM run completed its 270-stage read-only lifecycle,
including full allocation census, cache drainage, reverse restoration and intact
stack guards. It closed normally with an unchanged source seed. This establishes
the original-model ownership path; it does not certify a resource purge, a
physical brownout or a physical-device uninstall.
