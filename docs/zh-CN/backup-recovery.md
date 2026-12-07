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

## 恢复边界

| 情况 | 可执行的下一步 |
|---|---|
| 应用错误 | 返回 Shell，保留确切 AXF／版本与错误状态；替换前检查私有文件 |
| 准备／迁移失败 | 保留原件并阻止运行；检查磁盘和空间，解决前置问题后重试数据迁移 |
| 卷缺失但仍有迁移／退役记录 | 保留记录，恢复已有卷；不能用创建空盘替代 |
| USB 中断或脏卷 | 保留证据，按存储流程检查／修复；不要仅为消除错误而格式化 |
| 完整卸载／纯原厂固件 | 尚不是普通用户可用操作；诊断 finalizer 和归档 helper 都不会执行 |

完整模型 NAND 检查点会恢复**检查点时的旧数据**，属于维护恢复手段，不是从当前数据中
无损移除 Aspex。初始 Bootstrap 部署与恢复见[维护部署流程](deployment.md)；实体机
原生部署仍需独立设备验收。

[快速开始](quickstart.md) · [文件](files.md) · [English](../user/backup-recovery.md)
