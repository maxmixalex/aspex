# Persisted previous result

The UI emits `last` for Ans. The compact evaluator stores the previous
successful nonempty result as its actual expression tree in the reserved LAST
slot. Reading `last` returns that value without reevaluating it in subsequently
changed bindings. For example, `x`, then `x=9`, then `last` still returns the
previous symbolic result `x`. An assignment without a printed result preserves
Ans. Before the first result, reading Ans reports `Ans is not available`.

Session export now includes `last=quote(value)`, including full roundtrip
binary64 precision. `eigen_import_session` is the sole replay entry that accepts
this record; it installs the quoted tree without evaluating its contents.
Ordinary `eigen_eval` rejects assigning `last`, defining `last(...)`, indexed
assignment to `last`, or using it as a writable loop variable. Other variable
and function session syntax is unchanged. Historical saves without a result
record still load; their first new successful result creates Ans.

The engine phase imports the saved session before evaluation and commits the
new session only after complete successful export. Expression errors,
cancellation, exhausted memory, output overflow and unrepresentable result
values preserve both earlier variables and Ans. There is no second persistent
copy of a 4096-byte expression or result and no phase-ABI field change.

`check_ans.py BUILD` starts a new sanitized host process for every real engine
phase and passes only the serialized session between them. It checks exact
fractions, symbolic results after rebinding, tensor indexing, strings,
arbitrary-precision integers, float roundtrips, an earlier saved session,
reserved-name errors, and every failure boundary above under 32/48 KiB quotas.
`check_capacity.py BUILD --out OUTPUT` additionally exercises saved Ans through
fresh actual production ARM engine modules and the synthetic OS provider.

## Read-only exact and approximate display

The generated `eigen_cas.h` additionally exposes
`eigen_display_answer(int approximate, char* output, size_t capacity)`.
Pass `0` to print the complete saved value or `1` to convert its numeric
literals and normalize pure elementary arithmetic/functions. A normal exact
evaluation can therefore be followed by approximate display while the session
continues to export its exact `last=quote(...)` record. Switching display modes
requires only session import and this display call, with no reevaluation of the
original input.

The display path does not look up current user variable or function bindings.
For example, after `x+1/3` followed by `x=9`, approximate Ans still contains
`x`, rather than substituting `9`. Unknown functions remain symbolic; quoted
assignment/control syntax is data and cannot execute. Numeric normalization is
restricted to arithmetic, powers, roots, logarithms, exponential, and ordinary
or inverse trigonometric/hyperbolic functions. This is partial approximation of
the saved mathematical value, not a second general evaluator invocation.

Every display uses temporary atom, integer-cache and printer pools. Existing
values are borrowed immutably. The pool metadata lives on the call stack, and
new objects use the **same charged 32/48 KiB heap limit**, including the still
live exact value. The entire temporary allocation list is retired on success,
cancellation, work-limit failure, allocation failure, or output overflow. This
also safely retires partially constructed objects abandoned by the evaluator's
`longjmp`, without traversing them as valid atoms. No second engine heap or
full input/session buffer is reserved.

`EIGEN_OK` returns the rendered text and trailing newline. On a display error,
the output is empty and `eigen_error()` provides the reason; the exact LAST and
all bindings remain available. Call exact display again for fallback. Invalid
arguments return `EIGEN_INVALID`. A nonfinite binary64 intermediate or result
reports `approximation unavailable`, including when a finite exact large
integer overflows conversion. It is never published as a mathematical infinity
or new Ans. A later exact-display attempt can also report a bounded resource
failure; callers must preserve the saved session in that case.

`check_display.py BUILD` checks both heap quotas with ASan/UBSan: repeated
switching, exact and approximate allocation-failure positions, output limits,
in-flight cancellation, an actual quota refusal, later variable/function
rebinding, quoted side effects, complex/tensor values, a large exact integer,
and a fresh import. Every call must retain exactly its entry live-byte count;
each engine reset must release all owners. Its report distinguishes this host
contract from actual ARM/original-OS execution. Before UI integration, link-time
collection can remove this unused API, so an unchanged engine image size must
not be presented as the cost of the enabled feature.

## Read-only variable sources

`eigen_display_variable(const char* name, size_t length, char* output, size_t capacity)`
prints one existing user binding without evaluating its name or value. The
name is an exact byte span, so a caller can refer to the name in a saved
definition without copying or terminating it. Unknown and reserved names fail
without interning a symbol. Function bindings return their body without calling
it. Ans, other bindings, and every live allocation present on entry remain
unchanged on success and on failure.

The returned source uses explicit `list`, `vector`, and `matrix` constructors
where shape requires them. Binary64 literals use round-trip precision, including
negative zero and scientific notation. Successful output ends with a newline;
an editor can omit that final separator when inserting the value into an
assignment. This is source text, so strings include their quotes. Strings which
the ordinary editor grammar cannot represent (control characters, embedded
quotes, or non-ASCII bytes) fail with an empty output instead of exposing the
private `axvalue` persistence codec or altering the saved value. The original
typed session remains the lossless fallback.

The formatter shares the isolated temporary pools and quota of read-only Ans
display. It does not create a second heap, execute user functions, substitute
later variable bindings, or publish LAST. `check_display.py BUILD --bindings`
exercises complete typed values, exact float source, cancellation, missing
names, every observed printer allocation failure, and each insufficient output
capacity under both engine quotas. These are sanitized host tests; the report
does not imply original-OS execution.

The optional companion uses phase version `0x0001000a` for this preview. Opening
a typed variable requests `CAS_UI_BINDING` with a bounded name slice in the
unchanged session. The supervisor allocates one 4096-byte source buffer on
demand, unloads the UI, imports the session in the engine, and calls the read-only
formatter. It then unloads the engine and lends the source to the next UI call.
No AST, engine pointer, or additional full result/session array enters the
persistent view. Its 20 new bytes contain only the request's indices, action,
and status. The matched UI entry and engine request ABI must both be rebuilt.

This phase preserves the input checkpoint, caret, current answer, Ans link,
exact/decimal preference, history, and complete session. The UI renders the
ordinary mathematical source and uses it for explicit Edit at full precision.
It never inserts a clipped value or the private codec. A failed preview keeps
the saved value and permits returning to input or selecting another variable.
The temporary owner is reused for another preview and released before an
ordinary calculation, save, or exit. A failed release ends the application and
leaves cleanup to Core's scope owner instead of loading another module.

`check_binding_phase.py BUILD` runs the matched actual ARM engine and loader in
38 cases across both workspace quotas. It checks every preserved view byte,
session and owner lifetime, exact source, rejected overlapping outputs and
invalid requests, cancellation, exit, work/quota exhaustion, and recovery.
The OS services in this fixture are synthetic; original-OS model acceptance is
a separate run with its own frozen source and artifact identities.
