# Natural Math SDK example

This independent MIT app uses the optional `mathui`, `softgfx` and `uikit`
archives. It has no evaluator or CAS engine. `main.c` supplies the invocation's
memory callbacks, creates a 32-node editor with a 256-node ceiling and one undo
step, renders a clipped scrolling math pane, and destroys every dynamic owner
before restoring the original screen.

F1 cycles through fractions, derivatives, integrals, sum/product, a limit,
rectangular matrix, equations, indexed roots, Greek symbols and a complex value.
Arrows move within and between fields. F2 wraps the current field in a root,
F3 squares the current operand atomically, F4 undoes, F5 redoes, and F6/ON exits. Failed operations preserve
the expression and show a status. The pane scrolls in both axes to the cursor.

Build its manifest through the normal SDK app pipeline, just like
`examples/optional-libraries`. The manifest selects only optional application
archives; no new Core service is required. The GUI source is separately
cross-compiled by the natural-math verification command. The production model
and allocator behavior are exercised by the host and ARM926/Thumb contracts
listed in [natural-math.md](../../natural-math.md).

This example is source and executable integration guidance. Its pixels are
application-owned; it is not a claim of original-OS visual acceptance.
