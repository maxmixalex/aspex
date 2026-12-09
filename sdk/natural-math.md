# Natural mathematics SDK

The optional MIT `mathui` archive contains three layers: `ax_mathui.h` owns the
neutral editable model and painter, `ax_mathdoc.h` parses source with exact
spans, and `ax_mathedit.h` adds application-owned dynamic storage, transactions,
selection, undo/redo, viewport following, and a versioned editing checkpoint.
None links an evaluator, GPL source, Runtime service, resident allocation, or
Core registration. Existing `axm_node`/`axm_tree` fields and original enum values
are unchanged. Existing applications only pull the archive members they use.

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

## Explicit dialects

| Structure | Neutral form | Eigenmath export |
| --- | --- | --- |
| Fraction / power | Parenthesized quotient / power | Same |
| Indexed root | `root(body,index)` | `(body)^(1/(index))` |
| Absolute value | `abs(body)` | Same |
| Derivative | `d(body,var,order)` | Same |
| Integral | `integral(body,var)` / `defint(body,var,lo,hi)` | Same |
| Sum / product | `sum` / `product(body,var,lo,hi)` | Same |
| Limit | `limit(body,var,target,direction)` | Same call; the engine determines its supported forms |
| Equation / system | `eq(left,right)` / `system(...)` | Standalone values unsupported; explicit `solve`/`nsolve` first arguments become residuals |
| List | `list(...)` | Unsupported; never coerced to a tensor |
| Vector / matrix | `vector(...)` / `matrix(vector(...),...)` | Tuples when both tensor axes are representable |
| Singleton tensor axis | Explicit shape retained | Unsupported; never scalar |
| Complex | `complex(real,imaginary)` | `real+imaginary*sqrt(-1)` with explicit grouping |
| Constant / Greek symbol | `constant(i)` / `symbol(theta)` | `sqrt(-1)` / `theta` |
| Infinity | `constant(infinity)` / `-constant(infinity)` | Reserved `infty` / `-infty`; printed `minfty` imports as negative infinity |
| CAS answer | `constant(ans)` | `last` |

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

`AXD_PARSE_SPACED_PRODUCTS` accepts printed products such as `1/3 x^3` while
retaining their exact source spans. The natural editor also opts into
`AXD_PARSE_NATURAL`, which accepts equation values and signed exponents. The
strict legacy `axd_parse` entry retains its existing grammar. General implicit
multiplication such as `2x` is not invented.

## Build and verification

Select `"mathui"` under `sdk_libraries`, with `standard_c: true`. The
[standalone SDK example](examples/natural-math/README.md) links the model,
software painter and UIKit without a CAS engine.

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

Imported Eigenmath expressions must pass `AXD_PARSE_EIGENMATH` to `axme_load`
(or `axd_parse_ex`). This explicitly distinguishes Eigenmath's
`sum(index,lower,upper,body)` and `product(index,lower,upper,body)` from the neutral
`sum(body,index,lower,upper)` and `product(body,index,lower,upper)`. The flag keeps
exact source spans and normalizes the displayed fields, including nested calls.
`AXME_EIGENMATH` exports the engine order; `AXME_NEUTRAL` exports the neutral order.
When switching an editable expression to a linear CAS input, use the engine
dialect, since `AXME_SOURCE` may contain neutral syntax after an edit.
