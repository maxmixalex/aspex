# USB presentation and resident memory

The full USB screen is rendered by the Shell. The Core owns the storage and
USB state machine; a size-checked private `ax_storage_presenter` is borrowed
for one synchronous `storage_session` call. No presenter pointer is placed in
a scope, original task, interrupt callback, timer or retained allocation.
The Shell cannot unload until that call returns. The existing stop operation
must detach every USB callback before returning a terminal result.

The optional tail of `ax_shell_ops` does not change the public storage ABI.
Older tables use the existing storage entry points. Archive and recovery
sessions can run without the Shell and retain a small resident English
renderer that does not call the original font pager while USB owns the disk.
Normal Shell screens reuse its current language, fonts, gray levels, bounded
text boxes and soft keys. Busy create/finish screens do not advertise an exit
key that the operation cannot currently honor.

The Core describes a view using scalar values only. Connection and error
changes request a complete frame. Counter changes request only the affected
number rectangle, and changes smaller than one displayed KiB request no
frame. A finishing screen is not overwritten by counter polling while a
safe eject or forced stop drains. Display presentation remains separate from
the original-UI restore performed after the storage session ends.

## Measured build budget

The initial all-Core presentation prototype added 1,024 bytes and crossed a
physical-page boundary. Moving the full renderer and translations into the
Shell avoids that cost during applications. With the same ARM GCC 14.2.1,
mixed ARM/Thumb, `-Oz`, bounded LTO and four optional provider settings as the
preceding Core candidate, the measured paired build is:

| Computed request | Previous candidate | Shell-owned presentation |
|---|---:|---:|
| Core image + BSS + Bootstrap header/alignment | 94,055 B | 94,079 B |
| Rounded Core pages | 23 | 23 |
| Shell image + BSS/alignment | 37,231 B | 38,671 B |
| Rounded Shell pages | 10 | 10 |

BSS remains 328 bytes. These are link-layout calculations, not an allocator
capacity guarantee or original-OS acceptance of the changed build. The
existing frozen candidate is not replaced by this measurement.

Focused sanitizer contracts exercise creation admission, no callbacks before
a failed start, displayed-KiB changes, safe eject, cancelled confirmation,
forced stop while callbacks drain, unplug/error cleanup, and older operation
table prefixes. The production Shell renderer is also checked by comparing
each incremental counter update with a complete frame across decimal-width
changes; pixels outside the changed rectangle must remain unchanged. These
host checks do not establish USB throughput, hardware timing or visual
acceptance. The new paired image still requires its own original-OS LCD,
transfer, restore and final-release run.

## Combined Home-input candidate

Combining this presentation with the optional Bootstrap 1.6 Home-input
handoff initially required 94,303 bytes, crossing into 24 Core pages.
A byte-sized loader-error translation table and shorter resident fallback
messages reduce that combined request to 94,199 bytes (23 pages, 9 bytes
below the boundary). The Core image is 93,800 bytes and BSS remains 328
bytes; the full Shell renderer remains 38,664 bytes. No API error mapping,
USB confirmation, storage barrier or cleanup boundary was removed.

The catalog contracts check every named loader error, the reserved gaps,
positive values and both signed extremes through an actual failed launch.
Unsigned indexing avoids signed overflow. This is a page-budget optimization,
not a measured loading-speed improvement. The 0x30118 combined build still
requires its own original-OS acceptance, including a supporting Bootstrap
for the optional Home-input operation. Its calculated 23-page footprint does
not inherit the earlier candidate's CAS or long-run results.

## 中文

完整 USB 界面和中英文文字随 Shell 加载，并在应用运行前一起卸载。Core
只负责存储、USB 状态以及一次同步调用期间借用的绘制回调；回调和上下文
不会进入原厂任务、中断、计时器或长期资源。原有安全弹出、强制停止确认、
脏标记及等待回调退出的规则保持不变。

读写计数只更新对应数字区域，不足一个 KiB 的变化不触发绘制。连接或错误
状态变化才重绘整页。结束传输时，计数更新不会覆盖等待页面。归档和恢复
入口保留独立的简洁英文界面，不依赖 Shell 或原厂字体分页。

测量构建中，Core 请求仅增加 24 字节，仍为 23 个舍入页；Shell 仍为 10 页。
这不是应用可申请内存或实体机吞吐量的承诺。新的二进制仍需单独完成原厂
系统中的界面、USB、恢复显示以及完整退出验收，不能继承旧构建的运行结果。

加入可选 Home 输入交接后的组合构建最初需要 94,303 字节，会升至 24 页。
把加载器错误转换改为有界字节表，并精简独立恢复界面的提示文字后，组合
请求降至 94,199 字节，重新保持 23 页。所有已知错误、保留值和整数边界均
通过实际失败加载路径检查；确认、同步及清理规则保留。这个结果只证明链接
预算改善，新的 0x30118 二进制仍须单独进行原厂系统运行验收。
