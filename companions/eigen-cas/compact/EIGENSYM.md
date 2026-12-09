# Optional real symmetric eigensolver: independent leaf stage

`eigensym.c` implements a bounded numeric leaf for real, finite, symmetric
binary64 matrices. `eigensym_module.c` makes it a complete separately linked
AXRT. This stage does **not** enable the excluded Eigen keywords or change the
phase-10006 host ABI, the existing product build, or Core. It is ready for the
separately reviewed integration described below. All five implementation and
test files are GPL-2.0-or-later within the independent companion; no Eigen
algorithm or header is added to the MIT SDK.

## Mathematical and storage contract

The pinned upstream `src/eigen.cpp` explicitly stores eigenvectors in **rows**:
`A = transpose(Q) D Q`. The replacement preserves that orientation. Eigen's
`eigenval(A)` returns a square diagonal matrix D, `eigenvec(A)` returns Q, and
`eigen(A)` sets D and Q and returns nil. The leaf returns D, Q, and a convenient
ascending vector of diagonal values in caller-owned workspace. Sorting is new;
the eigenvector rows undergo exactly the same permutation. Signs and bases in
repeated-eigenvalue subspaces are deliberately unspecified.

Supported order is 1 through 64. This is an arithmetic/work bound, not a promise
that every order fits an Eigen session's selected heap. Every order is checked
before computing `n*n` or any byte extent. The immutable input occupies `n*n`
doubles; work occupies `2*n*n+n` doubles. The request, input and used workspace
must be aligned, nonnull, nonwrapping, mutually disjoint regions. The leaf checks
these integer extents and alignment before accessing arrays. As with an ordinary
in-process C API, its caller must supply live mapped regions and a valid callback;
integer range checks cannot establish allocation provenance or page permissions.
Unused workspace beyond the required extent is neither inspected nor changed.

Input is never overwritten. Workspace is scratch until the function returns
`CAS_ES_OK`; **all workspace output is invalid on any other return**. No heap,
file, Eigen object, external pointer or callback is retained. The wrapper has a
private newlib errno word, matching the existing scalar math leaves, to exclude
newlib stdio/reentrancy state from its link closure. The solver itself has no
mutable global state.

Every input entry must be finite. Mirrored off-diagonal entries must compare
exactly equal as binary64 (equal signed zeros are accepted). A discrepancy of
one ulp or 1e-100 is rejected; neither triangle is copied over the other and no
averaging or symmetry tolerance changes the problem. An engine adapter must
first reject symbolic/complex entries that do not evaluate to real finite
binary64. Converting exact rational input to binary64 is an explicitly numerical
operation; this solver supplies no exact algebraic eigenvalues.

## Convergence and accuracy

The working matrix is divided by its largest absolute entry. Cyclic Jacobi
rotations use a scaled hypotenuse calculation and the bounded tangent root;
neither a large `theta*theta` nor the original input scale is squared. A sweep
rotates every pair once. The stopping condition is

```
||offdiag(D / scale)||_F <= 8 * DBL_EPSILON * ||A / scale||_F.
```

At most 64 sweeps are accepted. The caller can select a smaller positive sweep
limit for bounded work; reaching it returns `CAS_ES_CONVERGENCE`, with no answer.
The original implementation's note followed by a purported result is not used.
Each pair rotation and each certificate dot product polls cooperatively, as do
input rows and final return. The callback may return OK, CANCELLED or WORK_LIMIT;
other values are an explicit callback error. It must not mutate request/arrays,
allocate, reenter Eigen, throw, longjmp, or unload code.

After sorting and rescaling the eigenvalues, certificates are independently
recomputed from the untouched original input and the **actually representable
output**. Compensated dot sums produce

```
residual = ||(A/scale) Q^T - Q^T (D/scale)||_F / ||A/scale||_F
orthogonality = ||Q Q^T - I||_F
tolerance = 64 * n * DBL_EPSILON.
```

Both must be finite and at most tolerance. The zero matrix uses Q=I, D=0 and
zero residual. This is a normwise accuracy contract. It does not promise relative
accuracy for an eigenvalue very close to zero, a unique eigenvector sign or a
particular basis for a repeated eigenvalue. Very small entries lost during
normalization remain subject to the same original-input residual check.

A finite input can have an eigenvalue outside binary64's finite range. That is
`CAS_ES_RANGE`, never a published mathematical infinity. A nonzero normalized
eigenvalue that rounds to zero during rescaling is also rejected. Representable
subnormal values are allowed only when the certificates on the rounded output
pass. For example, a subnormal diagonal matrix passes; a tiny dense matrix whose
eigenvalues lose a substantial fraction of their magnitude fails accuracy.

## Reproducible evidence

Run with the pinned ARM sysroot and the repository Python environment:

```sh
ARM_SYSROOT=/path/to/toolchain/sysroot/usr \
python companions/eigen-cas/compact/check_eigensym.py --output /new/empty/output
```

The runner uses one compiler at a time, builds a host ASan/UBSan contract
executable and numerical library, then packs the real ARM926 Thumb/ARM module.
The actual AXRT bytes are relocated to a nonzero base and executed with a real
compiled ARM callback. The request layout is compile-asserted at 96 bytes.
Callee-saved registers, stack return, immutable input and a workspace end guard
are checked. The resulting JSON records commands, source digests, ELF and AXRT
identities, diagnostics, oracle results, and the limits of the fixture.

The independent mathematical oracles do not reuse Jacobi: exact rational
Householder matrices provide known spectra, and exact Faddeev-LeVerrier
characteristic polynomials plus rational Sturm isolation bracket arbitrary
simple spectra. A separate 90-digit Decimal calculation checks residuals and
orthogonality from all returned binary64 values. Repeated and clustered
eigenvalues are checked by these identities rather than by fixed vector signs.
Huge and tiny normal inputs, representable subnormal diagonals, zero, negative
eigenvalues, one-ulp asymmetry, NaN/Inf, overflow, inadequate precision,
nonconvergence, cancellation and work exhaustion have explicit test cases.

The first complete run passed 218 sanitizer contracts, 29 host numerical and
failure oracles, and 32 actual ARM cases. The leaf is 6,616 image bytes plus 8 BSS
bytes (6,631 charged bytes including the existing AXRT alignment allowance).
The 24-order input/work blocks require 14,032 bytes including the fixture's
16-byte allocation charge. The 36-order block fits 32 KiB; a 45-order block is
rejected at 32 KiB and fits 48 KiB. These are **numeric-buffer bounds**, not a
claim that a full Eigen session fits those orders. The fixture does not execute
the product supervisor's load/unload path, original OS or Core. It establishes
no original-OS Guest time or physical-page availability. LeakSanitizer is disabled
because this host runs under ptrace; AddressSanitizer and UBSan remain enabled,
and this leaf owns no allocation.

## Follow-on host/engine integration design

This is a separate phase-10007 change, not an extension silently attached to a
phase-10006 host. Append one function pointer to `cas_host`:

```c
int32_t (*eigensym)(void* context, struct cas_eigensym_request* request);
```

On ARM the host grows from 20 to 24 bytes. No Aspex public ABI or `cas_view` field
changes are required. The engine and supervisor must agree on both version and
size. The supervisor closes a rule scan, loads the independently identity-pinned
`eigensym.axrt`, calls it synchronously, then unloads it before returning. A load
or unload error remains a resource/lifecycle error; it is never a numerical
success. No scalar math callback is invoked while the matrix leaf is live, since
the leaf contains its own complete square-root closure.

The adapter allocates input and work through the existing charged Eigen
allocator, after checked dimensions, and passes a **non-longjmp** work/cancel
poll. After the callback returns, the optional module must already have been
unloaded. The adapter frees owned numeric buffers before any error `stop()`.
On success it can first free input, build the requested Eigen tensors from
workspace, then release workspace; allocation failure while constructing the
result is cleaned by the established outer transaction/reset path. D/Q bindings
and LAST are published only after all required tensors are ready. No pointer or
external callback survives the engine return. Full phase fixtures must cover
missing/corrupt assets, load/unload failures, every allocation boundary, cancel,
work limit, and previous session/D/Q/LAST preservation, at actual 32/48 KiB arena
limits. Overlapping engine/leaf/arena pages must be measured before any original
OS acceptance claim; Core's 15-page allowance is unchanged.

## Remaining DSOLVE and INVG audit

The pinned `src/dsolve.cpp` only implements a first-order linear integrating
factor for `q(x)y' + p(x)y = g(x)`. Its `distilly()` loop keeps differentiating
until a residual vanishes, with no local order bound; successful return requires
exactly three peeled coefficients. It divides by q without proving q nonzero,
uses the ordinary symbol `C` for its arbitrary constant, and does not certify
that its two integrals were resolved or that substitution satisfies the original
ODE. Enabling it wholesale would overstate supported ODE scope. A future bounded
adapter should structurally extract affine coefficients in y and y', reject
higher order/nonlinear forms, prove a nonzero leading coefficient on the stated
domain, use an explicit fresh integration constant, require resolved integrals,
then differentiate/substitute the whole solution and prove a zero residual.
Failure to prove a step is unsupported, not an implicit branch choice. Systems,
initial-value singular points and general higher-order ODEs require separate
contracts. No DSOLVE code is enabled by this commit.

`INVG` is an excluded keyword, but ordinary `inv()` already calls `yyinvg()` for
fully numeric matrices; the algorithm has not been removed. Its stack contains
two n*n atom-pointer matrices. Pivoting chooses the first entry not equal to
symbolic zero, so an unknown symbolic expression is not thereby proved nonzero,
and floating-point partial pivoting/condition estimates are absent. Symbolic
`inv()` uses adjugate/determinant and inherits its nonzero-domain condition. A
future explicit INVG restoration should distinguish exact rational elimination
with proven pivots from certified numeric inversion, bound stack/work products,
test A*B and B*A independently, and reject unresolved symbolic pivot conditions
instead of treating them as assumptions. No INVG code is enabled by this commit.
