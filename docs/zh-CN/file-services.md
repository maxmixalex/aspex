# Aspex 3.0 文件服务

API 1.7 在同一 FAT 卷中保存 AXF、文档、资源和应用私有文件。Runtime 在 Shell
会话期间保持挂载；每次应用运行拥有独立的子资源范围。应用退出时关闭剩余句柄并
回收内存，不卸载 Shell 的卷，也不递归启动另一个 Runtime。

| C 路径 | 含义 |
|---|---|
| `note.txt` | `/Data/<八位大写十六进制应用 ID>/note.txt` 私有叶文件 |
| `ASPEX:/Documents/note.txt` | 公共 FAT 绝对路径 |
| `aspex:/Documents/note.txt` | 同一路径，小写前缀也支持 |
| `/Documents/note.txt` | 同一路径，无前缀写法 |
| `workspace:note.txt` | 私有叶文件的兼容别名 |
| `exchange:/Documents/note.txt` | 公共 FAT 路径的读写兼容别名 |

ID 为 8 的 Tally 将私有计数保存在 `/Data/00000008/tally.dat`，共享计数单独保存在
`/Documents/tally.dat`。移动或重命名 AXF 不改变私有目录。相同 ID 的 AXF 共享私有
数据；应用自己负责文件格式升级。私有名不允许目录分隔符和路径穿越。

默认目录为 `/Apps`、`/Data`、`/Resources`、`/Documents`、`/System/Updates`。
应用可直接运行任一支持目录内的 AXF。读取元数据及缩略图不会隐式安装或运行文件。

实际 newlib 提供 `r/w/a/r+/w+/a+` 及二进制 stdio 模式。读写可能部分完成，应循环
处理；越过末尾后写入的空隙填零。`fflush` 排空 C 缓冲，成功关闭可写文件还请求原厂
存储屏障；关闭失败仍是 I/O 错误。ABI 1.6 的 seek/size 前缀保持兼容，1.7 追加容量、
扩容和元数据缩略图服务。访问可选扩展前需检查版本、结构大小、能力位和函数指针。

存储管理表仅供常驻 Shell 使用，不授予普通 AXF。ABI 1.8 应用可查询可选的只读
系统信息服务（ID 4）；查询入口存在不保证具体服务可用。详见
[版本化服务合同](../../sdk/native-services.md)。

绝对路径支持 stat、mkdir、rename、删除、目录遍历和排他创建。旧私有 open API 不
支持排他创建。重命名、删除、扩容或 USB 交接前关闭 FAT 文件及目录句柄。C 分配应
与 C free/realloc 配对，原始 API 分配与原始 API 释放配对。

新卷默认 32 MiB，Shell 可选 16/32/64 MiB 或自定义 MiB。容量受原厂文件系统实际
可用空间限制，不能把标称 NAND 总容量视作可用空间。旧 4 MiB 卷不会自动覆写；
兼容几何可原地扩容，旧几何可能需要同时保留旧卷与新卷的空间。失败保留旧的已提交
卷，不提供缩容。USB 模式由主机独占同一个卷；安全弹出后才恢复设备 FAT 访问。

完整仓库中的 SDK 合同测试覆盖真实 FatFs 上的 1 MiB 流式外部资源、故障/满盘以及 ARM newlib
多种模式与路径。主机合同、ARM 库执行、原厂 OS 模型执行与实体机验证是不同证据。
这些验证命令需要完整仓库和开发依赖，独立 SDK 源码包不包含这些仓库门禁入口。
详见[英文合同](../development/file-services.md)、[SDK](../../sdk/README.md)及
[3.0 验收记录](../acceptance/3.0.0.md)。
