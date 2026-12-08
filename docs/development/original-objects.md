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

The `sdk/examples/original-objects` AXF is an original-OS integration probe.
Set `Z:=314159` and `L9:={2,4,8}` in the original environment, then launch the
probe from Shell. It enumerates the58 roots, reads Z and L9 through serviceID9,
and returns314159 only if every value matches. A still-lazy L9 fails explicitly
with `AX_E_UNAVAILABLE`. The caller must record that outcome rather than
reporting the probe as a successful read.
