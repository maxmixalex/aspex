# Aspex 快速开始

以下步骤用于已安装匹配 Aspex 环境、并已回到原厂系统的计算器。
目前仍在首次实机适配阶段，公开发行包不是任意计算器都能直接使用的安装器。
收到 Windows 配套测试包时，先看[简短只读步骤](windows-readonly.md)；
[部署文档](deployment.md)中的构建和审查命令供维护人员参考，不是普通使用步骤。

1. 在原厂 Apps 中打开 **Aspex**，或按 **ALPHA + APPS**，进入内置 Shell。
2. 首次需要时会自动恢复内置 Runtime。进入**新磁盘容量**后，默认已选中
   **32 MiB（默认）**：按 **F1／Enter**，到创建确认页再按 **F1／Enter**。
   等待准备完成。已有磁盘会跳过此步，不要重复创建；**F6** 取消，上下键选择其他容量。
3. 按两次**更多**，选择**磁盘 → USB 传输**。把配套的 `Apps`、`Resources`、
   `Documents` 文件夹复制到 USB 卷，保持目录结构，只使用匹配原厂固件版本的应用包。
4. 在电脑端安全弹出 USB 卷，等待 Shell 恢复设备侧所有权。
5. 在 `/Apps` 选中 AXF，按 **RUN** 或 ENTER。所附示例按 F6 或 ON 返回同一个 Shell。
6. 在 Shell 主界面按 ON/C，或使用 **菜单 → 退出**，返回原厂系统。

语言、容量显示和默认排序位于 **更多 → 更多 → 设置**。修改先预览，**保存**才
写入，**返回**放弃修改。原生字体的可用性及 Unicode 输入见[设置指南](settings.md)。

[备份与恢复](backup-recovery.md)和[诊断应用](diagnostics.md)另有操作指南。

AXF 是普通文件。重命名或移动它不会改变 `/Data` 中按应用 ID 保存的私有数据。
公共资源和文档分别放在 `/Resources`、`/Documents`，不需要逐应用安装原厂 App 对象。

Runtime 更新是 `.axrt` 文件：放入 `/System/Updates`，选中并确认 UPDATE，退出再重新进入
Aspex 后生效。这不更新 Bootstrap。详见 [Shell 手册](manual.md)和[文件管理](files.md)。
