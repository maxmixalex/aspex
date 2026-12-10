# Compact CAS calculation interface

The optional GPL companion owns this interface and both math editors; the MIT
math SDK contains no engine. Phase `0x10006` carries only plain values. There
are no UI trees, painter pointers, undo blocks or preview caches in the resident
supervisor. The 4096-byte input/result extents and 8192-byte logical draft remain
unchanged. The main natural view uses one header, a thin input/result separator,
and six softkeys; the old Symbols strip appears only in Linear input, where it
still chooses punctuation. Complete wide results use seven text rows per page.

| Action | Keys | Behavior |
| --- | --- | --- |
| Calculate exact | Enter or F1 | Publishes a complete exact Ans |
| Calculate decimal | Shift Enter | Saves exact Ans, then displays a read-only approximation |
| Result focus | Shift Down | Toggles input/result focus in both input styles |
| Exact / Decimal | F1 in result focus | Reads complete saved Ans; does not evaluate the input or add history |
| Reuse result | F2 in result focus | Copies the selected exact source, or the complete wide result |
| Math templates | F2 in natural input, or Shift Math | Fractions, roots, bounds, derivatives, sums, limits, matrices and equations |
| Functions | Math; Left/Right category | Algebra, calculus, trig, powers/logs, matrices, complex values |
| Common functions | SIN/COS/TAN/LN/LOG | Atomic operand wrappers; LOG exports `log(arg)/log(10)` |
| Shift functions | Shift SIN/COS/TAN/LN | Inverse trig / exponential |
| Square / square root | Square / Shift Square | One undoable structured action |
| Power / indexed root | Power / Shift Power | Natural power or root with an editable exponent/index; Shift key 18 also opens an indexed root |
| Undo / redo | Shift F3 / Shift F2 | Restores one complete last structured edit |
| Select parent | Shift Up | Selects a whole expression for wrapping |
| Ans | Shift (-) | Uses the protected CAS Ans, independently of Home |
| Variables | Vars, or Tools → Variables | Full definitions, 2D value preview, Use/Edit/New/Delete |

Variable Edit selects the full value in a normal assignment, ready to replace;
Calc commits that assignment. Function definitions retain their parameter list.
Delete requires the menu's explicit Delete confirmation and removes only that
replay definition. Ans never appears among editable variables. The value preview
uses the existing document model, without another full-size persistent buffer.

History reads and validates the complete saved record before rendering input
and answer with the shared natural model. Its temporary source buffer is at most
4096 bytes and is freed within the frame. Recall leaves current variables alone;
`+ Vars` restores the saved variable snapshot explicitly. The record distinguishes
exact and decimal displays without dropping any saved input, answer or session.
Historical results recalled without their variables are not falsely associated
with the current Ans; recalculate before toggling their exact/decimal display.

Draft `ECED` v2 retains the existing 64-byte header. Its checked flags preserve
answer mode, association with Ans and error display. Version 1 drafts still load.
Exact syntax offsets refer to the same source string actually sent to the engine.
On a syntax error, that source opens in Linear input with the offending byte
selected (or the caret at end of input). Domain, memory, cancellation and output
errors have no invented location. None of these paths commits partial bindings.

## Acceptance inputs

[product-acceptance.json](product-acceptance.json) is the compact, numeric-key
manifest for original-OS model acceptance. `check_ui.py --captures DIR` executes
the mathematical recipes through the real UI loop and emits `product-keys.jsonl`
with its resulting CAS source and structured caret field. These are synthetic
public-API checks, not original-OS LCD acceptance. Every recipe starts in natural
Calculate mode with Alpha unlocked and x unbound. `factorial-200` deliberately
switches to Linear input for the factorial punctuation; restore Natural input
before starting another natural recipe. Shift affects letter case only while
Alpha is active, so selecting a parent does not change the next variable name.

The manifest includes exact source and mathematical expectations for fractions,
fraction exponents, cube roots, definite integrals, a second derivative of
`sin(x^2)`, sums/products, a removable rational limit, a matrix cell edit, explicit
`solve(eq(...),x)`, and all 375 digits of `200!`. Stateful flows cover result reuse,
Exact/Decimal, Shift Enter, history and variable management. The second derivative
sequence uses Right twice when entering the prefilled order field: the first
Right enters before its default `1`, and the second advances past it for Delete.

Run `check_product_phase.py BUILD` for fresh-engine exact/decimal transactions at
32 and 48 KiB, including symbolic Ans after later binding changes, approximation
overflow of 200!, and verified syntax/domain error offsets. Run `check_ui.py`,
`check_session.py`, `check_notebook.py` and `check_notebook_arm.py` for keyboard,
full-source rendering, draft migration, record validation, and ARM/Thumb ownership.

## Additional certified commands

The Calculus category includes **Linear ODE**, inserting `dsolve(`. Its natural
function template has four fields, so the arbitrary constant is explicit. Use
`dsolve(F,y(x),x,K)` within the domain described in `ODE.md`.

Matrices includes **Gaussian inverse**, **Symmetric eigenvalues** and
**Symmetric eigenvectors**, inserting `invg(`, `eigenval(` and `eigenvec(`.
Gaussian inversion requires a square real numerical matrix. Eigenvalues and
eigenvectors use the optional real symmetric numerical solver with certified
residuals. Existing function IDs and category order remain unchanged.
