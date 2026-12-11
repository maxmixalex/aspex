# Natural input and durable editor state

The independent GPL CAS UI now uses the optional MIT `ax_mathedit` component.
Natural input is the default, while Tools retains an explicit linear-input
choice. No editor code, tree, callback or allocator is added to resident Core.
Each UI invocation owns the dynamic editor and releases it before returning
to the supervisor. A versioned logical checkpoint retains incomplete fields,
cursor, subtree selection and structural boundaries across overlay returns.

The physical divide and power keys create structures; Shift+Square creates a
root. Arrows navigate fields and completed outer boundaries. Shift+Up selects
a containing expression. Shift+F3 and Shift+F2 request undo and redo. Function
selection wraps actual argument fields rather than inserting an unfinished
function-name string. Unsupported conversions retain the expression and
report that it cannot be evaluated. They do not reinterpret equations as
assignments.

A physical-key regression exposed an operand-boundary error in the first
integration: `1 / 3, Right, + 1 / 6` incorrectly absorbed the plus into the
second numerator. The shared editor now selects the operand at the caret,
preserving surrounding operators. The resulting CAS source is exactly
`((1)/(3))+((1)/(6))`. Explicit subtree and range selections still apply to the
whole selected expression.

## Saving unfinished work

`editor2.0.cas` and `editor2.1.cas` are private generation-bound draft records.
They contain full input, full result, logical editor checkpoint and plain
display state. A save stages the inactive draft, closes it, independently
reopens it, checks the complete header/payload CRCs and EOF, and only then
publishes the matching `session2.*.cas` generation. Startup accepts only the draft
whose generation exactly matches the restored definitions. An uncommitted
draft cannot replace the editor paired with the earlier session.

Draft I/O streams through a 512-byte buffer and introduces no extra full-sized
heap copy. A failed second read resets editor/result fields while retaining
the independently restored variable definitions. The natural tree is decoded
by the UI on entry; no host pointers, native layout boxes or undo allocation is
persisted. Earlier session files without a draft remain readable. The typed-value
candidate uses draft version 3, session version 2 and history version 2. It may
read the old namespace only when no valid new slot exists; it never overwrites
an old session, draft or history. Equal generation numbers across namespaces
do not pair unrelated data. See [typed values and downgrade safety](../../companions/eigen-cas/compact/VALUES.md).

## Verified scope

The synthetic UI contract runs the production key loop, source conversion,
module re-entry and EN/Chinese text-service contracts with ASan and UBSan. It
accounts for every editor allocation and requires zero live bytes at each UI
return. Long-result and notebook tests preserve all 375 digits and the full
4,095-byte input extent, including corruption beyond a short history preview.

The storage contract covers 3-byte reads, 5-byte writes, complete long draft
payloads, wrong generations, twenty interrupted writes, twenty interrupted
reads, late payload corruption, trailing bytes and uncertain close. The
supervisor contract verifies that draft staging precedes session publication
and that failed saves cannot hand off a result to original Home.

Copied-object import also executes on ARM926 and Thumb with a guarded 16-KiB
stack. Its explicit linear-input fixture traverses the expanded Tools menu;
the extra complete redraws require a 140-million-instruction bound. A bounded
diagnostic of the previous 100-million limit showed forward progress at
check 21 with zero faults, then completion of check 26 before 120 million.
This instruction allowance is not a calculator performance measurement.

These are component and ABI results. Later original-OS key/LCD, saved-draft,
exact/approximate and Chinese-interface observations are recorded in
[CAS product evidence](cas-product-evidence.md), with each exact combination
and failed test plan retained separately. Physical-device and final combined
candidate acceptance remain separate; the component checks alone prove neither.

## Unified input and result layout

Both panes now use `axme_layout` and `axme_render`, including the smaller script
font, stretched delimiters and explicit multiplication between adjacent
structures. The earlier fixed source-document buffer was removed. A separate
application-owned result model retains exact source spans, skips internal
operator/concatenation nodes during navigation and releases all allocations at
the same overlay return boundary as the input editor. Long atomic values keep
their complete paged text view.

Square is one undoable edit. Shift plus the physical negative-sign key inserts
the protected CAS Ans value without replacing adjacent input; it is independent
of original Home Ans. The UI contract now covers nested fractions, fractional
exponents, atomic square/undo, `1+Ans`, full-result pages, exact subexpression
reuse and visible complete upper/lower script glyphs. The real production key
loop passes ASan/UBSan with zero outstanding model allocations after each return.
This remains a synthetic drawing contract, not original-LCD acceptance.

## Lists, shapes and equation preparation

The optional SDK now has an explicit Aspex Eigenmath dialect. It preserves
ordered lists, single-element vectors and one-row/one-column matrices. The
generic Eigenmath dialect remains separate and rejects unsupported shapes.
The list functions and matrix settings in the CAS UI use this explicit
profile; original lists are imported as lists rather than converted to tensors.

Calculate on a completed equation or system prepares one undoable Solve
structure and moves the caret into its unknown field. The user supplies the
unknown or variable vector and then calculates. No variable is guessed, no
equation becomes an assignment, and a named unknown's existing binding is not
substituted into that syntax. The independent SDK-to-engine adapter checks
both product work ceilings and verifies pre-existing variable values afterward.

These changes also isolate persistence formats because ordered values cannot
be replayed safely by an older engine. Incomplete formulas, one-axis matrix
preferences and complete history sessions follow the versioned namespace.
Allocation, save or close failure preserves the earlier committed checkpoint.
The corresponding UI, session, notebook and actual ARM engine checks are
component evidence; the combined candidate still requires original-system
keyboard, LCD, storage and exit acceptance.

## Read-only variable values and matched integration checks

Phase `0x10008` adds an explicit variable-value request. The UI leaves with
`CAS_UI_BINDING`; the supervisor obtains a temporary 4 KiB output buffer and
loads the engine only after the UI's owners have retired. The engine imports
the saved session and formats the selected binding directly. It does not
evaluate the input, intern an unknown name, update Ans or append history.
The value source preserves typed lists, tensor shape and all round-trip
binary64 digits. The UI renders that source with the same mathematical layout
as input and results. The borrowed buffer is freed before a subsequent overlay
change; an uncertain release stops the application lifecycle.

The complete `build-binding-r11-pre1` build has a receipt SHA-256 of
`968d8f24fa6020f16f9c428d254dc6e17e283c5dba18ec61e61a2aec34660366`.
Its read-only formatter passes 600 ASan/UBSan checks and six allocation failures
under both 32 and 48 KiB ceilings. Its matched ARM engine passes 38 binding
phase cases and 184 typed-value/eigensystem cases. Observed fixture stack use
is 1,816 and 3,276 bytes respectively; those figures are not original-system
stack measurements. The supervisor's buffer-ownership checks also pass.

The original-object UI regression now explicitly expects an imported stock
list to remain `list(2,4,8)`, rather than treating it as a vector. It also
exercises `list(2)` and `list()` through the actual production key loop.
ARM and Thumb each pass 352 serializer checks and 28 UI checks with unchanged
register, stack, failed-read, close and rollback requirements. This corrects
the stale integration fixture that had failed CI after typed lists were added;
it does not change the production importer to satisfy the old expectation.

The subsequent `build-inverse-r12-pre1` combines the same preview UI with the
[certified numerical inverse](../../companions/eigen-cas/compact/INVERSE.md).
Its loader requests are 52,959 bytes / 13 pages for the supervisor, 80,655 bytes
/ 20 pages for the UI, and 130,551 bytes / 32 pages for the engine. Compared
with the preview-only r11 engine, this adds 2,904 bytes and stays within the
same 32 pages. The older r10 engine requested 126,567 bytes / 31 pages. These
module requests exclude the separately charged work heap and optional leaves;
they are not a measured combined original-OS peak. Resident Core remains a
separate 61,047-byte / 15-page candidate.

The r12-pre1 complete host engine passes 306 inverse phase cases, including
independent exact-rational residual oracles, both heap ceilings, cancellation,
work exhaustion, allocation failure and subsequent recovery. The repaired
engine resource is SHA-256
`966e8f325d0ed2d4e24e106d1ff5f88734f55b1f36a36803cafba61978e6203e`.
These records identify separate development builds. They do not turn the
older Core29/r8 original-key plan into acceptance of phase `0x10008`, the new
archive helper, or a final Aspex 3.1 release.
