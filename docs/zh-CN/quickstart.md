# Aspex 快速开始

需要在受支持的原厂 Rev 19148 ARM 环境安装匹配的包内 Bootstrap ABI 1.4。
普通会话仍兼容 ABI 1.3 前缀；启动归档诊断需要 1.4。
公开发行包不是可刷写固件；首次准备见[部署](deployment.md)，当前验收边界见
[兼容性](compatibility.md)。

1. 在原厂 Apps 中打开 **Aspex**，或按 **ALPHA + APPS**，进入内置 Shell。
2. 真正首次缺盘时选择并确认容量：默认 32 MiB，可选 16 MiB、64 MiB 或自定义
   整数 MiB。等待原生准备／迁移完成；取消或迁移失败时保留原数据并阻止 RUN，
   可用 DISK 查看空间、新建／扩容或重试。
3. 按两次 **MORE**，选择 **DISK → USB TRANSFER**。把所需 AXF 复制到
   USB 卷的 `Apps`，把 `sdk.txt` 和 `sdk-large.dat` 都复制到 `Resources`。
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
