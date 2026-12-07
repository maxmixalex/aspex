# Original saved-data cases / 原厂保存数据案例

The completed Home scalar case preserves `Z = 314159` across normal OFF,
a new original-OS model process, an ordinary USB Runtime update, and another
cold startup. It uses the actual Rev19148 ARM OS and normal front-panel keys.
It does not expose a typed-object SDK service or establish complete uninstall.
Each additional type and Runtime version has its own evidence requirement.

已完成案例验证了原厂 Home 实数变量 `Z = 314159` 经过正常 OFF、新模型进程冷启动、
普通 USB Runtime 更新及再次冷启动后的保持。
输入通过普通面板按键，由原厂 Rev19148 ARM 系统实际执行；这不表示已提供原厂对象
SDK 服务，也不等于完整卸载。其他类型及 Runtime 版本分别验收。

| Case / 案例 | Result / 结果 | Exact scope / 精确范围 |
|---|---|---|
| Home `Z = 314159` | **PASS: ordinary save and cold readback / 普通保存与冷读通过** | Z was observed as 0, assigned with ordinary STO, queried separately, saved by original OFF, and queried in a fresh process |
| Runtime `0x30102 → 0x30103` with this Z | **PASS: update and fresh cold readback / 更新及再次冷读通过** | Ordinary MSC copy, confirmed update, actual new Runtime execution, original HID, normal OFF, and Z queried before Aspex in a fresh process |
| Bounded archive comparison | **PASS for recorded files and settings / 所记录文件与设置比对通过** | Post-update archive completed normally; 83 original content files are byte-identical and the Z-linked settings prefix is unchanged. Pre-update content came from a verified export whose later teardown failed; that failed NAND was never a healthy seed |
| Home list `L9 = {2,4,8}` | **PASS: ordinary save and cold readback / 普通保存与冷读通过** | Old empty L9 preserved in the original backup; ordinary STO and independent query on a new model copy, normal OFF, then query before Aspex in a fresh process. Update/archive comparison is separate |
| New complex, Matrix, Note, Program or App-workspace sentinels | Not claimed / 尚未宣称 | Existing files in an archive do not substitute for independently created and queried typed cases |

## Scalar Z: completed cold case / Z 实数变量：已完成冷启动案例

The normal input was `314159`, F1 **STO▶**, ALPHA then `3` for **Z**, ENTER.
A second `Z` expression returned `314159`. Ordinary original OFF completed,
including the checked original save/flush path and a clean model-process exit.
A new process booted that exact saved NAND and queried `Z` again before opening
Aspex. The value was still `314159`.

普通输入依次为 `314159`、F1 **STO▶**、ALPHA 后按 `3` 输入 **Z**、ENTER；
随后单独查询 `Z` 返回 `314159`。原厂 OFF 的保存／刷写路径及模型退出均通过检查。
新进程使用该精确 NAND 启动，并在打开 Aspex 之前再次查询 `Z`，结果仍为 `314159`。

The value-row pixels match the pre-OFF readback exactly and differ from the
previous `Z = 0` row. Independently, all **32,512 LCD pixels** in the cold
readback frame equal the actual G0 bytes. This comparison uses captured pixels,
not OCR or a generated reference image. The subsequent ordinary helper-staging
and OFF sequence also completed; archive acceptance remains separate.

冷读结果行的像素与关机前读回完全一致，并与原 `Z = 0` 的结果行不同；冷读整幅 LCD
的 **32,512 个像素**还与实际 G0 字节逐点一致。比较使用实际采集像素，没有 OCR 或
生成参照图。之后的普通归档 helper 暂存和 OFF 也完成；归档仍是独立验收步骤。

| Evidence / 证据 | Identity / 身份 |
|---|---|
| Store run | `typed-z-stage-run`: 6 commands, 36 completed observed calls; normal OFF |
| Cold readback and staging run | `typed-z-cold-run`: 18 commands, 249 completed observed calls; normal OFF |
| Frozen Runtime | `0x00030102`, SHA-256 `9e378979d3a4ca69f55497ee4ca350897b63ee6b10601e40c4e54d2649e1541a` |
| Store-run base audit SHA-256 | `59922435dac26f6724ef26dc2e6de237ce370d74b6472c4d2334e853578b6433` |
| Cold-run base audit SHA-256 | `8468b22b76d6d32a95ef6df8bbc9b2158b7938a5131ff2aa9eca32b804ec9b13` |
| Stored raw NAND SHA-256 | `7d4b12a1bf7f4abadb0a0cb669ba8f44038ba266c3c5990bc755bbfd13161825` |
| Cold-readback source PNG SHA-256 | `cf7dbb286ec31723827ec804f6aab0d308c391e9dbde5755a8f15b1110ddd629` |
| Compared value-row RGB SHA-256 | `0216def4412999696bba8831974d1e6d675e4296d4c8f2e391721222f6b770a4` |

## Ordinary update and cold readback / 普通更新及再次冷读

The update starts from the healthy checkpoint saved immediately after the Z
assignment. In the ordinary Aspex browser, the host copies the exact `0x30103`
AXRT to Inbox through MSC. All 28 expected files are read back and hashed. The
user opens that AXRT and confirms the update, exits the old Shell, and reopens
Aspex. The new Runtime's relocated code and initially zero BSS are observed
before returning to the original Home. `Z` still evaluates to `314159`.

更新从刚完成 Z 赋值并正常保存的健康 checkpoint 开始。在普通 Aspex 浏览器中，
主机经 MSC 将精确的 `0x30103` AXRT 复制到 Inbox，并逐项读回核对 28 个预期文件。
用户打开该 AXRT、确认更新、退出旧 Shell，再打开 Aspex；观察确认新 Runtime
实际装载，重定位代码和初始零 BSS 均匹配。返回原厂 Home 后，`Z` 仍为 `314159`。

The original HID exchange and normal OFF complete. A fresh model process then
boots the saved NAND and queries `Z` **before opening Aspex**. Its value-row
pixels exactly match the original assignment and both update-run readbacks;
all 32,512 LCD pixels independently match G0. This second process also completes
normal OFF after staging the existing archive helper. Only this scalar and
these exact Runtime inputs are covered; lists, matrices and other object types
remain separate cases.

原厂 HID 通信和正常 OFF 均完成。随后新模型进程从保存的 NAND 启动，**在打开
Aspex 之前**再次查询 `Z`；结果行与首次赋值、更新前及更新后读回的像素完全一致，
整幅 LCD 的 32,512 个像素独立核对 G0 也一致。该进程在暂存已有归档 helper 后
再次正常 OFF。结论只覆盖这个实数变量和这些精确 Runtime 输入；列表、矩阵等对象
类型仍需分别验收。

| Evidence / 证据 | Identity / 身份 |
|---|---|
| Ordinary update run | `typed-z-update-run`: 33 commands, 607 completed calls; normal OFF |
| New Runtime | `0x00030103`, SHA-256 `bb489afd6ba58772efb465d22ecf0c20de5016b39cc33cf8310df8e62a8b92fd` |
| Independent update audit SHA-256 | `bcc165704fdd2fc20533b289edb12d247d7dd5660893a80e7db9ba55e2d4a500` |
| Post-update cold run | `typed-z-postcold-run`: 18 commands, 248 completed calls; normal OFF |
| Independent post-update cold audit SHA-256 | `a602c1514c156d7b20d04eebd8351f622b4078f9160a298c35adbebd58f7975d` |
| Post-update cold source PNG SHA-256 | `1d1fdc1e0dd586100e47f1a1bfde1687cc99e90ed9beb7e355cf9789535acd09` |

## List L9: completed cold case / L9 列表：已完成冷启动案例

A new working copy starts from the accepted pre-update Z checkpoint. Before any
change, the original Home query shows `L9 = {}`. The original `L9.hplist` remains
preserved in the earlier backup: 8 bytes, SHA-256
`f51ad02c8b5ca82e1aef4fdc0857086b5a70683b986c963f502a2f567651568c`.
The test copy is not presented as the original user snapshot.

新的工作副本从更新前已验收的 Z checkpoint 启动；修改前先在原厂 Home 查询，观察
`L9 = {}`。先前备份中的原始 `L9.hplist` 继续保留，长度 8 字节，SHA-256 如上。
修改后的测试副本不作为原始用户快照。

The normal keys enter `{2,4,8}`, F1 **STO▶**, ALPHA then **(** for **L**, `9`,
ENTER. A separate `L9` expression returns `{2,4,8}`; a separate `Z` query still
returns `314159`. After normal original OFF, a fresh model process boots that
exact checkpoint. Before opening Aspex, both expressions return the same values.
All 32,512 pixels in each selected actual LCD frame match its G0 bytes, and each
value row matches its independent pre-OFF readback exactly.

普通按键输入 `{2,4,8}`，按 F1 **STO▶**、ALPHA 后按 **(** 输入 **L**、`9`、ENTER。
随后单独查询 `L9` 返回 `{2,4,8}`，再查询 `Z` 仍返回 `314159`。原厂正常 OFF 后，
新模型进程从该精确 checkpoint 启动，在打开 Aspex 之前分别查询，两个值均保持。
所选实际 LCD 的全部 32,512 像素逐点匹配 G0，结果行也与独立的关机前读回完全一致。

| Evidence / 证据 | Identity / 身份 |
|---|---|
| Store and independent query | `typed-l9-stage-run`: 10 commands, 55 completed calls; normal OFF |
| Store semantics audit SHA-256 | `11a5725db8f5d7069c561940a1ca0cdba1225d7f1e575fbb338ba34ae3318ce3` |
| Fresh cold queries and helper staging | `typed-l9-cold-run`: 20 commands, 257 completed calls; normal OFF |
| Cold semantics audit SHA-256 | `265b5a87ce3474a3a0518e1b8732233dd3ee39ec915073c009ddf261d75e6cd7` |
| Cold L9 source PNG SHA-256 | `a7bef2331dd302dbea3a211b41de9d2a8ce584d04b09e309d367b2fb2c38cbaa` |
| Matched L9 value-row RGB SHA-256 | `7401d77c6e1f7449577b4faf562ec8661dad13c41e072ca7194bb74f14586d2a` |
| Runtime | The exact `0x30102` / `9e3789…` artifact recorded above |

This proves the ordinary save/cold case for this one three-element list. It does
not yet claim this list's update or archive comparison, arbitrary nested lists,
a typed-object SDK provider, or complete removal. The existing helper was staged
after the cold queries and the process ended with normal OFF; the subsequent
archive is a separate run.

结论只覆盖这个三元素列表的普通保存和冷读；尚不宣称本列表的更新／归档比对、任意
嵌套列表、原厂对象 SDK 服务或完整卸载。冷读之后暂存既有 helper 并正常 OFF；之后的
归档属于单独运行。

## Saved-file comparison / 已保存文件比对

The post-update `archive-v2-export-run5` completes all 14 commands, 2,296
observed calls, restored original HID and normal OFF. Its external backup has
89 original content files and the same opened-name set as the verified
pre-update export data. **83 files are byte-identical**. The six changed files
are `calc.settings` and five Aspex Runtime, staging or journal files; no other
content-file change is present in these two captures.

更新后 `archive-v2-export-run5` 完成 14 条命令、2,296 次观察调用、原厂 HID 恢复及
正常 OFF。外部备份含 89 个原厂内容文件，其实际打开名称集合与更新前已核验导出数据
一致，其中 **83 个文件逐字节相同**。改变的六个文件是 `calc.settings` 和五个 Aspex
Runtime、暂存或日志文件；这两份采集中没有其他内容文件改变。

The existing bounded settings parser accepts both `calc.settings` files and
preserves their bytes. Their first 444 bytes, 16 saved workspace names and saved
Ans record agree. The prefix includes the bytes correlated with this Z
assignment; the actual numeric meaning is established by the independent
original Home queries. This is not a general numeric decoder. History has 12
records before and 16 afterward; the entire history is not claimed unchanged.

既有有界设置解析器接受两份 `calc.settings`，并保持其原字节。两者前 444 字节、16 个
已保存工作区名称及 Ans 记录一致；该固定头包含与本次 Z 赋值相关的字节，实际数值含义
由原厂 Home 的独立查询验证。这不构成通用数值解码器。历史记录从 12 条变为 16 条，
没有宣称整段历史不变。

The pre-update content is independently verified data from `archive-v2-export-run3`.
That run's later `quiet_end` failed to return, so its overall status remains
**FAILED**, with no ordinary OFF or healthy checkpoint. The update instead
started from the earlier healthy assignment checkpoint. The observed post-update
directory and handle checks are described in the [archive acceptance](archive-v2-3.1.md);
they do not authorize conversion, deletion or full uninstall.

更新前内容取自 `archive-v2-export-run3` 中独立核验的数据；该次随后 `quiet_end`
未返回，整轮仍为 **FAILED**，没有正常 OFF，也不是健康 checkpoint。更新使用的是更早
的健康赋值 checkpoint。更新后的目录及句柄观察见[归档验收](archive-v2-3.1.md)，
这些结果不授权转换、删除或完整卸载。

Comparison audit SHA-256 / 比对审计摘要：
`9b084a6d5da6e909e9f329fba93993c1a11114e07e0bcc4a5bf709fb396e09ed`.

The complete journals, model NAND and original user-file contents are private.
These are model observations from 2026-12-07 UTC (2026-12-08 UTC+08:00), not
physical-device measurements. [Archive-v2 acceptance](archive-v2-3.1.md) records
the earlier complete logical-backup case and its distinct identity limitations.

完整日志、模型 NAND 和原厂用户文件内容保持私有。运行日期为 UTC 2026-12-07，
对应中国时间 12 月 8 日，属于模型观察，不是实体机测量。
[归档 v2 验收](archive-v2-3.1.md)记录此前完整逻辑备份案例及其独立的身份限制。
