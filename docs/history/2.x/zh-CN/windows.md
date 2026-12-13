> 本页保留 2.x 历史工具流程，其中完整 App 封装与 Program 安装步骤不适用于 3.0。当前使用请参阅[快速入门](../../../zh-CN/quickstart.md)和[3.0 部署](../../../zh-CN/deployment.md)；旧 USB/对象备份结果不代表实体机原生支持。

Rev 17818 真机的当前流程请参阅[只读 USB 与原厂对象备份](../../../zh-CN/windows-readonly.md)。

# Windows PC Manager

PC Manager 是 Aspex 的可选电脑端配套工具，用于检查 AXF/AXRT、准备安装 Program、
使用原厂 USB 接口，并备份可传输的原厂对象。这些操作不需要 Linux、Make 或
ARM 编译器。

已经兼容的平台通过 [Aspex Files](../../../zh-CN/files.md)完成普通安装：把完整 `.axapp`
复制到交换盘，安全弹出，在 Files 中确认，再从 Apps START。本篇 HID Manager
流程与 [Windows MSC 验收](../../../zh-CN/compatibility.md#usb-电脑系统验收)分别记录。
已检查的 Windows Connectivity Kit 没有 App 文件导入入口。

**Windows Python 源码工具已在 Rev 17818 实体机上完成 USB 探测及对象备份。**
用户使用已有 Python 环境运行了提供的脚本；原生 HID 实现通过现有 Microsoft
驱动读取设备身份、列出目录并备份了 58 个原厂对象。独立打包的
`AspexManager.exe` 尚未完成与实体计算器连接的验证。
普通 PPL 另有验证，但这不代表原生应用已经获得实机支持。原生 Bootstrap
安装、固件恢复和原生存储持久性仍未完成硬件验收，具体范围见[兼容性表](../../../zh-CN/compatibility.md)。

## 下载与启动

独立打包的 Manager 适用于 **64 位 Windows 10 和 Windows 11**。它使用 Windows
提供并维护的通用 C 运行库（UCRT），安装包不附带单独的 UCRT 副本。系统提供方式
见 Microsoft 的 [UCRT 部署说明](https://learn.microsoft.com/en-us/cpp/windows/universal-crt-deployment?view=msvc-170)。

从选定的 [Aspex 发布页面](https://github.com/maxmixalex/aspex/releases)下载 Windows
Manager 产物及校验文件，并匹配所选平台版本。包名格式为
`aspex-manager-VERSION-windows-x86_64.zip`，应使用实际存在的发布产物或明确
标识的开发构建。完整解压到可写文件夹，保留其中的依赖
文件和许可证，运行 `AspexManager.exe`。其中包含 Python 运行环境，无需另外
安装 Python 或 ARM 工具链。

对应的 `aspex-platform-VERSION.zip` 提供应用和 Runtime。新的完整 App 布局中，
`Aspex-VERSION/apps/` 保存 AXF 和 `.axapp` 消息，`runtime/aspex-runtime.axrt`
是独立 Runtime。第三方开发者也可以单独提供包。这些都不是固件镜像，不能交给 HP Firmware
Updater。Runtime 要求目标已有兼容 Bootstrap；GUI 应用还需要 Runtime。

复现历史 2.1.1 时，原包名为 `aspex-manager-2.1.1-windows-x86_64.zip` 和
`aspex-platform-2.1.1.zip`。该电脑端维护版保留 Runtime 2.1.0，不提供新的 Files
或完整 App 路径。[快速入门](../../../zh-CN/quickstart.md#应该下载哪些文件)标明当前开发候选，
不将其当作已经宣布的正式发布。

Manager 会在本地浏览器中显示界面，由电脑上的程序提供服务，不是在线账户或
云端安装服务。使用完毕后点击 **Close Manager**，结束 USB 会话和本地服务。

## 检查计算器并备份对象

1. 记录固件版本与日期。已有可靠照片时，无需为这一步再次进入诊断。
2. 用数据线连接计算器，保持原厂系统正常运行。若 Connectivity Kit 或其他程序
   正占用该设备，请先关闭它。
3. 使用 **Read calculator information** 检查设备及原厂对象目录。USB 身份本身不代表固件版本识别。
4. 在以后修改对象之前，使用 **Create a new backup** 创建备份，保留 `.axb`，并保存界面显示的摘要与
   校验值。备份文件内部已包含对象清单及逐项校验信息。

已观察到的原厂接口是 `VID 03F0 / PID D507`，使用 Microsoft HID 驱动。请保留
该驱动，Manager 不要求替换 WinUSB/libusb。找不到设备时，检查设备管理器并
保留错误；[只读 PowerShell 采集脚本](../../../../tools/windows/device-info.ps1)可以记录
相关身份信息，不发送 USB 命令。

Manager 备份保留受支持 F8 对象传输实际返回的数据。它**不包含**完整原生私有
文件、全部 App 工作区和全局状态、原厂固件或 NAND。其他原厂对象可使用对应
版本 HP Connectivity Kit 支持的导出方式，应用若有专门导出功能也应保留。
不同备份的范围见[用户手册](../../../zh-CN/manual.md#备份与恢复)。

## 处理应用包

选择文件后，界面会显示通过验证的包身份与要求。**Prepare installation files** 在本地生成多个小型辅助
Program 源码，例如 `AXSETUP.0001.ppl`，以及 `AXSETUP.stream.json`。所有分段
使用同一个预留 Program 名称；必须按编号传输、执行并核对每一段，再用下一段
替换它，不能一次上传全部文件。准备文件不会改变计算器数据。支持的模拟器流程
会通过原厂 USB 接收和 Program Catalog 完成这些步骤。

**当前实体机原生安装会在发送任何 Program 前停止。** 原厂 USB 身份不足以确认
所需 Bootstrap 或固件配置。新的完整 App 路径要求 Bootstrap ABI 1.2 与 Runtime
2.2.0 或更新版本。Manager 不升级固件，也不添加 Bootstrap；原生安装
请使用[模拟器流程](emulator.md#安装-runtime-或应用)。另一种多名称 Program 链因
大型 Runtime 传输在模型中失败，仍属实验功能，不是默认安装方式。

GUI 应用成功安装后，按计算器上的 **Apps**，选中应用并选择 **START**。日常
启动入口是原厂目录。

## 命令行与源码运行

下面是 Python 版本的等效操作，适合开发者或已经安装 Python 版本的用户。
Windows 打包程序不要求 ARM 开发工具链。

```powershell
python -m aspex_manager
python -m aspex_manager inspect .\graphpad-1.0.0.axf
python -m aspex_manager prepare .\graphpad-1.0.0.axf --out .\prepared --name AXSETUP
python -m aspex_manager probe
python -m aspex_manager backup .\before-aspex.axb
```

管理源码生成是独立的本地操作：

```powershell
python -m aspex_manager manage runtime-disable --out .\disable-runtime --name AXSTOP
python -m aspex_manager manage app-disable --app-id 5 --out .\disable-graphpad --name AXSTOP
```

不提供 `--model` 时，`manage` 只生成小型管理 Program，返回 `executed: false`。只能在另行验证为兼容的
原生环境中运行；仅创建 `.ppl` 不会改变计算器。可用操作为
`runtime-status`、`runtime-disable`、`runtime-remove`、`runtime-rollback`、`app-disable`、
`app-enable`、`app-remove`。

实体机界面的按钮是 **Prepare management Program**。配置好的 Linux 模拟器
环境中，按钮变为 **Run management operation**，会实际执行所选操作并验证
原厂系统保存。[模拟器管理指南](emulator.md#管理-runtime-和应用)提供这一模式的
界面与命令示例；Windows 原生 USB 后端不执行这些原生管理写入。

## 恢复选定 Program

Program 恢复尚未完成实机验收。以下命令说明工具已经实现的恢复操作；
对象备份成功不代表已经验证了在这台设备上的恢复过程。

恢复范围比备份更窄：Manager 可以恢复选定的普通 Program 源码并准确读回校验，
不会直接重放尚未验证的 App 对象，也不代表恢复计算器全部状态。明确指定需要
恢复的 Program 名称，以及新的操作前备份文件：

```powershell
python -m aspex_manager restore .\before-aspex.axb --program MYPROGRAM --safety-backup .\before-restore.axb
```

工具先备份当前可传输对象，再替换选定 Program 的源码。需要多个时，重复添加
`--program NAME`。保留前后两份备份；其他受支持原厂对象通过 HP Connectivity Kit
恢复，原生私有数据通过应用明确提供的导出机制恢复。

完整参数见 `python -m aspex_manager --help`。安装及管理命令受相同兼容性条件约束。
当前只读实机流程不包含给 Rev 17818 更新固件或创建原生 App 对象。

## 排查问题

| 现象 | 检查内容 |
| --- | --- |
| 没有设备 | 数据线、电源、原厂正常运行模式及已有 HID 驱动 |
| 拒绝访问或超时 | 关闭占用接口的其他程序；仍失败时保留探测错误 |
| 包验证失败 | 重新取得匹配的原始发布文件并核对校验值，不要修改包头 |
| 实体机原生安装被拒绝 | 使用兼容模拟器；USB 探测成功不足以确认对应 Bootstrap |
| 载体与个人 Program 重名 | 先备份个人 Program，再选择另一个受支持的载体名称 |
| 固件更新器要求格式化 | 停止该独立流程；它不是 Runtime 或 AXF 更新 |

实机信息采集和恢复前提见[首次设备检查](../../../hardware/first-device-check.md)。
