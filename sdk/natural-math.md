# Natural mathematics SDK

The optional MIT `mathui` archive contains three layers: `ax_mathui.h` owns the
neutral editable model and painter, `ax_mathdoc.h` parses source with exact
spans, and `ax_mathedit.h` adds application-owned dynamic storage, transactions,
selection, undo/redo, viewport following, and a versioned editing checkpoint.
None links an evaluator, GPL source, Runtime service, resident allocation, or
Core registration. Existing `axm_node`/`axm_tree` fields and original enum values
are unchanged. Existing applications only pull the archive members they use.

| Public header | Responsibility and ownership |
| --- | --- |
| `ax_mathui.h` | Caller-owned nodes, validation, neutral/Eigenmath serialization and natural layout/painter callbacks |
| `ax_mathdoc.h` | Bounded source parser, exact byte spans and logical subexpression navigation; the source must outlive this low-level document |
| `ax_mathedit.h` | Allocator-backed editor; copies imported source, manages transactions, caret/selection, history and checkpoints |
| `aspex_unicode.h` | Separate optional `unicode` archive for UTF-8/UTF-16 encoding; no fonts, parser or evaluator |

These headers supply their own `extern "C"` guards. Include them normally from
C or C++; compile the implementation as C and link `libaspex_mathui.a` (and
`libaspex_unicode.a` when used). Application manifests select the archives with
`sdk_libraries`; they do not need to list the four math implementation files.
C++ applications additionally use the [documented C++ profile](cpp-profile.md).
The bundled C++ linkage contract calls the C-built archives directly without a
C++ standard library, exceptions or RTTI.
Use the same ARM ABI for both languages: the pinned bare-metal GCC uses short
enums. The linkage fixture explicitly selects `-fshort-enums` and checks the
42-byte `axm_node` layout before calling the C archive.

The model covers fractions, powers, square/indexed roots, subscripts, grouped
expressions, absolute values, definite/indefinite integrals, derivative orders,
sums/products, directed limits, rectangular matrices, vectors, lists, equations,
systems, complex components, constants, generic functions, and nested forms.
Matrices align each column across all rows; bounds and script fields occupy
separate navigable positions. Root, integral, sum/product and bracket marks are
application-owned lines. Pi, infinity and the 24 named lowercase Greek symbols
use original 5×7 bitmaps drawn through the line callback; each occupies one
six-pixel cell, regardless of its ASCII identifier length. `symbol(theta)` is
the variable `theta`; `constant(i)` is an atomic imaginary unit, serialized to
`sqrt(-1)` for Eigenmath. `constant(e)` becomes `exp(1)`. `constant(ans)`
displays `Ans` and becomes the CAS `last` value, independent of OS Home Ans.
The engine names `infty`/`minfty` import as atomic positive/negative infinity;
the neutral name remains `constant(infinity)`. The ordinary identifier
`infinity` is not silently reinterpreted as an engine constant.

`axme_layout`/`axme_render` use the same natural typography for edited input,
imported results and history. Plain text uses the existing 6×7 ASCII callback;
exponents, subscripts, root indices, derivative orders and operator bounds use
an original 3×5 alphabet drawn through the line callback with four-pixel cells.
Nested scripts keep a five-pixel legibility floor and continue to nest spatially.
Compound bases and operator bodies receive precedence-preserving parentheses;
structure juxtaposition renders a multiplication dot and exports an explicit
asterisk. Contiguous raw text chunks still join without multiplication.
Root bars, integral signs, sums/products and parentheses/braces stretch with their
measured children. Matrix columns align across differently sized nested cells.
The low-level equivalents are `axm_layout_natural` and `axm_render_natural`;
match these two functions. The original `axm_layout`/`axm_render` pair remains
available for callers with custom text measurement.

Unsupported UTF-8 input is rejected without replacing the current document.
Symbol templates and the ASCII neutral vocabulary provide mathematical glyphs
without passing UTF-8 byte lengths to an ASCII painter. Named Greek variables
also become symbols when a source document is imported.
The `unicode` archive does not make arbitrary Unicode valid math input: it
converts bounded code units and reports byte/code-unit counts, not glyph widths.
Its conversions neither add a NUL terminator nor choose replacement characters.
Use `axme_insert_symbol(editor, "theta")` or
`axme_insert_constant(editor, "pi")` for mathematical glyphs. General UI labels
may separately use the [native text service](native-services.md#text-and-language).

## Ownership and limits

Supply allocate/release callbacks to `axme_init`. No allocator is assumed.
Node/box/workspace arrays grow when needed. A node uses 42 bytes on the pinned
ARM ABI (44 on the host), its box uses 44, and validation uses one byte/node.
Imported sources additionally retain four bytes per node for exact spans.
Undo stores only used logical nodes, optional original source and its spans. The initial
history limit is four operations; applications can set 0–32. Allocation or
capacity failure preserves content, cursor and undo state. Growth, temporary
parse trees, compaction and transaction snapshots contribute to peak memory;
`maximum_nodes` is a node ceiling, not a total-heap-byte promise.

A practical embedded starting point is 32 nodes, a ceiling of 256, and one
undo step. The ARM926 fixture's mixed structures, 375-digit value, edits,
checkpoints and undo sequence peaks at 9,280 allocator bytes. The fixture owns
a larger synthetic arena for instrumentation; that arena is not linked into
an application. Every allocation is freed by `axme_destroy` before an overlay
returns. Never retain the editor or its pointers in a resident phase record.

Each low-level text leaf still has 31 bytes. The dynamic editor joins longer
fields with balanced rows, with no added spaces, operators, rounding or digit
loss. Repeated insertion rebalances these rows. The host contract types 4,096
characters one at a time, exports all 4,096 unchanged, then checkpoints and
restores the tree. Such a large field needs a larger caller ceiling (the
contract uses 512 nodes), and its transient peak is higher than the embedded
375-digit case. Limits are explicit: at most 65,534 nodes/source bytes, tree
depth 64, 64 rows/columns, and 32,767 pixels per layout dimension. Geometry or
budget overflow returns a status; it never truncates an expression.

## Editing and preserving unfinished input

`axme_load` parses into the same tree that receives later edits. Fully unsupported
or malformed ASCII syntax becomes balanced raw text and returns
`AXME_FALLBACK`; the exact original source remains available. A successful edit
invalidates that original spelling and produces an unambiguous neutral form.
Allocation failure returns `AXM_FULL` and leaves the previous editor intact.
`AXME_FALLBACK` is a positive success status: render the retained raw text and
let the application decide whether its selected engine accepts it. It does not
certify the syntax or convert it into a supported mathematical structure.
Unsupported non-ASCII bytes return `AXM_UNSUPPORTED` and preserve the old document.

`AXM_OK` is zero; `AXM_INVALID`, `AXM_FULL`, `AXM_RANGE` and
`AXM_UNSUPPORTED` are negative. Check each operation's status before using new
layout/output. Node indices and layout boxes may change after any successful
edit; retain selection through the editor or a checkpoint rather than saving
raw pointers. The allocator must return suitably aligned, disjoint live blocks
or NULL, and its release callback must reliably release each owned block.
Destroy a successfully initialized editor exactly once when its owner exits.

Left/right cross field edges, and up/down use layout positions. Right from a
completed final field reaches the enclosing structure's outside insertion
boundary; Left reenters that structure. Moving to the boundary leaves the tree
and its evaluated expression unchanged. Typing `+3` there creates a row after
the entire fraction/power/function in one transaction. An empty required field
is never inserted just for moving outside. `axme_cursor_position` returns the
correct inside/outside caret coordinates; scrolling and checkpoints preserve
that boundary as well. Select a whole
subtree with `axme_select_node`, or a byte range within a text leaf with
`axme_select_range`. Insertion replaces that selection; wrapping preserves it
as the body of the selected template. With no explicit selection, a template
wraps the complete operand before the caret, preserving surrounding operators.
Thus typing `1 / 3 RIGHT + 1 / 6` exports `1/3+1/6`, and applying power after
`3+4` wraps `4`. The operand scan respects grouped calls, indexing, powers,
postfixes and scientific exponent signs. Long operands cross text-leaf boundaries
without losing digits. Explicit node/range selection still wraps exactly the
selected expression.

`axme_power(exponent)` fills the exponent and leaves the caret outside the
completed power in one undo transaction. `axme_insert_constant` and
`axme_insert_symbol` insert atomic values at the caret, preserve surrounding
text and add explicit multiplication at adjacent operand boundaries. The
original `axme_constant`/`axme_symbol` replace the current field or selected
subtree. `axme_function(name, argument_count)` wraps it as argument zero of a named function and creates real empty additional
arguments in the same undo transaction; the cursor enters the first new argument. Wrapping a substring adds explicit
multiplication at adjacent operand boundaries, so the resulting expression is
not accidentally parsed as a new function identifier. Backspace/delete replace
selected structures atomically. Backspace at an empty field first selects its
parent; a subsequent deletion removes the selected structure. `axme_undo` and
`axme_redo` restore content and editing state. All history is application-owned.

`axme_solve(editor)` prepares an explicit Solve function around the complete
equation or system, with an empty unknown field for a scalar equation or an
empty variable vector for a system. Even a system with one equation retains
that vector shape. The cursor enters the first unknown; no variable name is
guessed and no evaluation occurs. This is one transaction, including the
variable-vector fields, so one Undo restores the original cursor and tree.
An application can call it when Calculate is pressed on an equation, let the
user fill the unknowns, and submit the completed export on the next Calculate.
Non-equation roots return `AXM_UNSUPPORTED` without changing the editor.

Incomplete fields are real empty leaves. Evaluation exports return
`AXM_INVALID` until required fields are filled. Use
`axme_checkpoint_export/import` to cross an overlay boundary or save unfinished
work. This `AXME2` format (also accepting previous `AXME1` checkpoints) encodes the logical tree with two printable tag bytes
per node plus its text, and a short cursor/selection header. It contains no
pointers, ABI padding, font boxes or engine objects. Empty slots remain empty;
no zero is substituted. A 4,096-byte field fits an 8,192-byte checkpoint buffer.
Import checks every length, kind, index, depth, geometry and caller capacity
before replacing the editor. All truncated checkpoints in the host fixture are
rejected atomically. A checkpoint preserves editing structure and raw fallback
bytes; the separately available original source spelling is not duplicated in it.

For a durable draft, first measure the checkpoint with a NULL output, reserve
exactly the returned capacity, and write the completed buffer only on success:

```c
size_t bytes = 0;
int status = axme_checkpoint_export(editor, NULL, 0, &bytes);
if (status == AXM_OK && bytes <= draft_capacity) {
    status = axme_checkpoint_export(editor, draft, draft_capacity, &bytes);
    if (status == AXM_OK) {
        /* Persist bytes - 1 bytes; the final NUL is not part of import length. */
    }
}
/* After initializing a new editor, validate/import the saved bytes: */
status = axme_checkpoint_import(editor, saved_draft, saved_length);
```

The application supplies the file or overlay record and handles its own write
errors. Keep the old durable draft until a complete new one is saved. Import
does not restore undo history; it restores the current editing state. An 8 KiB
buffer is an example budget, not a bound for every 65,534-node tree. Measure
arbitrary checkpoints and reject a draft that exceeds the chosen budget.

## Keyboard integration

The SDK consumes editing commands, not physical key events. An application
maps its own key scheme and modifiers; one user action should call one
transactional operation. The standalone example uses this complete mapping:

| Physical key (`AX_KEY_*`) | Numeric code | Example action |
| --- | --- | --- |
| F1 | 0 | Load the next neutral sample |
| F2 | 1 | `axme_wrap(editor, AXM_ROOT)` |
| F3 | 2 | `axme_power(editor, "2")`, one square/undo transaction |
| F4 / F5 | 3 / 4 | `axme_undo` / `axme_redo` |
| F6 / ON_C | 5 / 46 | Destroy the editor and restore the managed screen |
| UP / RIGHT / LEFT / DOWN | 9 / 10 / 14 / 15 | `axme_move` with the corresponding direction |

A text-entry application maps digits/operators to `axme_insert`, Backspace to
`axme_backspace`, Delete to `axme_delete`, and template keys to `axme_wrap`,
`axme_function` or `axme_container`. Use the atomic square operation above
instead of a wrap followed by a second insertion. Function names and argument
counts are application policy; the SDK does not assign the SIN/COS/TAN keys or
invoke an evaluator. After a successful move or edit, call `axme_scroll` with
the actual pane dimensions, draw at `(-scroll_x, -scroll_y)`, and use
`axme_cursor_position` for the caret. Clip both painter callbacks to the pane.

## Explicit dialects

| Structure | Neutral form | Generic Eigenmath export |
| --- | --- | --- |
| Fraction / power | Parenthesized quotient / power | Same |
| Indexed root | `root(body,index)` | `(body)^(1/(index))` |
| Absolute value | `abs(body)` | Same |
| Derivative | `d(body,var,order)` | Same |
| Integral | `integral(body,var)` / `defint(body,var,lo,hi)` | Same |
| Sum / product | `sum(body,var,lo,hi)` / `product(body,var,lo,hi)` | `sum(var,lo,hi,body)` / `product(var,lo,hi,body)` |
| Limit | `limit(body,var,target,direction)` | Same call; the engine determines its supported forms |
| Equation / system | `eq(left,right)` / `system(...)` | Standalone values unsupported; explicit `solve`/`nsolve` first arguments become residuals |
| List | `list(...)` | Unsupported; never coerced to a tensor |
| Vector / matrix | `vector(...)` / `matrix(vector(...),...)` | Tuples when both tensor axes are representable |
| Singleton tensor axis | Explicit shape retained | Unsupported; never scalar |
| Complex | `complex(real,imaginary)` | `real+imaginary*sqrt(-1)` with explicit grouping |
| Constant / Greek symbol | `constant(i)` / `symbol(theta)` | `sqrt(-1)` / `theta` |
| Infinity | `constant(infinity)` / `-constant(infinity)` | Reserved `infty` / `-infty`; printed `minfty` imports as negative infinity |
| CAS answer | `constant(ans)` | `last` |

`AXME_ASPEX_EIGENMATH` (or low-level `AXM_ASPEX_EIGENMATH`) is a separate,
explicit profile for a compact companion engine with ordered-list and tensor
constructors. It emits `list(...)`, `vector(...)` and
`matrix(vector(...),...)`, preserving singleton axes. A system inside Solve
becomes a vector of residuals, with an explicitly supplied variable vector.
The scalar/aggregate argument orders, constants and other conversions match
the generic Eigenmath profile. Standalone equation/system values remain
unsupported until the caller prepares Solve and the user fills its unknowns.
Selecting this profile does not link, load or provide an engine; a generic
Eigenmath application should continue using `AXME_EIGENMATH`.

Printable quoted strings are retained as text when parsing the natural
dialect, allowing heterogeneous lists to render and round-trip. Unsupported
string encodings retain the existing lossless source fallback. The SDK does
not execute or decode an engine's private value/session representation.

`AXME_SOURCE` returns exact input before edits, then the neutral serialization.
`axme_extract(node)` copies a displayed imported node's exact original byte
span, including internal spacing; generated join nodes fall back to neutral
serialization. `axme_navigate` traverses that same displayed tree using
`AXD_PARENT`, `AXD_FIRST_CHILD`, `AXD_PREVIOUS` and `AXD_NEXT`. Imported
source navigation skips operator joins and long-number chunks: a long number
is one logical operand, and its next sibling is the next source expression. Applications can
therefore use one dynamic editor/painter for input, results and history without
keeping a second fixed-size document scratch buffer. Edits discard original
spans; undo restores them together with the original source. Checkpoints retain
logical structure rather than duplicating the original spelling.

Imported Eigenmath expressions must pass `AXD_PARSE_EIGENMATH` to `axme_load`
(or `axd_parse_ex`). This explicitly distinguishes the engine's aggregate
argument order from the neutral order above, including nested calls, while
preserving exact source spans. `AXME_EIGENMATH` exports the engine order;
`AXME_NEUTRAL` exports the neutral order. When switching an editable expression
to a linear CAS input, use the engine dialect: `AXME_SOURCE` may contain neutral
syntax after an edit. A byte span from an engine source belongs to that original
string, not to a newly serialized neutral or engine string.

An explicit `solve(eq(lhs,rhs),x)` exports `solve(((lhs)-(rhs)),x)`; an explicit
system becomes a tuple of residuals with a separately supplied variable tuple.
`nsolve` preserves the application's explicit lower/upper bounds. The adapter
does not invent variables or intervals, nor convert a standalone equation into
an assignment or an implicit solve request.

`AXME_EIGENMATH` is a deliberate conversion, not an assertion that every model
construct is implemented by the engine. Limits retain their explicit target
and direction (`-1` left, `0` both, `1` right), and unsupported cases remain
engine errors. An equation value cannot silently become an assignment. Unsupported conversion
leaves the output untouched; callers retain source/checkpoint data and explain
that the selected operation has no engine representation.
Measure export capacity with `axme_export(editor, dialect, NULL, 0, &needed)`;
`needed` includes the terminating NUL. A complete output requires at least that
many bytes. Do not submit a previous buffer after a failed export. Dynamic
`axme_export` leaves it unchanged on failure, while the legacy low-level
`axm_serialize_ex` clears it as documented in `ax_mathui.h`. Neither returns a
successful shortened expression. Save unfinished content as a checkpoint when
evaluation export returns `AXM_INVALID` for an empty required field.

`AXD_PARSE_SPACED_PRODUCTS` accepts printed products such as `1/3 x^3` while
retaining their exact source spans. The natural editor also opts into
`AXD_PARSE_NATURAL`, which accepts equation values and signed exponents. The
strict legacy `axd_parse` entry retains its existing grammar. General implicit
multiplication such as `2x` is not invented.

## Build and verification

Select `"mathui"` under `sdk_libraries`, with `standard_c: true`. The
[standalone SDK example](examples/natural-math/README.md) links the model,
software painter and UIKit without a CAS engine.

The extracted SDK contains the example, the standalone ARM verifier, the C++
linkage contract, and the ARM/Thumb editor contract. After installing the
[pinned development inputs](README.md#start-here), run from that extraction:

```sh
python -I apps/build.py --manifest sdk/examples/natural-math/manifest.json \
  --out build/natural-app --dist dist/natural-app
python -I runtime/tools/axf.py verify dist/natural-app/natural-math-0.1.0.axf
python -I sdk/examples/natural-math/check_natural_arm.py --out build/natural-check
python -I sdk/tests/check_mathedit_arm.py --out build/natural-contract
```

Each verifier accepts `--toolchain-prefix /path/to/arm-none-eabi-`. A new output
directory is required by the example verifier. It builds the actual GUI AXF,
executes both relocations and failure paths with synthetic public services,
checks every math-pane pixel against the application's raster, and requires all
allocations to be released. It also links and executes a C++ caller of the
separately C-compiled math and Unicode archives. No engine, firmware, repository
checkout, prebuilt library or optional C++ standard-library package is required.
The ordinary C example itself needs only the C compiler/newlib; the linkage
verifier also invokes the pinned GCC `g++` frontend.

The full repository additionally supplies sanitizer tests:

```sh
python -m unittest tests.test_sdk_extensions tests.test_sdk_libraries
python sdk/tests/check_mathedit_arm.py --out build/natural-math-arm
python sdk/build_libraries.py --library mathui --out build/natural-math
```

Host tests use ASan/UBSan and independently check geometry bounds, reduced
script cells/carets, 24 nested roots, exact source selection, exact digits,
round trips, placeholder checkpoints, range replacement, structural undo/redo,
capacity limits and allocation failure. The ARM926 and Thumb fixtures execute
production instructions with a guarded 16 KiB stack, verify callee-saved
registers and ARM return state, and require zero outstanding allocations.
The current fixture writes at most 4,452 stack bytes (ARM) / 4,652 (Thumb).
These are synthetic public fixtures, not original-OS or physical-device
acceptance evidence. The exact integrated UI must still be measured separately.
