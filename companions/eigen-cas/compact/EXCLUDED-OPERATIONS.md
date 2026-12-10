# Compact capability audit

This audit uses the pinned `gbl08ma/eigenmath` commit
`8be989f00f2f6f37989bb7fd2e75a83f882fdc49`, with every input verified against
`../SOURCE.json`. Exclusion of a keyword does not necessarily remove every
algorithm reachable through another keyword. Likewise, a source file's presence
does not establish a complete or reliable feature.

| Operation or family | Pinned implementation and current disposition |
| --- | --- |
| `limit` | `src/limit.cpp` exists behind `HAS_LIMIT_SOLVER`, but the normal port omits the file. Its fixed `taylorprec=5` path and reciprocal substitutions do not establish an adequate order/domain/side certificate. Compact now supplies the bounded replacement described in `LIMITS.md`; it does not activate this old implementation. |
| `BESSELJ`, `BESSELY` | Restored with optional integer-order `jn`/`yn` AXRTs, finite/domain checks and numeric order bounded to 4096. Exact half-integer J recurrences retain the upstream signed `MEQUAL` semantics. Corrected the Y0 derivative, restricted negative-order Y reflection to integers, and preserved formal derivatives when the order depends on the variable. Independent series/recurrence and actual ARM checks are in `SPECIAL-FUNCTIONS.md`. |
| `ERF`, `ERFC` | Restored with optional direct `erf`/`erfc` AXRTs, finite argument checks and exact zero values. Direct erf avoids the upstream `1-erfc(x)` cancellation near zero. Independent high-precision series test small arguments and tails. Gaussian integration rules can now return erf. |
| `GAMMA` | Restored exact positive integers and half-integers, corrected whole-sum recurrences, and an optional numeric `tgamma` AXRT. Poles and nonfinite results fail explicitly. Exact factorial/Fraction tests and an independently integrated Euler integral check the values. Other symbolic arguments can remain formal Gamma expressions. |
| `EIGEN`, `EIGENVAL`, `EIGENVEC` | Restored in phase 10007 through the optional certified symmetric-matrix leaf, replacing the upstream path that continued after 100 unsuccessful sweeps. Checked extents, explicit convergence/accuracy failure, immutable input, status-returning cancellation, D/Q/LAST transactions and 32/48 KiB complete arenas are verified; see `EIGENSYM.md`. This remains a real symmetric numerical eigensolver, not a generic nonsymmetric or exact algebraic eigensolver. |
| `DSOLVE` | Still excluded. The upstream integrating-factor implementation does not establish linearity merely by accepting three extracted coefficients. Its derivative loop reaches the port's work/cancel checks, but nonlinear cases can exhaust that work budget or return an incomplete solution family. Existing variable/function/constant bindings also affect the computation. A bounded, explicitly verified first-order linear design is described in `REMAINING-CAPABILITIES.md`; the upstream body is not enabled. |
| `INVG` | Restored for square real numerical matrices. Pure rational input retains exact Gaussian elimination; mixed binary64 input uses the certified inverse described in `INVERSE.md`. It requires exactly one argument. Symbolic and complex entries fail explicitly because their Gaussian pivot conditions are not established; ordinary symbolic `inv` keeps its existing adjugate path. This is a documented numerical domain, not an unconditional symbolic alias. |

Hermite, Laguerre and Legendre were restored separately with exact independent
polynomial oracles. Explicit polynomial/linear-system `solve` and bracketed
`nsolve` were implemented and tested separately; they are not supplied by
silently treating an equation as assignment. See `SOLVERS.md`.

Relevant normalized source SHA-256 values:

| Source | SHA-256 |
| --- | --- |
| `src/limit.cpp` | `29dde29982d96b4548ada418783d17a6758bc114be43b43eb6663e544d6655d9` |
| `src/eigen.cpp` | `5727d58234ba8f526d6a45e94fe370bece3178dc573eb506dccd1794a2880676` |
| `src/dsolve.cpp` | `fe6f4db25f17d32957c7d98a55647896f29a8e8ce7e2805a52af4f79e0f00813` |
| `src/gamma.cpp` | `682342ed4e240181ea51fc9b87c23f2e3dceef5ddbf489cd13735a3e7f1a050e` |
| `src/erf.cpp` | `60f6f4f4965e8b13c68b9e1e43d27d42542cec34aebf705577e2cd480e26c4d9` |
| `src/erfc.cpp` | `76ab759be7d6d373608a0f9b09b675c196db88fd7d6777d48adda3a00a121808` |
| `src/besselj.cpp` | `6a637843d6ee1f2e35cb4bd287100ae25115aba715fc4162627702bd07b59e5a` |
| `src/bessely.cpp` | `435c4ca577957ea8e820fc4839e3f13c953023485f350fdc10fabe4c9dd2756c` |
| `src/inv.cpp` | `f755323cd455dc6fbeb16c5dfb2cf0aaf8e344207cf6b4e1e1f25622fdcf1da9` |

Any optional numerical leaf still requires actual matched ARM module checks and
measurement of overlapping engine/leaf/working-memory allocations. The Core
15-page budget is not increased to make a companion pass, and quota success
alone is not evidence of sufficient original-OS physical pages. Explicit data
paging and separately loaded numeric modules do not constitute transparent VM.
