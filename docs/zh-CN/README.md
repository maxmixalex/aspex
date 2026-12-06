# Aspex 3.0 用户与开发指南

Aspex 在 HP 39gII 原厂系统中提供常驻 ARM 环境。打开唯一的 **Aspex** 入口，或按
**ALPHA + APPS**，即可进入 Runtime 内置 Shell。应用是 FAT 卷上的普通 `.axf`
文件；应用结束后返回同一 Shell，按 ON 退出 Shell 后返回原厂界面。

| 指南 | 内容 |
|---|---|
| [快速入门](quickstart.md) | 进入 Shell，运行四个示例 |
| [用户手册](manual.md) | 按键、菜单、应用生命周期与恢复 |
| [文件操作](files.md) | 导航、文件管理、USB 与 Runtime 更新 |
| [架构](architecture.md) | 常驻 Runtime、独立应用与资源归属 |
| [构建与部署](deployment.md) | 模型部署与验证边界 |
| [Hello World](hello-world.md) | 编译独立 C 应用 |
| [文件服务](file-services.md) | API 1.7、私有与共享路径 |
| [应用分发](native-app-distribution.md) | 普通 AXF 与资源文件 |
| [兼容性](compatibility.md) | 当前目标与待验收项目 |
| [3.0 验收记录](acceptance-3.0.0.md) | 精确候选、已完成操作和剩余验证 |
| [常见问题](faq.md) | 数据、容量与迁移 |

当前原生目标是维护后的 Rev 19148 ARM 模型。完整 3.0 集成验收单独记录；实体机
原生部署尚未验收。[Windows 工具](windows.md)与[旧模拟器体验包](emulator.md)页面
保留历史工具细节，不作为 3.0 常规安装步骤。

[English](../user/README.md) · [开发文档](../development/README.md) ·
[C SDK](../../sdk/README.md)
