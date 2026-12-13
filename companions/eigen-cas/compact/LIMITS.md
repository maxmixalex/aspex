# Bounded exact symbolic limits

The compact profile enables `limit(body, variable, point[, direction])` through
its own `compact_limit.cpp`. The variable must be explicit. Direction `-1`
means approach from below, `+1` from above, and omitted/`0` means both sides.
For `infty` or `minfty`, direction must be omitted/`0`; the target determines
the side after the reciprocal-variable transformation. The SDK's natural limit
template exports these arguments without silently substituting a numerical
sample.

This implementation certifies a restricted class of limits. It is not a
general asymptotic solver, a numerical extrapolator, or a restored copy of the
upstream limit algorithm.

## Mathematical certificate

Taylor expansion for an analytic function gives coefficients
`f^(n)(a)/n!` ([NIST DLMF 1.10.1](https://dlmf.nist.gov/1.10.E1)).
If the first nonzero numerator and denominator coefficients have orders `m`
and `n`, their quotient has leading term
`(P^(m)(a)/m!)/(Q^(n)(a)/n!) * (x-a)^(m-n)`.
Consequently `m>n` gives zero, `m=n` gives the derivative ratio, and `m<n`
gives a pole whose sign follows its coefficient and the parity of `n-m`.
An odd pole has different left and right limits; an even pole has the same
signed infinite limit. Left/right conventions follow
[DLMF 1.4(ii)](https://dlmf.nist.gov/1.4.ii).

The implementation first proves the local analyticity and domain requirements,
then computes exact derivatives. It examines orders 0 through 32. Exhaustion
is explicitly **undetermined**, never an assumption that later coefficients
vanish. A literal zero expression is distinguished from an expression whose
first 33 evaluated coefficients happen to be zero.

## Accepted expressions and domain checks

At a finite exact real point, the supported language includes rational
constants, ordinary formal parameters, arithmetic, integer powers, and analytic
compositions of `exp`, `sin`, `cos`, `sinh`, `cosh`. `log`, `sqrt`, and general
powers require a proved positive real base at the point. Products and nested
powers inside those bases receive additional positivity checks before the
upstream simplifier can distribute a logarithm or root across them.

The original expression is checked **before** normalization. Every original
negative or zero integer power must have a proved punctured domain. Its base
is normalized to an analytic quotient, and finite zero orders must be proved
for both numerator and denominator. Thus cancelling `(b*x)/(b*x)` cannot
silently assume the unknown parameter `b` is nonzero. Continuity and a proved
first nonzero coefficient establish a sufficiently small interval in which
these divisors exist and do not vanish except possibly at the approach point.
This analysis concerns the input expression tree; it cannot reconstruct domain
information already discarded by an earlier independent assignment/evaluation.

After normalization, the resulting numerator and denominator must each be
analytic at the point. A denominator with nonzero value permits direct exact
substitution. Otherwise both zero orders must be certified. When a sign or
zero test is needed, only exact rational signs, `pi`/`exp(1)`, and conservative
structural sign rules are used. Unknown coefficients, mixed-sign symbolic
constants, and unresolved zero tests produce an explicit proof error. No
floating approximation decides zero, nonzero, domain, or pole sign.

At infinity, the original variable-dependent syntax and the normalized
expression must both be rational functions. Variable-independent analytic
coefficients can remain symbolic subject to the same domain/sign proofs.
Substitution `x=1/t` maps positive infinity to `t -> 0+` and negative infinity
to `t -> 0-`. Checking the original syntax prevents a cancelled expression
such as `sqrt(1-x)/sqrt(1-x)` from inventing a real domain near positive infinity.

Examples with exact results:

| Input | Result |
| --- | --- |
| `limit(sin(x)/x,x,0)` | `1` |
| `limit((1-cos(x))/x^2,x,0)` | `1/2` |
| `limit((sqrt(1+x)-1)/x,x,0)` | `1/2` |
| `limit((sin(x)-x+x^3/6)/x^5,x,0)` | `1/120` |
| `limit(1/x,x,0,1)` | `infty` |
| `limit(1/x,x,0,-1)` | `minfty` |
| `limit(-1/x^2,x,0)` | `minfty` |
| `limit((3*x^2+2)/(x^2-1),x,infty)` | `3` |

## Explicit boundaries

- `limit(1/x,x,0)` reports that the left and right limits differ.
- Piecewise expressions (`test`, `abs`, floor/ceiling and similar operations)
  are outside the certified language, including cases whose answer is easy.
- Root/logarithm branch endpoints such as `sqrt(x)` at zero are unsupported,
  even for a specified side. `sqrt(x^2)` at a negative point is conservatively
  rejected because the retained upstream simplifier distributes nested powers.
- Essential/oscillatory singularities such as `exp(1/x)` and `sin(1/x)` are
  rejected. Removable singularities nested inside elementary function
  arguments can also exceed the local-analytic checker; no heuristic fallback
  is used.
- Floating literals or bindings containing them are rejected; use exact
  fractions. Unproved symbolic approach points, variable-dependent points,
  tensor inputs, side effects and unsupported function calls are rejected.
- `limit(sin(x)/x^33,x,0)` reports order-budget exhaustion. It does not
  manufacture zero or infinity after inspecting too few terms.
- Depth, memory, work and cancellation budgets retain their ordinary explicit
  failure semantics.

`infty` and `minfty` use the existing engine atoms and cannot be rebound.
Supported atomic arithmetic preserves their signs; indeterminate forms such as
opposing infinite sums, zero times infinity and infinity to power zero are
errors. A binary64 overflow is not one of these exact infinity atoms. The SDK
keeps its neutral `constant(infinity)` semantics and displays the same infinity
glyph for the reserved engine atoms.

The chosen variable's value and function argument binding are restored after a
successful limit. The ordinary phase transaction preserves the previous
serialized bindings and Ans after errors, cancellation or allocation failure.
On an error, `eigen_eval` resets its temporary engine; it does not perform an
in-place binding rollback. `engine.c` imports the saved session into a fresh
phase, exports only after `EIGEN_OK`, and copies that complete candidate into
the caller's session only after export succeeds. A longjmp can therefore skip
the local limit restore without publishing the temporary variable binding.
The host contract explicitly replays the following phase after a proof error,
mid-proof cancellation and `limit(2^200000*x,x,0)` exhausting either heap. It
checks both `x=7` and `x(t)=t+2`, including the function argument list and Ans.
No MMU, exception vector, NAND locking, Core image, or runtime ABI change is
involved. This is explicit symbolic evaluation, not transparent virtual memory.

## Reproducible validation

`check_limits.py BUILD` compares expanded polynomials constructed independently
with Python `Fraction` and binomial arithmetic against the engine's derivative
algorithm. It covers nonzero points, both sides, removable zeros and poles,
elementary identities, infinity, unknown-coefficient/domain counterexamples,
binding restoration, and failed/cancelled session transactions with ASan/UBSan.

`check_capacity.py BUILD --limits --out OUTPUT` runs a separate 56-case branch
against the actual generated ARM engine and math AXRT modules, with both
32/48 KiB working heaps and a guarded 16 KiB stack. The synthetic OS provider
also checks unchanged Ans/bindings after error, cancellation and allocator
failure and requires all owners to be released. It is not an original-OS timing
or physical-device acceptance run. The normal capacity contract remains a
separate unchanged case sequence.
