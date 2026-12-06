# One-time original-filesystem maintenance / 一次性原文件系统维护

This is a standalone AXF for the pinned Rev19148 OS. It is separate from the
normal Aspex3 Shell and application launcher. Its production source, builder,
host capture driver, typed converters and ARM boundary tests are tracked here.
Those tests are not original-OS execution or physical-device acceptance. The
current read-only RSP/QMP host driver is **model-only**. An integrated Aspex3
maintenance launch and a real-device export transport are still required before
this can be presented as a complete physical uninstall flow.

这是针对固定 Rev19148 系统的一次性独立 AXF，不属于普通 Shell 或应用启动流程。
源码、构建器、捕获工具、类型转换及 ARM 边界测试均在仓库中；边界测试不等同于实际
原系统或真机验收。目前 RSP/QMP 主机工具仅适用于模型。Aspex3 内的维护启动入口及
真机外部备份传输尚须完成，不能把当前工具描述成已经验收的完整真机卸载流程。

## Build and select the operation / 构建与选择操作

```sh
python -m migration build-helper --mode legacy --output /new/upgrade-helper \
  --cc /path/to/arm-none-eabi-gcc
python -m migration build-helper --mode uninstall --output /new/removal-helper \
  --cc /path/to/arm-none-eabi-gcc
```

Each new output directory contains an AXF, its ELF, compile log and `build.json`
with source/artifact hashes and observer symbol offsets. Both artifacts use
ABI1.4 so the upgrade preparation helper can run before replacing a2.2 Runtime.
No original firmware or extracted Function template is distributed.

`legacy` removes only saved compiled bindings to `ASPEX`, `ASPEXCTL` and
`ASPEXPUT`. It retains `ASPEXRT`, complete class15 App/workspace bodies, Notes,
Program source, symbol tables, numeric settings and unrelated files. Run it
**before** the2.2-to3 Bootstrap update. After successful capture, rewrite and
flush, stop without ordinary SAVE, use the original updater to install3, and let
the first Shell session migrate the retained Apps/private data to FAT.

`uninstall` also removes the saved `ASPEXRT` bindings and converts class15 App
bodies to original Function placeholders while preserving their numeric
settings. App bodies are validated through a4096-byte stream, including large
workspace records. Programs, settings and value files currently have a12288-byte
input limit and an8192-byte parser pool. Either limit may block preflight; no
typed writes start until every source passes that native preflight. Unknown
serialized layouts also block. Keep the external archive and report the actual
blocker; these limits are not silently skipped.

`legacy` 仅解除三个旧命令的已保存编译绑定，保留 `ASPEXRT`、完整原生工作区及用户
源码、Note、符号表和设置。应先执行该准备步骤，再升级 Bootstrap；转换并刷新成功
后不执行普通 SAVE，直接结束会话并通过原厂更新程序安装3，再由首次 Shell 迁移至
FAT。`uninstall` 还解除 `ASPEXRT` 并把旧原生 App 变为保留数值设置的 Function 占位
对象。大型 App 使用4096字节流式检查；程序、settings、值文件仍有12288字节输入及
8192字节解析池限制。所有对象先预检，任一限制或未知布局均在写入前阻止操作。

## Capture and apply in a disposable model / 在可丢弃模型副本中捕获与执行

Launch the chosen AXF through the existing ordinary launcher and leave it at
`CONNECT HOST BACKUP TOOL`. The model must already expose its normal GDB/QMP
ports. Use a fresh writable NAND clone; retain original inputs unchanged.

```sh
python -m migration model-helper \
  --model-pid MODEL_PID --gdb-port GDB_PORT --qmp-port QMP_PORT \
  --binary /path/to/qemu-system-arm --binary-receipt /path/to/build-receipt.json \
  --helper-elf /new/upgrade-helper/aspex-upgrade-preparation.elf \
  --helper-build /new/upgrade-helper/build.json \
  --stock-image /path/to/original19148.sb --output /new/migration-run
```

The driver checks the exact model identity/PID/ports and live relocated helper
image. It sends only ordinary key events; RSP memory/register writes are rejected.
Before entering the backup code, it captures every original file with exact
UTF16 name and attributes, writes and fsyncs `recovery.axm`, reopens it, and
independently checks the entire typed plan. The helper then re-reads the complete
inventory and refuses any change. Every replacement is reopened and byte-checked.
The driver captures all resulting files, verifies the exact plan, observes both
original cache/media flush results, and closes the model without an ordinary
SAVE. `before.bin`, `after.bin`, `observations.json`, the archive and wire log
remain available for the existing removal receipt and original-updater gate.

主机检查模型身份、进程与端口以及加载后重定位的 helper 字节；只发送普通按键，拒绝
RSP 内存或寄存器写入。完整原文件清单被外部备份、fsync、重新打开并分类校验后才
输入备份确认码；helper 再次读取完整清单，变化则拒绝。替换文件逐字节读回，主机
复核全部结果并观察两次原系统刷新，再直接结束模型，避免 SAVE 恢复内存中的旧绑定。

Rev19148 truncates some names at embedded U+FFFF. Such files require a reviewed
raw directory capture with a complete immutable inventory. Prepare and pass
exact LFN/SFN evidence; the tool checks ordinals, short-name checksum, raw UTF16,
attributes, length and current content. A same-content match alone is refused:

```sh
python -m migration prepare-name-bindings /path/to/original-inventory \
  --output /new/name-bindings.json
# Add --name-bindings /new/name-bindings.json to model-helper.
```

The inventory directory uses the existing readback layout: `snapshot.bin`,
`readback.json`, `name-bindings.json`, and captured512-byte `sectors/<lba>.bin`.
All LFN entries preceding each selected SFN must be present. Missing preceding
sectors or an empty/ambiguous truncated prefix block rather than guess.

## Explicit cleanup / 显式清理清单

Full removal can additionally take `--purge-selection selection.json`:

```json
{
  "schema": "aspex.uninstall-selection.v1",
  "names_utf16_hex": ["410058005200540030002e00620069006e00"]
}
```

This example selects exactly `AXRT0.bin`. Review names against the captured
inventory; a filename prefix is not ownership evidence. At most64 exact resource
filenames can be selected. Typed App/Program/Note/settings files, protected files,
absent files and ambiguous entries are rejected. The complete current bytes are
included in the externally reopened archive before approval. The selection is
bound into the backup challenge; native code checks each selected file's length
and CRC again, calls the original unlink primitive, and requires the exact
missing-file status afterward. The host verifies absence of selected files and
every byte/attribute of all retained files. Any partial failure stops without
SAVE and keeps the archive for recovery. No prefix-wide deletion is implemented.

示例只选择 `AXRT0.bin`。选择必须逐项核对，不能把前缀当作所有权证据。最多64个
明确的普通资源文件；类型文件、受保护文件或不存在文件会被拒绝。清理名单也绑定到
备份确认码；原调用先复核长度及 CRC，删除后必须返回精确的文件不存在状态。主机
核对选中文件确已删除、其余内容和属性完全保留。部分失败时停止且不 SAVE，备份不删。

All Shell/app FAT handles must be closed and the shared FAT volume unmounted
**before loading the helper's maintenance execution scope**. Loading the AXF
fully into RAM may precede that unmount; execution and original container deletion
must follow it. The helper never returns after mutation, so a maintenance launcher
must not plan to resume the old Shell. Running full cleanup inside an ordinary
child App scope is not supported. Removing the active Runtime/container before
this ownership handoff is unsafe and is not authorized by the model driver.

A physical-friendly completion path should carry the same bounded inventory/data
frames over an explicitly owned USB maintenance transport, stream the archive to
the external host, then require a reopened/hash-verified backup before accepting
the selection-bound code. It must retain only a4KiB transfer buffer, release
ordinary USB/FAT ownership before maintenance, and preserve the stop-without-SAVE
ordering before the original updater. That transport and its disconnect recovery
are proposed work, not implemented or accepted functionality in this driver.

真机后续需要独占 USB 的维护传输，把相同的有界数据帧直接备份到外部主机，并在主机
重新打开校验后才允许确认。它不能把整个 FAT 容器备份回同一个容器。普通 Shell/应用
句柄应先关闭，FAT 先卸载；helper 可预先完整加载至 RAM，之后才执行维护。修改后
不得返回旧 Shell，也不能 SAVE。此真机传输及掉线恢复尚未实现或验收。
