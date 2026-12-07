# CAS memory experiments

These separate experiments preserve Eigenmath's function set and the reference
ARM AXF. They do not change the Runtime loader, its ABI, the default ARM build
profile, or stock allocator policy. The initial measurements and source identities are recorded in
`measurements-20261207.json`; generated sources, ELF files, logs and experimental
AXFs remain outside the repository in the selected output directory.

The subsequent explicit mixed-code packaging and two-address execution gate is
documented in [MIXED_AXF_REVIEW.md](MIXED_AXF_REVIEW.md). It produces a separate
experimental AXF through the validated opt-in reader; the ordinary packer and
product builders remain ARM-only. That gate also updates the memory calculation
for the newer Runtime with a dynamically allocated application stack.

The strict-warning reference built with the unsigned `axm_direction` check is
313,408 bytes, SHA256
`b50e3c5450cc11d5f84e896dc9be30fd415c1a0e4926434b50d9701ee5e427d9`.
Its image+BSS+stack is 374,544 bytes, with 16 KiB of stack. The earlier display
reference `c716b7b1...` and its complete corresponding source remain preserved.

| Profile | Text | Read-only data | Data | BSS | Loader request including 16 KiB stack and 31 bytes | 4 KiB pages |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Strict-warning ARM reference | 242,736 | 58,000 | 1,680 | 55,744 | 374,575 | 92 |
| ARM plus prime gaps | 242,784 | 28,632 | 1,680 | 55,744 | 345,255 | 85 |
| Thumb body, ARM entry/adapter | 195,760 | 57,736 | 1,680 | 55,744 | 327,335 | 80 |
| Thumb body plus prime gaps | 195,792 | 28,360 | 1,680 | 55,744 | 297,991 | 73 |

The parent investigation identified 75 ordinary physical pages with at least
five retained by the original allocator. Thus even the combined **73-page fixed
image exceeds the 70-page ceiling before Runtime residency or engine heap**.
The approximate 176 KiB resident Runtime consumes another 44 pages, leaving at
most about 26 pages (106,496 bytes) before other use/fragmentation. This is a
capacity bound, not an assertion about the live free-page count. The tested GUI
uses up to 28,864 dynamic allocation bytes; the larger engine fixture observes
85,968. Splitting allocations into smaller blocks does not reduce this resident
total. The current experiments do not make the companion runnable on that path.

## Lossless prime-table representation

The 10,000-entry 32-bit table occupied 40,000 bytes. Byte differences plus one
32-bit anchor per 64 entries use 10,628 data bytes. Every valid index is compared
with the original table by executing the linked target function. All 10,000
values match, including 2 and 104,729. A lookup now performs at most 63 additions;
this preserves values and bounds but changes execution cost. No prime range,
algebra function, numeric precision, matrix limit or cancellation test is removed.

All three profiles pass the existing 19-feature/64-allocation-failure ARM engine
fixture. The ARM prime-gap AXF additionally passes all 12 relocated GUI scenarios,
including natural matrices, exact reuse, history, cancellation, OOM rollback and
ABI/display fallback. These are API/CPU fixtures, not stock-OS execution.

## Interworking and relocation boundary

Only the C adapter containing the ARM entry and the engine fixture entry stay
ARM; maintained engine/UI/math code is compiled for Thumb. Existing newlib/libm
archives remain ARM. Mixed execution at link base zero passes the engine fixture.
The reference snapshot's AXF packer correctly rejects both mixed ELFs as `Thumb
mapping symbol`; this initial experiment produces no mixed AXF. The subsequent
explicit packaging gate uses the separately reviewed mixed reader.

A nonzero-base probe reveals why relaxing that check is insufficient. GNU ld
adds ten ARM-to-Thumb veneers of the exact form `ldr ip,[pc]; bx ip; literal` to
the engine fixture. Their absolute Thumb-target literals have no retained ELF
relocation entry. Moving only ABS32/TARGET1 entries to 0x01000000 immediately
fetches from the old unmapped address 0x14b88 before any feature case completes.
An experimental probe which first verifies that exact veneer instruction shape,
checks each target against an internal function symbol, and relocates those ten
literals completes all 19 cases at the new base. Its scope is this exact linked
ELF, not general acceptance of arbitrary mixed-code objects. The production
validator remains unchanged. Any future mixed-code format support needs explicit
instruction/branch/mapping validation and complete linker-generated reference
coverage, in addition to solving the memory budget.

## Stack and static storage

The released application already declares 16 KiB stack. The 64 KiB reservation
belongs only to the independent engine test harness. Reducing that harness does
not change an application allocation. Observed deepest engine stack is 7,232
bytes for ARM and 6,192 for Thumb; GUI examples observe 1,168 bytes. These examples
do not prove a worst-case bound for recursive evaluation, parser nesting and C
library formatting. No application stack reduction is made.

The largest BSS symbols are:

| Symbol | Bytes |
| --- | ---: |
| `symtab` | 8,000 |
| adapter `input_copy` | 4,097 |
| rollback `checkpoint` | 4,096 |
| result `answer` | 4,096 |
| `previous_pixels` | 4,064 |
| `pixels` | 4,064 |
| `document_nodes` | 3,840 |
| `document_boxes` | 3,840 |
| `math_boxes` | 2,816 |
| `math_nodes` | 2,688 |

Removing the previous raster would save 4,064 bytes at the cost of complete
redraw work. Temporary layout boxes could be reused after a careful lifetime
review; persistent natural-input nodes and result-document nodes are not simply
interchangeable. Lower answer/node limits change supported capacity. The rollback
checkpoint must survive evaluation while the answer buffer is being written.
The 500-symbol table also contains fixed built-ins, not just user variables.
These small reductions do not close the present memory gap.

## Overlay feasibility boundary

The combined ELF's 195,792 text bytes include 85,070 in the GPL engine/adapter,
46,464 in libm, 40,272 in libc, 10,182 in optional MIT graphics/math, 5,760 in the
UI/session layer, 3,228 in the MIT C adapter and 4,100 in libgcc, plus linker code
and alignment. The composition tool counts merged strings only once.

The direct function-call graph contains a 344-function strongly connected group
occupying 56,368 bytes: evaluator, symbolic transformations and their recursive
helpers call back into one another. At object-file granularity the conservative
group is 168 objects/126,172 bytes; this is larger because unrelated functions in
one object are grouped. There are also 211 function-address references. Direct
call analysis omits indirect callbacks and cannot prove an unload boundary.

A feature overlay cannot be replaced while callers retain return addresses into
it. Recursive evaluation may invoke another feature and then re-enter the first.
A safe design would need permanent call gates, explicit overlay residency/pinning,
return-path handling, mutable-state ownership, and OOM/longjmp/cancel cleanup.
That is an execution architecture change, not a file-backed allocation option.
Cold data such as the prime table can instead use an explicit bounded reader,
but after compression it saves only about 10.6 KiB. No verified original-OS
executable paging/cache service or transparent NAND page-out path was found by
the parent memory investigation. This work introduces none.

Reducing Runtime residency is necessary but insufficient for the current full
fixed image: even zero resident Runtime leaves the combined image above the
ordinary allocator ceiling. A viable design needs substantial additional
code/data reduction or verified explicit overlays plus a smaller resident host;
those changes must be measured with live heap and return/lifetime behavior.

## Reproduction

Use the preserved complete corresponding-source archive with SHA256
`ab8dc2982e9dcf46f3172d87634f2e79855ed096015382055f2f9df93aef32c9`.
The experiment applies the signed-enum warning correction in its private SDK
snapshot, regenerates the pinned engine, and records modified input hashes.
Each `--out` must be a new directory. Run from the repository's locked Python
environment with ARM GCC/newlib installed:

```sh
python companions/eigen-cas/experiments/memory.py \
  --source /path/to/eigen-cas-3.1.0-preview-source.tar.gz \
  --sysroot /path/to/arm-sysroot/usr --variant prime-gap-thumb \
  --out /path/to/new-prime-gap-thumb
python companions/eigen-cas/experiments/relocation.py \
  --root /path/to/new-prime-gap-thumb/eigen-cas-source \
  --out /path/to/new-prime-gap-thumb/relocation.json
python companions/eigen-cas/experiments/composition.py \
  --elf /path/to/new-prime-gap-thumb/eigen-cas-source/eigenmath-port/build-arm/eigen-cas.elf \
  --out /path/to/new-prime-gap-thumb/composition.json
```

Use `prime-gap-arm` and `thumb` for the other two profiles. The experiment copies
no firmware, original-OS image or upstream binary and publishes no release.
