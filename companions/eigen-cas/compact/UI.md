# CAS screen and controls

The screen keeps Expression above Result, with eight-pixel mathematical margins,
light gray section bands, and the shared six-key footer. Input is left aligned;
complete mathematical results are right aligned. Short results, including 1/2,
use a 2× bitmap painter when the whole expression fits. Selection and longer
results use the normal scale and pan to the selected field. The source string
is unchanged by layout or scaling.

Result parsing accepts the engine's space-separated products, including the
actual output `1/3 x^3` from `integral(x^2,x)`. These retain two-dimensional
fractions and powers instead of silently falling back to linear text. An
immediately adjacent opening parenthesis denotes a function call; a space
before it denotes multiplication, matching the engine's scanner. Exact source
spans, including those spaces, remain available for selection and reuse.

结果解析支持引擎以空格分隔的乘积，例如 `integral(x^2,x)` 实际输出的 `1/3 x^3`，
保留分式与幂的二维排版。名称紧邻左括号时表示函数调用；中间有空格时表示乘法，
与引擎扫描器一致。选取和复用子表达式时保留原始文本及空格。

The default Calculate screen offers a compact symbol strip. F4 opens a visible
Tools menu; Up/Down chooses Calculate, Functions, Use result, Templates, History,
Edit input, or Matrix. F1 or Enter selects. F4, F6, or ON backs out of this menu
without clearing the expression or exiting. Function, template, and history
pickers show two or three entries and their position in the list. Natural input
and structural editing retain a 38-pixel pane so integral and sum bounds remain
visible; result-text paging follows the remaining three or four rows. Literal expressions
and function names keep their exact case, including with the ASCII fallback.

| Control | Action outside the Tools menu |
| --- | --- |
| F1 / Enter | Evaluate; return to Calculate so the new result is visible |
| F2 | Insert symbol/function/template, reuse result, recall history, edit selection, or build matrix |
| F3 / Delete | Delete input; F3 in Use result switches Text / 2D |
| F4 | Open Tools |
| F5 | Save session and history |
| F6 | Save and exit; after a reported save failure, exit without saving |
| ON | Clear the expression |
| Left / Right | Move the input cursor or selected mathematical field |
| Up / Down | Choose a picker item; in result Text view, change page |

Use result retains exact source spans for subexpression reuse. Arrows traverse
its expression tree; F2 copies the selected source into the expression. Edit
input similarly selects a source span or natural field for replacement. The
matrix builder accepts 2–6 rows and columns: Up/Down changes rows, Left/Right
changes columns, and Build creates the editable matrix. Natural fractions,
powers, roots, 2×2 matrices, integrals, and sums use `ax_mathui`; result documents
use `ax_mathdoc`.

Physical digits, decimal, addition, subtraction, multiplication, division,
parentheses, comma, power, negative, Delete, Enter, ALPHA, and Shift are enabled.
The verified additional Rev19148 physical events are:

| Event | Unmodified insertion |
| --- | --- |
| 35 | `*` |
| 30 | `/` |
| 28 / 29 | `(` / `)` |
| 31 | `,` |
| 27 | `^` |
| 49 | `-` |
| 26 | `^2` |

ALPHA translation takes precedence over these insertions. ALPHA cycles one
letter, locked letters, then ordinary input; lowercase is the initial state.
Shift switches case. The `abc` / `ABC` indicator and `*` lock marker use the
mathematical bitmap font so the fallback retains their case and punctuation.
Keyboard state survives unloading, as do the expression, answer, history,
selection, cursor, and editable math nodes.

Chrome uses the optional original-font service through the allocation-free
SDK UIKit. It follows the original OS English or Chinese setting, including
tool names, softkeys, and UI-owned messages. When that service is unavailable
or unsuitable, the screen uses bounded English bitmap labels. Mathematical
notation remains on the application-owned monochrome canvas. The active
packed LCD mode uses only its four uniform codes, 0/2/4/7.

`cas_ui_entry(api, view)` performs only screen interaction. It returns
`CAS_UI_EVALUATE`, `CAS_UI_SAVE`, `CAS_UI_SAVE_EXIT`, or `CAS_UI_EXIT_UNSAVED`
after its drawing and input stacks have unwound. The 9,364-byte `cas_view` ABI
is unchanged and contains no pointers. Each entry validates it and reconstructs
its local math tree; incomplete natural input remains editable and a failed
serialization preserves the previous expression. Layout/source-span scratch,
font contexts, the transient Tools menu, and both pixel buffers remain local
to the unloadable UI module. No heap allocation, resident registration, or
callback escapes a return.

Drawing completes in this order: monochrome canvas, gray/native-font chrome,
then `display_present`. A native-font overlay that covers the canvas forces a
complete repaint on the next frame, preventing stale selection pixels when a
menu closes. Every completed frame is presented before the next key wait or
evaluation request. The supervisor alone owns final original-screen restoration;
UI phase returns never call `managed_redraw`.

Run the focused check from the repository root:

```sh
python companions/eigen-cas/compact/check_ui.py --captures build/cas-ui-fixtures
```

The ASan/UBSan fixture relocates the POD state and poisons its old address,
exercises every return request and natural template, reuses an exact result
subtree, recalls history, edits bounded matrices, and checks visible-menu
selection/cancellation without stale gray. Real physical-event sequences type
`factor(x^4-1)` and `d(x^3,x)`, all ordinary operators, square, one-shot ALPHA,
locked ALPHA, and a case change across reentry. It also covers maximum-length
history, invalid state, drawing failures, and English/Chinese native-font
requests at the maximum supported line height. Each key wait checks that all
drawing, including native text, preceded the latest presentation.

Optional PGM images are production C renderer fixtures on a synthetic public
surface. They are not original-OS LCD captures. The optional-font fixture checks
localized text requests and bounds; it does not fabricate original or Chinese
glyph images. Original-OS visual acceptance, native font appearance, and final
module image/BSS measurements belong to the exact integrated build.
