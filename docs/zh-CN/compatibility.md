# 哪些设备支持 Aspex？

| 设备或环境 | 状态 | 目前可进行的操作 |
| --- | --- | --- |
| 维护后的 EmuGII，Rev 19148 ARM 系统 | 原生平台开发目标 | 按已验收模型流程安装 Runtime/AXF、从 Apps 启动、保存并恢复数据 |
| 实体 HP 39gII，Rev 19148 | 硬件部署尚未验收 | 备份原厂对象、采集设备信息；不能由模拟器推断修改镜像可被实机接受 |
| 实体 HP 39gII，Rev 17818，2012 年 9 月 4 日 | Windows Python 源码 HID 后端已验证身份与目录探测、58 个对象备份，原生适配未完成 | 使用原有 Microsoft HID 驱动，保留固件，按文档范围备份原厂对象 |
| 其他 HP 39gII 固件 | 无已验证原生地址配置 | 记录完整版本与日期，等待对应配置 |
| HP Windows Virtual Calculator | 不同的 x86 实现 | 使用其原有 PC 功能；不是 ARM 原生应用目标 |
| HP Prime、HP 39gs 及其他型号 | 不支持 | 不能使用 Aspex 应用包 |

上述 USB 实机结果来自用户已有的 Python 环境。独立打包的 Windows 可执行程序
和 Program 恢复操作尚未完成设备验收。

## 匹配 Bootstrap、Runtime 与应用

| 部件 | Aspex 2.1 要求 |
| --- | --- |
| Bootstrap | ABI 1.1，具有工作区保留能力 |
| Runtime | 2.1.0 或更新版本；加载、安装、回退均拒绝旧版本 |
| 已有 AXF 应用 | 继续兼容 ABI 1.0–1.4 |
| 使用工作区文件的应用，包括 Tally | ABI 1.5，需从原厂 App 工作区启动 |

当前 2.1.1 电脑端分发版随附已验收的 Runtime 2.1.0。打包修正不改变本表要求，
也不要求已有 2.1.0 环境更新原生组件。

已有 2.0.3 模拟环境必须先更新对应 Bootstrap，才能运行新 Runtime。请保留停止
状态的检查点，再按 [Bootstrap 安装参考](../installation.md)操作。这项要求独立
于固件版本检查：新旧环境使用的都是 Rev 19148。

## 查看固件版本

诊断界面顶部会显示日期与版本。计算器开机后，按住 **ON** 再按 **F4** 可打开该
界面。记录整行内容，例如 `04/Sep/2012 Rev 17818`；不要选择更新、清空或格式化
操作。按键组合及实际显示见 [HP Support 中的 39gII 用户现场记录](https://h30434.www3.hp.com/t5/Tablets-and-Mobile-Devices-Archive-Read-Only/HP-39gII-first-impressions/m-p/5071791/highlight/true)。

已有可靠照片或记录时可直接使用，不需要重复进入诊断。USB 产品 ID、电脑上的
Connectivity Kit 版本、安装包文件日期，都不能代替计算器 ARM 固件的版本信息。

## 为什么 Rev 19148 安装器不能直接用于 Rev 17818

Aspex 调用原厂系统服务，并检查它们的具体布局。仅修改版本数字不能完成适配。
Rev 17818 仍需要来源可靠的 ARM 镜像及独立验证的地址配置；写入实体系统之前，
还需要确认能保留并恢复这台设备当前状态的方法。

较新的 HP Connectivity Kit 包含 Rev 19148，但官方固件升级与已验证的 Aspex
安装是不同流程。本预览版并不要求 Rev 17818 用户先升级固件。

[硬件就绪说明](../hardware/readiness.md)记录镜像身份、恢复条件、NAND mapper 与
RTC 模型修正的区别；[验收记录](../acceptance.md)绑定具体已运行的模型版本。
