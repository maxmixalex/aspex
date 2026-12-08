# Reloadable CAS screen

`cas_ui_entry(api, view)` owns only the current screen interaction. It returns
`CAS_UI_EVALUATE`, `CAS_UI_SAVE`, `CAS_UI_SAVE_EXIT`, or `CAS_UI_EXIT_UNSAVED`
after the painter and input call stacks have returned. The supervisor performs
the requested work and owns final stock-screen restoration. Intermediate UI
returns never call `managed_redraw`.

`cas_view` contains no pointers. Its expression, answer, history, cursor,
selection, editable math nodes, and keyboard state survive unloading. Each
entry reconstructs its local `axm_tree` and validates bounded strings, control
ranges, history, and the natural tree before acquiring a surface. Incomplete
natural input stays editable; a failed serialization preserves the preceding
expression. Layout nodes, source spans, painters, surfaces, and pixel buffers
remain module-local and can all be released before evaluation.

Natural fractions, powers, roots, 2×2 matrices, integrals and sums use the
existing `ax_mathui` renderer. Result documents retain exact source spans for
subexpression reuse. The matrix builder retains 2–6 rows and columns. Input and
result layout storage share a union because they are consumed sequentially;
cursor movement rebuilds the natural layout after a result was displayed.

The six softkeys expose Evaluate, Insert/Reuse/Recall/Edit/Build, Delete or
Text/Math, Mode, Save and Exit. Physical number keys, decimal, plus, minus,
Delete, Enter, ALPHA and Shift use the same Rev19148 codes as the Shell editor.
ALPHA cycles one character, locked letters, then digits; Shift switches letter
case. An `abc`/`ABC` indicator and `*` for lock reflect the persistent state.
Other operators remain available in the visible character/template picker
until their physical event codes are independently confirmed.

Run the focused reentry check from the repository root:

```sh
python companions/eigen-cas/compact/check_ui.py --captures build/cas-ui-fixtures
```

The ASan/UBSan contract moves the state to another address and poisons the old
copy, exercises all return requests, renders all natural templates, reuses a
result subtree, recalls history, builds a 3×4 matrix, checks physical input,
and rejects malformed state and drawing failures. Optional PGM images come
from the production C renderer through a synthetic public-API surface. They
are not original-OS LCD captures; integrated module execution and LCD review
must be recorded for the exact final application build.
