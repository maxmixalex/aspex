# 文件备份、更新与恢复

更换应用或 Runtime 前先做备份。AXF 是可执行代码，应用私有数据单独放在
`/Data/<app-id>/`。若数据格式会变化，应同时保留匹配版本的应用。

## 普通文件与 Runtime 更新

1. 退出应用回到 Shell，打开**更多 → 更多 → 磁盘 → USB 传输**。
2. 在电脑把普通卷复制到新的日期目录，包括 `/Data`、`/Documents`、`/Resources`、
   应用及两个设置文件，也保留卷上已有的维护归档。核对复制结果；同卷的另一个副本
   不是独立备份。
3. 把要安装的 `.axrt` 放进 `/System/Updates`，在电脑安全弹出，返回 Shell 选中该文件，
   确认**更新**。
4. 等待结果，退出并重新进入 Aspex 后启用已提交的 Runtime。普通 FAT 文件及已保存设置
   与 Runtime 双槽分别存储。

普通更新只替换非活动 Runtime 槽。包被拒绝或提交失败不代表新版本已经启用；重试前
核对详情或显示的版本。永久 Bootstrap 带有独立恢复 Runtime，复制 AXRT 不会替换
Bootstrap，也不是刷固件。

恢复普通文档、资源或应用私有文件时，先备份当前文件、关闭应用，再通过 USB 复制选定
的备份。明确处理同名文件替换，并使用兼容的应用／数据组合；不要把旧系统或维护目录
整体覆盖到当前元数据上。重开应用检查实际恢复内容。此操作不恢复原厂 Program 或设置。

## 已保存的原厂数据与 FAT 文件树

独立归档 helper 可捕获已保存的原厂系统文件及普通 FAT 树。在兼容环境中复制配套的
`aspex-original-archive.axf`，安全弹出后在 Shell 选择并确认启动归档。返回原厂系统，
完成**普通 OFF 保存**；下一次启动选择 **EXPORT**，记录精确捕获目录名，再进入 USB。

打包后的 Manager 提供 **Saved original files and shared-volume backup** 入口，
填写同样的挂载目录、捕获目录及新输出目录。对应命令为：

```sh
AspexManager archive-copy --mount /mounted/calculator \
  --capture System/Maintenance/EXACT-CAPTURE-NAME --out /external/new-backup
AspexManager archive-verify /external/new-backup \
  --receipt-sha256 EXACT-LOWERCASE-64-DIGIT-HASH
```

Windows 使用 `AspexManager.exe`，含空格路径加引号；无需另装 Python。Manager 复用
相同的复制／核对实现，只读取计算器挂载卷并写入、核对外部备份；该凭据不授权转换、
删除文件或安装固件。上面的计算器端 EXPORT 步骤仍必须完成。

在包内 `maintenance/host` 目录使用 Python 3.12 或更新版本：

```sh
python -S -m migration.msc_archive copy --mount /mounted/calculator \
  --capture System/Maintenance/EXACT-CAPTURE-NAME --output /external/new-backup
python -S -m migration.msc_archive verify /external/new-backup \
  --receipt-sha256 EXACT-HASH-REPORTED-BY-COPY
```

替换为真实路径与 copy 输出摘要。输出必须是**不同文件系统中的新目录**。工具检查
完成标记、复制内容并再次读取源树；读取或同步失败就判失败，保留部分输出供检查。
保存 helper／构建身份、凭据和归档。[完整归档指南](../../migration/ARCHIVE_USER.md)
解释各项保证及不同宿主的持久化记录。

这证明经过核对的已保存文件捕获，不代表所有此前未保存编辑、完整 NAND 克隆，也不
授权转换或删除原厂文件。Rev17818 原厂计算器的 Windows 用户另用范围更窄的
[只读 USB 对象备份](windows-readonly.md)。

## 核对已保存的卸载证明并生成续接包

Manager 的 **Verify saved removal proof** 区域连接已有的双阶段卸载证明流程。
填写经过审核的精确 finalizer 镜像目录、独立保存的镜像 SHA-256、已保存的 USB 输出
目录及完整外部备份。镜像目录必须保留 `candidate.json`、`admission.bin` 和审核过的
SB；USB 输出目录必须完整保留证明读取器生成的五个文件。

```sh
AspexManager finalizer-verify --image /reviewed/image --image-sha256 REVIEWED-SB-SHA256 \
  --usb-output /saved/usb-output --backup /external/verified-backup
AspexManager finalizer-continue --image /reviewed/image --image-sha256 REVIEWED-SB-SHA256 \
  --usb-output /saved/usb-output --backup /external/verified-backup \
  --out /external/new-continuation.bin
```

核对会重新打开实际镜像及嵌入的准入包、全部备份内容和两遍 USB 读回记录。第一阶段
成功显示 `sealed-before-control-removal`；只有该阶段可以生成新的续接包。输出是
交给既有镜像构建器的不可变包，不是可刷入的 SB 固件；已有输出文件会被拒绝覆盖。
最终阶段核对成功显示 `controls-removed`，并提示保留证据，供独立的原厂固件还原
门禁继续检查。

这些 Manager 操作只处理已保存文件，不启动 updater、不连接正在运行的 finalizer，
也不安装固件。实体激活和还原仍需另外通过实际设备／固件配置和完整备份准入。
Rev17818 实体机的 finalizer 准入仍待完成。
[原生 USB 模型验收记录](../development/finalizer-output-model-evidence.md)保留双阶段
实际结果，以及 Manager 使用其真实导出文件完成核对和续接的证据。

## 恢复边界

| 情况 | 可执行的下一步 |
|---|---|
| 应用错误 | 返回 Shell，保留确切 AXF／版本与错误状态；替换前检查私有文件 |
| 准备／迁移失败 | 保留原件并阻止运行；检查磁盘和空间，解决前置问题后重试数据迁移 |
| 卷缺失但仍有迁移／退役记录 | 保留记录，恢复已有卷；不能用创建空盘替代 |
| USB 中断或脏卷 | 按下方步骤恢复，保留文件和已有迁移记录 |
| 完整卸载／纯原厂固件 | 双阶段原生卸载和精确原厂还原已在 Rev 19148 模型通过。Manager 提供归档复制／核对、已保存 USB 证明核对及续接包生成；实体卸载另需支持的 updater 传输和实际设备准入 |

## USB 中断后的恢复

进入 USB 模式后，磁盘由电脑独占，直到安全弹出完成。因此，即使尚未开始复制文件，
中断也可能触发**磁盘需要修复**。旧版在相同情况下显示**数据迁移尚未完成**和错误
**12**。单凭这条提示不能认定迁移记录已丢失。

1. 选择**返回**，再按**更多**找到**磁盘**，进入**磁盘 → USB 传输**。
   RUN 被阻止时，文件和磁盘工具仍然可用。
2. 在电脑上保留能够读取的文件，对 **Aspex USB 卷**运行文件系统检查／修复工具。
   不要为消除提示而格式化磁盘或删除迁移记录。
3. 检查／修复完成后，在电脑上安全弹出该卷，等待计算器返回文件浏览器。
4. 选择**磁盘 → 重试数据迁移**。成功后，浏览器显示**数据迁移已完成**。
   若仍有错误，请保留文件和确切错误，不要创建空盘替代原卷。

[原生卸载证据](../development/finalizer-native-terminal-evidence.md)绑定外部备份、不可变
阶段、终态控制文件与中断恢复；只读归档 helper 本身仍不是卸载器。

完整模型 NAND 检查点会恢复**检查点时的旧数据**，属于维护恢复手段，不是从当前数据中
无损移除 Aspex。初始 Bootstrap 部署与恢复见[维护部署流程](deployment.md)；实体机
原生部署仍需独立设备验收。

[快速开始](quickstart.md) · [文件](files.md) · [English](../user/backup-recovery.md)
