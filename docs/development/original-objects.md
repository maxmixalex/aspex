# Original object reads

The optional original-object provider lets an ordinary, zero-argument AXF read
current original variables, lists and matrices. Service ID9 version1 supplies
live copies; the optional version2 tail supplies read-only backing streams for
current lazy fixed lists. Both use `sdk/include/aspex_objects.h`. Build it explicitly with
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

The original-OS gate uses ordinary front-panel input to store the four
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

The actual revision19148 model gate is now recorded separately from the v2
implementation. Ordinary UI input created all four values and completed
save/OFF. On an independent cold start, v1 copied Z, Z0 and all M1 cells exactly;
L9 was genuinely lazy and returned -6. Normal original `L9` evaluation then
read a68B `L9.hplist`, closed its file, deserialized three values and published
a new live root. A second SDK invocation copied all four roots and sent only
unevaluated `314159` to empty Home input after every owner retired. The30-step
run completed normal save/OFF. This proves the diagnostic UI-load path, not
cold SDK list support or physical-device acceptance.

The private evidence is bound by whole-run audit SHA256
`989062ff5a540bb7743e96332f0f1bad661dc0021141db5ae938eec44777e93a`
and saved file SHA256
`da1f6b507960e56c34a3ee3118883c37954addcf81b9bb0b7f0afc0e87dbebfa`.
The audit independently replayed1,632,164 continuous RSP records,386 CPU
boundaries,364 memory packets, all137 copied SDK outputs, the native file and
publication chain, actual release erasure, and the normal save/OFF profile.
Original firmware, raw media, journals and serialized pointer bytes remain
private; synthetic public fixtures contain none of them.

## Version2 read-only backing

Version1's24B ARM table and exact version1 query remain unchanged. Version2
returns a28B table containing that same24B prefix and `open_backing`. Its20B
`ax_object_backing` result names a fixed-root identity, format, exact length and
ordinary scope-owned file token. Only a currently lazy L0–L9 root is eligible.
A missing root fails; a live nonlazy root never falls back to an older file.

Core opens the fixed read-only `A:/Ln.hplist` path and never changes the
working directory, invokes the throwing getter, frees a placeholder, allocates
an original object or publishes a new root. The original getter and independent
archive enumeration both opened the relative `L9.hplist` in drive A's root.
The original directory-setup spelling does not establish a `data` subdirectory:
an exact-firmware ARM parser replay resolves that spelling to the drive root.
Core30126's attempted `A:/data/L9.hplist` returned an original directory error;
the SDK correctly returned `AX_E_IO`, published no token or value, and released
its temporary owner. Core30127 removes that unsupported directory component.
The corrected absolute path still requires its own original-OS execution gate.
The failed cold30126 run is retained as failure evidence and has no normal
save/OFF checkpoint; it is not relabeled as cold-reader acceptance.

A backing descriptor adds12B of identity state to the ordinary44B ARM file
owner, for56B total. Root address, all four header bytes and saved file length
are checked around I/O. Any mismatch permanently invalidates that token with
`AX_E_DIRTY`; a cached application must check `file_size` before committing a
value. Reads, seeks, size queries and close use existing foreground scope
checks. The token is read-only, blocks USB handover like every open scope file,
and cannot open while that scope's storage is host-owned. Close consumes the
token even when reporting an I/O failure. Scope exit closes an abandoned token
through the existing original-file owner; no application callback is retained.

The original getter frees the old placeholder before allocating/reading the
file and can throw. Calling it from an application cannot meet this contract.
The v2 path therefore copies a saved representation only while the matching
live lazy root remains authoritative. It does not claim general original
object loading, mutation, transactions or access to unsaved disk snapshots.

## Bounded SDK reader

Select `"sdk_libraries": ["objects"]` and include `ax_object_reader.h`.
`ax_object_reader` occupies560B on ARM, including a512B cache, and uses no heap.
The caller chooses `max_bytes`, `max_nodes` and `max_depth` (at most16).
`open` checks the whole structural stream before exposing it; every access
checks identity/length again, including cache hits. Numeric and string outputs
remain unchanged on failure. Structural or I/O errors latch until close;
selection range/type errors leave a valid reader usable.

```c
struct ax_object_reader reader = {0};
const struct ax_object_reader_limits limits = {65536, 4096, 8};
ax_status status = ax_object_reader_open(&reader, api, AX_OBJECT_ROOT_LIST + 9, &limits);
if (!status) {
    ax_u32 index = 0;
    struct ax_object_path path = {AX_OBJECT_ROOT_LIST + 9, 1, &index};
    struct ax_object_number number = {.size = sizeof(number)};
    status = ax_object_reader_number(&reader, &path, &number);
    /* Use number only after success; always consume the file token. */
    ax_status closed = ax_object_reader_close(&reader);
    if (closed) status = closed;
}
```

The reader supports the independently inspected revision19148 serialization:

| Kind | Saved extent and interpretation |
| --- | --- |
| Real0 |16B; fifteen decimal coefficient digits and signed exponent |
| Integer1 |8B; signed40-bit integer |
| String2 |8+2×lengthB; UTF-16 units and checked zero terminator |
| Complex3 |32B; two real representations |
| Matrix4 |16+rows×columns×strideB; stride8 for real,16 for complex |
| List6 |8+4×countB header, then serialized child subtrees **last to first** |

List pointer words are ignored. Checked arithmetic bounds every extent and
matrix dimension. Unknown kinds fail with `AX_E_TYPE`; unsupported/nonfinite
numeric representations never become a fabricated number. An iterative
counter stack bounds traversal; no recursive C call follows nested lists.
`string` copies at most64 UTF-16 units per call. Format support for these kinds
has public synthetic host/ARM coverage; the native saved-file observation
above specifically covers a three-real list, not every possible original type.

The version0.3 four-root probe preserves v1 copying for live values and uses
this reader only after v1 reports L9 lazy. Its explicit limits are4096B,
64nodes and depth4. It closes backing before showing Send/Cancel. A backing
failure shows a bilingual unavailable message and offers Back without a Home
result. The8KiB declared app stack remains unchanged.

`tests.test_objects_backing` combines production Core copying and file owners
under ASan/UBSan, including identity changes during open/read/seek/size, sticky
invalidation, USB/suspended-scope rejection, file write denial, close failure and
scope cleanup. `tests.test_sdk_object_reader` covers reverse/nested lists,
complex matrix cells, Unicode slices, cache boundaries, every truncation of a
mixed fixture, explicit limits, I/O failures and unchanged cached output.
`tests.test_sdk_object_reader_arm` executes those contracts as actual ARM
instructions at two independently linked addresses and checks callee-saved
registers, exact SP restoration and8KiB stack guards. These tests use synthetic
files, not the original OS.

The Core30126 candidate requests60,919B (60,704B initialized +144B BSS
+71B loader/alignment), still15ordinary4KiB pages. This is864B above30125;
521B remain inside its fifteenth page. The optional SDK reader resides only in
applications that select it. Actual cold v2 reading, unchanged lazy-root
identity, scope retirement and normal Home/save/OFF are pending a fresh,
exact-binary original-OS gate; host/ARM results do not close that gate.
