# Original data archive / 原厂数据归档

This optional maintenance tool captures saved original-system files and the
ordinary FAT tree through standard USB Mass Storage. Normal application use
needs only AXF files and the resident Shell. The archive helper is separate
from application execution and is identified as AXDG, not an ordinary app.

此可选维护工具通过标准 USB Mass Storage 备份已保存的原厂文件及普通 FAT 文件树。
日常应用使用只需要 AXF 和常驻 Shell；归档工具具有独立的 AXDG 标识与启动流程。

## Calculator / 计算器

Use the compatible Rev19148 Bootstrap ABI1.4 and Aspex3 Runtime. Copy
`aspex-original-archive.axf` to any ordinary FAT directory, safely eject USB,
and select it in Shell. Read and confirm the startup archive prompt. Return
to the original OS and complete its normal OFF/save before the next startup.
The protected one-time request starts the helper during original initialization.
The helper offers EXPORT, USB after completed export, and cancellation/return.

使用兼容的 Rev19148 Bootstrap ABI1.4 及 Aspex3 Runtime。把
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
Model execution, physical-device deployment and complete removal have separate
acceptance records in the repository. The public package contains no HP firmware.

凭据始终为 `conversion_authorized: false`，证明本次已保存文件及文件树的复制核验，
不证明此前所有未保存 RAM 编辑均已落盘。应保留工具及构建凭据。模型执行、真机部署
和完整卸载分别验收，公开包不含原厂固件。

## Captured journal inspection / 已捕获 journal 检查

The standalone host package includes both archive-v1/v2 decoders and the existing
read-only AXMSTRE2 tool. Decoder availability does not upgrade an older helper's
identity guarantees. For maintenance research, the same package can inspect two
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

独立主机包带齐 v1/v2 归档解码器与现有 AXMSTRE2 只读工具，不会提升旧 helper 的身份
保证。以上命令还可检查两个明确捕获的 AXURJNL2 槽位；缺失槽位必须显式使用对应的
`--slotN-absent`，给定路径的文件不存在或读取失败不会被当作缺失。工具对至多512字节
的实际文件重新打开比对，输出结构分类、哈希、阶段及绑定；没有设备 I/O 或写入。
健康链和终态镜像仍不授权 apply，也不证明设备端持久化或启动见证。

The explicit `archive-v2` helper has a separate [actual model acceptance record](../docs/acceptance/archive-v2-3.1.md). The ordinary package still supplies its v1 helper;
the helper build receipt identifies the version. Shared host decoders do not
change an older capture into v2.

显式 `archive-v2` helper 的[实际模型验收](../docs/acceptance/archive-v2-3.1.md)独立记录；
普通维护包仍提供 v1，以 helper 构建凭据辨别版本，公共主机解码器不会升级旧捕获。
