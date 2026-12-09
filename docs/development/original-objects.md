# Original object reads

The optional original-object provider lets an ordinary, zero-argument AXF read
current original variables, lists and matrices. It is selected by service ID9,
version1, with `sdk/include/aspex_objects.h`. Build it explicitly with
`integration/build_runtime.py --experimental-objects`; the flag is recorded in
the build receipt. The default build does not include an enabled provider.
Actual original-OS acceptance remains required before promotion.

The first catalogue contains the 58 fixed roots: A–Z and θ, Z0–Z9, M0–M9,
L0–L9 and Ans. These are the live roots, not an archive of previously saved
values. Named program locals, App-specific symbols and arbitrary expressions
are outside this version. Root enumeration returns copied UTF-16 names and
stable numeric identities. A path follows zero-based list indices without
exposing any original address or retaining an original object.

All calls use the existing foreground resource-scope guard; background
computation workers and a suspended parent scope with live children are
rejected. Original objects are borrowed only within a provider call. The
provider does not invoke the original dispatcher, UI, file loader, poll loop,
allocator, reference-count helpers or arithmetic operators. No callbacks or
original pointers escape. Reading depends on the original foreground
invocation keeping its object manager and object graph valid, the same trusted
lifetime supplied to the existing original service boundaries; this API does
not claim to validate arbitrary memory or isolate a hostile application.

`inspect` copies the kind, availability, list/string length and matrix shape.
`number` copies an integer, finite real or finite complex value. Signed40-bit
integers are decoded without calling original conversion routines. Real and
imaginary parts use an SDK-owned sign, exponent and fifteen decimal digits, so
conversion to binary floating point is not forced. `matrix_number` decodes the
original packed twelve-digit cells, preserving real or complex values.
`string` copies a caller-selected UTF-16 slice, without appending a terminator;
its original length and terminator are checked. Numeric destinations are
published only after the complete read and representation checks succeed.
`ax_decimal_i32` offers a checked exact integer conversion; a fraction or
out-of-range value leaves its destination unchanged.

Original lists may be represented by a lazy file-backed placeholder. Inspecting
one returns `AX_E_UNAVAILABLE` with `state == AX_OBJECT_LAZY`. Other reads return
`AX_E_UNAVAILABLE` without manufacturing an empty list or substituting an old
file. The original list getter loads and deserializes the list, which can enter
the original throwing allocator; this provider deliberately does not call it.
Loading an original list, mutation, writeback and arithmetic require separate
ownership and failure contracts.

The revision19148 adapter follows the roots used by the original USB exporter:

| Roots | Manager offset | Original export branch |
| --- | ---: | ---: |
| A–Z, θ | `0x624` | `0x13F692` |
| Z0–Z9 | `0x690` | `0x13F646` |
| M0–M9 | `0x8E0` | `0x13F72C` |
| L0–L9 | `0x908` | `0x13F6DA` |
| Ans | `0x24` | original settings callback `0x10AEA8` |

The manager pointer is at `0x91A4`. The original list getter at `0x10B01F`
checks the lazy marker before calling file read/deserialization; the provider
recognizes that marker only for the fixed list roots. It does not interpret
numeric flag bits as list state. Original integer extraction at `0x137005`,
list constructors at `0x136525`/`0x136563`, and real/complex constructors at
`0x1366FD`/`0x136777` establish the copied layouts. The packed matrix form is
confirmed by the non-allocating conversion boundaries at `0x1B0977` and
`0x1B08FF`.

`tests.test_objects` executes host C contracts with ASan and UBSan: all58 root
names; positive/negative real values; signed40-bit bounds; exact32-bit
conversion and fraction rejection; list bounds and nested UTF-16 strings;
real/complex matrix coordinates and overflow; lazy and missing roots; failed
reads; unchanged numeric outputs and original storage; foreground and parent
scope rejection. Independent private ARM926 execution of the exact original
numeric routines checks twelve values including314159, the32-bit endpoints and
the40-bit endpoints, without any original allocation/free or lifetime call.
That focused firmware execution is not original-OS acceptance.

The `sdk/examples/original-objects` version0.2 AXF is an original-OS integration
probe for four independently prepared roots:

| Root | Ordinal | Required copied value |
| --- | ---: | --- |
| Z | 25 | Scalar314159, zero imaginary part |
| Z0 | 27 | Complex value with real part2 and imaginary part3 |
| M1 | 38 | Real2×2 matrix with rows1,2 and3,4 |
| L9 | 56 | Three-element list2,4,8 |

It enumerates all58 roots, checks the scalar and complex value, copies all four
matrix cells with zero-based coordinates, and then inspects and reads the list.
A cold lazy list returns `AX_E_UNAVAILABLE` after the first three roots have
been checked. A different value returns `AX_E_DIRTY`. Neither outcome opens a
confirmation view or produces a Home result.

Only after all four values match does the app show the copied expectations and
offer **Send** and **Cancel**. Send returns the verified Z text `314159` through
the existing `AX_RESULT_HOME_INPUT` contract. Core copies the static application
text before retiring its image; Bootstrap inserts it only into a validated
empty original Home editor after all application, Shell and Core owners have
retired. It does not evaluate or store that text. Cancel, ON, or a Runtime
without Home exchange returns an ordinary zero result. The app uses no heap;
its manifest retains an8KiB foreground stack.

The host integration test links this exact app, UIKit and the actual copied
object provider. It checks all four values, explicit Send/Cancel/ON behavior,
unsupported Home exchange, malformed service flags, each value mismatch, lazy
list rejection and failure at every original-memory read. Failed reads never
draw a success view or produce a Home result, and the original fixture bytes
remain unchanged. ARM packaging and those host tests are not original-OS
persistence evidence.

## Save and independent cold-read gate

The pending original-OS gate uses ordinary front-panel input to store the four
values. It records the exact input edges, the original Home identity and
independent read-only root decodes, then completes the original save/OFF path.
No debugger write, synthetic evaluator call or direct root replacement is part
of this procedure. A second model process must start from that saved checkpoint,
with the checkpoint's full raw and compressed hashes recorded, before the SDK
probe is invoked.

The first cold root observation must precede any normal UI evaluation of Z,
Z0, M1 or L9. If the list is already available, the exact copied cells and list
elements can be compared with the independent root decoder, followed by the
normal Home result handoff and another save/OFF. If L9 is lazy, preserve that
first result as an incomplete cold-read capability. Evaluating L9 normally and
repeating the probe is useful to locate the missing loading boundary, but it
does not close the requirement that an application read a saved list without
the user first opening it.

A future loading service requires a separately verified contract for the
existing original getter: file backing, original allocation/exception handling,
temporary references, synchronization and retirement must all be bounded.
Calling that getter merely because its address is known is insufficient.
Version1 remains a synchronous copy of available live objects while that
independent cold-start evidence and loading contract are being established.
