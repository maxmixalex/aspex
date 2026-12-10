# Bounded numerical inverse repair

`prepare_inverse.transform_inverse` installs `inverse.cpp` at the existing
`yyinvg` dispatch. It applies only to square real numerical matrices containing
at least one binary64 entry. Pure exact integers/rationals continue through the
upstream exact Gaussian arithmetic. Symbolic `inv` continues through its
adjugate/determinant path. The separate `invg` keyword is restored for this real
numerical matrix domain, including pure exact rationals. It requires one argument
and a square matrix; symbolic and complex entries fail explicitly because their
Gaussian pivot conditions have not been proved. It does not silently call the
symbolic adjugate algorithm. Ordinary symbolic `inv` is unchanged.

The upstream numerical implementation exchanged rows only for a zero pivot.
For example, the finite matrix `((1.0e-309,1.0),(1.0,0.0))` previously returned
successful raw evaluation with NaNs, although its inverse is finite. The repair
chooses the largest-magnitude remaining entry in each pivot column and swaps
the corresponding whole rows before elimination. `inv` also requires exactly
one argument; extra arguments are no longer silently ignored.

## Numerical contract

All input entries must convert to finite binary64. An exact nonzero entry that
converts to zero is rejected. In a mixed exact/floating matrix, the numerical
problem is the converted binary64 matrix; this is not an exact rational inverse.
The implementation normalizes by the largest input magnitude, checks every
division, multiplication and subtraction in elimination, and rejects nonfinite
intermediates. Loss of a nonzero entry during normalization or final rescaling
is an explicit range error. Representable subnormal inputs and outputs are
allowed when the subsequent checks pass.

There is no heuristic epsilon cutoff that declares a small pivot to be zero.
A zero pivot after floating elimination reports singularity **or** unavailable
accuracy, because rounded elimination cannot establish exact rank in general.
The exactly zero input matrix is known to be singular. A finite input with a
representable inverse can still exceed this algorithm's intermediate range or
available precision; that is an explicit failure, never a fabricated infinity,
NaN, exact zero or asserted inverse.

The actual representable output X is checked in both orientations. The claimed
numerical bounds use the original converted matrix A:

```
||A X - I||_infinity <= 512 * n * DBL_EPSILON
||X A - I||_infinity <= 512 * n * DBL_EPSILON
```

The certificate normalizes A and X separately. It compares the normalized dot
products with `1/(scale_A*scale_X)`, calculated by dividing by the larger scale
first, so the scales themselves are never multiplied. Compensated dot sums are
accompanied by a conservative `gamma_(16*n)` allowance for normalization,
products and accumulation, plus an absolute subnormal-rounding allowance.
Target rounding is included. The allowance is divided by the target together
with the observed residual; severe cancellation therefore causes an accuracy
failure even when the rounded dot sum happens to look like identity. An
unrepresentable target also fails explicitly. These checks concern the residual
of the supplied binary64 problem; they do not promise good relative accuracy
for ill-conditioned input data.

## Allocation, cancellation and transaction

The one charged allocation contains three `n*n` double arrays: normalized input,
elimination scratch, and the candidate inverse. All dimension products and the
allocation extent are checked before allocation. Input tensor atoms remain GC
roots and are never overwritten. The result tensor and every result double are
also charged while the scratch allocation is live. There is no second evaluator
arena, external allocator, Core service, optional-module callback or phase-ABI
change. The two-sided certificate passes before result atoms are constructed.

Input conversion, normalization, each elimination row/entry, both certificates
and output construction poll the existing work/cancellation mechanism. Every
failure stays inside the engine's ordinary longjmp/reset boundary. The scratch
allocation is part of the evaluator's owned allocation list, so OOM and cancel
also release it. A raw `eigen_eval` failure resets its ephemeral evaluator; the
production `engine.c` commits the saved session only after evaluation and
complete export succeed. Its previous serialized variables and exact Ans must
remain unchanged on failure. These are distinct contracts.

## Reproducible checks and integration

Install the transform from `compact/prepare.py` after the base port has been
prepared, before the profile is compiled. Keep `inverse.cpp`,
`prepare_inverse.py`, `check_inverse.py` and this document in the corresponding
source closure. The `invg` restoration removes that keyword from `EXCLUDED`.
The phase interface is unchanged.

```
ASPEX_COMPACT_JOBS=1 python companions/eigen-cas/compact/check_inverse.py BUILD
```

The runner requires the matched source receipt to contain the repair. It builds
the existing ASan/UBSan engine phase fixture and checks both 32 and 48 KiB heaps.
Small arbitrary matrices use exact cofactor/permutation inverse oracles; larger
families use the Sherman-Morrison identity. Neither oracle uses production
elimination. All published binary64 values are recovered from the complete
saved session, and both products and forward error are recomputed with exact
Python `Fraction` arithmetic, including subnormal and very large values.

The tests cover extreme nonzero pivots, row exchange, nonsymmetric matrices,
dyadic scaling, singular/ill-conditioned cases, nonfinite input, unrepresentable
intermediates, input immutability, exact/symbolic compatibility, arity errors,
cancel positions, work exhaustion and every allocation failure up to the first
successful phase. Failed phases must retain the previous a/D/Q/LAST session
byte-for-byte, retire all owners and permit a subsequent successful phase.
`ASPEX_TEST_WORK` is a host-fixture control only; it changes no product protocol.

The matched ARM phase gate is separate:

```
python companions/eigen-cas/compact/check_inverse_phase.py BUILD
```

Its `--prepare-only` option builds and seals the fixture without creating a
Unicorn machine. Include `inverse_phase_contract.c` and
`check_inverse_phase.py` in the matched source receipt. The fixture loads the
actual production engine through its supervisor and AXRT loader, using a
synthetic allocator/file/key provider. It checks both 32/48 KiB quotas, the same
independent exact-rational matrix oracles, original input preservation, and
failure recovery. OOM, cancellation and work exhaustion must reach the new
numerical workspace allocation. The existing `inverse()` function is a scalar
reciprocal and is deliberately **not** the observation point. The repaired
matrix routine may be shared or inlined by LTO. The observer therefore binds
the actual `inv`, `invg`, `yyinvg` and numeric-helper function extents present
in the exact ELF and requires the direct allocator caller to lie in one of them,
`p1 == p9` to root the complete rank-two tensor, the dimensions and every
binary64 input bit to match the current case, and the requested allocation to
equal `24*n*n`. A small independently compiled layout object binds every atom
and tensor offset/tag to this build's generated header. Only this proved call
arms the fixture flag; session replay and scalar reciprocals cannot arm it.
The subsequent work-limit case repeats the same input with the measured
expression-local poll budget. No production arithmetic or engine allocation
counter is replaced by the observer. All failure paths preserve the
complete prior a/D/Q/LAST session and then execute `2+2` in a fresh engine phase.
Every public allocator failure between image load and successful publication
is exercised in addition to the engine-quota OOM. The 16 KiB stack, callee-saved
registers and zero remaining owners are checked. Hooks are explicitly removed
before the one machine is released.

The initial isolated static ARM relink against the older `r10-pre1` object set
measured +2,920 image bytes and unchanged BSS. That is a different build base
from the subsequent complete phase-10008 product builds. The complete
`r11` variable-preview engine is 127,647 charged bytes; `r12-pre1` with the
inverse repair is 130,551 bytes, a +2,904 byte difference. **Both complete
builds occupy 32 engine pages.** Relative to the older `r10-pre2` engine
(126,567 bytes, 31 pages), the combined preview and inverse changes add 3,984
bytes and cross one page. Core remains 61,047 bytes/15 pages. These size
observations do not substitute for the matched ARM gate or original-OS phase
admission.

Host numerical and transaction evidence does not establish an original-OS page
admission or latency result. A combined product build must record its actual
engine image delta and pass the matched ARM phase gate before original-model
acceptance. No frozen build, model observer or firmware input is changed by this
standalone transform.

## Explicit Gaussian entry point

The numerical `invg` restoration adds 328 bytes to the matched engine request,
from 130,551 to 130,879 bytes, retaining the same 32 requested pages. Its engine
resource is `db219da9c3c860bfb5db5310d8cbe7586fbe7296f0f36affbd56fa23fe352cd4`.
The supervisor, UI, optional leaves and phase interface are unchanged. The
underlying exact and numerical algorithms are shared with ordinary `inv`;
there are no matrix-specific answers or expression-dependent shortcuts.

The expanded ASan/UBSan phase suite passes 610 cases under the two existing
32/48 KiB ceilings. Both entry points run the independently computed cofactor
and Sherman-Morrison families, including extreme pivots, scaling and subnormal
results. Exact rational and row-exchange cases, unsupported symbolic/complex
inputs, singular matrices, arity/shape errors, cancellation, work exhaustion
and every injected tracked-allocation failure preserve the prior session.
The maximum observed host charged peak is 18,099 bytes; host allocation sizes
are not target RAM measurements.

The matched production ARM suite passes 166 complete phases, with independent
two-sided exact-rational residual checks for both entry points. The same
16 KiB stack, saved-register and zero-owner guards pass; observed touched stack
is 2,324 bytes. The maximum evaluator peak is 29,339 bytes. Its bounded allocator
and file providers remain synthetic. This is no claim of original-OS admission,
LCD interaction, physical-device timing or a final combined product release.
