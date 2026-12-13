# Aspex 3.0 complete removal / 完整卸载

Removing AXF applications, disabling Runtime, and restoring the original system
are separate operations. Complete removal restores the pinned original Rev19148
system only after every persistent native command and native App dependency has
been transformed and backed up. The primary FAT containers and user files can
remain as inert recovery data, or be removed through an explicit externally
backed-up cleanup selection. Deleting files by an `AX`, `U`, `D` or `ASPEX`
filename prefix is not part of this process.

删除 AXF 应用、停用 Runtime、恢复原厂系统是三个不同的操作。完整卸载应先备份并迁移
原系统中所有原生应用对象及已绑定命令，再通过原厂更新程序恢复经过校验的 Rev19148
镜像。FAT 容器和用户私有文件可以作为恢复数据保留，也可在外部备份校验后按明确
清单逐项删除；不能仅凭文件名前缀批量删除。

The standalone native helper, build/capture commands, selective2.2-to3 upgrade
mode, exact cleanup protocol and current limits are documented in
[migration/HELPER.md](../../migration/HELPER.md). Its maintained ARM tests are
boundary tests, not original-OS or physical acceptance. The RSP/QMP capture
driver is model-only. Current Aspex3 stages only the dedicated AXDG read-only
archive tool for controlled startup and rejects historical mutable AXUN tools.
Verified preservation of the current live state and physical backup transport
remain requirements before complete user-facing removal is accepted.

独立 helper、构建与捕获命令、2.2到3选择性升级、清理协议和现有限制详见上述文档。
ARM 测试不等同于原系统或真机验收；RSP/QMP 工具仅供模型使用。当前3.0只暂存专用
AXDG只读归档工具供受控启动使用，并拒绝历史可写 AXUN 工具；当前 live-state 保存
保证及真机备份传输仍须验证。

The commands below prepare and verify evidence. They do not directly flash a
physical calculator. The existing original-updater model workflow accepts the
resulting removal receipt; physical-device removal still needs its own validated
firmware, transport, power and recovery acceptance. No original firmware image
or firmware-derived template is distributed with these tools.

以下命令负责生成和校验卸载材料，不直接刷写真机。现有模型更新流程接受其生成的
卸载凭据；真机仍须有独立验证的固件、传输、供电与恢复流程。工具不附带原厂固件或
从原厂镜像提取的模板。

## 1. Capture and archive / 完整捕获与备份

Use a complete original-filesystem capture, not just the Connectivity Kit App
list. Preserve exact UTF-16 filenames, attributes, complete contents, directory
termination evidence, and the capture receipt. This includes `calc.settings`,
App/Note/Program files, AXRT and AXF banks, both `ASPEXUSB.DAT` and `ASPEXALT.DAT`
if present, `AX3MIG0.DAT`/`AX3MIG1.DAT`, `AX3RET0.DAT`/`AX3RET1.DAT`, and original
private files. A complete FAT export alone is not a
complete original-filesystem uninstall backup.

使用原文件系统的完整清单，而不是仅使用连接套件的应用列表。保留文件名的原始
UTF-16 编码、属性、全部内容、目录遍历完成证据和捕获记录。必须包含 settings、
App/Note/Program、代码库、存在的两个 FAT 容器以及原私有文件。单独导出 FAT 中的
文件不能代替完整卸载备份。

```sh
python -m migration plan before/snapshot.bin \
  --stock-image /path/to/original19148.sb \
  --capture-receipt before/capture-receipt.json \
  --output recovery.axm
python -m migration inspect recovery.axm
python -m migration uninstall-plan recovery.axm --output uninstall-plan.json
```

The plan lists every typed replacement and every retained file with exact hashes.
Exit code 2 means classification or original-profile verification is incomplete;
keep the archive and resolve the listed blockers before applying any removal.
Existing archive/plan filenames are never overwritten.

计划逐项列出需要替换的类型文件和原样保留的文件及哈希。退出码 2 表示分类或原厂
配置校验尚未完成；应保留备份并解决计划中的阻塞项，不能继续恢复系统。已有备份或
计划文件不会被覆盖。

## 2. Transform and verify / 迁移并逐字节复核

Apply the approved replacements with the existing native typed migration helper
while the original OS is running. Class-15 native workspaces become ordinary
Function placeholders under their existing names, retaining numeric settings;
the archive retains their original App body and embedded private data. The unique
canonical 60-byte `Aspex.hpapp` instead requires explicit deletion and the paired
settings name/count change; the complete-removal receipt refuses an Aspex
Function placeholder. Associated user Notes and Program source remain preserved.
The
compiled expression walker unbinds only actual `ASPEX`, `ASPEXCTL`, `ASPEXPUT`
and `ASPEXRT` descriptors in Programs, history and Ans. Original source text,
symbol tables, associated Notes and unrelated user content are preserved.

在原系统运行期间，用现有的原生类型迁移辅助程序应用已审核的替换。第 15 类原生
工作区转为同名的普通 Function 占位工作区并保留数值设置；完整原对象及嵌入私有数据
保存在备份中。表达式遍历器只解除上述四种真实命令描述符的绑定，不按文本搜索删除
同名字符串。程序源码、符号表、关联 Note 和无关用户内容保持不变。

唯一的标准60字节 `Aspex.hpapp` 则需明确选择并删除，同时只移除 settings 中对应的
精确名称并减小计数；保留一个 Aspex Function 入口不能获得完整卸载凭据。完整选择
和新 helper 功能标记要求见维护工具文档。

Recapture the complete original filesystem after transformation. Every file and
attribute must match the archive's planned result, with zero native App classes
and zero bound native commands. Then observe successful original cache and media
flushes and stop that session **without an ordinary SAVE**. A later SAVE can
serialize stale in-memory objects back over the verified files.

迁移后重新完整捕获原文件系统，逐项核对文件内容与属性，确认没有原生 App 类或
仍绑定的原生命令。原缓存及介质刷新均成功后，**不要再执行普通 SAVE**，直接结束
该会话；普通保存可能把内存中的旧对象重新写回已经校验的文件。

Record the observed facts, rather than assuming them from file existence:

记录实际观察结果，不能仅因输出文件存在就推定操作成功：

```json
{
  "schema": "aspex.uninstall-observations.v1",
  "cache_flush_status": 0,
  "media_flush_status": 0,
  "model_stopped": true,
  "normal_save_after_migration": false
}
```

```sh
python -m migration uninstall-receipt \
  --archive recovery.axm --before before/snapshot.bin --after after/snapshot.bin \
  --nand stopped-migrated-nand.bin --base-image current-aspex.sb \
  --stock-image original19148.sb --observations observations.json \
  --output removal-receipt.json
python -m migration uninstall-check removal-receipt.json \
  --archive recovery.axm --before before/snapshot.bin --after after/snapshot.bin \
  --nand stopped-migrated-nand.bin --base-image current-aspex.sb \
  --stock-image original19148.sb
```

The receipt binds all actual inputs by hash and verifies that no dependent typed
root remains. It is reproducibility evidence, not a signature or a hardware
permission override. An altered capture, NAND, archive or target invalidates it.

凭据绑定全部实际输入的哈希，并校验所有类型根对象已脱离原生依赖。它是可复现性
证据，不是签名，也不是绕过硬件校验的授权；任一清单、NAND、备份或目标变化都会
使凭据失效。

## 3. Restore and cold boot / 原厂恢复与冷启动

For the accepted model workflow, pass the same exact inputs to the original
updater. The tool creates a working NAND copy and keeps the stopped input intact:

在已经验证的模型流程中，将相同输入交给原厂更新程序。工具会创建工作副本，并保留
停止状态的输入 NAND：

```sh
python tools/model_deploy.py \
  --base current-aspex.sb --target original19148.sb --updater original-updater.sb \
  --binary /path/to/qemu-system-arm --binary-receipt /path/to/build-receipt.json \
  --seed stopped-migrated-nand.bin --migration-receipt removal-receipt.json \
  --migration-archive recovery.axm --migration-before before/snapshot.bin \
  --migration-after after/snapshot.bin --out /path/to/new-stock-restoration
```

Require original-system readback, a fresh stock boot, ordinary calculations,
Catalog/Program/Note access, then an ordinary save and a second cold boot. An old
native workspace is now a Function placeholder, not its former native program.
A Program source that intentionally calls Aspex no longer has an implementation
under stock; unbinding the saved descriptor preserves loadability rather than
inventing equivalent behavior. Keep `recovery.axm` until the user's content has
been checked. The earlier exact model evidence and format limits are documented
in [bootstrap-migration.md](bootstrap-migration.md).

完成原系统读回校验后，应执行首次原厂冷启动，检查普通计算、应用/程序/Note，再正常
保存并进行第二次冷启动。旧原生工作区此时是 Function 占位对象，不再是原生程序。
源码若本来就调用 Aspex，在原厂系统中仍缺少对应实现；解除绑定只保证保存对象可被
读取，不会凭空提供等价功能。用户内容完成复核之前，必须保留 `recovery.axm`。
