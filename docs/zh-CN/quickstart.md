# 快速入门

Aspex 应用使用计算器本身的屏幕、键盘和文件服务。随项目提供的 GraphPad 绘图应用
适合作为第一次体验。

## 选择你的使用路径

| 你现在有…… | 建议先做什么 |
| --- | --- |
| 已配置 Aspex 的 Rev 19148 模拟器状态 | [打开模拟器](emulator.md#打开已准备好的环境)，然后按照下面的步骤绘图 |
| 已安装 Aspex Files 的兼容环境 | 复制完整 `.axapp` 包，再在 [Files](files.md) 中确认安装 |
| 一台实体 HP 39gII | [核对兼容性](compatibility.md)，再按 Windows 指南检查 USB 并备份原厂对象 |
| 已构建的 `.axapp`、AXF 或 AXRT | 在兼容目标的 Files 中检查；可选 PC Manager 也能在电脑上检查 AXF/AXRT |
| 想编译的应用源码 | 阅读[开发环境](../building.md)和 [C SDK](../../sdk/README.md) |

实体机原生安装尚未完成验收。尤其不能把 Rev 19148 Bootstrap 安装到 Rev 17818
计算器上。采集设备信息期间，请保留现有固件。

## 用 Files 复制完整 App

这条路径需要 **Bootstrap ABI 1.2**、**Runtime 2.2.0 或更新版本**，以及
**Aspex Files** 应用。它描述新的 2.2 流程；使用前先核对
[USB 电脑系统验收表](compatibility.md#usb-电脑系统验收)。

1. 打开 **Apps → Aspex Files → START**。首次使用时选择 **F4 — CREATE**，
   确认创建交换卷。
2. 选择 **F1 — USB TRANSFER**。电脑出现磁盘后，用普通文件管理器把完整
   `.axapp` 文件复制到 `Inbox`。
3. 等待复制完成，在电脑上选择 **弹出 / 安全删除**，再等 Files 完成提交并退出 USB 模式。
4. 打开 **F2 — INBOX**，检查名称、版本和要求，确认安装。只复制文件不会自动安装或运行。
5. 返回原厂 **Apps Catalog**，选中已安装的应用，选择 **START**。

完整 App 包含独立 AXF、初始工作区、原厂名称、Note 和关联 Program。Runtime 更新
使用 `.axrt`，同样通过 Files 检查并确认。[Files 指南](files.md)说明更新与恢复。
PC Manager 是可选工具。已检查的 Windows Connectivity Kit 没有 App 文件导入入口，
不通过 CK 的 File 菜单安装 `.axapp` 或 `.hpapp`。

缺少 Runtime 或 Files 时，先按[首次配置和恢复流程](../installation.md)操作；
该流程继续保留有界分段 Program。App 文件不能为纯原厂计算器安装永久 Bootstrap。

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

只使用选定 [Aspex 发布页面](https://github.com/maxmixalex/aspex/releases)实际附带的
产物及校验文件。当前源码标识为 **2.2.5 开发候选版**；下文的 `VERSION` 代表选定
分发包的版本号，文件名模板不表示新的公开下载已经存在。

| 文件或软件包 | 用途 |
| --- | --- |
| `aspex-platform-VERSION.zip` | Runtime、完整 `.axapp` 分发文件、独立 AXF 和 SDK |
| `aspex-manager-VERSION-windows-x86_64.zip` | 可选 Windows Manager：包检查、恢复文件准备及原厂对象备份；不需要 ARM 编译器 |
| `aspex-manager-VERSION-linux-x86_64.zip` | 用于已配置模拟器环境的可选 Linux Manager，也适用于 WSL2 中的 Ubuntu 24.04 |
| 源码压缩包或 Git 检出 | SDK、构建工具、模拟器补丁及开发文档 |
| 已准备好的模拟器环境 | 模型程序及另行取得的原厂系统输入，见模拟器指南 |

完整解压平台 ZIP 后，Runtime 位于 `Aspex-VERSION/runtime/aspex-runtime.axrt`，
应用例如 `Aspex-VERSION/apps/graphpad-1.0.0.axapp` 及其 `.axf`，SDK 位于
`Aspex-VERSION/SDK/`。这些都是 ZIP 内的路径。
Runtime 要求目标已有兼容 Bootstrap，应用要求已有兼容 Runtime。SDK 中的
README 提供开发环境说明和在线教程链接。

分发包、Runtime 和单个 App 的版本号分别管理。请核对包内清单及 Files 显示的要求，
不能只看电脑端 ZIP 的版本号。当前 ABI 1.6 服务表继续兼容已有 ABI 1.0–1.5 AXF；
新的完整 App 传输路径仍需要更新后的 Bootstrap 和 Runtime。

GitHub 源码压缩包不是计算器固件安装器。公开源码和发布包不包含 HP 固件、集成
镜像或 NAND 状态。不要把 AXRT/AXF 改名为 `.sb`，也不要交给 HP Firmware Updater。

接下来可以阅读 [Files 与更新](files.md)、[应用管理](manual.md#应用)，或
[可选 Windows Manager 指南](windows.md)。
