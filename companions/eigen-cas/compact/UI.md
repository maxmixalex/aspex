# CAS screen and controls

The screen keeps Expression above Result, with eight-pixel mathematical margins,
light gray section bands, and the shared six-key footer. Input is left aligned;
complete mathematical results are right aligned. Short results, including 1/2,
use a 2× bitmap painter when the whole expression fits. Selection and longer
results use the normal scale and pan to the selected field. The source string
is unchanged by layout or scaling.

A single value wider than the 240-pixel mathematical pane automatically wraps
at 40 characters. All 158 digits of `100!` fit in four rows with ordinary input;
natural input leaves three rows, so the same result has two pages. The Result
band shows current/total pages. Up/Down pages directly from Calculate when there
is more than one page; Use result offers First to return to the beginning.
F2 reuses the exact selected source when it fits the 256-character editor. Wrapping does not change the saved
answer, the Text/2D preference, or compound-expression selection and panning.

超过数学区域宽度的单个数值会自动按每行40个字符换行。普通输入布局可用四行
完整显示 `100!` 的158位；自然输入布局保留三行，因此分为两页。结果栏显示
当前页与总页，多页时可直接在计算页用上下键翻页；“使用结果”中可按“首页”返回
开头。自动换行保留原始结果、保存内容和文本/二维偏好，复合式仍可二维选取和平移。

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
Edit input, Matrix, or Original objects. Seven menu rows remain visible; the
window scrolls to the eighth item without covering the softkeys. F1 or Enter selects.
F4, F6, or ON backs out of this menu
without clearing the expression or exiting. Function, template, and history
pickers show two or three entries and their position in the list. Natural input
and structural editing retain a 38-pixel pane so integral and sum bounds remain
visible; result-text paging follows the remaining three or four rows. Literal expressions
and function names keep their exact case, including with the ASCII fallback.

While Tools is open, F5 Memory opens the workspace selector. Up/Down chooses
32 KiB or 48 KiB, F1/Enter applies, and F6/ON cancels without changing the
previous choice. Applying preserves the expression, result and current variables.
F5 Save on the calculation screen persists the choice with the session; older
sessions default to 32 KiB. This is the engine's allocation ceiling. The original
allocator can refuse memory before it is reached; failure returns to the UI with
the previous bindings intact. There is no automatic repeat or silent budget change.

工具页按 F5“空间”选择 32 KiB 或 48 KiB，上下选择，F1 应用，F6 或 ON 取消。
应用后保留当前算式、结果和变量；回计算页保存会话后，下次启动保留所选值。
旧会话默认使用 32 KiB。这是计算引擎的分配上限，并非可用物理内存读数；
原厂分配器仍可能提前拒绝，失败后回到界面并保留原有变量，不会自动重复计算。

Tools F2 Home is available when the platform offers the optional input handoff.
It accepts a complete successful result of at most 30 printable ASCII characters,
including a verified History recall. A single trailing display newline is removed;
multiline, long and failed results are rejected. A confirmation shows the complete
text: F1/Enter saves the session and exits CAS, while F6/ON/F4 cancels back to Tools.
If saving fails, CAS stays open with the result and variables intact. The original
Home target is checked again by the platform, so a nonempty input is preserved.
Insertion never evaluates the text; the user chooses whether to press Enter in
the original OS. CAS and original-OS expression syntax can differ, so the original
OS still decides whether an inserted expression is supported.

平台提供可选的主页交接功能时，工具页 F2“主页”可发送不超过 30 个可打印
ASCII 字符的完整成功结果，也支持历史记录中的成功结果。确认页显示完整文本；
F1 或确认键保存会话并退出 CAS，F6、ON 或 F4 返回工具页。保存失败时保留
当前结果和变量并停留在 CAS。原厂输入框必须为空；填入后不会自动执行，
由用户决定是否在原厂界面按确认键计算。两种系统的表达式语法可能不同。

| Control | Action outside the Tools menu |
| --- | --- |
| F1 / Enter | Evaluate; return to Calculate so the new result is visible |
| F2 | Insert symbol/function/template, reuse result, recall history, edit selection, or build matrix |
| F3 / Delete | Delete input; F3 in Use result switches Text / 2D, or First for a long single value; F3 in complete History restores that calculation and its variables |
| F4 | Open Tools |
| F5 | Save session and history |
| F6 | Save and exit; after a reported save failure, exit without saving |
| ON | Clear the expression |
| Left / Right | Move the input cursor or selected mathematical field |
| Up / Down | Choose a picker item; multi-page results page directly in Calculate or Use result |

Use result retains exact source spans for subexpression reuse. Arrows traverse
its expression tree; F2 copies the selected source into the expression. Edit
input similarly selects a source span or natural field for replacement. The
matrix builder accepts 2–6 rows and columns: Up/Down changes rows, Left/Right
changes columns, and Build creates the editable matrix. Natural fractions,
powers, roots, 2×2 matrices, integrals, and sums use `ax_mathui`; result documents
use `ax_mathdoc`.

History keeps eight complete successful calculations, including separate records
for repeated expressions. Recall restores the full input and answer without
changing current variables; Vars explicitly restores that record's replayable
variable snapshot too. Dual checked files preserve history across launches.
Unknown or insufficient storage keeps the current result and reports that
complete history is unavailable. All history paging/cache/file owners belong to
the UI overlay and are released before calculation. See [NOTEBOOK.md](NOTEBOOK.md)
for exact limits, failure behavior and validation.

Original objects reads the original OS's current A–Z/theta, Z0–Z9, M0–M9,
L0–L9 and Ans roots through optional public service ID9. Up/Down chooses a root;
Left/Right or F3 changes the group. F1/Enter or F2 copies the selected value into
the Expression field. F4 returns to Tools; F6 or ON cancels the picker. Copying
does not evaluate, write a variable, or load a saved value into the original
OS. Current live values use ID9 version 1 copied-value callbacks. With the
optional ID9 version 2 reader, a currently lazy L0–L9 value is shown as a
saved list and can be copied directly from its validated read-only stream.
An unsaved live value never falls back to an older file. Without the optional
reader, lazy lists retain the instruction to open the value in the original
OS first; the other CAS tools continue to work.

Supported values are finite real/integer/complex scalars, flat numeric lists
with 2–16 elements, and numeric matrices containing at most 16 elements with
both dimensions at least two. The complete literal must fit the existing
256-character expression limit. Empty lists, singleton dimensions, nested or
mixed-type lists and other original object types are rejected. In particular,
`(x)` and `zero(1)` are scalars in this Eigenmath grammar; the importer never
silently changes a one-element container into a scalar. Exact copied decimal
digits become integers and powers of ten, not rounded binary floating point.
Complex values use `sqrt(-1)` so a user binding of `i` cannot change the value.

All object reads build a complete temporary literal before the input is
replaced. A failed read, malformed value, unsupported shape, cancellation or
capacity error preserves the expression and the original value. Saved-list
imports use a 560-byte stack reader with a 512-byte cache, capped at 4096 input
bytes, 33 serialized nodes and depth 2 before applying the stricter numeric
shape and expression limits above. The current root identity and stream length
are checked even on cache hits. Its scoped file is closed before publishing
the literal; a failed close also preserves the input and consumes the token
without retry. No reader or file owner survives the Copy action. No original
object pointer is exposed by ID9. Its scoped Core table is borrowed only during
the UI phase and cleared at every return; this adds no supervisor state,
resident allocation or callback. Importing a value does not guarantee that a
later expensive calculation will fit the unchanged engine budget.

Natural input uses the readable `Natural / 自然` mode label in the Expression
header. Alphabetic input still shows its case and lock state in that position.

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

`cas_ui_entry_session(api, view, session)` performs screen interaction and
checked history I/O. The two-argument `cas_ui_entry` remains a fixture-compatible
entry with complete history disabled. It returns
`CAS_UI_EVALUATE`, `CAS_UI_SAVE`, `CAS_UI_SAVE_EXIT`, `CAS_UI_EXIT_UNSAVED`, or
`CAS_UI_SEND_HOME`
after its drawing and input stacks have unwound and temporary history owners
have been released. Internal phase ABI `0x10003` includes the two plain history
flags, selected heap ceiling and complete-result validity; the 9,380-byte host `cas_view` (9,252 bytes on
ARM) contains no pointers. Matched supervisor and UI
resources must be rebuilt together. Each entry validates it and reconstructs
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
Switching between the 24- and 38-pixel input panes also repaints the complete
canvas, so the old gray Result band cannot remain over mathematical digits.
Frames with an unchanged pane height retain differential canvas drawing.

Run the focused check from the repository root:

```sh
python companions/eigen-cas/compact/check_ui.py --captures build/cas-ui-fixtures
python companions/eigen-cas/compact/check_objects.py --out build/cas-object-contract
python companions/eigen-cas/compact/check_supervisor.py build/cas-compact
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
Home checks include absent capability, explicit confirmation and cancellation,
all accepted length boundaries, invalid characters, failed-result refusal and
both font languages. The supervisor contract injects a failed session save,
requires reentry with the old definitions/result intact, then permits only an
explicit retry after all phase owners have retired. The private entry contract
checks the static answer lifetime and suppresses Home intent after application
failure, missing capability or a later invocation without a new request.
Within one UI invocation, the fixture reuses a long result, clears natural
input, inserts a template, and opens/closes the native-font Tools overlay.
Every input/result/title/footer pixel must equal a fresh complete repaint, with
every long-value glyph checked; only the transient status message cleared by
Save is excluded. A same-height cursor movement must retain differential drawing.
The copied-object contracts cover malformed discovery, exact decimal/complex
text, list/matrix shape, every failed element read and bounded atomic output.
Saved-list contracts execute the real bounded SDK decoder, including reversed
serialized element order, stale pointer words, every cache identity check,
open/read/short-read/close errors, malformed numbers, structural limits,
insufficient input space, a missing v2 service, and live-value precedence.
They require unchanged input through close and a successful copy after failure.
The ARM926 and Thumb fixtures execute both the production serializer and the
UI Copy/Cancel paths with the existing 16 KiB stack, including saved-list copy,
close failure and recovery, and the eighth-menu row's actual raster bounds.
Providers and framebuffer are synthetic; they do
not replace actual original-OS acceptance of a matched candidate.

Optional PGM images are production C renderer fixtures on a synthetic public
surface. They are not original-OS LCD captures. The optional-font fixture checks
localized text requests and bounds; it does not fabricate original or Chinese
glyph images. Original-OS visual acceptance, native font appearance, and final
module image/BSS measurements belong to the exact integrated build.
