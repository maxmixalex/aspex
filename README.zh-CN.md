# Aspex

**在 HP 39gII 原厂操作系统内运行的常驻 ARM 应用环境。**

[English](README.md) · [快速开始](docs/zh-CN/quickstart.md) ·
[Shell 手册](docs/zh-CN/manual.md) · [设置与语言](docs/zh-CN/settings.md) ·
[文件与容量](docs/zh-CN/files.md)

![原厂系统模型中的 Aspex Shell 与三个独立应用](docs/media/3.1/overview.png)

以上是实际 Rev19148 **原厂系统模型**的 LCD 状态，不是实体机照片。
[源画面与验证范围](docs/media/3.1/README.md)。

从原厂 Apps 打开 **Aspex**，或按 **ALPHA + APPS**，进入内置文件 Shell。
选中普通 `.axf` 文件即可运行应用；应用结束后返回同一个目录和选中项。
Runtime 在整个会话期间保持常驻，在 Shell 主界面按 ON/C 返回原厂界面。

应用、资源和文档通过 USB 大容量存储复制。Shell 支持文件图标、多选、复制、
移动、重命名、删除、新建目录、排序、详情和文本预览。应用私有数据按稳定 ID
保存，移动或重命名 AXF 不改变其数据目录。

**Aspex 3.1 正在完成最终验收。** 普通构建现已采用完整的分离 Core/Shell 配置，
包括原厂字体、批量图形、计算任务、同步、原厂对象访问和只读硬件服务。
设置中可选择简体中文或英语。[兼容性说明](docs/zh-CN/compatibility.md)列出
仍需完成的实体机项目；原厂系统模型通过不等于实体安装和恢复已经通过。

## 3.1 的主要功能

| 类别 | 功能 |
|---|---|
| 应用 | 独立 ARM 应用、文件 Shell、返回时恢复目录和选中项、应用私有数据 |
| 数学 | 独立 Eigen CAS 应用，支持自然输入、结构化光标、精确与近似结果、矩阵、列表、变量、历史和会话保存 |
| 高级数学 | 特征值与特征向量、复数多项式求根、已支持的特殊函数及一阶线性微分方程；各函数保留其文档说明的定义域和资源限制 |
| 开发 | 独立 C/C++ SDK，提供图形、Unicode、自然数学编辑、原厂对象、计算线程与同步能力 |
| 大型工作负载 | 显式分页数据和按需装卸的代码模块；小型数值工作集可直接留在 RAM 中，无需创建分页文件 |
| 维护 | Windows Manager 提供安装更新、备份、继续已保存操作、完整卸载及原厂系统恢复入口 |

[CAS 界面指南](companions/eigen-cas/compact/PRODUCT-UI.md)说明当前分阶段加载的应用。
CAS 引擎及完整对应源码按 GPL 单独发行。[分页指南](sdk/paged-memory.md#中文用法与边界)
说明数据视图及其有效期；它不会把任意 C/C++ 指针自动变成透明虚拟内存。

## 开始使用

在已安装匹配 Bootstrap 的环境中：

1. 打开 **Aspex**。真正首次缺盘时选择容量并确认创建；默认 **32 MiB**，
   也可选择 16 MiB、64 MiB 或自定义整数 MiB。
2. 按两次 **更多（More）**，进入 **磁盘 → USB 传输**。把 AXF 放到 `/Apps`，
   公共资源放到 `/Resources`，文档放到 `/Documents`，随后在电脑安全弹出。
3. 选中 AXF，按 **运行（Run）** 或 ENTER。应用退出后返回 Shell。
4. 按 **更多 → 更多 → 设置**，或进入 **菜单 → 设置**，调整语言、容量显示及
   默认排序。**保存**提交修改，**返回**放弃预览。

状态栏可显示剩余容量、剩余百分比、可用／总量、两个独立容量条，或隐藏。
磁盘信息分别显示 Aspex 卷和原系统存储的总量、已用、可用量；Aspex 容器已计入
原系统占用，两组总量不能相加。[容量说明](docs/zh-CN/files.md)区分当前容器、
历史容器、迁移备份与保留空间。

更新 Runtime 时选中 `.axrt` 并确认 **更新**，退出再进入 Aspex 后生效。
普通文件卷和已保存设置独立于 Runtime 双槽。首次安装 Bootstrap 属于系统部署，
支持版本和检查步骤见[部署指南](docs/zh-CN/deployment.md)。

## 按操作采集的画面

![Shell、三个应用及返回原厂 Home 的实际模型画面](docs/media/3.1/shell-tour.gif)

按操作顺序选取真实模型截图，每幅固定停留 2.5 秒；不是实时录像或测得的帧率。
[MP4 观看副本](docs/media/3.1/shell-tour.mp4) · [来源与重建方法](docs/media/3.1/README.md)。

另见[诊断、显式分页与 Standard C 的实际画面](docs/media/3.1-diagnostics/README.md#中文)，
分别来自独立验收的运行，保留各自的构建身份和适用范围。
新增[中英文设置、Unicode 与容量画面](docs/media/3.1-settings/README.md)、
[SDK 数学编辑与图形](docs/media/3.1-sdk/README.md)和
[原厂数据归档复制](docs/media/3.1-archive/README.md)。
[104 次启动／52 次工作负载](docs/acceptance/long-sequence-3.1.md)另有绑定实际时段的
LCD 与分配审计；后续 Runtime 候选需单独验收。
[Runtime 0x30106 上的 C++17 示例](docs/acceptance/cpp-30106.md#中文说明)也已在冷启动新进程中
连续运行两次，并保留[真实 LCD 画面](docs/media/3.1-cpp/README.md)。这些历史画面保留
原有构建身份。当前独立 SDK 重建与大型工作负载结果见
[SDK 验证](docs/development/aspex-3.1-ci-sdk-qualification.md)和
[原厂模型工作负载记录](docs/development/sdk-original-model-3.1.md)。

## 按任务查找文档

| 任务 | 文档 |
|---|---|
| 日常使用 | [快速开始](docs/zh-CN/quickstart.md)、[手册](docs/zh-CN/manual.md)、[设置](docs/zh-CN/settings.md) |
| 管理文件与空间 | [文件与容量](docs/zh-CN/files.md)、[备份与恢复](docs/zh-CN/backup-recovery.md) |
| 查看环境信息 | [系统信息与有界测试](docs/zh-CN/diagnostics.md) |
| 使用 CAS 与自然数学 | [CAS 界面](companions/eigen-cas/compact/PRODUCT-UI.md)、[支持的运算及限制](companions/eigen-cas/compact/README.md) |
| 在 Windows 读取和备份原厂计算器 | [只读 USB 流程](docs/zh-CN/windows-readonly.md)，包含 Rev 17818 的实际边界 |
| 编写应用 | [C/C++ SDK 中文入口](sdk/README.zh-CN.md)、[可选服务](sdk/native-services.md)、[显式分页](sdk/paged-memory.md) |
| 构建与维护 | [维护流程](docs/maintenance/README.zh-CN.md)、[架构](docs/zh-CN/architecture.md)、[技术参考](docs/development/README.md) |
| 查看验证边界 | [验收记录](docs/acceptance.md)、[兼容性](docs/zh-CN/compatibility.md) |

普通应用是独立 ARM 文件，正常分发采用一个 Aspex 入口及内置 Shell。
SDK、ABI 与维护工具的详细约定集中在开发文档。

## 历史版本与许可

[2.x 记录](docs/history/2.x/README.md)、[旧画面](docs/history/2.x/media/README.md)、
[Windows 工具](docs/history/2.x/zh-CN/windows.md)和[旧模拟器包](docs/history/2.x/zh-CN/emulator.md)保留
对应版本的工作流。其中的 Catalog、Files、完整 App 结构和媒体不作为当前 Shell
的展示或新候选的验收证据。

Aspex 自有代码采用 [MIT 许可](LICENSE)。EmuGII/QEMU 修改继续遵守上游 GPL；
newlib、libgcc 等依赖的声明见 [THIRD-PARTY.md](THIRD-PARTY.md)。公开包不包含
HP 固件。Eigen CAS 二进制随附完整匹配的 GPL 源码及依赖声明。
Aspex 是独立项目，与 HP 无隶属关系。
