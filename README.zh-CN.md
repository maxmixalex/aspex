# Aspex

**在 HP 39gII 原厂操作系统中运行独立的 ARM 原生应用。**

[![CI](https://github.com/maxmixalex/aspex/actions/workflows/ci.yml/badge.svg)](https://github.com/maxmixalex/aspex/actions/workflows/ci.yml)
[![许可证：MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![预览版 2.1.1](https://img.shields.io/badge/preview-2.1.1-blue.svg)](https://github.com/maxmixalex/aspex/releases)

[English](README.md) · [快速入门](docs/zh-CN/quickstart.md) ·
[用户手册](docs/zh-CN/manual.md) · [Windows](docs/zh-CN/windows.md) ·
[SDK 教程](docs/zh-CN/hello-world.md) · [兼容性](docs/zh-CN/compatibility.md)

Aspex 应用会出现在原厂 **Apps Catalog** 中，与 HP 内置应用并列。安装独立的
AXF 后，从 Apps 选择并启动，退出后返回计算器。GraphPad 提供原生绘图、擦除、
撤销和页面保存；SDK 还支持标准 C `main`、内存分配及原厂系统文件服务。

**当前状态：** 原生平台已在维护后的 **EmuGII + Rev 19148 ARM 固件**中运行。
实体机 Bootstrap 安装、恢复及存储持久性仍在验证。已用持有者既有的 Python
探测/备份后端，在 Rev 17818 实体机上读取身份、列出目录并备份原厂对象。
新打包的 Windows Manager 尚未经实机 USB 验收，Rev 17818 原生适配也尚未完成。操作实体计算器前
请先查看[支持范围](docs/zh-CN/compatibility.md)。

**2.1.1 分发版**更新电脑端打包，保留已验收的 **Runtime 2.1.0**、Bootstrap 和应用。
详见[维护版说明](docs/releases/2.1.1.md)。

## 实际运行

| 原厂 Apps Catalog | GraphPad 保存后的画布 |
| --- | --- |
| ![EmuGII 原厂目录中与 Function 等系统应用并列的 GraphPad 和 Hello World](docs/media/apps-catalog.png) | ![EmuGII 中 GraphPad 已保存的房屋草图和绘图界面](docs/media/graphpad.png) |

画面来自运行原厂 Rev 19148 操作系统的 EmuGII。录像完整展示从 Apps 打开
GraphPad、画出房屋、保存并返回 Home。

![EmuGII 实际录屏：打开 GraphPad、绘图、保存及退出](docs/media/quick-tour.webp)

[快速体验录像](docs/media/quick-tour.mp4) ·
[安装应用](docs/media/installation.mp4) ·
[保存与重启](docs/media/persistence.mp4) ·
[2.1.0 验收结果](docs/acceptance/2.1.0.md)

## 开始使用

- **体验原厂系统中的应用：** 阅读[模拟器指南](docs/zh-CN/emulator.md)和
  [GraphPad 操作说明](docs/graphpad.md)。
- **使用 Windows PC Manager：** 从[发布页面](https://github.com/maxmixalex/aspex/releases)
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
| C SDK | 图形、键盘、计时、内存、文件及基于 newlib 的标准 C 入口 |
| PC Manager | 包检查、安装准备及原厂 USB 对象操作 |
| EmuGII 维护补丁 | 可重建模型源码和原厂系统验收工具 |

应用可以独立更新，不必为每个应用重新构建固件。禁用或移除 Runtime 时，保留
应用、个人文件及 Bootstrap。彻底恢复纯原厂系统还需要迁移持久化原生对象，
目前不属于自动、保留数据的卸载操作。

2.1 预览版要求 Bootstrap ABI 1.1 与 Runtime 2.1。原有 2.0.3 环境还需更新
对应 Bootstrap；已有 ABI 1.0–1.4 AXF 应用仍然兼容。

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
`sdk/`、`apps/` 和 `aspex_manager/`；`firmware/`、`emulator/`、`tools/` 保存已验证
配置、依赖获取方式和可复现工具。[贡献指南](CONTRIBUTING.md)与
[开发文档](docs/development/README.md)介绍工程契约；
[2.1.0 验收记录](docs/acceptance/2.1.0.md)说明当前结果，
[此前验收](docs/acceptance.md)保留已经建立的运行基础。

## 许可证与致谢

Aspex 自有源码保留原有 [MIT 许可证](LICENSE)。EmuGII/QEMU 修改保留上游 GPL
条款；newlib、libgcc 和 InstallShield 解包辅助代码各有许可说明，见
[THIRD-PARTY.md](THIRD-PARTY.md)。

项目参考 [Ndless](https://github.com/ndless-nspire/Ndless)、
[arTIfiCE](https://github.com/YvanTT/arTIfiCE) 和
[HP-GCC / ARM Toolbox](https://sourceforge.net/projects/hpgcc/) 的架构与开发体验，
基于 [EmuGII](https://github.com/ExistOS-Team/EmuGII) 和 [QEMU](https://www.qemu.org/)
进行模拟。Aspex 是独立项目，与 HP 无隶属关系。
