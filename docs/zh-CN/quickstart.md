# 快速入门

Aspex 应用使用计算器本身的屏幕、键盘和文件服务。随项目提供的 GraphPad 绘图应用
适合作为第一次体验。

## 选择你的使用路径

| 你现在有…… | 建议先做什么 |
| --- | --- |
| 已配置 Aspex 的 Rev 19148 模拟器状态 | [打开模拟器](emulator.md#打开已准备好的环境)，然后按照下面的步骤绘图 |
| 一台实体 HP 39gII | [核对兼容性](compatibility.md)，再按 Windows 指南检查 USB 并备份原厂对象 |
| 一个 AXF 应用文件 | 在 PC Manager 中使用 Inspect，查看名称、标识符、版本及要求 |
| 想编译的应用源码 | 阅读[开发环境](../building.md)和 [C SDK](../../sdk/README.md) |

实体机原生安装尚未完成验收。尤其不能把 Rev 19148 Bootstrap 安装到 Rev 17818
计算器上。采集设备信息期间，请保留现有固件。

## 绘图、保存并返回计算器

在已经安装 Runtime 和 GraphPad 的模拟器中：

1. 按 **Apps**，选中 **GraphPad**，选择 **START**。
2. 按 **F1 — DRAW**，再用方向键画一条短线。
3. 再按一次 **F1** 可只移动光标。也可以试用 **F2 — ERASE** 和 **F3 — UNDO**。
4. 按 **F5 — SAVE**，确认标题栏显示 **SAVED**。
5. 按 **F6 — EXIT** 或 **ON/C**，返回原厂 Home 界面。
6. 从 **Apps** 再次打开 GraphPad，应能看到刚才保存的图画。

GraphPad 退出时不会自动保存。结束整个模拟器会话时，还要回到 Home，使用原厂
**Shift → ON/C** 正常关机，并保留本次会话最新的已停止 NAND 文件。
[模拟器指南](emulator.md#保留你的修改)说明如何继续使用该状态。

## 应该下载哪些文件

从选定的 [Aspex 发布页面](https://github.com/maxmixalex/aspex/releases)获取对应产物及
校验文件。

| 文件或软件包 | 用途 |
| --- | --- |
| `aspex-manager-2.1.1-windows-x86_64.zip` | Windows Manager：检查和准备应用包、检查 USB 设备、备份可传输的原厂对象；不需要 ARM 编译器 |
| `aspex-manager-2.1.1-linux-x86_64.zip` | 用于已配置模拟器环境的 Linux Manager，也适用于 WSL2 中的 Ubuntu 24.04 |
| `aspex-platform-2.1.1.zip` | Runtime、独立 AXF 应用和 SDK，目录位置见下文 |
| 源码压缩包或 Git 检出 | SDK、构建工具、模拟器补丁及开发文档 |
| 已准备好的模拟器环境 | 模型程序及另行取得的原厂系统输入，见模拟器指南 |

完整解压平台 ZIP 后，Runtime 位于 `Aspex-2.1.1/runtime/aspex-runtime.axrt`，
应用例如 `Aspex-2.1.1/apps/graphpad-1.0.0.axf`，SDK 位于
`Aspex-2.1.1/SDK/`。AXRT 和 AXF 在该 ZIP 内，不是单独的发布下载项。
Runtime 要求目标已有兼容 Bootstrap，应用要求已有兼容 Runtime。SDK 中的
README 提供开发环境说明和在线教程链接。

2.1.1 分发版包含 Runtime 2.1.0，以及相同的已验收 Bootstrap 和原生应用。本次维护
更新针对电脑端软件包；已经使用 Runtime 2.1.0 的环境不需要为此更新原生组件。

GitHub 源码压缩包不是计算器固件安装器。公开源码和发布包不包含 HP 固件、集成
镜像或 NAND 状态。不要把 AXRT/AXF 改名为 `.sb`，也不要交给 HP Firmware Updater。

接下来可以阅读[应用管理](manual.md#应用)或 [Windows 安装与管理指南](windows.md)。
