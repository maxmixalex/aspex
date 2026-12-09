# SDK Math and Graphics / SDK 数学与图形示例

This independent C application demonstrates the optional MIT SDK libraries and
services: bounded Unicode conversion, original-font text requests, batched software
images, two-dimensional templates, field editing and source-exact subexpression
reuse. It contains no evaluation engine. It is distributed independently of the
GPL CAS companion and does not establish that the larger CAS can run.

这是独立的 C 应用，展示可选 MIT SDK 的 Unicode 转换、原厂字体服务、批量软件
图像提交、二维模板、字段编辑和原文精确的子表达式复用。应用不包含求值引擎，
独立于 GPL CAS companion 发布；此示例通过也不代表较大的 CAS 可以启动。

## Build and verify / 构建与验证

From the SDK/repository root, using its pinned ARM GCC/newlib toolchain:

在 SDK 或仓库根目录，使用项目固定的 ARM GCC/newlib 工具链：

```sh
python apps/build.py --manifest sdk/examples/optional-libraries/manifest.json \
  --out build/optional-example --dist dist/optional-example
python sdk/examples/optional-libraries/tests/check_optional_arm.py \
  --axf dist/optional-example/optional-sdk-0.2.0.axf \
  --elf build/optional-example/optional-sdk-0.2.0.elf --out build/optional-arm
```

The fixture output directory must be new. Install development dependencies with
`poetry sync` for the bundled checker (including Unicorn); a build alone needs
only `poetry sync --only main` plus the toolchain. `--toolchain-prefix` selects a compiler
outside PATH. In the **full repository**, `python -m unittest tests.test_optional_sdk_example -v` rebuilds and
runs the same gate, using `CROSS_COMPILE` when set. The existing library tests in
`tests.test_sdk_extensions` exercise the parsers/layouts under ASan/UBSan.

fixture 输出目录必须不存在。包内 checker 需要 `poetry sync` 的开发依赖（含 Unicorn）；
只编译应用使用 main 依赖和工具链即可。`--toolchain-prefix` 可指定 PATH 之外的工具链；
上述 unittest 仅在**完整仓库**提供，会重新构建并执行同一门禁，也支持 `CROSS_COMPILE`。既有 SDK 库
测试使用 ASan/UBSan 检查解析和排版边界。

The application is `OPTIONAL_SDK`, app ID `1096305730`, version `0x200`.
`build-report.json` identifies the sources, compiler, linked archives, selected
archive members, commands, ELF and AXF. Keep the MIT `LICENSE` and applicable
newlib/GCC notices with a distribution. Default ARM compilation and the Runtime
ABI are unchanged; no GPL source is linked.

## Controls / 操作

Copy `optional-sdk-0.2.0.axf` through normal USB exchange, eject the volume, and
RUN it in Aspex. The first view is an editable fraction with a blinking-free
cursor, a Unicode font line and a logical-gray gradient.

通过普通 USB 交换复制 AXF，安全弹出后在 Aspex 中选择 RUN。初始页为可编辑
分数，附固定光标、Unicode 字体行和逻辑灰度条。

| Key / 按键 | Field editor / 字段编辑 | Document selection / 文档选择 |
| --- | --- | --- |
| F1 | Next/reset template: fraction, power, root, 2×2 matrix, integral, sum / 下一模板 | Next fixed document / 下一示例文档 |
| F2 | Open document selection / 打开文档 | Return to editor / 返回编辑 |
| Arrows / 方向键 | Move cursor or nearest field / 移动光标或字段 | Up parent, Down child, Left previous sibling, Right next sibling / 父、子、前、后节点 |
| F3 | Select next input digit 0–9 / 选择下一个数字 | Copy the exact selected source span into an editable field / 原文复用所选子表达式 |
| F4 | Insert selected digit / 插入数字 | No action / 无操作 |
| F5 | Delete before cursor / 删除光标前字符 | Select document root / 选择文档根节点 |
| F6 or ON / F6 或 ON | Restore original UI and return / 恢复原界面并退出 | Same / 同左 |

The digit palette deliberately uses the already verified function-key codes;
this small example does not infer unverified physical number-key mappings. The
SDK leaf editor itself accepts bounded ASCII. Each field holds at most 31 bytes,
the example uses 16 editor nodes and 32 document nodes, and an oversized layout
shows a limit message while retaining its input. F1 selects a fresh template.
No file, original object or persistent preference is modified.

The six shallow editor templates and source documents share one document
layout/painter and scratch buffer. The editor footer shows the selected field;
the result footer retains the exact selected source. This example therefore
does not pull a second template renderer or the full CAS dialect exporter into
its executable. The complete optional `mathui` archive and independent
[natural editor example](../natural-math/README.md) retain those capabilities.
The ARM gate still includes the original 8 KiB declared stack and a 50 KiB
combined image/BSS/stack/heap ceiling; it also checks the linked symbol closure.

数字选择器仅使用已验证的功能键编码；示例不假定未经验证的实体数字键映射。
SDK 字段编辑组件本身支持有界 ASCII。每字段最多 31 字节，本示例使用 16 个
编辑节点和 32 个文档节点。排版超出视图时保留输入并显示限制提示；F1 切换到
新的模板。应用不修改文件、原厂对象或持久设置。

## Exact original-OS observation plan / 原厂系统观察步骤

The completed [exact original-OS record and real LCDs](../../../docs/media/3.1-sdk/README.md)
cover 13 editing states with this independent example on the recorded Runtime.
The steps below describe that bounded workload, not physical-hardware acceptance
or execution of Eigenmath. Optional providers remain disabled in default builds.

已有[精确原厂记录与真实 LCD](../../../docs/media/3.1-sdk/README.md)覆盖此独立示例的
13 个编辑状态及记录中的 Runtime。下面是有界操作步骤，不代表实体机或 Eigenmath
运行；默认 Runtime 构建仍关闭可选字体／图形／显示提供程序。

Use a separately recorded exact AXF hash and the Runtime with optional services.
Do not count a successful API return as LCD completion. At each checkpoint below,
observe both the ordinary G0 content and independently captured LCD pixels after
normal original processing; retain original font glyphs or missing-glyph results.

使用另行记录哈希的精确 AXF 和带可选服务的 Runtime。API 返回成功不代表 LCD
完成；每个检查点都应在正常原厂处理之后，分别采集 G0 与 LCD，并保留原厂字体
实际字形或缺字结果。

1. Launch: fraction `1/(x+1)`, `Unicode: A中π`, logical-gray bar and footer.
2. F1, F1: root template; capture its root stroke and operand.
3. F1: 2×2 matrix. F4 inserts the initial selected digit `1` into the first cell,
   making `11`. Down moves to the lower first cell; F4 inserts into that field.
4. F2: fixed document `((1/2,x^2),(sqrt(3),4))` shows a fraction, power, root and
   matrix together. Down, Down selects exact span `1/2`; capture the underline.
5. F3 reuses `1/2` in the editor. F4 inserts `1` at its end, yielding `1/21`.
   F5 removes that digit, returning exactly to `1/2`.
6. F6: verify clean Shell return, normal original HID and normal OFF. A separate
   invocation can use ON to verify the alternate exit.

1. 启动采集分数、Unicode 字体行、逻辑灰度条和操作栏。
2. F1 两次采集根式，F1 再一次进入矩阵；F4 修改首格，Down 后 F4 修改下方首格。
3. F2 显示同时含分数、乘方、根式的矩阵；Down 两次选择 `1/2`。
4. F3 精确复用，F4 变为 `1/21`，F5 恢复 `1/2`。
5. F6 退出，检查 Shell、原厂 HID 和正常 OFF；另一轮可检查 ON 退出。

## Memory and service boundaries / 内存与服务边界

The example keeps a 4,064-byte Mono1 canvas and a 512-byte Gray8 gradient in static
storage. It uses caller-owned math nodes/boxes and no application heap allocations.
The declared stack is 8 KiB. The ARM gate enforces `image + BSS + stack + observed
heap + 31 <= 50 KiB`; stack-write and heap observations are recorded per scenario.
This bound is for the application, not total Runtime/original-OS residency.

本示例静态保存 4,064 字节 Mono1 画布、512 字节 Gray8 灰度条及数学节点/排版框，
不申请应用工作堆，声明 8 KiB 栈。ARM 门禁要求映像、BSS、栈、观察到的工作堆
及 31 字节对齐余量之和不超过 50 KiB。该预算不含 Runtime 和原厂系统驻留。

Service ID 1 supplies the Unicode font request; unavailable glyphs use the
explicit question-mark policy and are counted. ID 2 submits the full Mono1 canvas
and a separate Gray8 rectangle. The documented positional 3/3/2 logical storage
precision applies; Gray8 is not 256 physical LCD levels. ID 5 requests presentation
before each input wait and retains the managed surface lease. `managed_redraw`
is called once on a normal or handled-error exit to restore the original UI.
An older Runtime uses the existing line adapter and periodic refresh, with a
visible font-unavailable label. It never substitutes redraw for presentation.

ID1 请求 Unicode 原厂字体，缺字明确替换为问号并计数；ID2 批量提交 Mono1 画布和
Gray8 区域，遵循位置相关的 3/3/2 位逻辑存储，不声称 256 级物理 LCD 灰度。
ID5 在等待输入前请求显示，保留 surface 借用。正常或已处理错误退出时只调用
一次 `managed_redraw` 恢复原界面。旧 Runtime 使用线段适配和周期刷新，显示字体
服务不可用标签，不将 redraw 当作 present。

The ARM fixture executes the exact relocated AXF on ARM926 at two nonzero bases,
then covers capacity, ON exit, ABI 1.7, unavailable services, malformed descriptors,
submission/text failures and absent managed surface. It checks register/stack
preservation, service extents, draw-before-present-before-wait ordering and zero
retained working allocations. Its font pixels are explicitly synthetic. Original-OS,
LCD and physical-device acceptance must be attached separately to the exact AXF.
