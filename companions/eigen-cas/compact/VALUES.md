# Ordered lists and explicit tensor shapes

This GPL companion extension gives the compact engine distinct ordered lists
and constructors that retain every tensor axis. The optional MIT math editor
has its own syntax tree; it neither includes these engine files nor links this
implementation into the runtime.

| Input | Value and indexing |
| --- | --- |
| `list()` | Empty ordered list |
| `list(1,"label",vector(2),list(3))` | Four heterogeneous list items; duplicates and order are retained |
| `vector(7)` | Rank one, length one; `last[1]` is `7` |
| `matrix(vector(7))` | Rank two, shape 1×1; `last[1,1]` is `7` |
| `matrix(vector(1,2,3))` | Shape 1×3 |
| `matrix(vector(1),vector(2))` | Shape 2×1 |
| `tensor(vector(1,2,1),vector(4,5))` | Rank three, explicit dimensions and row-major cells |

Vectors and matrix rows must be nonempty. Matrix rows must have equal length.
Tensor cells are scalar expressions; nested lists, strings and ragged data
belong in a list. An ordinary multi-element tuple retains its existing tensor
meaning. A parenthesized scalar does not acquire a tensor dimension.

`length(list)` and `length(vector)` return item counts. Use `rank` and `dim`
for matrices and higher-rank tensors. `item(list,index)` and `list[index]` use
one-based indices. `append(list,value)` adds one item, including a nested list;
`concat(list1,list2,...)` joins item sequences. Indexed assignment copies the
list spine, so assigning `a[1]` does not change an earlier `b=a` value. Lists
cannot participate in scalar/tensor arithmetic without explicit item selection.
These constructor and operation names are reserved.

`solve(vector(equation,...),vector(unknown,...))` reads these vector arguments
as syntax before evaluating a residual. It does not execute an equality as an
assignment or replace a named unknown with its old binding. A variable vector
always produces a solution vector, including one unknown; an explicitly
scalar variable retains the existing scalar result. The supported system
solver remains exact linear algebra; a one-equation system does not silently
switch to the scalar polynomial solver.

Stored list items are values. Reading a list does not reevaluate its symbols or
calls in newer variable bindings. The explicit `float` operation visits list
items recursively. The separate read-only Ans display also visits them, using
its existing pure-function and binding guards; toggling display never changes
the exact answer, variable bindings or saved session.

## Text output and persistence

Ordinary tensors whose axes all have length at least two keep the established
tuple output. A singleton axis uses an explicit `vector`, `matrix` or `tensor`
constructor, so displayed text can be reused without losing rank or shape.
Lists use `list(...)`, and ordinary string items retain their quotes. A string
containing a quote or line break uses the lossless value form described below.

Session replay must distinguish a tensor value from an unevaluated call such
as `quote(vector(7))`. It must also preserve a floating value's bits and the
identity of list values. Values that require this distinction are serialized
inside the existing `quote(...)` replay form using `axvalue("1...")`. The
versioned encoding represents rationals, finite binary64 values, symbols,
strings, lists, tensors and proper expression lists. It is a value decoder: it
does not execute functions or read current bindings. Literal `axvalue` calls
are encoded as expression data, avoiding an ambiguity with the replay marker.

The encoding uses explicit counts, hexadecimal bytes and integer words; it is
independent of host byte order and pointer width. Negative zero and subnormal
floating values round-trip bit for bit. The decoder rejects unsupported
versions, trailing data, invalid counts, noncanonical rationals, nonfinite
doubles, embedded NULs, invalid new symbol names, malformed dimensions and
nesting beyond 28 levels. The existing caller-provided input/output capacities
and configured engine heap remain in force. It never truncates a saved value
or substitutes a scalar for an unsupported shape.

## Integration and verification

Apply `transform_values` from `prepare_values.py` once, immediately after
`transform_display`. Each source replacement has one strict anchor. The
transform adds private builtin symbols, so every generated engine translation
unit must be rebuilt together. It changes no `cas_host` callback, phase POD,
Core ABI or runtime service. A generic Eigenmath SDK dialect must continue to
reject unsupported shapes; only a caller explicitly selecting this compact
extension may emit the new constructors.

Run `check_values.py BUILD` against a matching generated build receipt. It
checks all bound engine sources, compiles one job at a time and runs the real
engine under ASan/UBSan with 32 and 48 KiB quotas. The contract covers tensor
rank/shape and operations, heterogeneous and empty lists, list assignment,
function/session replay, literal constructor calls, exact floating bits,
malformed input, every measured import/display allocation failure, display
cancellation and output exhaustion. Display checks require unchanged session
text and live bytes; reset/import-failure checks require zero retained owners.
This host contract is independent of original-OS model acceptance.

## Files and downgrade safety

The compact application writes this capability into a separate persistent
namespace. Session files are `session2.0.cas` / `session2.1.cas`, with the
`ECS2` magic and format version 2. Generation, complete payload length, CRC and
exact end-of-file remain mandatory. Matching drafts use `editor2.*.cas` with
draft version 3; complete history records use `history2.*.cas` with version 2.
These histories also contain typed session snapshots and therefore require the
same isolation. Draft version 3 additionally preserves one-row/one-column
matrix preferences.

If neither new slot is valid, the application may read the earlier
`session.*.cas`, `editor.*.cas` and `history.*.cas` formats. It never writes to
those old names. Migration stages a new draft and commits a new session
generation; a failed write or close leaves the old checkpoint available. The
draft reader follows the format namespace of the session that actually loaded,
so equal generation numbers cannot select an unrelated draft. Once a valid new
session or history exists it takes precedence over the old lineage, without
comparing generations across formats.

An older application discovers only its preserved old files. Even if a new
file is manually copied to an old name, its magic/version fails the old
reader's check before replay. Older applications must not be given the raw
exported session text containing `axvalue`; that text is a matched-engine
transport, not a cross-version interchange format. Unknown future file
versions are rejected and may recover an earlier valid checkpoint. The
application does not merge later edits made independently by old and new
versions.
