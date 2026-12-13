# One-time original-filesystem maintenance / 一次性原文件系统维护

This is a standalone AXF for the pinned Rev19148 OS. It is separate from the
normal Aspex3 Shell and application launcher. Its production source, builder,
host capture driver, typed converters and ARM boundary tests are tracked here.
Those tests are not original-OS execution or physical-device acceptance. The
current read-only RSP/QMP host driver is **model-only**. Current Aspex3 accepts
only the dedicated archive/diagnostic artifact (`AXDG`, App ID `0x41584447`).
It stages that helper for the controlled startup entry. This build contains no
conversion or deletion path. Historical `AXUN` helpers (`0x4158554E`) are rejected
by the normal Aspex3 launcher. A verified live-state preservation gate and a
real-device export transport are still required for complete physical removal.

这是针对固定 Rev19148 系统的一次性独立 AXF，不属于普通 Shell 或应用启动流程。
源码、构建器、捕获工具、类型转换及 ARM 边界测试均在仓库中；边界测试不等同于实际
原系统或真机验收。目前 RSP/QMP 主机工具仅适用于模型。当前 Aspex3 只接受专用 AXDG
归档/诊断构建，将其暂存以供受控启动入口使用；该构建不包含转换或删除路径，普通
启动器拒绝历史 AXUN 工具。当前 RAM 状态保存保证及真机外部备份传输仍须验证。

## Build and select the operation / 构建与选择操作

```sh
python -m migration build-helper --mode archive --output /new/archive-helper \
  --cc /path/to/arm-none-eabi-gcc
python -m migration build-helper --mode legacy --output /new/upgrade-helper \
  --cc /path/to/arm-none-eabi-gcc
python -m migration build-helper --mode uninstall --output /new/removal-helper \
  --cc /path/to/arm-none-eabi-gcc
```

Each new output directory contains an AXF, its ELF, compile log and `build.json`
with source/artifact hashes and observer symbol offsets. All three artifacts use
ABI1.4; the upgrade preparation helper can run before replacing a 2.2 Runtime.
No original firmware or extracted Function template is distributed.

`archive` is the only Aspex3 maintenance mode accepted by the current source. After export it only
accepts return/cancel; F1, F3 and numeric keys cannot reach conversion, original
file writes, or unlink. The host automatically treats it as `--capture-only` and
refuses cleanup selections. Its ELF has no migration, replacement or purge
functions. The other two builders remain for controlled earlier-API upgrade and
model research. Newly built legacy/uninstall tools also force archive-only when
invoked with API1.7 or newer; this cannot retrofit old binaries, so Aspex3 rejects
the historical App ID rather than trusting it.

`archive` 是当前 Aspex3 的维护操作：导出后只可返回/取消，F1、F3 及数字键不能进入
转换、原文件写入或删除。主机自动只捕获，拒绝清理选择；ELF 不包含迁移、替换或
purge 函数。其余两个构建保留给受控的旧 API 升级与模型研究。新编译的旧模式在
API1.7及以后也会强制只读，但这不能修改历史二进制，因此3.0直接拒绝旧 App ID。

`legacy` removes only saved compiled bindings to `ASPEX`, `ASPEXCTL` and
`ASPEXPUT`. It retains `ASPEXRT`, complete class15 App/workspace bodies, Notes,
Program source, symbol tables, numeric settings and unrelated files. Run it
**before** the2.2-to3 Bootstrap update. After successful capture, rewrite and
flush, stop without ordinary SAVE, use the original updater to install3, and let
the first Shell session migrate the retained Apps/private data to FAT.

`uninstall` also removes the saved `ASPEXRT` bindings and converts class15 App
bodies to original Function placeholders while preserving their numeric
settings. The unique canonical `Aspex.hpapp` is an exception: full removal
requires its explicit archived deletion, paired with removal of its exact saved
Catalog name. Leaving an Aspex Function entry is not accepted as complete removal.
App bodies are validated through a4096-byte stream, including large
workspace records. Programs, settings and value files currently have a12288-byte
input limit and an8192-byte parser pool. Either limit may block preflight; no
typed writes start until every source passes that native preflight. Unknown
serialized layouts also block. Keep the external archive and report the actual
blocker; these limits are not silently skipped.

`legacy` 仅解除三个旧命令的已保存编译绑定，保留 `ASPEXRT`、完整原生工作区及用户
源码、Note、符号表和设置。应先执行该准备步骤，再升级 Bootstrap；转换并刷新成功
后不执行普通 SAVE，直接结束会话并通过原厂更新程序安装3，再由首次 Shell 迁移至
FAT。`uninstall` 还解除 `ASPEXRT` 并把旧原生 App 变为保留数值设置的 Function 占位
对象。唯一的标准 `Aspex.hpapp` 必须在明确选择并备份后删除，同时移除已保存 Catalog
中的对应名称；留下 Aspex Function 入口不算完整卸载。大型 App 使用4096字节流式
检查；程序、settings、值文件仍有12288字节输入及
8192字节解析池限制。所有对象先预检，任一限制或未知布局均在写入前阻止操作。

## Capture and apply in a disposable model / 在可丢弃模型副本中捕获与执行

Use the controlled startup workflow for the current archive artifact. Earlier
legacy experiments use their explicitly supported older launcher. Leave it at
`CONNECT HOST BACKUP TOOL`. The model must already expose its normal GDB/QMP
ports. Use a fresh writable NAND clone; retain original inputs unchanged.

```sh
python -m migration model-helper \
  --model-pid MODEL_PID --gdb-port GDB_PORT --qmp-port QMP_PORT \
  --binary /path/to/qemu-system-arm --binary-receipt /path/to/build-receipt.json \
  --helper-elf /new/archive-helper/aspex-original-archive.elf \
  --helper-build /new/archive-helper/build.json \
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

For archive-only invocations there is no backup code or apply stage: the driver
stops after the external archive has been fsynced, reopened and verified. It
records `archive_only: true` and `live_state_preservation_verified: false`.
If a startup context is present, frame7 copies the96-byte ACM1 context. The host
checks its ENTERED phase, origin, read-only mode, sequence, nonce and exact helper
SHA-256/length/version. This is startup provenance, never proof of a hardware
cold reset, successful SAVE, or permission to convert files.

只读调用不输入备份确认码、不执行 apply：外部归档 fsync、重新打开并核验后即停止。
若有启动上下文，frame7复制96字节 ACM1，并核对 ENTERED 阶段、来源、只读模式、序号、
nonce与工具精确哈希/长度/版本。这只能记录启动来源，不能证明硬件冷复位、SAVE成功，
也不能授权转换。归档明确记录尚未验证 live-state 保存。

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

The following conversion/cleanup protocol is retained for controlled older-API
research and its ARM/host contract tests. It is not enabled by the current
Aspex3 archive-only startup path. That path may prepare a reviewable selection,
but refuses to apply it until an independent live-state preservation gate exists.

以下转换与清理协议保留用于受控旧 API 研究及 ARM/主机契约测试；当前 Aspex3 启动
归档路径不启用它。可以从归档制作审核清单，但不能通过归档工具执行该清单。

An explicitly supported mutable invocation can take `--purge-selection selection.json`:

```json
{
  "schema": "aspex.uninstall-selection.v1",
  "names_utf16_hex": ["410058005200540030002e00620069006e00"]
}
```

This example selects exactly `AXRT0.bin`. Review names against the captured
inventory; a filename prefix is not ownership evidence. At most64 exact names
can be selected. Typed App/Program/Note/settings files are rejected, with one
exception for the exact canonical platform entry described below. Protected,
absent and ambiguous files are rejected. The complete current bytes are
included in the externally reopened archive before approval. The selection is
bound into the backup challenge; native code checks each selected file's length
and CRC again, calls the original unlink primitive, and requires the exact
missing-file status afterward. The host verifies absence of selected files and
every byte/attribute of all retained files. Any partial failure stops without
SAVE and keeps the archive for recovery. No prefix-wide deletion is implemented.

示例只选择 `AXRT0.bin`。选择必须逐项核对，不能把前缀当作所有权证据。最多64个
明确文件；类型文件仅允许下述标准平台入口例外，受保护文件或不存在文件会被拒绝。清理名单也绑定到
备份确认码；原调用先复核长度及 CRC，删除后必须返回精确的文件不存在状态。主机
核对选中文件确已删除、其余内容和属性完全保留。部分失败时停止且不 SAVE，备份不删。

For Aspex3, first capture a complete archive with `--capture-only`, then review
and select the canonical entry from that archive. Only include files that are
actually present in the inventory:

```sh
python -m migration select-cleanup /new/capture/recovery.axm \
  --name Aspex.hpapp --name AX3RET0.DAT --name AX3RET1.DAT \
  --output /new/selection.json
# Review only: the current Aspex3 archive-only invocation refuses to apply this.
```

The canonical exception requires the exact UTF-16 filename `Aspex.hpapp` and its
60-byte class15/AXCA/schema/App-ID/version structure; nondefault numeric settings
are permitted and remain in the recovery archive. The host requires the built
helper feature `canonical-platform-removal-v1`, creates a new plan with
`remove_platform: true`, and binds the selected original length/hash/attributes.
Native preflight keeps that App body unchanged, transforms settings by removing
only the exact Aspex name and decrementing its count, and preserves all remaining
name order and preferences. Only after every typed replacement succeeds can the
helper recheck the original 60 bytes/CRC and unlink the entry. A receipt requires
both its absence and the exact planned settings. `Aspex.hpappnote` and
`Aspex.hpappprgm` remain unless a separate future policy explicitly covers them;
Program command bindings are transformed while their source is preserved.

`AX3MIG0.DAT`/`AX3MIG1.DAT` are migration journals and
`AX3RET0.DAT`/`AX3RET1.DAT` are retirement backup-identity ledgers. The review plan
recognizes these exact names as role hints; that never automatically selects or
deletes them. Capture all existing slots, containers, code banks and private data.
Only explicitly selected, externally archived files may be removed.

Aspex3 的标准入口例外同时要求精确文件名、60字节结构、类号、AXCA、schema、App ID
及版本匹配；数值设置无需是默认值，原始字节全部进入备份。主机要求新 helper 的功能
标记，并将 `remove_platform: true` 与明确选择绑定。原生预检保留原 App 字节，只在
settings 删除精确的 Aspex 名称并减小计数，保持其余顺序和偏好。所有类型替换成功后，
再次核对原始60字节和 CRC 才删除入口；凭据同时验证入口不存在与 settings 精确匹配。
关联 Note/Program 默认保留，Program 仅解除绑定并保留源码。AX3MIG 双槽及新增 AX3RET
双槽都应完整备份；识别名称只用于审核提示，不会自动选中或按前缀删除。

These archives cover persisted original files. They do not yet prove that every
unsaved Home/history/Ans/App change was persisted before capture. A normal OFF
followed by an independent cold maintenance entry must be checked against an
independent expected live-state manifest; a successful original writer return
is insufficient because the original typed writer ignores short writes. The
post-load entry and this preservation gate are separate acceptance work. Do not
describe the current model-only raw-file receipt as proof of arbitrary live-state
preservation or a complete physical uninstall.

当前备份覆盖原文件系统已保存内容，尚不能证明捕获前所有未保存的 Home/history/Ans/
App 改动均已落盘。正常 OFF 后独立冷启维护仍须与独立预期清单比对；原厂类型写入器
忽略短写，返回成功不能代替验证。启动门禁与该保存保证属于独立验收项目。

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
