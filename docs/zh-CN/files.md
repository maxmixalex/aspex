# Aspex 3.0 普通文件管理

文件 Shell 内置于 Runtime，不是单独安装的 Files 应用。
AXF 是 FAT 普通文件；复制或查看不执行代码，RUN 也不创建逐应用原厂 App 条目。

| 路径 | 内容 |
|---|---|
| `/Apps` | AXF 应用 |
| `/Data/XXXXXXXX` | 按八位十六进制稳定应用 ID 保存的私有数据 |
| `/Resources` | 外部资源 |
| `/Documents` | 公共文档 |
| `/System` | 原生环境状态 |
| `/System/Updates` | AXRT 更新默认位置；其他目录也可更新 |

`ASPEX:/Documents/file.txt`、`aspex:/Documents/file.txt` 和
`/Documents/file.txt` 表示同一个文件。相对叶名称如 `note.txt` 表示当前应用的私有文件。
移动或重命名 AXF 不改变应用 ID；同 ID 的两个副本有意共享私有数据。

## USB 与容量

进入 **DISK → USB TRANSFER**，用电脑的标准 USB 大容量存储功能复制文件并安全弹出。
电脑与计算器不能同时写 FAT 卷。模型、USB 主机和真机结果分别记录，见[兼容性](compatibility.md)。

首次准备在无卷且空间足够时创建 32 MiB FAT 卷。DISK 显示容量、卷内剩余空间和
原厂文件系统剩余空间；支持 16/32/64 MiB 及自定义整 MiB 容量。
后端根据真实空间和格式限制检查请求，不把物理 NAND 总容量当成可用空间。

兼容的新格式可就地扩容；旧卷可能需要保留原卷的同时复制到非活动容器，
此时临时空间需求可能超过扩容量。失败后查看错误与当前容量；只有实际提交后才报告成功。

## 文件操作

选择或标记项目，COPY/MOVE，进入目标目录后 PASTE。复制使用有界流缓冲，
目录遍历使用堆帧。目标重名会保留原文件；中途失败可能留下部分新目标目录，
但不会删除源文件。DELETE 需确认并包含子目录内容。完整按键见[手册](manual.md)。

AXRT 单独使用经确认的 Runtime 双槽更新协议，退出并重新进入 Aspex 后激活。
AXF 则始终按普通文件管理。旧 `exchange:`、`workspace:` SDK 前缀保留兼容别名；
`.axapp`、`.hpapp` 和 Program 载体工具仅保留用于迁移和旧格式分析，
不是 3.0 正常应用分发流程。
