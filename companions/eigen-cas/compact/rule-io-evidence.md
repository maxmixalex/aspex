# Rule-file I/O comparison

The production supervisor's sequential rule stream reduces actual original-OS
file-service calls for `integral(sin(x),x)` from 480 to 99, while returning the
same `-cos(x)` result from the same 96 rules and 6,721 bytes. Both complete
53-command trials passed application/Core retirement, original HID, original
SAVE and normal OFF on the pinned Rev19148 ARM926 model. This is model evidence;
physical-device timing remains unmeasured.

The [machine-readable receipt](rule-io-evidence.json) records the exact public
binary/source identities, counts, requested-byte ledgers and private audit
digests. Both trials began from the same independent healthy seed and used Core
`0x30125`, the same engine, UI and all 21 resources, a 16,384-byte application
stack and the default 32,768-byte evaluator quota. Only the supervisor's rule
callback policy differs in the guest source. The independently rebuilt reference
supervisor requests 40,535 bytes; production requests 40,559. Both have a
10-page request ceiling. The engine request is 100,431 bytes in both trials.

## File operations and mathematics

The reference callback opens, checks the size, seeks, reads and closes the rules
file for every candidate. The production callback retains one read-only stream
and its current offset across consecutive candidates. It still checks each
complete rule's length, terminator and CRC; it seeks when an offset is not
sequential. It closes the stream at the end of the scan, on failure, and before
loading a numerical leaf module. The latter boundary prevents a retained file
owner from crossing an executable overlay transition.

Each of the three evaluations in each complete trial had these actual direct
supervisor-to-Core calls:

| Operation | Reference | Production |
| --- | ---: | ---: |
| Open | 96 | 1 |
| File size | 96 | 1 |
| Seek | 96 | 0 |
| Read | 96 | 96 |
| Close | 96 | 1 |
| Total | 480 | 99 |

The raw audit binds each call to the active engine thread, supervisor caller,
scope context and live file token. Actual returned bytes match the pinned rule
resource; all 96 complete callback payloads and the final close marker are
checked separately. Every evaluation returned `-cos(x)`, status zero and zero
live evaluator allocations. No rule was omitted to obtain the lower count.

## Observed elapsed intervals

The counter is sampled at actual engine entry and return, before the observer
advances the caller. Corresponding positions in the three-evaluation sessions
give these elapsed seconds:

| Evaluation position | Reference | Production |
| --- | ---: | ---: |
| First | 7.609699 | 3.265351 |
| Second | 7.277109 | 3.194782 |
| Third | 7.022293 | 3.520999 |

These intervals are 49.86–57.09% lower in the completed production trial. They
are observations of the model's virtual-clock microsecond counter. Both runs
use the same TCG configuration with a 64 MiB translation cache and no `icount`;
host scheduling/concurrency was not pinned. Three serial observations do not
establish a timing distribution, deterministic instruction cost or physical
device speedup. Earlier Core23 integral timings are outside this comparison.

## Allocation and retirement evidence

The independent request ledgers show the same pattern in every evaluation:

| Observed interval metric | Reference | Production |
| --- | ---: | ---: |
| API allocations / matched releases | 5 / 5 | 5 / 5 |
| API live requested bytes, entry → maximum → return | 100,431 → 112,877 → 100,431 | 100,431 → 112,877 → 100,431 |
| Original allocator calls / matched releases | 293 / 293 | 8 / 8 |
| Original allocator tracked requested bytes, entry → maximum → return | 202,233 → 215,375 → 202,233 | 202,257 → 214,887 → 202,257 |
| Observed allocation refusals | 0 | 0 |

The two ledgers overlap and must not be added. The API entry/return value is the
still-resident engine module; its temporary owners have been released. Engine
return scopes contain no file owners. The evaluator's own reported peak is
10,753 bytes and is a different accounting layer. Physical pool sampling was
disabled inside these timed calculations, so none of these figures is a
physical RAM peak or a newly guaranteed allocation capacity.

Independent audits replayed 2,382,858 reference and 1,586,212 production raw
records. Each trial's nine actual loaded images were reconstructed with their
relocations and fresh BSS. Separate phase audits checked actual CPU boundaries,
bounded memory snapshots and the complete supervisor/Core erasure before their
release. Final original HID and SAVE/OFF were checked against the recorded
original-OS boundaries.

## Host-observer revision and excluded attempt

The first production attempt stopped in the host observer after 34 completed
commands. A repeated overlay-unload entry caused a second attempt to remove an
already-retired watch. That attempt and its stopped medium are preserved as a
failure; its partial timing is excluded above.

The completed production retry adds a strict unload-entry guard before the
existing observer layers. Only an already-started retirement with a unique
matching pending frame, identical full registers/thread, unchanged descriptor
and exact live prologue can delegate to the existing base observer's real CPU
single step. Ordinary first entries and all release checks remain unchanged.
Two positive checks and 37 rejection checks include execution of the actual
production ARM prologue; the existing 46 rule-I/O checks also pass. The old
failed prefix does not contain every second-visit register and is not described
as full-register proof.

The completed retry observed zero guarded revisits. It therefore proves the
complete ordinary application flow, while the exceptional branch retains its
separate ARM/host contract coverage. The reference trial predates this host-only
guard. The retry keeps the failed production trial's guest and 53 commands
unchanged; its timing-helper bytes also match the reference. The intentional
guest policy difference is the one described above. Complete corresponding
GPL source rebuilds, private raw evidence
and failures remain separately identified; no firmware or user medium is
included in this public receipt.
