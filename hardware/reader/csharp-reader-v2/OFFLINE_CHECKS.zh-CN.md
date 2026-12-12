# Windows 离线兼容性检查

把整个 ZIP 解压到一个新文件夹，双击 `run-offline-checks.cmd`。无需连接 USB、进入 ROM 或改变计算器状态。此阶段只运行这一个入口。

启动器执行四项检查：协议合同自检、ARM/ROM 向量、候选程序合同自检、嵌入镜像身份检查。所有模式都不打开 HID、不发送设备命令。成功时显示 `Result: passed` 和退出码 `0`。

运行后，把 `offline-results` 下新生成的 ZIP 报告放回已授权的 Aspex 目录。报告包括每项检查的数字退出码及完整标准输出、错误输出。若失败，返回报告即可。

包中的两个 EXE 使用 Windows 的 .NET Framework 编译器构建，目标 API 为 .NET Framework 4.5.2。原始源码包、构建回执、哈希清单随包提供。候选 EXE 保留后续 INFO/STOP 入口；本阶段不要单独双击它。

离线检查通过不等于实体 INFO/STOP、NAND 读取或备份通过。实体步骤需要另行核对。
