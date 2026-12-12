# Original data archive / 原厂数据归档

This optional maintenance tool captures saved original-system files and the
ordinary FAT tree through standard USB Mass Storage. The current platform
package supplies archive-v4, protocol format 4, under the stable filename
`maintenance/aspex-original-archive.axf`. Its original-file capture preserves
directory ancestry, raw long-name identity including Chinese names, and verified
empty directories. Normal application use needs only AXF files and the resident
Shell. The archive helper has its own AXDG startup flow.

此可选维护工具通过标准 USB Mass Storage 备份已保存的原厂文件及普通 FAT 文件树。
当前平台包以稳定文件名 `maintenance/aspex-original-archive.axf` 提供 archive-v4、
协议格式 4，原厂文件捕获保留目录层级、包含中文名的原始长文件名身份及经过验证的
空目录。日常应用使用只需要 AXF 和常驻 Shell；归档工具有独立的 AXDG 启动流程。

## Calculator / 计算器

Use the Bootstrap, Runtime and helper built for the same original firmware
revision. Separate Rev17818 and Rev19148 builds are supported; inspect
`maintenance/build.json` for `mode: "archive-v4"`, `firmware_revision`, and the
exact artifact/source hashes, and the package manifest for `protocol_format: 4`.
Building or packaging does not establish physical-device acceptance; use a
helper only through its accepted device profile and startup path. Copy the
packaged `aspex-original-archive.axf` to an ordinary FAT directory, safely eject
USB, and select it in Shell. Read and confirm the startup archive prompt. Return
to the original OS and complete its normal OFF/save before the next startup.
The protected one-time request starts the helper during original initialization.
The helper offers EXPORT, USB after completed export, and cancellation/return.

Bootstrap、Runtime 和 helper 必须为同一原厂固件版本构建。构建器分别支持 Rev17818
与 Rev19148；在 `maintenance/build.json` 核对 `mode: "archive-v4"`、
`firmware_revision` 及精确产物／源码摘要，在包清单核对 `protocol_format: 4`。
构建和打包不等于实体机验收，使用时仍需已通过验收的设备 profile 与启动路径。把包内
`aspex-original-archive.axf` 复制到普通 FAT 目录，安全弹出 USB 后在 Shell 中选择，
阅读并确认启动归档提示。返回原系统并完成普通 OFF 保存，再启动。受保护的一次性
请求会在原系统初始化期间进入工具；可执行 EXPORT，完成后进入 USB，或取消/返回。

EXPORT creates an exclusive `System/Maintenance/<sequence>-<nonce>` directory
on the existing FAT volume. Preserve its exact name. An interrupted request is
consumed and must be explicitly armed again. The active FAT container is backed
up as its logical file tree; inactive original containers remain in the native
capture. This is not a raw NAND image or a complete uninstallation operation.

EXPORT 在现有 FAT 卷建立独占的 `System/Maintenance/<序号>-<nonce>` 目录，记录其
精确名称。请求中断后不会自动重复，需再次明确暂存。当前 FAT 容器按文件树备份，
未激活的原厂容器仍包含在原厂文件捕获中；此备份不是裸 NAND 镜像或完整卸载操作。

## External backup / 外部备份

Use Python3.12 or newer on a host with the calculator mounted by its ordinary
Mass Storage driver. The `host` directory is self-contained and uses only the
Python standard library. No debugger, PC Manager or third-party Python package
is needed. Choose a new output directory on a different filesystem from the
calculator. Keep both source and output connected until verification finishes.

主机使用 Python3.12 或更新版本，由普通 Mass Storage 驱动挂载计算器。`host` 目录
自包含且只使用 Python 标准库，不需要调试器、PC Manager 或额外 Python 依赖。
输出必须为计算器以外文件系统中的新目录；核验完成前保持源卷和输出介质连接。

The packaged Manager can run the same operation without a separate Python
installation: `AspexManager archive-copy --mount PATH --capture CAPTURE --out NEW`
and `AspexManager archive-verify BACKUP --receipt-sha256 HASH`. Use
`AspexManager.exe` on Windows. Its backup UI accepts the same paths. This is the
same read-only mounted-volume operation; it does not flash firmware or grant
removal permission. The standalone Python alternative follows.

打包 Manager 可直接运行相同操作，无需另装 Python；命令见上段，Windows 使用
`AspexManager.exe`，界面填写相同路径。它仍是读取挂载卷、写入并核对外部副本的操作，
不会刷固件或授予卸载权限。下面是独立 Python 用法。

```sh
cd maintenance/host
python -S -m migration.msc_archive copy \
  --mount /path/to/mounted-calculator \
  --capture System/Maintenance/<exact-sequence-nonce> \
  --output /path/to/external-backups/new-backup
python -S -m migration.msc_archive verify \
  /path/to/external-backups/new-backup \
  --receipt-sha256 <exact-receipt-hash-reported-by-copy>
```

Once USB is mounted, open `System/Maintenance` on the calculator volume and
select the exact directory created by this EXPORT. It must contain both
`native.axs` and `complete.axc`; the copy tool validates their shared sequence,
nonce and hashes. Keep that directory name with the receipt. A retained partial
directory or an older complete directory is not the current capture.

USB 挂载后，在计算器卷的 `System/Maintenance` 中选择本次 EXPORT 新建的精确目录。
其中应有 `native.axs` 与 `complete.axc`；copy 工具会校验共同序号、nonce 及哈希。
将目录名与凭据一起保留，不能用残留的部分目录或旧完整目录替代本次捕获。

Replace the bracketed placeholders with the actual paths and reported digest.
The copy command checks the completion record, copies bounded chunks, flushes
and reopens every output, validates the original-file stream and independently
rescans the mounted FAT tree. Verification also flushes the external files before
reading them. POSIX hosts additionally flush directories; the receipt records
this as `host_directory_fsync`. Other hosts do not claim that directory barrier.
A failed flush or changed source fails the command. A partial output directory is retained for diagnosis;
use a new directory for a later attempt. Safely eject through the host OS after
successful verification, then return on the calculator.

将占位项替换为真实路径和 copy 输出的精确摘要。工具校验完成记录、分块复制、逐文件
同步关闭重开、检查原厂文件流，并独立重扫挂载的 FAT 树。verify 在读回前同步外部
文件；POSIX 主机额外同步目录，并记录 `host_directory_fsync`，其他主机不声称完成
该目录屏障。同步失败或源文件变化会报错。部分输出保留供诊断，
重试使用新的目录。成功后通过主机系统安全弹出，再返回计算器。

The receipt always records `conversion_authorized: false`. It proves the
checked saved-file capture and copied tree, not that every previously unsaved
RAM edit was saved. Retain the exact helper/build receipt with the backup.
Names remain bound to their original raw entries; the tool does not repair or
guess unsupported names. An empty directory needs its own completed proof,
not merely a failed enumeration. An interrupted or rejected export is retained
for diagnosis and does not produce a valid complete archive.
Model execution, physical-device deployment and complete removal have separate
acceptance records in the repository. The public package contains no HP firmware.

凭据始终为 `conversion_authorized: false`，证明本次已保存文件及文件树的复制核验，
不证明此前所有未保存 RAM 编辑均已落盘。名称仍绑定原始目录项，不会修补或猜测不支持的
名称。空目录需要自身完整证明，不能把枚举失败当作空目录。中断或被拒绝的导出保留供
诊断，不产生有效的完整归档。应保留工具及构建凭据。模型执行、真机部署
和完整卸载分别验收，公开包不含原厂固件。

## Captured journal inspection / 已捕获 journal 检查

The standalone host package includes the supported archive decoders through v4
and the existing read-only AXMSTRE2 tool. Decoder availability does not upgrade
an older helper's identity guarantees. For maintenance research, the same package can inspect two
explicitly captured AXURJNL2 journal files:

```sh
python -S -m migration.journal_inspect --slot0 /backup/slot0.bin --slot1 /backup/slot1.bin
```

If a slot was absent in the capture, replace its path argument with the explicit
`--slot0-absent` or `--slot1-absent`. A missing/unreadable supplied filename is an
error, never absence. Present files are bounded to 512 bytes, reopened, compared
and structurally classified using the existing codec; the report contains exact
hashes, phases and bindings. It performs no device I/O or writes. Even a healthy
chain or terminal mirror has `apply_authorized: false`: host-supplied absence,
stored bindings and two matching reads do not establish native durability,
the startup witness, external backup authority or permission to remove files.

独立主机包包含支持至 v4 的归档解码器与现有 AXMSTRE2 只读工具，不会提升旧 helper 的身份
保证。以上命令还可检查两个明确捕获的 AXURJNL2 槽位；缺失槽位必须显式使用对应的
`--slotN-absent`，给定路径的文件不存在或读取失败不会被当作缺失。工具对至多512字节
的实际文件重新打开比对，输出结构分类、哈希、阶段及绑定；没有设备 I/O 或写入。
健康链和终态镜像仍不授权 apply，也不证明设备端持久化或启动见证。

The earlier `archive-v2` helper retains its separate
[actual model acceptance record](../docs/acceptance/archive-v2-3.1.md).
That record applies to its original artifacts. The current package's v4 identity
comes from its own build receipt; shared decoders do not convert an older capture
into v4 or transfer a model result to a different helper or physical device.

早先 `archive-v2` helper 的[实际模型验收](../docs/acceptance/archive-v2-3.1.md)仍独立保留，
只适用于原记录中的产物。当前包的 v4 身份来自自身构建凭据；公共解码器不会把旧捕获
变成 v4，也不会把模型结果移用于不同 helper 或实体机。
