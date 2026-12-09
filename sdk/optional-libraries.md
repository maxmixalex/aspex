# Optional application libraries / 可选应用静态库

These libraries compile into ordinary ARM archives and are linked only by an
application that selects them. They do not add resident code to the Runtime,
or contain a CAS engine. All eight are MIT-licensed
Aspex source; the compact ASCII font is included as source. Keep the root
`LICENSE` and the notices for any linked newlib/GCC routines with a distribution.
The paging core accepts an injected backend; its default runtime adapter needs
the ABI 1.8 optional transient-file service and reports unavailable without it.

这些库独立编译为 ARM 静态库，仅链接到选择使用它们的应用中，不增加 Runtime
常驻代码，也不包含 CAS 引擎。八个库及紧凑 ASCII
字体均为 MIT 许可的 Aspex 源码。发行时保留根目录 `LICENSE`，并保留实际链接的
newlib/GCC 运行库所要求的声明。
分页核心可注入后端；默认后端需要 ABI 1.8 的可选临时文件服务，缺少时报告不可用。

| Selection / 名称 | Archive / 静态库 | Public header / 公开头文件 |
| --- | --- | --- |
| `unicode` | `libaspex_unicode.a` | `aspex_unicode.h` |
| `softgfx` | `libaspex_softgfx.a` | `ax_softgfx.h` |
| `mathui` | `libaspex_mathui.a` | `ax_mathui.h`, `ax_mathdoc.h`, `ax_mathedit.h` |
| `uikit` | `libaspex_uikit.a` | `ax_ui.h` |
| `sync` | `libaspex_sync.a` | `ax_sync.h` |
| `paged` | `libaspex_paged.a` | `aspex_paged.h` |
| `overlay` | `libaspex_overlay.a` | `ax_overlay.h` |
| `objects` | `libaspex_objects.a` | `ax_object_reader.h` |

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
from a freestanding application, as can `uikit`, `sync`, `overlay` and `objects`. Direct linker users must supply those support
routines and use the same ARM, soft-float and relocation configuration.

构建器支持 `--toolchain-prefix` 和 `--newlib-include`。每个应用在 manifest 中用
`sdk_libraries` 选择需要的库；未知名称或重复名称会被拒绝。应用构建器先生成
对应静态库，再链接并删除未引用的代码节。`softgfx`、`mathui` 和 `paged` 需要
`standard_c: true`，以提供其 C 库和编译器运行库依赖；`unicode` 也可用于不链接
newlib 的应用，`uikit`、`sync`、`overlay` 与 `objects` 也可以。自行调用链接器时，必须提供这些依赖并保持 ARM、软浮点及重定位
配置一致。

An archive is rebuilt from its exact current member list, so rebuilding does
not retain removed object files. `build.json` records input hashes, commands,
archive hashes and the compilation scope. A successful archive build is not
evidence that an application ran on the original OS or a physical calculator.

静态库每次均由当前完整成员列表重新生成，避免旧目标文件残留。`build.json`
记录输入哈希、命令、产物哈希和编译范围。编译成功不代表应用已在原厂系统或
实体计算器上运行通过。

## Original saved lists / 原厂已保存列表

The `objects` reader uses optional serviceID9 version2 to open a current lazy
L0–L9 backing stream. It owns no heap: its application-owned560B structure includes
a512B cache. The application sets explicit file-byte, node-count and nesting
limits. Reads verify the original root identity and file length even on a cache
hit; all numeric/string outputs are copied, and saved pointer words are never
followed. Close before returning or changing application phases. See the
[provider and format contract](../docs/development/original-objects.md).

`objects` 通过可选服务ID9版本2读取当前尚未载入的 L0–L9 列表。560B 工作对象由
应用持有，其中512B为缓存，不申请堆内存。调用方明确设置文件字节数、节点数和
嵌套深度上限；缓存命中也要复查原厂根身份和文件长度。返回值全部复制，文件中
遗留的指针字段不作为地址使用。应用退出或切换代码阶段前必须关闭 reader。
此接口不调用原厂 getter，不替换活对象，也不把旧保存值冒充未保存的新值。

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
font and follow the effective Shell language copied at application entry. On an
older Runtime, or when no preference is available, they follow the original OS
language. The optional system-information tail supplies only explicit English
or Chinese values; invalid descriptors, short tables and failed reads preserve
the fallback. The original text service still reports the original OS language.
`axui_label(ui, "Files", "文件")` chooses Chinese only when that font service is
available; callers can also set `ui.language` explicitly. Without native fonts,
it selects English and the compact ASCII font. Text is bounded to 255
scalars/1020 UTF-8 bytes and clipped with ellipsis.
Drawing errors latch in `ui.status`; applications check it before presenting.
Presentation and stock-screen restoration remain separate caller operations.

`uikit` 提供标题栏、分类标题、标签与数值、选中行、容量条和六个软键。调用者
持有 ARM 上 28 字节的 `struct axui`、当前绘图表面及事件循环；库不分配堆、
画布或常驻服务。矩形裁剪到 256×127，容量计算覆盖 32 位无符号整数范围。
仅显式选择该库的应用携带代码与 ASCII 字体。
当前原系统的打包 LCD 模式输出四级灰度；控件使用 `aspex_lcd.h` 中的
`0/2/4/7` 合法编码，不能将 3/3/2 位存储误认为八级均匀灰度。
有原厂字体服务时使用小字体，并采用应用启动时复制的 Shell 有效语言。旧 Runtime
或偏好不可用时跟随原系统语言；原厂文字服务的语言查询仍返回原系统设置。可选
信息表尾部只接受明确的英文／中文值，非法描述符、短表和读取失败均保留回退结果。
调用者也可设置 `ui.language`。没有字体服务时使用英文 ASCII 回退。单行上限为
255 个 Unicode 标量／1020 字节，过长显示省略号。
绘制错误保存在 `ui.status`，应用应在提交前检查；显示提交与退出恢复由应用负责。

## Task synchronization / 任务同步

The optional [`sync` library](synchronization.md) provides caller-owned counting
semaphores, fixed-item FIFO queues, event bits and an explicitly started periodic
event worker using the existing ID6 original tasks/mutex/sleep service. It adds
no Runtime code, scheduler, background allocation or worker C-library access.
Waits have one finite cumulative sleep-request budget; they are not wall-clock
deadlines. Close cancels pending waits on their next retry. All workers must
join before the foreground destroys handles or releases buffers.

The separate [background tasks example](examples/sync-progress/README.md)
retains the existing `thread-progress` example for comparison. It demonstrates
two computation workers, a four-item progress queue, a startup semaphore and
a third explicitly owned timer worker. Repeated event notifications coalesce.

可选 [`sync` 库](synchronization.md) 在现有 ID6 原厂任务／互斥锁／休眠接口上提供
调用者持有的计数信号量、固定项 FIFO 队列、事件位及显式启动的周期事件任务。
没有第二套调度器或新增 Runtime 常驻代码，也不扩大后台 C 库、文件、UI 权限。
有限等待累计原厂 sleep 请求预算，不是绝对时钟期限。关闭后在下一次重试退出；
全部 worker 完成 join 后，前台才能销毁句柄和释放用户缓冲区。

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

`softgfx` operates on caller-owned software buffers. Existing format values and
`axg_image`, `axg_rect` and `axg_blend` layouts are unchanged. Gray2 and Gray4 are
additive formats; they do not change any native service table or LCD mode.

| Format | Value | Pixels per byte | Decoded intensity | Minimum row bytes |
| --- | ---: | ---: | --- | --- |
| `AXG_GRAY8` | 1 | 1 | Stored byte, 0 white to 255 black | width |
| `AXG_MONO1` | 2 | 8 | 0 or 255 | ceil(width/8) |
| `AXG_GRAY2` | 3 | 4 | code × 85 | ceil(width/4) |
| `AXG_GRAY4` | 4 | 2 | code × 17 | ceil(width/2) |

Packed samples run from the most significant bits to the least significant
bits. Thus Gray2 byte `0x1B` represents intensities `0,85,170,255`; Gray4 byte
`0x2D` represents `34,221`. Pixel/fill shades and transparency keys always use
0..255 intensity, not raw packed sample codes. Packed writes round to the
nearest sample: `floor((intensity * max_code + 127) / 255)`. Mono1 retains its
existing threshold at 128. Conversion is logical integer intensity arithmetic,
not a claim of photometric linearity or a calibrated physical alpha blend.

Dimensions must be nonzero and at most `INT32_MAX`. The byte stride must cover
one complete packed row; the checked extent is `(height-1)*stride + row_bytes`,
so trailing padding after the final row is optional. Extent and pointer-range
overflow reject before writing. Unused low bits of a partial final byte and
all row padding remain unchanged. Fills, pixels, text, format conversion and
logical-shade export work with all four formats.

`axg_blit` retains its original opaque/uniform-alpha/color-key behavior.
`axg_blit_masked` adds an independent `axg_mask` descriptor; a null mask is the
same operation as `axg_blit`. Mask `(x,y)` corresponds to the requested source
rectangle's top-left. Operation offset `(i,j)` reads source `(source.x+i,
source.y+j)`, mask `(mask.x+i,mask.y+j)`, and destination `(dx+i,dy+j)`.
Source bounds, destination bounds, optional destination clip and mask bounds
intersect; they never shift these coordinate relationships.

Any format may supply mask coverage. Decoded mask 0 skips the pixel, 255 gives
full coverage, and intermediate values give partial coverage. Let uniform alpha
be `a` (255 when the blend descriptor is null) and decoded coverage be `c`:

```
effective_alpha = floor((a*c + 127) / 255)
intensity = floor((source*effective_alpha + destination*(255-effective_alpha) + 127) / 255)
```

The destination is then quantized to its packed precision. These two rounding
steps are intentional. The key compares decoded source intensity before blending;
for a Gray2 code 2, the matching key is 170, not 2. Alpha 0 and coverage 0 preserve
the destination exactly.

Same-image source/destination overlap has snapshot/memmove semantics, including
packed sub-byte shifts, masks, keys and alpha. Different overlapping image views
are rejected. A mask's complete checked byte extent, including inter-row padding,
must not overlap the destination; source/mask aliasing is allowed while both
remain read-only. Validation and overlap rejection precede writes even for
alpha 0 or an empty clip. Descriptors themselves must remain immutable and
outside writable destination storage for the call. Operations allocate nothing
and use constant temporary storage; work scales with the clipped pixel count.
Applications can split large copies into tiles when they need cancellation.

```c
struct axg_blend blend = {192, 0, 1}; /* alpha 192/255, source key = white */
struct axg_mask coverage = {&mask_image, 0, 0};
int status = axg_blit_masked(&canvas, 8, 4, &sprite,
    (struct axg_rect){0, 0, sprite.width, sprite.height}, &destination_clip,
    &blend, &coverage);
```

`axg_export_shades` keeps its existing unpacked `levels=1` or `levels=7` output,
with optional fixed 4×4 spatial dithering. It does not return original LCD-packed
bytes. Gray2/Gray4 images must be converted/exported before use with the existing
native graphics API; their enum values are not native service formats. Software
Gray2 is also distinct from the original 3/3/2 storage layout. None of these
formats enables 16/256 physical LCD shades, asynchronous refresh, DMA, another
display driver or double buffering.

The [Packed Graphics example](examples/packed-graphics/README.md) is an independent
AXF with format/mask/alpha/key/dither controls and clipping through arrow movement.
The older [math/graphics example](examples/optional-libraries/README.md) keeps its
Mono1/Gray8 interfaces and separately recorded original-OS acceptance.

`softgfx` 的四种格式都属于调用者持有的软件图像：Mono1、Gray2、Gray4 按字节高位
优先排列，分别解码为 2、4、16 个逻辑强度，Gray8 使用 0..255。填充、像素、色键
参数仍使用 0..255，写入打包图像时舍入到最近的样本；行填充和尾字节未用低位不变。
新增遮罩函数不改变原结构布局。遮罩原点对应请求源矩形的左上角；源、目标、裁剪
和遮罩边界取交集，坐标关系保持不变。遮罩零为透明，255 为全覆盖，中间值与统一
透明度相乘后再混合，最后量化目标。色键比较解码后的强度，Gray2 样本 2 的色键是
170。相同图像支持重叠快照语义；不同重叠视图、目标与遮罩的范围重叠均在写入前拒绝。
库不分配内存，也不修改 Runtime 或显示硬件；这些逻辑格式不代表 16/256 级实体
LCD 输出。示例先导出逻辑灰度，通过现有 API 绘制，显示请求和退出恢复仍然分离。

## Mathematical layout / 数学排版

`mathui` provides the neutral structured model, exact-span source documents,
and the optional dynamic `ax_mathedit` editor. It supports fractions, powers,
indexed roots, subscripts, groups/absolute values, integrals, derivatives,
sum/product, limits, aligned rectangular matrices, vectors/lists, equations and
systems, complex values, constants and named Greek symbols. The dynamic editor
adds transactional allocation, balanced long fields, selection, undo/redo and
lossless unfinished-input checkpoints. See [the complete contract and dialect
mapping](natural-math.md) and [the independent example](examples/natural-math/README.md).

数学组件新增可选动态编辑器：完整结构、对齐矩阵、长字段、结构光标、选择/包裹、
撤销/重做，以及保留空占位符的版本化检查点。它仍为 MIT 应用侧库，不引入
CAS 引擎、Core 服务或常驻注册。无对应引擎语义的结构保留中性形式，不能默默
将方程转换为赋值、将单元素向量转换为标量。低层节点、布局框和工作区仍由
调用者持有；原有字段及枚举值兼容。完整预算和限制见上述契约。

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
100,000 image copies against snapshot-based references, all 65,536 alpha/coverage
pairs and 17,408 quantization/padding combinations, and check all mathematical
templates and malformed trees under address/undefined-behavior sanitizers.
The direct ARM and Thumb contracts additionally execute 4,800 snapshot cases,
200 directed overlapping copies and all 17,408 quantization/padding combinations
per ISA, plus alpha boundary cases. The standalone packed example compares every
canvas with an independent pixel oracle after relocation.
The maintained ARM build compiles all six archives and the standalone examples;
Clang checks both host and ARM compilation contexts. Original-OS, LCD and physical
device acceptance must be recorded separately for a particular AXF.

主机测试逐个比较全部 Unicode 标量与独立 Python 编码结果，检查非法编码及错误
原子性，以快照参考实现比较 100,000 次图像复制、全部 65,536 个透明度与覆盖率组合和
17,408 个量化／填充组合，并在地址和未定义行为检测器下
检查各数学模板及畸形树。实际 ARM 与 Thumb 合约另行验证复制、重叠、透明度及全部量化／填充组合。
正式 ARM 构建覆盖六个静态库及独立示例，Clang 覆盖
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

The legacy document path uses 4,095 source bytes, a 192-byte render validation
workspace, parser depth 24 and a
4,096-pixel extent per box. The font is fixed 6×7 ASCII with baseline callbacks;
there is no Unicode shaping. Source and nodes remain immutable through layout
and drawing. The existing `axd_parse` entry point requires explicit `*`;
`axd_parse_ex(..., AXD_PARSE_SPACED_PRODUCTS)` additionally accepts the
space-separated products printed by Eigenmath, including `1/3 x^3` and
`(-1+x) (1+x)`. In this optional dialect, `x (y+1)` is a product while
`x(y+1)` is a function call. Source spans keep the original spaces; `2x`
without a separator remains unsupported. Zero flags preserves the original
grammar, and unknown flags invalidate the document. Assignments, strings,
singleton tensor axes and tensors above rank two are unsupported. Parentheses
and algebraic precedence are preserved. `x^(-2)` is supported; `x^-2` falls
back to text. The strict host contract checks callback geometry, source-exact
reuse, malformed graphs, resource limits and 10,000 malformed inputs in each grammar
under address/undefined-behavior sanitizers.

`axm_move` adds cursor movement across natural fields. Left/right cross field edges; up/down use the validated layout to select a nearby field and clamp the text cursor. The API performs no allocation and requires the same unchanged layout used for drawing.

旧文档入口使用 4,095 字节源码、192 字节绘制验证区、24 层解析深度及每框 4,096 像素范围。
通过基线回调绘制固定 6×7 ASCII；不提供 Unicode 塑形。原有 `axd_parse` 仍要求显式写
`*`；`axd_parse_ex(..., AXD_PARSE_SPACED_PRODUCTS)` 可选择接受 Eigenmath 输出的
空格乘法，例如 `1/3 x^3` 和 `(-1+x) (1+x)`。此模式把 `x (y+1)` 视为乘积，
把紧邻括号的 `x(y+1)` 视为函数调用；原始文本区间保留空格，无分隔的 `2x` 仍不支持。
零标志保留原语法，未知标志使文档失效。赋值、字符串、单元素张量轴和二维以上张量
不支持。`x^(-2)` 可解析，`x^-2` 应保留为文本。
源码和节点在布局／绘制期间不可变。`axm_move` 左右跨字段，上下按已验证布局选择
邻近字段并限制光标；它不分配内存，调用时使用的布局须与绘制时一致。

The opt-in natural dialect permits caller storage up to 65,534 source bytes/nodes
and 64 matrix rows/columns. `axd_render_ex` accepts caller-owned validation
workspace for larger trees. The dynamic editor uses this parser and its own
larger scrolling geometry; the low-level source-span renderer keeps its explicit
extent limit. The strict legacy grammar and `axd_extract` source fidelity remain
unchanged.

The [independent example](examples/optional-libraries/README.md) has separately
audited [original-OS LCD evidence](../docs/media/3.1-sdk/README.md), including
Unicode glyphs, batch graphics, matrices and exact subexpression reuse. It is a
small MIT layout/editing example, not an executing CAS or a hardware-gray claim.

[独立示例](examples/optional-libraries/README.md) 已有单独审核的
[原厂系统 LCD 记录](../docs/media/3.1-sdk/README.md)，覆盖 Unicode 字形、批量图形、
矩阵与原文子表达式复用。它是小型 MIT 排版／编辑示例，不代表 CAS 执行或硬件灰阶能力。

The dynamic editor's `axme_layout`/`axme_render` pair uses reduced 3×5 script
letters and geometry that stretches with nested children. `axme_extract` and
`axme_navigate` expose exact source selection on that same displayed tree, so
result and history panes can reuse its typography and dynamic capacity. Original
spans cost four bytes/node only while source spelling is retained. Atomic
`axme_power`, constant insertion and symbol insertion each create one undo step;
see [natural-math.md](natural-math.md) for ownership and explicit CAS conversion.
