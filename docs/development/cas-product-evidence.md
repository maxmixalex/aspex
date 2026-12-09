# CAS product and integer-memory evidence

The independent GPL companion has separate host, ARM-provider and original-OS
model evidence. None of the measurements below represents a physical calculator
test. Complete mathematics, history, original-object import and final-platform
acceptance are separate from this focused run.

## Frozen production binaries

The 60-command original-OS model run used Core `0x30121` and these identities:

| Input | SHA-256 |
| --- | --- |
| Core AXRT | `5ca7abd45fa5d32f0298cd106bd08b014bb2778f8d7c9bfec96a2db7353fa1be` |
| CAS AXF | `b0c16535244556ce6c11de8b8e809ba00ff4fd1753a6787af71ffa23bfeb8683` |
| Engine AXRT | `252b1837c1ad860502aeddc9684bc34576e531c1a7ce608fa3262813e42567ce` |
| UI AXRT | `e0e9a3861c5d07bb73742a2fafd85a1e29c8b5c9391f71c982f5cec923365102` |

Cold startup verified the platform identity. Normal USB copied the application
and resources and checked every destination hash. Input came through ordinary
calculator keys. Every command and observation was journaled separately; the
read-only audits checked the complete journal hashes. The run finished all 60
commands, original HID recovery and normal saved OFF, with no finalization error.
Its report hash is
`131e6cc829607ae4baca49f74688deb0ff925f2771e9d077f34db5d372365598`.

The supervisor requests 40,576 bytes before the loader's 31-byte alignment
allowance: ten 4 KiB pages, including the unchanged 16 KiB stack. The UI and
engine module requests are 55,711 and 96,847 bytes. UI history resources close
before calculation. These are requested byte extents, not measured physical
page residency.

## Original Home handoff

The CAS evaluated `1/3+1/6` as `1/2`. The original-font Chinese confirmation
showed the complete result and explicit Send/Cancel controls. Cancelling returned
to Tools with the result and its validity intact. Reopening and confirming saved
the session and returned an `AX_RESULT_HOME_INPUT` pointing into the supervisor's
static answer. Core copied the text while that image was still alive.

The independent audit tied the returned pointer to the compiled answer-field
offset and actual BSS bytes, then to the exact capture read and Bootstrap-owned
UTF-16 copy. All application, Shell and Core owners retired before the original
insert. Exactly one insert produced visible `1/2` in the original empty Home
editor without evaluating it. Twelve Home snapshots were checked against their
actual bounded RSP read responses within 2,285,060 contiguous wire records.

Nonempty-input protection and probe cancellation have their own original-OS
evidence in [Home input acceptance](home-input-evidence.md). They are not extra
CAS scenarios in this 60-command run. The CAS failed-save retry, capability
absence, invalid/long result rejection and both font-language layouts have
sanitized host contracts. The integrated English-font flow and the complete
final-platform suite remain to be run.

## General integer changes and remaining capacity limit

The implementation changes three generic operations: left-to-right integer
power retains one growing power; multiplication accumulates each product and
carry directly into its output; remainder division omits an unused quotient
array. No expression-specific modular-power shortcut is present.

The exact generated functions passed 478 Python-integer oracle cases under
ASan/UBSan, including signed values, zero, carry/limb boundaries, allocation
failures, cancellation and recovery. The complete generated-engine host gate
passed 3,064 checks and 355 allocation-failure positions. Production ARM module
gates passed 28 phase cases at two addresses, retaining the 16 KiB stack and
zero live owners on return. The separate 13-case capacity gate uses a synthetic
public-API allocator:

| Expression | 32 KiB ceiling | 48 KiB ceiling |
| --- | --- | --- |
| `mod(2^100000,97)` | exact `61`, charged peak 31,156 B | exact `61`, charged peak 31,156 B |
| `mod(2^150000,97)` | quota exhaustion | exact `1`, charged peak 43,652 B |

The original-OS comparison used the same Core `0x30121` and the same healthy
starting seed as the earlier production baseline. Both 32 and 48 KiB selections
still encountered an original allocator refusal for `mod(2^100000,97)`. Both
preserved `a=7`, returned to the UI, then calculated `a+1` as `8`.

| First original-allocation failure, either ceiling | Earlier engine | Optimized engine |
| --- | ---: | ---: |
| Public API request refused | 8,263 B | 12,567 B |
| Underlying original request refused | 8,279 B | 12,583 B |
| Live temporary original allocations at failure | 15,837 B in 5 blocks | 13,598 B in 4 blocks |
| Sampled physical free / not locked / locked | 2 / 6 / 69 | 3 / 8 / 67 |

The optimized engine progressed to a larger allocation with 2,239 fewer live
temporary original bytes at that boundary. It did not complete this pressure
expression in the original OS. The unchanged entry sample was 0 free, 12 not
locked and 63 locked pages; not-locked pages are not an application heap quota.
The public allocator's 58 observed owners were all released. The final original
allocation ledger retained only the pre-existing 420-byte Bootstrap owner.
The final Home input itself remains original-OS state, so its page sample must
not be compared to an empty-editor endpoint as if the states were identical.

The application/UI byte extents changed along with the engine in this product
comparison. Whole-run allocator peaks and time therefore cannot be attributed
solely to the integer algorithms. This evidence establishes the specific
allocation boundary and recovery behavior; it does not establish additional
physical capacity, an integral speedup or a final-platform memory margin.
