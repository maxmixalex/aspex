# Localized Shell development / Shell 本地化开发

This increment connects the resident Shell to the optional scoped text service
and separates English/Chinese strings from its file-operation logic. It
does not contain an extracted font. The development provider uses the original
firmware fonts; a default build retains the English ASCII recovery path.
The same launch, file validation, USB and resource cleanup paths remain in use.

## Layout and settings

The small original font currently has a 12-pixel line height. The Shell checks
that metric and uses five file rows, seven choice rows and six 12-pixel softkeys.
The old fallback uses seven file rows. Text width, clipping and ellipsis use
the provider's measurements; UTF-8 names are not shortened inside a scalar.
The Shell submits each completed page before waiting for input, and submits
busy/progress views before their operation continues. Later drawing reacquires
the managed surface. Text-table validation accepts the complete font/measure/draw
prefix without requiring the independent current-language tail.
Preview converts CR/LF to line boundaries and tabs to spaces, with explicit
replacement for invalid/control input. The existing name editor preserves
and deletes whole UTF-8 scalars, but does not yet supply a Chinese input method,
grapheme editor or original-OS input-control adapter.

Settings are available from the file menu or the third softkey page. Language
choices are automatic, English and Simplified Chinese. Automatic uses the
verified raw original setting; an unavailable setting falls back to English.
A saved Chinese preference is preserved when fonts are unavailable, with a
visible English notice. The preference record covers language, sort order and eight header modes.
Display preferences and file sorting occupy separate groups; pickers focus the
current value. Empty softkey slots remain empty. The browser uses a compact
path, Name/Type/Size columns, separate selection and position indicators, and a
light column band. Its descriptive footer never implies that an AXF is valid.

| Stored mode | Header |
|---|---|
| 0 | Available capacity |
| 1 | Available percentage |
| 2 | Available / total |
| 3 | Separate Aspex and original-volume bars |
| 4 | Hidden |
| 5 | Battery percentage if verified, otherwise measured voltage |
| 6 | Configured CPU frequency (`cfg …MHz`) |
| 7 | Clock |

In the browser's two-volume mode, the Aspex volume label also identifies the
application; there is no second Aspex title. The two labelled bars use equal
88-pixel outlines with 84-pixel ratio interiors. They show separate logical
free-space ratios, not additive capacity. Unknown values show `?` inside their
own bar. Tree view keeps its distinct title and narrower two-volume status
region; the other header modes retain their existing title and layout.

The optional internal telemetry callback reports explicit known bits. Unknown,
failed or out-of-range readings display `--`; voltage is never converted into
an invented percentage. CPU mode uses configured frequency and ignores the
legacy CPU percentage field. A selected
telemetry header refreshes at most once per second while the file browser is
idle. Settings reads a preview when its selected row is a telemetry status
mode; other pages and capacity modes do not continuously request telemetry.

Opening the page is read-only. Changes are previews until Save; Back cancels
them. `/System/Settings/shell.a` and `shell.b` hold a 32-byte little-endian record:

| Bytes | Meaning |
|---|---|
| 0–3 | Magic `0x31535841` |
| 4–5 | Size 32 |
| 6–7 | Format version 1 |
| 8–11 | Modulo-2^32 generation |
| 12–15 | Language |
| 16–19 | Status mode |
| 20–23 | Sort order |
| 24–27 | Reserved, zero |
| 28–31 | CRC-32 of the first 28 bytes |

The codec source defines the exact field widths. Save rereads the baseline,
writes the inactive slot, closes it, reads it back, and compares the complete
record before adopting it in memory. It never overwrites a known newer format
or resolves an ambiguous generation by guessing. An I/O/close error is kept
distinct from a missing or corrupt slot. A failed close may still have produced
a valid disk record; reopening rereads it. These rules rely on the existing FAT
close/sync durability contract and do not by themselves prove power-loss safety.

## Application language snapshot

The Shell publishes its resolved display language through an optional internal
`ax_shell_ops` tail after font availability and preferences have been resolved.
The resident environment stores one 32-bit value, and copies it into the child's
private service scope at launch. That scope adds one 32-bit field; the public
getter neither allocates nor reads files, settings or original firmware. No
application setter exists. The internal setter rejects an active application
or maintenance invocation, so reinitializing controls within an application
observes the same value. Cleanup invalidates the scope; a new scope starts with
an unavailable preference until the trusted launch path copies one.

The existing system-information service (ID 4, version 1) gains an optional
`ui_language` function pointer. Its storage prefix remains 12 bytes on ARM and
the extended table is 16 bytes. Storage-only clients check
`AX_SYSTEM_INFORMATION_STORAGE_BYTES`; language clients require the complete
descriptor and tail. The getter applies the same live-scope, foreground-thread
and parent/child ownership checks as other scoped observations. It writes the
output only for `AX_UI_LANGUAGE_ENGLISH` or `AX_UI_LANGUAGE_CHINESE`; zero,
unknown values, stale scopes and errors leave the output untouched.

UIKit first resolves the original font and language, then applies a valid
invocation preference. Old Runtime tables, missing functions, invalid values
and failed queries retain the original-language fallback. Missing native fonts
retain English ASCII. These public language constants are distinct from raw
original-OS language IDs, and the text service's `current_language` keeps its
original-OS meaning. Shared-control applications inherit a saved choice when
next launched without reading the Shell preference files themselves.

Host contracts cover both language directions, exact allocated legacy and
malformed short tables under ASan, failed providers, absent fonts, old public
API prefixes, parent/child exclusion, background-thread rejection, cleanup and
200 child launches with alternating immutable snapshots. Original-OS LCD
acceptance remains a separate check on the rebuilt Runtime and applications.

## Capacity caching and evidence

The Shell caches successful and failed capacity queries. Cursor movement,
painting and ordinary directory navigation do not repeatedly ask the original
filesystem for capacity. Refresh, settings/disk pages, mutations, child return,
USB return, creation/growth and update invalidate the cache. Original-volume
space is queried only for a view that needs it. The Aspex container is already
part of original-volume use; the two totals are never added. Unknown capacity
has no percentage or invented zero-size bar.
Storage pages show used/total, free capacity and a bar for each volume. The
optional `storage_usage` callback supplies original-allocator occupied bytes for
the active backing file, old containers/backups, and other data. These occupied
categories must sum to original used when all are known. Protected reserve is
an indented subset of original free, not another occupied category. The inner
Aspex page explicitly says it is part of original storage. Missing categories
display `--`, and inconsistent partitions are suppressed rather than summed.

The internal deferred-launch tail in `ax_shell_ops` copies a versioned,
pointer-free snapshot into resident-owned memory, then releases all Shell
allocations before returning `AX_SHELL_LAUNCH`. The snapshot preserves the path,
page anchor, focus, marks, clipboard, sort, menu and preferences. Resume validates
the complete extent before publishing state, rolls back on allocation failure,
and does not repeat startup migration. Old providers retain synchronous launch.
This boundary releases Shell data; unloading Shell code requires a separate
module lifecycle and is not implied by this contract.

`python tools/render_shell_fixture.py` generates nine frames using the production
C renderer, real host file operations and SDK ASCII fallback. The image manifest
labels synthetic fixture data explicitly. These are layout review aids, not
original-OS or Chinese-font acceptance screenshots.

Host tests inject short reads/writes, corruption, record truncation/extension,
generation wrap/conflicts, unknown versions, occupied paths, changed baselines,
close errors, readback mismatch and full-disk errors. Separate Shell tests cover
language switching, missing providers, failure unwind, cache invalidation and
UTF-8 preview/edit boundaries. Private font fixtures verify every translated
string and generate layout rasters. Those rasters use synthetic file/capacity
data: they are not product screenshots or original-OS acceptance. Full Runtime
startup, settings cold persistence and actual LCD presentation remain separate
acceptance gates.

## 中文

本增量把常驻 Shell 接入同一作用域文字服务，将英文／中文资源从业务逻辑
分离。没有嵌入原厂字体；开发提供程序复用原固件字库，默认构建保留英文 ASCII
回退路径。文件校验、应用启动、USB 和资源清理仍使用现有平台路径。

Shell 核对小字体度量后使用五行文件、七行选项及六个完整软键；无文字服务时
使用原有七行文件布局。宽度、裁剪和省略号按像素计算，UTF-8 截断与删除不拆开
标量。文本预览处理 CR/LF、制表和错误编码。当前名称编辑器可以保留、删除
现有非 ASCII 名称，但尚未提供中文输入法、组合字符编辑或原厂输入控件适配。

设置页位于文件菜单及第三组软键。支持跟随原厂、英文、简体中文，以及排序和
八种顶部信息：剩余、可用百分比、可用／总量、两个存储空间、隐藏、电池、CPU、
时间。未知原厂语言回退英文；缺少字库时保留已选中文偏好并显示提示。
设置按“显示”和“文件”分组，选项打开时定位当前值。文件列表显示紧凑路径、
名称／类型／大小、选择数量及独立位置计数；页脚描述不表示应用已经验证。

文件浏览器的双卷模式只显示一次 Aspex 名称，同时标识应用与内部卷。两个卷名
各自对应等宽容量条，外框宽 88 像素、比例区域宽 84 像素。两条表示各卷独立的
可用比例，容量不能相加；未知值在对应条内显示 `?`。目录树仍保留独立标题和
较窄的双卷区域，其他顶部模式维持原有标题与布局。

电池百分比、电压、配置频率和时间均通过独立的已知位标记。缺失、失败或
越界数据显示 `--`。电压不换算成未经标定的电量百分比；CPU 模式忽略旧版负载
百分比字段，显示 `cfg …MHz`。文件浏览器选中相应顶部信息时，每秒最多刷新一次；
设置页选中相应状态行时读取预览，其他页面不持续采样。

打开设置不写盘，Save 才提交，Back 放弃预览。两个 32 字节小端记录位于
`/System/Settings/shell.a` 和 `shell.b`；具体字段宽度以编解码器为准。提交先
重读基线，再写非活动槽、关闭、读回并精确比对，成功后更新内存设置。未来格式、
序号歧义和不确定 I/O 不被当成“空配置”覆盖。失败关闭可能已写出有效记录，
重开时重新读取；其掉电耐久性仍依赖既有 FAT 提交契约。

Shell 在解析偏好与字体可用性后，将有效语言交给内部启动器。每个应用启动时
复制一个 32 位值，整个调用期间不变；应用不能修改全局偏好。共享控件优先使用
该值，旧 Runtime、缺失或错误返回回退原厂语言，缺少字体则回退英文 ASCII。
信息服务的版本 1 保留 ARM 上 12 字节存储前缀，语言函数只是可选的 4 字节尾部。
读取不分配内存、不读设置文件，也不修改原厂语言查询的含义。作用域清理后拒绝
旧句柄，后台线程及正在运行子应用的父作用域也不能查询。宿主测试覆盖短表、
旧接口、中英互换、失败回退和重复启动；实际 LCD 验收使用重新构建的组合。

容量查询的成功与失败都会缓存。光标、重绘和普通目录切换不反复查询原厂卷。
刷新、设置／磁盘页、文件修改、应用／USB 返回、创建、扩容及更新会使缓存失效。
仅需要原厂容量的页面才触发原厂查询。原厂已用空间已包含 Aspex 容器，两卷总量
不相加；未知容量不显示伪造百分比。原系统页分别显示当前 Aspex 磁盘、旧容器／
备份、其他数据以及可用空间；受保护余量缩进显示，属于可用空间。所有已知占用
分类之和必须等于原系统已用容量。缺失分类显示 `--`，不一致数据不作为有效占用
展示。Aspex 内部占用在另一页显示，不与外层占用再次相加。

延后启动接口把不含指针的快照交给常驻调度器，然后释放 Shell 全部数据，才返回
应用启动请求。恢复保留目录、页面、焦点、多选、剪贴板和偏好，不重复数据迁移；
非法快照及分配失败不会部分覆盖会话。此接口释放 Shell 数据，并不等同于卸载
Shell 代码。宿主 C 绘图夹具明确标为 ASCII 布局预览，实际 LCD 验收单独进行。

宿主回归覆盖截断、错误写入、校验错误、序号回绕与冲突、未知版本、关闭失败、
读回不一致和满盘等情况，也覆盖本地化、回退、错误退出及缓存规则。私有原厂
字体夹具核对全部资源，并生成使用合成文件／容量数据的布局图；这些图不作为
产品截图。完整 Runtime、设置冷启动持久化和实际 LCD 仍需单独验收。
