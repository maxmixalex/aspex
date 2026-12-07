# Original saved-data cases / 原厂保存数据案例

The first completed case preserves an ordinary Home scalar across normal OFF
and a new original-OS model process. It uses the actual Rev19148 ARM OS and
normal front-panel keys. It does not expose a typed-object SDK service or
establish complete uninstall. Each additional type and update case has its own
evidence requirement.

首个完成案例验证了原厂 Home 实数变量经过正常 OFF 和新模型进程冷启动后的保持。
输入通过普通面板按键，由原厂 Rev19148 ARM 系统实际执行；这不表示已提供原厂对象
SDK 服务，也不等于完整卸载。其他类型及更新过程分别验收。

| Case / 案例 | Result / 结果 | Exact scope / 精确范围 |
|---|---|---|
| Home `Z = 314159` | **PASS: ordinary save and cold readback / 普通保存与冷读通过** | Z was observed as 0, assigned with ordinary STO, queried separately, saved by original OFF, and queried in a fresh process |
| Runtime update with this Z | Pending / 待验收 | The cold-readback result alone does not cover an update |
| New List, complex, Matrix, Note, Program or App-workspace sentinels | Not claimed / 尚未宣称 | Existing files in an archive do not substitute for independently created and queried typed cases |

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
and OFF sequence also completed; archive and update acceptance are separate.

冷读结果行的像素与关机前读回完全一致，并与原 `Z = 0` 的结果行不同；冷读整幅 LCD
的 **32,512 个像素**还与实际 G0 字节逐点一致。比较使用实际采集像素，没有 OCR 或
生成参照图。之后的普通归档 helper 暂存和 OFF 也完成；归档及更新仍是独立验收步骤。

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

The complete journals, model NAND and original user-file contents are private.
These are model observations from 2026-12-07 UTC (2026-12-08 UTC+08:00), not
physical-device measurements. [Archive-v2 acceptance](archive-v2-3.1.md) records
the earlier complete logical-backup case and its distinct identity limitations.

完整日志、模型 NAND 和原厂用户文件内容保持私有。运行日期为 UTC 2026-12-07，
对应中国时间 12 月 8 日，属于模型观察，不是实体机测量。
[归档 v2 验收](archive-v2-3.1.md)记录此前完整逻辑备份案例及其独立的身份限制。
