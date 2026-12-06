# Aspex 3.0 快速开始

需要在受支持的原厂 Rev 19148 ARM 环境安装匹配的包内 Bootstrap ABI 1.4。
普通会话仍兼容 ABI 1.3 前缀；启动归档诊断需要 1.4。
公开发行包不是可刷写固件；首次准备见[部署](deployment.md)，当前验收边界见
[兼容性](compatibility.md)。

1. 在原厂 Apps 中打开 **Aspex**，或按 **ALPHA + APPS**，进入内置 Shell。
2. 等待原生准备/迁移完成。新卷默认 32 MiB。若迁移失败，原数据保留且 RUN
   被阻止；可用 DISK 查看空间、扩容或重试迁移。
3. 按两次 **MORE**，选择 **DISK → USB TRANSFER**。把四个 AXF 复制到
   USB 卷的 `Apps`，把 `sdk.txt` 和 `sdk-large.dat` 都复制到 `Resources`。
4. 在电脑端安全弹出 USB 卷，等待 Shell 恢复设备侧所有权。
5. 在 `/Apps` 选中 AXF，按 **RUN** 或 ENTER。所附示例按 F6 或 ON 返回同一个 Shell。
6. 在 Shell 按 ON/C，或使用 **EXIT**，返回原厂系统。

AXF 是普通文件。重命名或移动它不会改变 `/Data` 中按应用 ID 保存的私有数据。
公共资源和文档分别放在 `/Resources`、`/Documents`，不需要逐应用安装原厂 App 对象。

Runtime 更新是 `.axrt` 文件：放入 `/System/Updates`，选中并确认 UPDATE，退出再重新进入
Aspex 后生效。这不更新 Bootstrap。详见 [Shell 手册](manual.md)和[文件管理](files.md)。
