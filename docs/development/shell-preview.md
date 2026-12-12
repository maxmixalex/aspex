# Bounded AXF previews / 有界 AXF 预览

Moving the Shell selection must not perform work proportional to the selected
executable. The former list path called the public package-description service,
which verifies the complete CRC and relocation table. On a paged original
filesystem, reading a larger AXF could postpone the next frame and input wait.

Shell 移动光标时的工作量不应随可执行文件大小增加。旧列表路径调用公开文件详情
服务，完整检查 CRC 和重定位表；原厂文件系统的分页读取会延后下一帧和按键等待。

## Separate contracts / 分离接口契约

| Operation / 操作 | Reads and validation / 读取与验证 |
| --- | --- |
| List preview / 列表预览 | At most two source reads: the 128-byte header and at most 4,096 metadata bytes. Validate header layout, exact source length, metadata fields, UTF-8 and icon bounds. / 最多两次读取，验证结构、长度和元数据边界。 |
| Details / 详情 | Display `CHECKING FILE` before the public full description check. / 先显示检查进度，再执行公开的完整详情验证。 |
| RUN / 运行 | Keep the complete loader validation, relocation and application lifecycle. / 保留完整加载器验证、重定位和应用生命周期管理。 |

A preview is display data, not execution approval. It does not verify the body
CRC or relocation entries, allocate an executable image/BSS/stack, install an
application, or grant its requested capabilities. The list uses metadata only for the selected icon and descriptive footer; it
does not label the file as validated. A file with an invalid body may still
have a valid preview; details and RUN must reject the invalid executable.

预览只提供显示数据，不代表文件已经通过运行验证。它不检查正文 CRC 或重定位项，
不分配应用映像、BSS 或栈，不安装应用，也不授予申请的能力。正文损坏的文件仍可能
具有合法预览；详情和 RUN 必须继续拒绝损坏的可执行文件。

## Ownership and compatibility / 所有权与兼容性

`axl_preview_source` owns only its bounded metadata allocation. Every failure
releases that allocation and clears its result. `ax_platform_preview` retains
ownership of the FAT source until close completes, and publishes the description
only after a successful close. Short reads, malformed metadata, allocation
failure and close failure leave the Shell with a generic icon.

`axl_preview_source` 仅拥有受限的元数据分配；错误路径释放并清空结果。
`ax_platform_preview` 在成功关闭 FAT 来源后才发布描述。短读、损坏元数据、内存
不足及关闭失败均回退到通用图标。

The optional `preview` callback is appended to the internal `ax_shell_ops`
table. Its old exact prefix remains accepted; absent callbacks use the generic
icon and never fall back to an expensive public `describe` call. The public SDK
ABI prefix and AXF wire format do not change. The additional `minimum_core`
field belongs to an internal loader structure.

可选 `preview` 回调追加在内部 Shell 服务表末尾，旧前缀仍可使用。缺少回调时采用
通用图标，不退回完整详情读取。公开 SDK ABI 前缀及 AXF 文件格式保持兼容；新增
`minimum_core` 字段只存在于加载器内部结构。

## Verification / 验证

Loader tests assert the exact read budget, metadata-only allocation, independent
full validation, malformed headers and metadata, truncated reads and allocation
failure. Platform tests cover source and metadata ownership, close failure and
zeroed output. Shell tests cover the old callback prefix, missing callbacks,
selection changes and the visible check before full details. These host and ARM
build contracts do not replace original-OS cursor and long-session acceptance.

加载器测试覆盖读取上限、元数据分配、独立完整验证、格式错误、短读与内存不足；
平台测试覆盖句柄、元数据所有权及关闭失败；Shell 测试覆盖旧回调前缀、缺少回调、
选择切换及详情检查提示。主机测试和 ARM 构建不能替代原厂系统中的响应及长序列验收。
