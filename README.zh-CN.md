# Aspex

**在 HP 39gII 原厂操作系统中运行独立的 ARM 原生应用。**

[![CI](https://github.com/maxmixalex/aspex/actions/workflows/ci.yml/badge.svg)](https://github.com/maxmixalex/aspex/actions/workflows/ci.yml)
[![许可证：MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![2.2 开发中](https://img.shields.io/badge/development-2.2-blue.svg)](https://github.com/maxmixalex/aspex/releases)

[English](README.md) · [快速入门](docs/zh-CN/quickstart.md) ·
[用户手册](docs/zh-CN/manual.md) · [Files](docs/zh-CN/files.md) ·
[SDK 教程](docs/zh-CN/hello-world.md) · [兼容性](docs/zh-CN/compatibility.md)

Aspex 应用会出现在原厂 **Apps Catalog** 中，与 HP 内置应用并列。在兼容环境中，
将完整 `.axapp` 包复制到交换卷，在 **Aspex Files** 确认安装，再从 Apps 启动。
包中包含独立 AXF 可执行文件，以及原厂 App 的工作区、Note 和关联 Program。
GraphPad 提供原生绘图、擦除、撤销和页面保存；SDK 还支持标准 C `main`、内存分配
及原厂系统文件服务。

**当前开发候选版本：2.2.5。** 源码增加 Files、完整原厂 App 分发和 SDK ABI 1.6。
该版本号标识当前源码构建，并不表示已经完成公开发布。下载时以选定
[发布页面](https://github.com/maxmixalex/aspex/releases)实际附带的产物和校验值为准。
Runtime 2.2.5 已通过 Files 1.0.1 更新及独立冷启动；当前 Files 1.0.2 与
Standard C 1.1.1 尚待最终原厂系统验收。此前长序列原生运行中的内存异常尚未解决，
详见[当前验收记录](docs/acceptance/2.2.5.md)。

原生平台已在维护后的 **EmuGII + Rev 19148 ARM 固件**中运行，屏幕上的目录与应用
由这个原厂系统实际执行。USB 大容量存储分别记录 Linux、Windows 和 macOS 的验收。
实体机 Bootstrap 安装、恢复及存储持久性仍在验证。已用持有者既有的 Python
探测/备份后端，在 Rev 17818 实体机上读取身份、列出目录并备份原厂对象。
新打包的 Windows Manager 尚未经实机 USB 验收，Rev 17818 原生适配也尚未完成。操作实体计算器前
请先查看[支持范围](docs/zh-CN/compatibility.md)。

## 实际运行

| 原厂系统中的 Aspex Files | 标准 USB 大容量存储连接 |
| --- | --- |
| ![Rev 19148 模型中的 Aspex Files，显示交换卷和 Inbox 操作](docs/media/files-main-2.2.3.png) | ![Aspex Files 已连接标准 Linux USB 存储驱动](docs/media/files-usb-connected-2.2.4.png) |

以上实际截图分别来自 Files 1.0.1 在 Runtime 2.2.3 和 2.2.4 中的运行。
Linux 标准驱动已经完成真实 USB 复制、文件操作、空间耗尽、重新挂载校验、安全弹出
及原厂 HID 恢复；自动识别拔线和修复同一中断状态也已通过。
[验收记录](docs/acceptance/2.2.5.md)绑定具体构建，并单独记录实体机及 Windows/macOS 的范围。

[完整 App 首次 START](docs/media/native-first-start-2.2.3.mp4) ·
[Files 更新 Runtime](docs/media/runtime-update-2.2.3.mp4) ·
[Linux USB 文件传输](docs/media/usb-transfer-2.2.4.mp4) ·
[自动识别拔线](docs/media/usb-disconnect-2.2.4.mp4) ·
[录屏来源](docs/media/README.md)

### 此前的 Catalog 与 GraphPad 基线

| 原厂 Apps Catalog | GraphPad 保存后的画布 |
| --- | --- |
| ![EmuGII 原厂目录中与 Function 等系统应用并列的 GraphPad 和 Hello World](docs/media/apps-catalog.png) | ![EmuGII 中 GraphPad 已保存的房屋草图和绘图界面](docs/media/graphpad.png) |

画面来自 [2.1.1 基线](docs/releases/2.1.1.md)运行的 EmuGII，使用 Runtime 2.1.0 和原厂 Rev 19148 操作系统。录像完整展示从 Apps 打开
GraphPad、画出房屋、保存并返回 Home。

![EmuGII 实际录屏：打开 GraphPad、绘图、保存及退出](docs/media/quick-tour.webp)

[快速体验录像](docs/media/quick-tour.mp4) ·
[安装应用](docs/media/installation.mp4) ·
[保存与重启](docs/media/persistence.mp4) ·
[2.1.0 验收结果](docs/acceptance/2.1.0.md)

## 开始使用

- **体验原厂系统中的应用：** 阅读[模拟器指南](docs/zh-CN/emulator.md)和
  [GraphPad 操作说明](docs/graphpad.md)。
- **在兼容环境中安装或更新：** 使用 [Aspex Files](docs/zh-CN/files.md)复制完整 App 包，
  安全弹出交换磁盘，再到计算器确认安装。先查看[电脑系统验收表](docs/zh-CN/compatibility.md#usb-电脑系统验收)。
- **使用可选 Windows PC Manager：** 从[发布页面](https://github.com/maxmixalex/aspex/releases)
  下载 Windows 产物，按 [Windows 指南](docs/zh-CN/windows.md)操作。包内包含 Python，
  不需要 ARM 编译器。包检查、USB 对象备份及安装准备，与实体原生部署验收有明确区别。
- **开发一个应用：** [Hello World 教程](docs/zh-CN/hello-world.md)完整介绍独立 C
  源码、AXF 构建、安装及原厂 Apps 启动流程。

公开下载包含 Aspex 自有组件及允许分发的依赖。HP 固件、集成固件和 NAND 状态需
另行取得，不在源码仓库和公开发布包内。

## 项目提供什么

| 组件 | 用途 |
| --- | --- |
| Bootstrap | 稳定的原厂入口、原生 App 对象和 Runtime 恢复 |
| 独立 AXRT Runtime | 包验证、加载、生命周期、系统服务和 Catalog 管理 |
| 独立 AXF 应用 | GUI 元数据、ARM 代码、能力声明及应用资源 |
| 完整原厂 App 包（`.axapp`） | AXF、初始工作区、原厂名称、Note 和关联 Program |
| Aspex Files | 交换卷浏览器、Inbox、包检查和确认安装 |
| C SDK，ABI 1.6 | 图形、键盘、内存、随机访问文件、路径及基于 newlib 的标准 C 入口 |
| 可选 PC Manager | 包检查、原厂 USB 对象操作及恢复分段 Program 准备 |
| EmuGII 维护补丁 | 可重建模型源码和原厂系统验收工具 |

应用可以独立更新，不必为每个应用重新构建固件。禁用或移除 Runtime 时，保留
应用、个人文件及 Bootstrap。彻底恢复纯原厂系统还需要[迁移持久化原生对象](docs/development/bootstrap-migration.md)。
已验证的模型流程在设备上保留独立私有文件，并先将原生工作区对象归档到外部，再替换为
原厂 Function 占位对象。验证原生恢复之前，必须保留该归档。

新的完整 App 路径要求 **Bootstrap ABI 1.2 和 Runtime 2.2.0 或更新版本**。
当前 SDK 为 **ABI 1.6**；已有 ABI 1.0–1.5 AXF 应用仍按其声明的要求保持兼容。
这些是最低兼容版本，与某份验收回执绑定的具体候选构建不同。旧环境必须先更新
匹配的 Bootstrap，再使用新 Runtime。

已检查的 Windows Connectivity Kit 没有 App 文件导入入口。请使用 Files 或兼容
目标上的原厂 App 传输路径，不需要寻找 `.axapp` 或 `.hpapp` 的 CK 导入菜单。
Files 无法运行时，仍保留逐段替换同一 Program 的有界流程，用于首次配置和恢复。

原厂 Apps 的 **SAVE** 创建具名工作区；**DELETE** 与包管理共同维护目录状态。
应用级共享文件和工作区文件分别管理，Tally 演示两种范围。`ASPEX(id,a,b)` 继续供 HP PPL 调用。
[用户手册](docs/zh-CN/manual.md)说明这些操作，以及对象备份和 SEND 的范围。

## 开发

当前构建环境使用受支持的 Linux 主机、Python 3.12 或更新版本、Poetry 2.x，以及
固定版本的 ARM GCC/newlib。默认构建不需要 HP 固件。

```sh
git clone https://github.com/maxmixalex/aspex.git
cd aspex
poetry sync
poetry run python toolchain/install.py --download
poetry run poe check
```

[全新检出构建指南](docs/building.md)列出系统依赖。统一检查入口运行 Ruff、格式
检查、严格 mypy、unittest、Clang 分析、独立 ARM 构建、主机资源/事务检查及
Catalog 回归。底层构建继续使用 Makefile。

维护源码位于 `bootstrap/`、`integration/`、`catalog/`、`runtime/`、`services/`、
`storage/`、`migration/`、`sdk/`、`apps/` 和 `aspex_manager/`；`firmware/`、`emulator/`、`tools/` 保存已验证
配置、依赖获取方式和可复现工具。[贡献指南](CONTRIBUTING.md)与
[开发文档](docs/development/README.md)介绍工程契约；
[验收记录](docs/acceptance.md)与[兼容性表](docs/zh-CN/compatibility.md)区分具体操作、
模型和实体机结果；[2.1.0 验收记录](docs/acceptance/2.1.0.md)保留其准确的历史范围。

## 许可证与致谢

Aspex 自有源码保留原有 [MIT 许可证](LICENSE)。EmuGII/QEMU 修改保留上游 GPL
条款；newlib、libgcc 和 InstallShield 解包辅助代码各有许可说明，见
[THIRD-PARTY.md](THIRD-PARTY.md)。

项目参考 [Ndless](https://github.com/ndless-nspire/Ndless)、
[arTIfiCE](https://github.com/YvanTT/arTIfiCE) 和
[HP-GCC / ARM Toolbox](https://sourceforge.net/projects/hpgcc/) 的架构与开发体验，
基于 [EmuGII](https://github.com/ExistOS-Team/EmuGII) 和 [QEMU](https://www.qemu.org/)
进行模拟。Aspex 是独立项目，与 HP 无隶属关系。
