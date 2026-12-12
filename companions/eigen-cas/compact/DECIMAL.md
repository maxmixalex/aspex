# Exact decimal input and stable binary64 replay

The compact engine uses `decimal.cpp` for floating literals. The pinned upstream
`mystrtod` accumulated decimal digits in binary64 and multiplied by approximate
powers of ten. A 17-digit session spelling could consequently change by one ulp
when imported into the next engine phase. This was observed on the actual ARM
engine with an eigensolver vector component: `0.70710678118654746` became
`0.70710678118654735`. The new parser uses the existing charged integer backend;
it does not link newlib's allocating `strtod` implementation.

The existing language scanner still determines which tokens are floating
literals. For example, use `1.0e3` rather than an integer followed by `e3`.
`prepare_decimal.py` changes only floating conversion, floating unary-minus's
zero fast path, and negative-zero printing. Ordinary integer and exact rational
parsing, the mathematical test for a negative number, and mathematical infinity
atoms keep their existing meanings. Session export inserts a decimal point
before a scientific exponent when `%g` has omitted it: `1e+20` becomes
`1.0e+20`. Otherwise even correctly rounded digits would replay as a different
expression under the existing scanner grammar. Insertion uses the existing
100-byte formatter buffer; binary64's 17-digit finite spelling has ample room.

## Rounding argument

After removing leading and trailing decimal zeros, the input is represented as
an exact positive rational `a/b`, plus an independent sign bit. Decimal exponent
and significant-digit count classify values that are certainly overflowing or
rounding to zero before constructing a large power of ten. Borderline decimal
orders 308 and -324 proceed through exact conversion.

The bit-length difference of a and b is corrected by one exact shifted-integer
comparison, giving `e = floor(log2(a/b))`. The rounding quantum is `2^(e-52)` for
normal results, or `2^-1074` for the subnormal region. Shifting the numerator or
denominator converts rounding to an integer division with exact quotient q and
remainder r. Compare `2*r` with the divisor: increment q when greater, or on an
exact tie when q is odd. This is round to nearest, ties to even; no floating
operation participates in that decision.

A rounded significand carry advances the exponent. A subnormal carry naturally
becomes the smallest normal bit pattern. Overflow beyond the largest finite
rounding interval is an explicit evaluation error, not an infinity result.
Underflow rounds to signed zero. Both the parser and session printer preserve
negative zero, including repeated fresh-engine imports.

## Bounds and ownership

The conversion accepts at most 4,096 bytes; the current product expression
buffer allows 4,095 characters plus its terminator. Exponent accumulation
saturates once its magnitude is already decisive for this input bound. Leading
and trailing zeros do not inflate the coefficient. For d retained decimal
digits, `ceil(10*d/96)` 32-bit limbs suffice because `10/3 > log2(10)`.
That coefficient buffer is allocated once, and groups of at most nine digits
are appended in place with 64-bit multiply/carry. No complete second input
buffer and no allocation per digit or group is needed.

The exact power, shifted operands and division temporaries use the established
tracked integer allocator. Input size and the decimal-order check bound these
integers; every allocation is charged against the selected engine heap.
Coefficient groups and inner limb blocks poll, as do the integer arithmetic
primitives. Allocation failure or cancellation uses the existing evaluation
transaction: no new variables or LAST are exported, all engine allocations are
retired, and the following evaluation can proceed. No external callback or
allocation is added to the public Core ABI.

## Independent validation

Run after a matching compact build:

```sh
ASPEX_COMPACT_JOBS=1 python companions/eigen-cas/compact/check_decimal.py BUILD
```

The driver forms exact midpoint rationals independently with Python `Fraction`.
It checks both neighboring sides of ties near one, zero/subnormal, the
subnormal/normal boundary, and finite overflow. Known and seeded-random finite
binary64 words are exported as 17-digit inputs and compared bit for bit. The
cases also include signs, long decimals through the full product input bound,
and very long positive/negative exponents. A host ASan/UBSan engine checks two
fresh-session replays, every injected allocation boundary, cancellation, and
subsequent recovery. The fixture disables LeakSanitizer under this ptrace host;
its engine ownership and zero-live-byte checks remain active.

The ARM fixture uses the actual generated engine AXRT, production supervisor
and loader at both 32 and 48 KiB complete engine heap quotas. A separately
compiled layout probe supplies the LAST symbol index and atom offsets; the
observer reads the actual eight-byte LAST payload before export. Thus the ARM
oracle does not infer parser correctness from a decimal rendering or reuse the
production parser. It checks fresh-engine replay, statuses, zero live bytes,
stack return and callee-saved registers. The report records the build receipt,
current oracle hash, compile commands, layout and fixture ELF identity.

The first complete run with all three replay fixes passed 99 host inputs,
83 injected allocation boundaries, cancellation/recovery, and 390 actual ARM
literal/replay phases. The largest tracked engine peak was 15,677 bytes in
both heap configurations. One Unicorn instance executes the full C fixture;
there is no per-case emulator/hook cycle. The complete Python process peaked
at 537,504 KiB RSS and exited after writing its report, so this long instruction
test should not overlap a memory-constrained original-OS model run.

These are host sanitizer and actual ARM instruction executions with a synthetic
OS API provider. They establish neither original-OS Guest elapsed time nor
original allocator physical-page availability.
