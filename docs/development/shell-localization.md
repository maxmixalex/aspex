# Localized Shell development / Shell 本地化开发

This increment connects the resident Shell to the optional scoped text service
and separates 235 English/Chinese strings from its file-operation logic. It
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
visible English notice. The current preference record covers language, sort
order and five status modes: available capacity, available percentage,
available/total, two volume bars, and hidden. Battery, clock and CPU values
are unavailable; no estimate is presented as a calibrated measurement.
This first settings page does not yet cover every requested 3.1 setting.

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

## Capacity caching and evidence

The Shell caches successful and failed capacity queries. Cursor movement,
painting and ordinary directory navigation do not repeatedly ask the original
filesystem for capacity. Refresh, settings/disk pages, mutations, child return,
USB return, creation/growth and update invalidate the cache. Original-volume
space is queried only for a view that needs it. The Aspex container is already
part of original-volume use; the two totals are never added. Unknown capacity
has no percentage or invented zero-size bar.
Disk information pages show each volume's own total, used and free KiB. A missing
or invalid free count leaves used/free unknown. Historical containers, migration
backups and original reserve are not itemized by this API; the UI and user guide
identify that boundary without inventing separate amounts.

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

本增量把常驻 Shell 接入同一作用域文字服务，将 235 条英文／中文资源从业务逻辑
分离。没有嵌入原厂字体；开发提供程序复用原固件字库，默认构建保留英文 ASCII
回退路径。文件校验、应用启动、USB 和资源清理仍使用现有平台路径。

Shell 核对小字体度量后使用五行文件、七行选项及六个完整软键；无文字服务时
使用原有七行文件布局。宽度、裁剪和省略号按像素计算，UTF-8 截断与删除不拆开
标量。文本预览处理 CR/LF、制表和错误编码。当前名称编辑器可以保留、删除
现有非 ASCII 名称，但尚未提供中文输入法、组合字符编辑或原厂输入控件适配。

设置页位于文件菜单及第三组软键。支持跟随原厂、英文、简体中文，以及排序和
五种状态栏：剩余、可用百分比、可用／总量、双卷容量条、隐藏。未知原厂语言
回退英文；缺少字库时保留已选中文偏好并显示提示。CPU、电池和时钟没有伪造数值。
该页仍是增量实现，未覆盖用户要求的全部 3.1 设置。

打开设置不写盘，Save 才提交，Back 放弃预览。两个 32 字节小端记录位于
`/System/Settings/shell.a` 和 `shell.b`；具体字段宽度以编解码器为准。提交先
重读基线，再写非活动槽、关闭、读回并精确比对，成功后更新内存设置。未来格式、
序号歧义和不确定 I/O 不被当成“空配置”覆盖。失败关闭可能已写出有效记录，
重开时重新读取；其掉电耐久性仍依赖既有 FAT 提交契约。

容量查询的成功与失败都会缓存。光标、重绘和普通目录切换不反复查询原厂卷。
刷新、设置／磁盘页、文件修改、应用／USB 返回、创建、扩容及更新会使缓存失效。
仅需要原厂容量的页面才触发原厂查询。原厂已用空间已包含 Aspex 容器，两卷总量
不相加；未知容量不显示伪造百分比。

宿主回归覆盖截断、错误写入、校验错误、序号回绕与冲突、未知版本、关闭失败、
读回不一致和满盘等情况，也覆盖本地化、回退、错误退出及缓存规则。私有原厂
字体夹具核对全部资源，并生成使用合成文件／容量数据的布局图；这些图不作为
产品截图。完整 Runtime、设置冷启动持久化和实际 LCD 仍需单独验收。
