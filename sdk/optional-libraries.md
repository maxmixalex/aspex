# Optional application libraries / 可选应用静态库

These libraries compile into ordinary ARM archives and are linked only by an
application that selects them. They do not add resident code to the Runtime,
or contain a CAS engine. All six are MIT-licensed
Aspex source; the compact ASCII font is included as source. Keep the root
`LICENSE` and the notices for any linked newlib/GCC routines with a distribution.
The paging core accepts an injected backend; its default runtime adapter needs
the ABI 1.8 optional transient-file service and reports unavailable without it.

这些库独立编译为 ARM 静态库，仅链接到选择使用它们的应用中，不增加 Runtime
常驻代码，也不包含 CAS 引擎。六个库及紧凑 ASCII
字体均为 MIT 许可的 Aspex 源码。发行时保留根目录 `LICENSE`，并保留实际链接的
newlib/GCC 运行库所要求的声明。
分页核心可注入后端；默认后端需要 ABI 1.8 的可选临时文件服务，缺少时报告不可用。

| Selection / 名称 | Archive / 静态库 | Public header / 公开头文件 |
| --- | --- | --- |
| `unicode` | `libaspex_unicode.a` | `aspex_unicode.h` |
| `softgfx` | `libaspex_softgfx.a` | `ax_softgfx.h` |
| `mathui` | `libaspex_mathui.a` | `ax_mathui.h`, `ax_mathdoc.h` |
| `uikit` | `libaspex_uikit.a` | `ax_ui.h` |
| `paged` | `libaspex_paged.a` | `aspex_paged.h` |
| `overlay` | `libaspex_overlay.a` | `ax_overlay.h` |

## Build and select / 编译与选择

Use the repository's pinned ARM GCC/newlib installation. From the SDK root:

使用项目固定版本的 ARM GCC/newlib 工具链，在 SDK 根目录执行：

```sh
python -m sdk.build_libraries --out build/optional-sdk
python -m sdk.build_libraries --out build/unicode --library unicode
python apps/build.py --manifest sdk/examples/optional-libraries/manifest.json \
  --out build/optional-example --dist dist/optional-example
```

The builder accepts `--toolchain-prefix` and `--newlib-include`. Each manifest
application may name a distinct subset with `"sdk_libraries": ["unicode",
"softgfx", "mathui"]`. Unknown or duplicate names are rejected. The application
builder compiles those archives, links them after application objects, and uses
section garbage collection. `softgfx`, `mathui` and `paged` require `standard_c: true`
for their C-library/compiler runtime dependencies. `unicode` can also be used
from a freestanding application, as can `uikit` and `overlay`. Direct linker users must supply those support
routines and use the same ARM, soft-float and relocation configuration.

构建器支持 `--toolchain-prefix` 和 `--newlib-include`。每个应用在 manifest 中用
`sdk_libraries` 选择需要的库；未知名称或重复名称会被拒绝。应用构建器先生成
对应静态库，再链接并删除未引用的代码节。`softgfx`、`mathui` 和 `paged` 需要
`standard_c: true`，以提供其 C 库和编译器运行库依赖；`unicode` 也可用于不链接
newlib 的应用，`uikit` 与 `overlay` 也可以。自行调用链接器时，必须提供这些依赖并保持 ARM、软浮点及重定位
配置一致。

An archive is rebuilt from its exact current member list, so rebuilding does
not retain removed object files. `build.json` records input hashes, commands,
archive hashes and the compilation scope. A successful archive build is not
evidence that an application ran on the original OS or a physical calculator.

静态库每次均由当前完整成员列表重新生成，避免旧目标文件残留。`build.json`
记录输入哈希、命令、产物哈希和编译范围。编译成功不代表应用已在原厂系统或
实体计算器上运行通过。

## Explicit executable phases / 显式可执行阶段

The [overlay library](overlays.md) loads a pinned AXRT-v1 resource, checks its
complete CRC and relocation table, and publishes code through optional serviceID8.
The caller ends every module frame and callback before unloading it. Shared
state belongs to the supervisor; only non-overlapping phases reduce simultaneous
residency. Every active image and BSS must still fit ordinary original-OS RAM.
The complete source kit includes the phase linker script and AXRT packer.

[覆盖模块库](overlays.md) 校验固定身份的 AXRT-v1 资源，通过可选 ID8 发布代码。
应用负责先结束模块的全部调用栈与回调，再卸载；跨阶段状态属于主应用。
同一时刻不重叠的阶段才能降低驻留需求，当前映像与 BSS 仍须完整装入普通 RAM。
源码包包含阶段链接脚本与 AXRT 打包工具。

## LCD controls / 屏幕控件

`uikit` draws compact headers, section bands, label/value rows, selections,
capacity bars and six softkeys through the public drawing API. The caller owns
one `struct axui` (28 bytes on ARM), supplies the current managed surface, and
keeps its own event loop. It allocates no heap, canvas or resident service.
Rectangles clip to 256×127; progress uses bounded arithmetic even at UINT32_MAX.
Only applications selecting `uikit` carry its code and fallback ASCII glyphs.
The current original-OS packed LCD mode has four output levels. Controls use
`AX_LCD_WHITE/LIGHT/DARK/BLACK` (`0/2/4/7`) from `aspex_lcd.h`; the 3/3/2 bit
storage format must not be interpreted as eight uniform LCD gray levels.

When a valid original text service is present, labels use the original small
font and follow its language setting. `axui_label(ui, "Files", "文件")` chooses
Chinese only when that font service is available; callers can also set
`ui.language` explicitly. Otherwise it selects English and the compact ASCII
font. Text is bounded to 255 scalars/1020 UTF-8 bytes and clipped with ellipsis.
Drawing errors latch in `ui.status`; applications check it before presenting.
Presentation and stock-screen restoration remain separate caller operations.

`uikit` 提供标题栏、分类标题、标签与数值、选中行、容量条和六个软键。调用者
持有 ARM 上 28 字节的 `struct axui`、当前绘图表面及事件循环；库不分配堆、
画布或常驻服务。矩形裁剪到 256×127，容量计算覆盖 32 位无符号整数范围。
仅显式选择该库的应用携带代码与 ASCII 字体。
当前原系统的打包 LCD 模式输出四级灰度；控件使用 `aspex_lcd.h` 中的
`0/2/4/7` 合法编码，不能将 3/3/2 位存储误认为八级均匀灰度。
有原厂字体服务时使用小字体，并按原系统语言选择中英文；也可设置 `ui.language`。没有字体服务时使用英文
ASCII 回退。单行上限为 255 个 Unicode 标量／1020 字节，过长显示省略号。
绘制错误保存在 `ui.status`，应用应在提交前检查；显示提交与退出恢复由应用负责。

## Unicode

The zero-allocation helpers validate Unicode scalar values, encode/decode UTF-8
and UTF-16, and convert bounded strings in two passes. A malformed suffix or
insufficient output capacity leaves both output and result values unchanged.
Lengths exclude terminators; embedded U+0000 is preserved. Surrogates and values
above U+10FFFF are rejected. UTF-16 here is an array of native `ax_u16` code
units, not a file byte-order convention. Buffers/results must not overlap.

Unicode 辅助函数不分配内存，提供标量校验、UTF-8/UTF-16 编解码及有界转换。
完整转换先校验和计数，再写入；后缀非法或输出容量不足时，输出及结果参数保持
不变。长度不包含隐含终止符，保留字符串内的 U+0000；拒绝代理码点和超过
U+10FFFF 的值。UTF-16 表示本机 `ax_u16` 代码单元数组，并非文件字节序约定。
输入、输出和结果指针不得重叠。

These functions do not normalize, case-fold, shape, select fonts, or render
text. Conversion success does not imply that the original font has a glyph.

这些函数不负责规范化、大小写折叠、文字塑形、字体选择或文字渲染。编码转换成功
不代表原厂字体包含对应字形。

## Software images / 软件图像

`softgfx` operates on caller-owned Gray8 or MSB-first Mono1 buffers. Gray8 uses
0 for white and 255 for black; Mono1 uses 1 for black. It supports clipped
fills, pixels, blits, uniform alpha, a transparency key, a compact ASCII font,
and optional spatial dithering when exporting logical shades. Dimensions,
strides and extents are checked; padding remains unchanged. Overlapping copies
of the same image have memmove semantics. Aliased different views are rejected.

`softgfx` 操作由调用者持有的 Gray8 或高位优先 Mono1 缓冲区。Gray8 中 0 为白、
255 为黑；Mono1 中 1 为黑。支持裁剪填充、像素、区域复制、统一透明度、透明色键、
紧凑 ASCII 字体，以及导出逻辑灰度时的空间抖动。尺寸、步幅和缓冲区范围经过
检查，填充字节保持不变。同一图像的重叠复制具有 memmove 语义；重叠的不同视图
会被拒绝。

Gray8 is a software representation. It does **not** enable or claim 256 physical
LCD gray levels, asynchronous refresh, DMA, a display driver, or double buffering.
The example submits its Mono1 canvas and Gray8 rectangle through optional graphics
service ID 2, draws Unicode through text service ID 1, then requests presentation
through display service ID 5. Older ABI 1.7 environments use the existing line
adapter and periodic refresh without calling redraw for frame presentation.

Gray8 是软件像素表示，不表示已实现 256 级物理 LCD 灰度、异步刷新、DMA、显示
驱动或双缓冲。示例通过 ID2 批量图形服务提交图像、ID1 字体服务绘制 Unicode，
最后由 ID5 请求显示；旧 ABI 1.7 使用线段适配与周期刷新，不用 redraw 提交帧。

## Mathematical layout / 数学排版

`mathui` uses caller-owned nodes, layout boxes and traversal workspace. It
supports ASCII leaves, rows, fractions, powers, square roots, 2×2 matrices,
definite-integral and summation templates. Editing, measurement, rendering and
serialization are separate. Text measurement and drawing are callbacks, so an
application can use a different font. The layout pass rejects cycles, repeated
nodes, malformed indices, excessive depth and geometry overflow.

`mathui` 使用调用者持有的节点、布局框和遍历工作区，支持 ASCII 文本叶节点、行、
分数、乘方、根式、2×2 矩阵、定积分和求和模板。编辑、测量、绘制及文本序列化
相互分离；文字测量与绘制采用回调，可接入其他字体。布局过程拒绝循环、重复
节点、无效索引、过深结构及几何范围溢出。

The current limits are 1,024 nodes, depth 64 and 31 bytes in one text leaf. This
is a small optional building block, not a complete Unicode mathematical editor,
arbitrary-size matrix editor or CAS result parser. Node storage and validated
layout must remain unchanged during rendering. It performs no allocation and
does not understand any CAS engine's private expression representation.

当前限制为 1,024 个节点、64 层深度、每个文本叶节点 31 字节。这是可选的轻量
组件，尚不构成完整 Unicode 数学编辑器、任意尺寸矩阵编辑器或 CAS 结果解析器。
绘制期间节点和已验证的布局必须保持不变。库不分配内存，也不依赖任何 CAS
引擎的私有表达式结构。

## Verification / 验证

The optional [paged storage library](paged-memory.md) uses explicit offsets,
temporary pinned page views, a bounded RAM cache and an exclusively owned
transient file. It does not change ordinary `malloc/new` pointer semantics.
Its [Memory Benchmark](examples/memory-benchmark/README.md) is a separate AXF.

可选[分页存储库](paged-memory.md)使用显式偏移、临时固定页视图、有界 RAM 缓存
及独占临时文件，不改变普通 `malloc/new` 指针语义。
[Memory Benchmark](examples/memory-benchmark/README.md) 是独立 AXF 应用。

Host tests compare UTF encodings for every Unicode scalar against an independent
Python reference, exercise invalid encodings and atomic error behavior, compare
6,000 image copies against snapshot-based references, and check all mathematical
templates and malformed trees under address/undefined-behavior sanitizers.
The maintained ARM build compiles all five archives and the standalone examples;
Clang checks both host and ARM compilation contexts. Original-OS, LCD and physical
device acceptance must be recorded separately for a particular AXF.

主机测试逐个比较全部 Unicode 标量与独立 Python 编码结果，检查非法编码及错误
原子性，以快照参考实现比较 6,000 次图像复制，并在地址和未定义行为检测器下
检查各数学模板及畸形树。正式 ARM 构建覆盖五个静态库及独立示例，Clang 覆盖
主机与 ARM 编译配置。原厂系统、LCD 和实体设备验收需对具体 AXF 另行记录。

## Source-based math documents / 数学文档与结果复用

The `mathui` archive additionally contains `ax_mathdoc.h`: a caller-owned,
bounded parser and renderer for explicit ASCII algebra. It renders fractions,
powers, square roots, vectors, rectangular matrices up to 6×6, function calls,
subscripts, integrals and sums. It preserves each node's original source span;
`axd_extract` copies that span unchanged, and parent/child/sibling navigation
supports selecting a subexpression for reuse. It does not evaluate expressions
or expose an engine AST. Applications retain their original text and display
it directly when parsing, capacity, depth or layout limits reject a result.

`mathui` 静态库也提供 `ax_mathdoc.h`：由调用者持有存储的有界 ASCII 代数解析与
排版接口，支持分数、幂、根式、向量、最多 6×6 的矩形矩阵、函数、下标、积分
和求和。节点保留原始文本区间，提取操作不重建或改写表达式，父/子/相邻节点
导航可用于子表达式复用。它不执行运算，也不依赖引擎 AST；解析或资源限制超出
时，应用应保留并展示原文本。

The document limit is 4,095 source bytes, 192 nodes, parser depth 24 and a
4,096-pixel extent per box. The font is fixed 6×7 ASCII with baseline callbacks;
there is no Unicode shaping. Source and nodes remain immutable through layout
and drawing. Explicit `*` is required; assignments, strings, implicit products,
singleton tensor axes and tensors above rank two are unsupported. Parentheses
and algebraic precedence are preserved. `x^(-2)` is supported; `x^-2` falls
back to text. The strict host contract checks callback geometry, source-exact
reuse, malformed graphs, resource limits and 10,000 malformed parser inputs
under address/undefined-behavior sanitizers.

`axm_move` adds cursor movement across natural fields. Left/right cross field edges; up/down use the validated layout to select a nearby field and clamp the text cursor. The API performs no allocation and requires the same unchanged layout used for drawing.

数学文档上限为 4,095 字节源码、192 个节点、24 层解析深度及每框 4,096 像素范围。
通过基线回调绘制固定 6×7 ASCII；不提供 Unicode 塑形。必须显式写 `*`；赋值、字符串、
隐式乘法、单元素张量轴和二维以上张量不支持。`x^(-2)` 可解析，`x^-2` 应保留为文本。
源码和节点在布局／绘制期间不可变。`axm_move` 左右跨字段，上下按已验证布局选择
邻近字段并限制光标；它不分配内存，调用时使用的布局须与绘制时一致。

The [independent example](examples/optional-libraries/README.md) has separately
audited [original-OS LCD evidence](../docs/media/3.1-sdk/README.md), including
Unicode glyphs, batch graphics, matrices and exact subexpression reuse. It is a
small MIT layout/editing example, not an executing CAS or a hardware-gray claim.

[独立示例](examples/optional-libraries/README.md) 已有单独审核的
[原厂系统 LCD 记录](../docs/media/3.1-sdk/README.md)，覆盖 Unicode 字形、批量图形、
矩阵与原文子表达式复用。它是小型 MIT 排版／编辑示例，不代表 CAS 执行或硬件灰阶能力。
