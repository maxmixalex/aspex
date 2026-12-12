# Natural Math SDK example

This independent MIT app uses the optional `mathui`, `softgfx` and `uikit`
archives. It has no evaluator or CAS engine. `main.c` supplies the invocation's
memory callbacks, creates a 32-node editor with a 256-node ceiling and one undo
step, renders a clipped scrolling math pane, and destroys every dynamic owner
before restoring the original screen.

F1 cycles through fractions, derivatives, integrals, sum/product, a limit,
rectangular matrix, equations, indexed roots, Greek symbols, a complex value,
a singleton vector, a single-row matrix and a heterogeneous list.
Arrows move within and between fields. F2 wraps the current field in a root,
F3 squares the current operand atomically, F4 undoes, F5 redoes, and F6/ON exits.
Failed operations preserve the expression and show a status. A complete root
that fits the pane stays visible; larger expressions scroll in both axes to the
cursor. It is a template/navigation example; it does not
assign letter keys or evaluate the displayed samples.

From the extracted SDK root, install the [pinned build inputs](../../README.md#start-here)
and run:

```sh
python -I apps/build.py --manifest sdk/examples/natural-math/manifest.json \
  --out build/natural-math --dist dist/natural-math
python -I runtime/tools/axf.py verify dist/natural-math/natural-math-0.1.0.axf
python -I sdk/examples/natural-math/check_natural_arm.py --out build/natural-math-check
python -I sdk/tests/check_mathedit_arm.py --out build/natural-math-contract
```

The builders/verifiers accept `--toolchain-prefix /path/to/arm-none-eabi-` to
reuse an installed compiler. The example verifier requires a fresh output
directory and the locked Python Unicorn/pyelftools packages. It builds this
exact AXF, checks two load addresses, all thirteen sample pages, structural movement,
atomic square/root undo and redo, and failure cleanup. A deliberately rejected
allocation during an edit must leave the model unchanged; initialization and
initial import failures must free allocations and restore the borrowed screen.
Every captured math-pane pixel is checked against the application-owned raster.
The verifier also bounds the complete root in the viewport whenever it fits;
this rejects the older baseline-zero behavior that clipped a fraction numerator.

The verifier also compiles `sdk/tests/math_linkage.cpp` as C++17 and links it
against separately C-compiled `mathui` and `unicode` archives, without the
optional C++ standard library. It executes placeholder persistence, exact
dialect conversion, atomic Solve variable fields, allocation failure and unsupported-input preservation from
that C++ caller. The separate ARM/Thumb editor contract covers all structures,
375-digit fields, checkpoints and guarded-stack/allocator behavior.

The manifest selects only the listed optional application archives; no new Core
service is required. The `unicode` codec is a separate library and is used by
the linkage test, not silently added to the graphical example. Complete public
API, physical key codes, persistence lengths, resource limits and dialect rules
are in [natural-math.md](../../natural-math.md). All scripts and inputs in these
commands ship in the SDK; no CAS, repository-only test package or hidden checkout
is needed.

从独立 SDK 解压根目录运行上述命令即可构建和验证。`mathui` 与 `unicode` 都是
MIT 应用侧组件；后者只做编码转换，不自动赋予数学输入框任意 Unicode 语法或
字形。示例提供十三页结构、方向导航、一次平方、撤销和重做，退出及分配失败路径
都会恢复借用的界面。检查点保留空字段，导出容量包含结尾 NUL，导入长度不含 NUL；
完整契约见上面的数学指南。

The corrected executable also passed a 63-step Rev 19148 original-OS model run
with Core `0x30132`: all thirteen templates, field movement, root/square edits,
undo/redo and return to Shell. Actual fraction, limit and rectangular-matrix
frames retain the complete root. Dynamic API allocations peaked at 7,808 bytes
and returned to zero; a read-only USB remount checked unchanged files and empty
temporary storage, followed by full Core release, original Home/HID and normal
OFF. See the [exact model evidence and limits](../../../docs/development/sdk-original-model-3.1.md).
This verifies the application's own rendering on the model; it is not a claim
of original-OS editor integration or physical-device acceptance.

修正后的示例已在 Rev 19148 原厂模型完成十三模板、编辑、撤销／重做及退出续验；
分式、极限和矩阵的完整根框已检查实际画面。动态分配全部释放，文件读回、临时目录
清空、Core 释放、原厂 Home／HID／正常关机均通过。上述结果属于应用自行绘制的模型
验证，不代表接入原厂编辑器或实体机验收。
