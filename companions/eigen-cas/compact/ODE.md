# Certified first-order linear differential equations

`dsolve(F,y(x),x[,K])` solves a scalar residual `F = 0`, or a top-level equation,
when it can prove the form `q*y' + p(x)*y = g(x)`. The derivative coefficient q
must simplify to a nonzero exact rational constant. The other coefficients must
be exact, real and globally smooth under the checks below. The result is a
complete one-parameter solution family for this domain, not an initial-value or
general differential-equation solver.

Examples:

| Input | Result |
| --- | --- |
| `dsolve(d(y(x),x)-1,y(x),x)` | `x+C` |
| `dsolve(2*d(y(x),x)+3*y(x)-exp(x),y(x),x,K)` | `K*exp(-3*x/2)+exp(x)/5` |
| `dsolve(d(y(x),x)+2*x*y(x),y(x),x,K)` | `K*exp(-x^2)` |
| `dsolve(d(y(x),x)-exp(-x^2),y(x),x,K)` | `K+sqrt(pi)*erf(x)/2` |
| `dsolve(d(y(x),x)+2*x*y(x)/(1+x^2),y(x),x,K)` | `K/(1+x^2)` |

The independent variable must be a raw symbol and the dependent form must be
exactly a raw one-argument function of that symbol. `d(y(x),x)` and
`derivative(y(x),x[,1])` denote its first derivative. If a user function named
`d` exists, use the explicit `derivative` form. The default constant is C;
provide a distinct fourth symbol when C already has a binding. The constant
must be unbound and must not occur in the equation, including through aliases.
The existing x binding and argument list are restored. An existing y definition
is preserved and is never invoked during coefficient extraction, including
through coefficient aliases. Failures,
cancellation and allocation exhaustion retain the previous serialized session.

`ode_linear` derives the affine coefficients by structural induction over sums
and products. Multiplication of two dependent terms, dependent denominators,
implicit function occurrences and derivatives of another shape are rejected
before evaluation. This avoids accepting an expression merely because three
sampled coefficients happen to fit, or because simplification hid a domain
restriction. Coefficients may resolve ordinary numeric/expression aliases;
cyclic bindings and deep expressions reach the bounded proof limit.

The domain checker permits exact rationals, x, pi, e, sums/products, nonnegative
integer powers, and globally real smooth compositions of exp, sin, cos, sinh,
cosh, tanh, arctan, erf and erfc. General real powers, logarithms and square
roots require a structurally proved positive base (the constant square root of
zero is also allowed). Symbol bindings and aliases are resolved before granting
any smoothness or positivity certificate. The intrinsic pi and exp(1) constants
must not be rebound: integration and differentiation rules introduce them even
when they do not occur in the input. The ordinary user symbol e may still have
an exact real binding. Positivity covers positive constants, exponentials,
cosh, products of positive terms and sums of nonnegative terms with a positive
term. Even nonnegative powers establish nonnegativity. Thus `1+x^2` is a
permitted denominator while `x`, `x^2` and `x^2-1` are not proved nonzero on the
whole real line. This checker is intentionally incomplete: an unproved domain
is an error, never an assumed branch or nonzero condition. Binary64, complex,
piecewise, unknown free coefficients and side-effecting expressions are not
accepted by this exact solver.

The implementation constructs the integrating factor `mu=exp(integral(p/q))`
and returns `(integral(mu*g/q)+K)/mu`. Each primitive must itself have a proved
global real smooth domain, and differentiation must reproduce its integrand
exactly. The entire result must then satisfy `y'+(p/q)*y-g/q=0` exactly.
Unresolved integration, unknown equality or an unsupported primitive fails.
For example, the current integral rules cannot resolve every forced
trigonometric/exponential equation. All existing 161 rules and their order are
retained. This implementation does not claim complete elementary integration.

The proof recursion is bounded to depth 48 and polls the existing work/cancel
mechanism. All ASTs stay in the normal evaluator's collector roots and charged
32/48 KiB heap; there are no external expression caches or retained module
pointers. The integration resource lease and optional elementary-function leaves
use the existing ownership and release paths. This code belongs to the separate
GPL CAS companion and introduces no CAS implementation into the MIT SDK.

`check_ode.py` constructs rational polynomial and exponential-polynomial families
independently. A separate Python Fraction algebra parses the saved result,
differentiates it, proves a zero residual and verifies the arbitrary-constant
coefficient, without using the engine's integration or differentiation code.
It also checks preserved bindings, domain rejections, work/cancel and every
bounded allocation-failure position under both heap quotas. `check_ode_phase.py`
loads the exact production ARM engine through the actual AXRT loader, binds the
ODE dispatch and first-primitive entry to its ELF, validates the complete phase
request and rooted DSOLVE AST, and checks the same exact families plus ownership,
callee-saved registers and the 16 KiB stack. Its OS APIs are synthetic; these
contracts do not establish original-OS or physical-device acceptance.
