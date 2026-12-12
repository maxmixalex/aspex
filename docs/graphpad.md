# GraphPad

GraphPad is an ordinary native AXF for short diagrams, pixel drawings and saved
visual notes. Copy `graphpad-3.0.0.axf` through Shell's USB mode to `/Apps` or
`/Inbox`, safely eject, then select the file and **Run**. It returns to the same
Shell when finished. [中文说明](#中文)

## Controls

| Key | Action |
|---|---|
| Arrow keys | Move one cell; draw or erase while that mode is active |
| F1 — DRAW | Toggle drawing mode; mark the current cell when enabled |
| F2 — ERASE | Toggle erasing mode |
| F3 — UNDO | Swap with the previous stroke or clear operation; press again to redo |
| F4 — CLEAR | Clear the page; undo remains available |
| F5 — SAVE | Save and read back a complete new page |
| F6 — EXIT, or ON/C | Return to Aspex Shell |
| 1 — L1 | Plot the current original L1 list when the optional original-object service is available |

The page has 120×48 monochrome cells displayed at twice their size. The header
shows the current mode and unsaved changes. Exit does not silently overwrite a
saved page: press **SAVE** to keep a change.

The L1 importer reads finite real values directly from the original environment.
It accepts integer and fractional values, scales them to the sketch page and
connects the samples. Lists longer than120 elements are sampled evenly across
the complete list, including both endpoints. The plot has no numeric axes and
is intended as a quick visual sketch. It replaces the current page only after
all reads succeed; **UNDO** restores the prior page, and **SAVE** is still
explicit. The original L1 value is never changed.

This optional path requires an ABI1.8 Runtime with the experimental original
object provider enabled. **NO API** means that service is absent. **L1 LAZY**
means the original list has not been loaded into memory; the importer does not
silently load it or use an older saved file. **L1 EMPTY**, **L1 TYPE** and
**L1 ERROR** leave the current page intact. The decimal scaler uses six digits
relative to the largest sampled exponent and does not require a floating-point
library. The copied-object API and its acceptance boundary are documented in
[original object reads](development/original-objects.md).

## Files and updates

GraphPad uses stable application ID `5`. Its private files are
`/Data/00000005/page0.dat` and `page1.dat`. Each contains a format/version marker,
sequence, dimensions, cursor, pixels and CRC32. Startup selects the newest valid
complete page. Save writes the other bank, then reopens and checks it before
reporting success; a failed save leaves the previous bank available. This is an
application file protocol, not a guarantee against every storage or power failure.

Moving, renaming, replacing or deleting the AXF does not remove those private
files. Back up the folder before deliberate data deletion or restoration. A
compatible update with the same application ID can reopen the same data.
Original Function data and user Programs have a separate lifetime.

## Build and validation

The current [application manifest](../apps/manifest.json) declares a GUI AXF,
ABI/core 1.7, an 8 KiB private stack and a 16×16 icon. From the source repository
or extracted SDK after [toolchain setup](../sdk/README.md):

```sh
poetry run python apps/build.py --out build/my-apps --dist dist/my-apps
poetry run python runtime/tools/axf.py verify dist/my-apps/graphpad-3.0.0.axf
```

The source is [`apps/src/graphpad.c`](../apps/src/graphpad.c), using the public API
available to third-party applications. Copy the resulting ordinary AXF through
USB; it needs no Program installer or separate original App workspace.

[Actual 3.1 model LCD and invocation evidence](media/3.1/README.md) covers the
identified candidate's display, return and cleanup. The [3.0 baseline](acceptance/3.0.0.md)
and [historical 2.x record](history/2.x/user/graphpad.md) retain their own workflow
and persistence results. They do not automatically certify a new build's
cold-start behavior. See [backup and recovery](user/backup-recovery.md).

## 中文

GraphPad 是普通原生 AXF，用于像素草图和短笔记。通过 Shell 的 USB 模式把
`graphpad-3.0.0.axf` 复制到 `/Apps` 或 `/Inbox`，安全弹出，选中文件并运行；退出后
返回同一个 Shell，不需要 Program 安装器或额外原厂 App 工作区。

方向键移动；F1 开关绘制，F2 开关擦除，F3 撤销／重做上一步，F4 清空，F5 保存并读回
验证，F6／ON 返回 Shell。页面为 120×48 单色格，整数放大显示；退出不会自动覆盖
旧图，保留修改需要按 SAVE。

按数字键 **1** 可通过可选原厂对象服务读取当前原厂 **L1**，把有限实数列表画成折线。
整数、小数均可；超过120个元素时在完整列表范围内均匀取样，并保留首尾。
所有读取成功后才替换草图，F3 可撤销，F5 才保存；不会改写原厂 L1。
**NO API** 表示当前 Runtime 未提供对象服务；**L1 LAZY** 表示原厂列表尚未驻留，
程序不会暗中载入或改用旧文件。空列表、非实数或读取错误均保留当前草图。

应用 ID 为 5，私有文件在 `/Data/00000005/` 下，使用 `page0.dat` 与 `page1.dat`
双份记录。启动选择序号最新且校验完整的记录；保存写另一份并读回检查。失败保留上一份，
但这不等于对所有存储故障或断电作保证。移动、重命名、替换或删除 AXF 不删除这些数据；
主动恢复或删除数据前请备份此目录。同 ID 的兼容更新使用原数据。

上面的命令按当前 manifest 构建 ABI/core 1.7 应用。实际模型画面与版本边界见链接记录；
历史版本的数据保持结果不能自动外推到任意新构建。[中文备份恢复](zh-CN/backup-recovery.md)
提供当前可执行步骤。
