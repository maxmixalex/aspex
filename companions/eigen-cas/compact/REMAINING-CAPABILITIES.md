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

The pinned upstream `dsolve` was audited with exact inputs. Its `distilly()`
loop does not prove affine dependence, nonzero leading coefficient or complete
solution families; for example, nonlinear derivative trigonometric expressions
can return only a constant. That body remains unused.

Compact now provides the independently implemented, bounded first-order linear
adapter documented in `ODE.md`. Structural induction extracts all three affine
coefficients before evaluation can erase a dependent denominator or invoke an
existing dependent-function definition. A nonzero exact rational leading
coefficient and global real smoothness proofs define its domain. Both returned
primitives and the final solution are differentiated and checked exactly.
An existing independent-variable binding is restored; the dependent function is
not rebound or called; the explicit or default arbitrary constant must be
unused and unbound. Unknown proofs produce an explicit failure.

General systems, nonlinear or higher-order equations, singular intervals,
initial conditions and arbitrary free coefficient parameters remain outside
this initial contract. Elementary integration is also incomplete: supported
input syntax does not guarantee a resolvable primitive. No existing rule or
function is removed to improve ODE performance.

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
