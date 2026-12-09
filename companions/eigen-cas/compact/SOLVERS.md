# Explicit equation solving

`solve(lhs-rhs,x)` solves a polynomial using exact arithmetic. Text input may
also use `solve(lhs=rhs,x)` or `solve(lhs==rhs,x)`; these outer relations become
residuals before evaluation, so neither assigns the unknown. Explicit unknowns
temporarily hide their prior variable/function bindings and restore them after
success. Phase failures retain the entire previous serialized session.

`solve((r1,r2,...),(x,y,...))` solves a linear system and returns the unique
solution in the declared variable order. Coefficients remain exact (including
rational fractions); coefficients must evaluate to finite real constants.
Unknown symbolic parameters, nonlinear systems, inconsistent systems and
underdetermined systems report specific errors. Overdetermined consistent
systems are accepted. This entry does not enumerate parametric families.

The polynomial entry first checks every factor. The inherited roots algorithm
handles linear and quadratic factors, including products and repeated factors;
an unresolved higher-degree factor now fails the complete solve instead of
returning only another factor's roots. `nroots(polynomial,x)` remains available
for numerical polynomial roots.

`nsolve(residual,x,lower,upper)` performs bracketed binary64 bisection for one
real root. The user supplies an ordered finite interval for a continuous real
function. Endpoints must have opposite signs, or an endpoint must already be a
root. Every evaluation must be finite and real. Both interval convergence and
a residual test are required; a sign change at a pole or a jump is not itself a
root. A finite iteration/work limit can report failure. This does not claim all
roots, an unbounded search, complex roots, or nonlinear system solving.

Natural equation/system documents are exported by the math adapter only inside
an explicit `solve` or `nsolve` call, as residual expressions. Variable slots
and numerical bracket slots stay explicit. A bare natural equation is not an
assignment or an implicit request to guess a variable.

`check_solver.py BUILD` runs the actual generated engine under ASan/UBSan.
Its linear oracle constructs nonsingular rational matrices and independently
multiplies each by a prescribed rational solution. Analytic numerical roots,
relations, restored bindings, incomplete factorization, rank/error boundaries
and cancellation are checked separately. `check_capacity.py BUILD` executes
the actual production ARM engine/math modules with both 32 KiB and 48 KiB work
quotas. These are synthetic-provider tests, not original-OS elapsed timings.
