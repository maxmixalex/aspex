# Optional special-function leaves

The compact engine supports `erf(x)`, `erfc(x)`, `besselj(x,n)`,
`bessely(x,n)`, and `Gamma(x)`. Bessel's argument is first and order is second.
Exact inputs preserve symbolic forms and supported exact identities. A floating
argument or explicit `float(...)` requests binary64 evaluation. Read-only Ans
display can also approximate these saved symbolic values without replacing the
complete exact Ans or reevaluating user bindings.

## Numeric modules and ownership

Five independently linked AXRT modules contain the complete newlib closures:
`math-erf`, `math-erfc`, `math-jn`, `math-yn`, and `math-tgamma`. They are appended
to the existing operation enum, preserving every older numeric operation index.
The engine contains the symbolic algorithms and bridge calls, not those libm
implementations. The supervisor opens and validates only the requested module,
closes its file before executable publication, calls it synchronously, and
unloads it after return. Only a binary64 value escapes the call. The module has
no Eigen pointers, callbacks into the engine, allocator, resident worker, or
global lifetime beyond the call; its errno storage is private to the leaf.

An integral-rule stream is closed before loading a numeric module and can be
reopened at its verified offset afterward. This preserves the existing ordinary
thread I/O and publication contract. The leaves do not reenter Eigenmath or the
supervisor while loaded. A missing, truncated, corrupt, or uncloseable optional
resource yields `numeric resource unavailable`; the whole phase then discards
its tentative bindings and leaves the prior serialized session and Ans intact.
Symbolic evaluations which do not need a numeric leaf still work without it.

The Bessel numeric order must be an integer in `[-4096,4096]`. This bounds the
order-dependent loop in the synchronous newlib closure, which has no cooperative
poll inside it. Cancellation remains cooperative at engine boundaries. There
is no new worst-case wall-time or original-model latency claim. General real or
complex noninteger numeric Bessel evaluation is not provided by these leaves;
unsupported orders remain formal unless an existing exact half-integer J
identity applies. All floating arguments must be finite. Numeric Y requires a
positive real argument. Gamma rejects nonpositive integer poles and nonfinite
results. Bessel rejects nonfinite results. Very small finite binary64 results
can underflow to zero; this is an approximate result, not an exact zero proof.

## Exact behavior and corrected identities

- `erf(0)=0`, `erfc(0)=1`, and odd symmetry of erf remain exact. Numeric erf
  calls direct `erf`; it does not subtract erfc from one near zero.
- Gamma of a positive integer is a factorial. Positive and negative
  half-integers use exact rational products with `sqrt(pi)`. Pole checks precede
  recurrence. General positive noninteger symbolic arguments remain Gamma.
- `Gamma(1+x+y)` uses the entire residual sum `(x+y)*Gamma(x+y)`. The analogous
  minus-one recurrence and reflection retain their whole operands.
- `d(bessely(x,0),x)` is `-bessely(x,1)`. The old derivative called Bessel J.
  Negative-order reflection for Y is restricted to integer order: the simple
  parity formula is false for arbitrary negative fractional orders.
- When Bessel's order depends on the differentiation variable, the result
  remains a formal derivative. The engine does not silently omit the order
  derivative or return zero for `d(besselj(1,x),x)`.
- The original `MEQUAL` macro already includes the bignum sign. The J positive
  and negative half-integer branches are retained, including their signed
  tests; the independent exact tests cover both sides and the 3/2 recurrences.

Arguments, intermediate symbolic trees, print buffers, and proof work remain
subject to the selected 32/48 KiB charged engine heap and work/output bounds.
Large exact factorials or recurrences can fail explicitly with resource or
work errors. No larger arena is reserved to enable these functions.

## Independent mathematical checks

`check_special.py BUILD` uses 110-digit Decimal arithmetic, with pi obtained
from Machin's arctangent identity. It checks erf with its power series
([DLMF 7.6.1](https://dlmf.nist.gov/7.6.E1)), integer Bessel J with its defining
series ([DLMF 10.2.2](https://dlmf.nist.gov/10.2.E2)), and Y0 with its
harmonic-number series ([DLMF 10.8.2](https://dlmf.nist.gov/10.8.E2)). It
differentiates the latter series for Y1 and uses the three-term recurrence for
the remaining checked integer orders. Euler's constant is calculated from a
harmonic sum with explicit Euler–Maclaurin corrections, independently of libm.

Gamma reference values come from the
[Euler integral](https://dlmf.nist.gov/5.2.E1). For a positive rational argument
`p/q`, substituting `t=u^q` removes the endpoint singularity and gives
`q*integral(u^(p-1)*exp(-u^q),u,0,infty)`. Composite Simpson values at two
resolutions must agree before they are accepted; the selected rational cases
have negligible tails beyond the finite integration bound. Recurrence supplies
negative noninteger values. Python `math.gamma`, scipy and the production
newlib implementation are not used as the Gamma oracle. Exact integer and
half-integer identities use independent factorial and Fraction arithmetic.

The host contract checks negative/positive arguments and orders, tiny erf
arguments, the positive erfc tail, exact half-integers, derivative identities,
wrong arity, finite/domain/order errors and cancellation. The saved-answer
contract checks exact-to-approximate-to-exact display and preservation after
overflow. ASan/UBSan cover those host paths.

`check_capacity.py BUILD --special --out OUTPUT` executes the actual generated
ARM engine, loader, and newlib AXRTs. Its 60 cases use both 32 and 48 KiB heaps,
check exact leaf-open counts, include the Gaussian definite integral through
the actual rule resource, and require zero live files and allocations after
every phase. The test provider injects missing leaves, zero reads, payload
corruption and close errors, then replays the next phase to verify variables
and Ans. Cancellation and allocator refusal are checked separately. All live
allocations are poisoned when released. No firmware/MMU or physical hardware
operation is involved.

The matched measurements and identities are in `special-evidence.json`.
Engine heap peak, overlapping module/API allocation peak, and actual stack
high-water mark are reported separately. The engine remains below its selected
heap quota, but this alone does not prove original-OS physical page admission.
The largest new numeric leaves occupy five pages each; they overlap the engine
while called. The parent product build must account for the current supervisor,
Core, stack and original OS owners before claiming an original-model pass.
Core is unchanged. This is explicit module loading and is not transparent VM.
