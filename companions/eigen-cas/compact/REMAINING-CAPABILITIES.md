# Remaining compact capability decisions

This audit concerns the pinned Eigenmath source identified in
`EXCLUDED-OPERATIONS.md`. It separates keyword dispatch, already-resident
algorithms and startup definitions. Restoring a dispatch does not itself
establish a safe or mathematically complete operation.

## Inverse and `invg`

`inv()` sends all-numerical matrices, including exact rationals, through
`yyinvg`; it uses adjugate/determinant for symbolic matrices. Upstream `invg()`
always uses Gaussian elimination for a square tensor. Both are already present
in `src/inv.cpp`, so exposing numerical `invg` requires no new algorithm or
optional numerical leaf. However, the symbolic dispatch can introduce pivot
denominators whose nonzero assumptions have not been proved. For a generic 2×2
symbolic matrix the upstream output contains `1/a` and `d-b*c/a`; the ordinary
symbolic inverse is expressed with determinant `a*d-b*c` instead. These are
different intermediate domain conditions.

The old all-numerical path can succeed with NaNs for a nonzero tiny pivot. The
finite input `((1.0e-309,1.0),(1.0,0.0))` exposes this for ordinary `inv` as well
as for an independently re-enabled `invg` dispatch. The isolated probe observes
raw `eigen_eval` success; complete session export can separately reject nonfinite
values. This is a mathematical evaluator defect even when later publication
guards refuse the result. The dedicated repair and evidence are in `INVERSE.md`.

The subsequent `invg` restoration accepts the same real numerical matrix
domain as repaired `inv`, requires one argument and uses the existing Gaussian
dispatch. It supports arbitrary exact rational square matrices within the
ordinary evaluator budget, and mixed binary64 matrices that pass the two-sided
certificate. Symbolic and complex Gaussian inversion remains an explicit domain
error. Ordinary symbolic `inv` is unchanged. A future symbolic extension must
state its conditional-domain behavior; silently substituting the adjugate
algorithm would change the Gaussian operation's meaning.

## Differential equations

The upstream `dsolve` intends to solve `q(x)*y' + p(x)*y = g(x)` by an
integrating factor. `distilly` repeatedly substitutes a dependent expression
and its successive derivatives with zero; `n == 3` is its only final structural
test. It does not prove that the extracted coefficients are independent of y
and y', nor that q is nonzero. Each iteration calls `eval`, which reaches
`eigen_poll` in the port, so this is not an uninterruptible loop. Nevertheless,
an explicit bounded coefficient test is preferable to spending the entire
general work allowance on an unsupported nonlinear expression.

An isolated host build which changes only the disabled dispatch demonstrates:

- `dsolve(d(y(x),x)-1,y(x),x)` returns `x+C` with no existing C binding.
- `dsolve(2*d(y(x),x)+3*y(x)-exp(x),y(x),x)` returns the integrating-factor
  expression `C*exp(-3*x/2)+exp(x)/5`.
- `dsolve(d(y(x),x)+y(x)^2,y(x),x)` reaches a 30,000-poll work limit.
- `dsolve(sin(d(y(x),x)),y(x),x)` returns only C, omitting the nonconstant
  families `k*pi*x+C` for integer k. It is not a general nonlinear ODE solver.
- A prior binding `C=5` makes the first simple affine example fail with division
  by zero. Prior x or y-function bindings also change evaluation/failure.

These are diagnostic observations, not activated product features. Both
32/48 KiB quotas and the existing ASan/UBSan evaluator were used. They justify
keeping the dispatch disabled; no claim about ARM or original-OS behavior is
inferred from them.

A bounded initial implementation can support the whole first-order linear
family with a provably nonzero numerical constant q and arbitrary supported
functions p(x), g(x), without hard-coding particular equations:

1. Accept the raw dependent form `y(x)` and a raw independent symbol x. Replace
   the exact dependent form and its first derivative with private placeholders
   before evaluating coefficients. Reject other derivatives of y and invalid
   variable shapes. Existing x/y bindings must be restored on success and remain
   unchanged in the previous serialized session on every failure.
2. Extract constant, dependent and derivative coefficients, then require exact
   reconstruction of F as `q*V+p*U-g`. Require p, q and g to be free of U/V/y and
   reject unknown or nonlinear residuals. Limit structural work explicitly.
3. Require q to be a proven nonzero numerical constant in the first version.
   Variable q(x) needs a separately stated interval/nonzero-domain contract;
   an arbitrary symbol is not a nonzero proof.
4. Construct the integrating factor using the existing bounded integral engine.
   Verify each returned primitive by differentiation, reject unresolved integral
   forms, and verify the final expression by substitution into the original F.
   Unknown equality is an explicit failure, not a successful solution.
5. Prefer an explicit fourth parameter naming an unbound integration-constant
   symbol. Do not reuse a previously assigned C or scan a fixed constant name
   into an existing session. A three-argument convenience form would need a
   separate, observable fresh-constant convention.

All ASTs, integration-rule resources, work and allocations remain in the existing
engine ownership/transaction mechanisms. There is no numerical-library task
which a small independently loaded leaf would solve here. Before enabling the
operation, independent generated linear families must check substitution with
exact polynomial/exponential coefficient arithmetic, including nonconstant p/g,
binding restoration, unsupported nonlinear/high-order cases, cancellation, OOM,
rule failure and constant collisions. General systems, nonlinear equations and
initial-value problems are outside this first design.

## Vector startup definitions

`cross`, `curl` and `div` are not missing numerical algorithms. They are ordinary
startup function definitions built from indexing, multiplication and derivatives.
The compact transform removes the three definitions along with plot ranges.
Reintroducing them consumes user symbols and retained AST atoms on every fresh
engine/session replay; it does not require a leaf or new Core service.

Replaying the original definitions in the isolated 32 KiB host evaluator works
for exact vectors: cross of `(1,2,3)` and `(4,5,6)` is `(-3,6,-3)`; the curl of
`(x*y,y*z,z*x)` is `(-y,-z,-x)`; and divergence of `(x^2,y^2,z^2)` is
`2*x+2*y+2*z`. The original curl/div forms depend on the current bindings of the
implicit coordinate names x, y and z. With x already assigned, the result changes
because the expression has already been evaluated under that binding.

A restoration should therefore make vector rank/length and coordinate semantics
explicit. Cross requires two rank-one, length-three tensors; it need not accept
ordered heterogeneous lists or silently flatten a matrix. Curl/div should accept
an explicit ordered coordinate vector, validate distinct raw symbols, and use
the same protected variable treatment as other symbolic operations. Existing
function names may already be user-defined because they are currently absent;
startup insertion must not overwrite saved user definitions or invisibly consume
the available symbol budget. A lazy built-in or explicit definition resource
can avoid a permanent startup AST cost, but must be measured before selection.

The removed `trange`, `xrange` and `yrange` definitions serve plotting. Restoring
them alone supplies no plot renderer and is not a prerequisite for the mathematical
operations above. No change to these startup definitions or the phase interface
is made by this audit.
