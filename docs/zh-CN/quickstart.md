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
| Windows PC Manager 压缩包 | 检查和准备应用包、检查 USB 设备、备份可传输的原厂对象；不需要 ARM 编译器 |
| `aspex-runtime.axrt` | 可独立替换的 Runtime；目标必须已经有兼容 Bootstrap |
| `graphpad-1.0.0.axf` 或其他 `.axf` | 一个独立的原生应用；需要兼容 Runtime |
| 源码压缩包或 Git 检出 | SDK、构建工具、模拟器补丁及开发文档 |
| 已准备好的模拟器环境 | 模型程序及另行取得的原厂系统输入，见模拟器指南 |

GitHub 源码压缩包不是计算器固件安装器。公开源码和发布包不包含 HP 固件、集成
镜像或 NAND 状态。不要把 AXRT/AXF 改名为 `.sb`，也不要交给 HP Firmware Updater。

接下来可以阅读[应用管理](manual.md#应用)或 [Windows 安装与管理指南](windows.md)。
