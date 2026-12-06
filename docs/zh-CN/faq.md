# 常见问题

## 现在可以给实体 HP 39gII 安装 Aspex 吗？

文档中的原生应用、持久化与迁回原厂结果来自维护后的 Rev 19148 模拟器，实际
运行原厂 ARM 操作系统。实体机 Bootstrap 安装、恢复和持久化存储还需要验证。
实体 Rev 17818 已有原厂 USB/Program 基线，尚无通过验收的原生适配。请先核对
[兼容性表](compatibility.md)。原厂 Program 传输成功，不等于该设备已经支持
ARM 原生应用。

## 安装应用需要 Linux 或 ARM 编译器吗？

不需要。目标兼容且已安装 Aspex Files 时，把完整 `.axapp` 复制到交换盘的
`Inbox`，安全弹出，再在 Files 中检查并确认安装，最后从原厂 Apps 启动。
详见 [Files](files.md)和单独记录的[电脑系统验收](compatibility.md#usb-电脑系统验收)。

PC Manager 是可选工具，可检查已构建的 AXF/AXRT，并准备或执行原厂 Program
传输流程。Linux 和固定版本 ARM 编译器属于开发及源码构建模拟器流程。首次安装
Bootstrap、Runtime 与 Files 是单独的初始化步骤。

## Windows Connectivity Kit 能导入 App 文件吗？

已检查的 Windows Connectivity Kit 没有 App 文件导入入口。其内部 `.hpapp`
资源不能证明存在可用导入操作。兼容目标可使用 Files，或文档中的原厂 App SEND
流程。原厂 Program 传输继续作为初始化和恢复路径；复制包文件不会安装 Bootstrap。

## 为什么电脑没有出现 USB 磁盘？

请在 Files 中进入 **F1 — USB TRANSFER**。原厂系统的普通 USB 模式是 HID
对象传输接口，不是交换磁盘。Files 需要先创建交换卷，并运行于兼容 Runtime。
[Linux、Windows、macOS 与实体设备](compatibility.md#usb-电脑系统验收)分别验收，
不能共用一个通过结论。失败时保留错误和状态，不要通过重新格式化掩盖失败。

## 电脑显示 Program 已传输，为什么 Apps 中没有应用？

传输与安装是两步。从原厂 Program Catalog 运行安装载体，检查实际返回结果。
受支持目标成功安装 GUI 包后，会自动建立 Apps 条目。检查 Runtime 是否活动，
以及包是否为 GUI 应用；PPL 原生函数包可以没有图形目录项。

即使原厂解析器拒绝了 Program，USB 确认和源码读回仍可能成功。可使用
**EDIT → CHECK** 查看源码问题，不要把传输验证当成原生执行。

## 更新提示版本已经安装

应用代码有变化时，更新要求版本号增加。先检查活动版本：前一次操作可能已经
提交包，只是在 Apps 目录协调阶段失败。Files 可以重试**完全相同的文件**来
完成协调，无须删除工作区。相同版本但内容不同的包以及降级会被拒绝。保持 app ID
不变，才能继续使用原有私有文件命名空间；不要删除个人数据来绕过版本错误。

## GraphPad 的图画不见了

退出前按 **SAVE** 并确认 **SAVED**。先在同一会话重开 GraphPad；若此时正常，
而重启模拟器后消失，检查是否又用了旧 seed。结束时正常关机，保留最新已停止的
`nand-working.bin`，然后从该文件继续。详见[保留模拟器修改](emulator.md#保留你的修改)。

## Apps SAVE 后，两个副本为什么显示相同的原生数据？

SAVE 复制原厂 App 工作区。已有原生命名文件服务按 app ID 隔离，因此多个工作区
可能共享文件。ABI 1.5 另提供工作区文件，SAVE 会复制这些内容，后续修改相互
独立。应以应用的存储策略为准：Tally 演示两种范围，GraphPad 继续共享其应用
私有图画文件。

## 可以把原生 App SEND 给另一台计算器吗？

完整原生 App SEND 路径携带独立 AXF、当前原厂工作区、Note 和关联 Program。
接收端需要兼容的 Bootstrap ABI 1.2 与 Runtime 2.2.0 或更新版本，原厂接收后在
首次 START 时安装嵌入代码。App 消息不包含 Runtime 本身，也不包含共享的应用
私有文件；需要迁移这些个人数据时应另行导出。两台实体计算器间的完整传输尚未
验收。详见[原生 App 分发](../development/native-app-distribution.md)。

## 移除 Runtime 后，原生条目为什么还在？

永久 Bootstrap 仍负责已经保存的原生 App 对象。Runtime 缺失或被禁用时停止原生
执行，同时保留恢复和数据；重新安装 Runtime 即可恢复执行路径。完全移除 Bootstrap
需要单独的[迁回原厂流程](../development/bootstrap-migration.md)：原厂 Function
占位 App 保留普通字段，而原始原生对象体及其中的工作区文件内容保存在已验证的
外部恢复归档中。共享的应用私有文件仍留在数据卷。原生恢复验证完成前必须保留归档。

## 完整 App 需要哪个 Bootstrap 和 Runtime？

完整 App 路径需要 Bootstrap ABI 1.2、Runtime 2.2.0 或更新版本，并匹配固件配置。
该 Bootstrap 会在安装、选择及回退时拒绝更旧的 Runtime bank，因此已有 2.1 环境
需要先更新匹配的 Bootstrap。此前的 2.1 平台使用 Bootstrap ABI 1.1 和 Runtime 2.1.0。

这不意味着所有旧应用都必须升级 ABI。ABI 1.0–1.5 AXF 仍按其声明的 core、能力和
固件要求保持兼容；ABI 1.6 新增文件和交换卷服务。[部件兼容性表](compatibility.md#匹配-bootstrapruntime-与应用)
分别列出最低兼容要求和正在测试的具体候选版本。

## 模拟器提示输出目录已经存在

每次会话将输入复制到一个新目录。换一个 `--out`，并把最新停止的 NAND 作为
`--seed`。确认已保留所需状态和回执之前，不要删除旧会话。

## 模拟器程序或固件被拒绝

使用文档指定、彼此匹配的模型程序、源码构建回执和固件配置。不要修改校验值来
跳过检查；文件名或显示版本相同并不足够。[构建文档](../building.md)说明如何
取得并核验输入。

## Windows 找不到计算器

使用可选 Manager 的原厂 HID 流程时，请使用能传数据的 USB 线，保持原厂系统正常
运行，关闭可能占用 HID 接口的其他电脑程序。按 [Windows 指南](windows.md)检查设备管理器。保留 Microsoft HID
驱动，不需要替换 WinUSB/libusb。若仍失败，保留探测错误和硬件 ID。

## 报告问题时需要提供什么？

提供 Aspex 提交或发布版本、固件版本和日期、电脑或模型版本、应用名称/版本/ID、
完整错误及简短复现步骤。必要时附小型、已隐去个人信息的回执。不要把 HP 固件、
NAND、个人 Program 或大段原始轨迹放进公开 issue。
