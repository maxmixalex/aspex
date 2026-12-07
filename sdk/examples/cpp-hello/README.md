# C++ Hello

An independent `cpp17-sync-v1` AXF with ABI 1.4 requirements. It sorts a vector,
formats the result, writes `cpp-hello.txt` in its stable app-ID private directory,
and draws a logical surface before waiting for F6 or ON/C. It requests the optional
display service when available; `AX_E_UNAVAILABLE` keeps the original periodic
refresh, and other errors clean up and return. The ABI 1.4 minimum is unchanged.
The existing managed
redraw call restores the original UI only when exiting; it is not a display
publication operation. It uses scoped
ownership and checks recoverable allocation and file errors.

Build it with the commands in [the C++ profile guide](../../cpp-profile.md), copy
the resulting AXF to `/Apps`, safely eject USB and run it from Shell. The normal
C example distribution does not automatically include this optional sample.

普通文件 `cpp-hello.txt` 保存在该应用稳定 ID 的私有目录。示例展示容器、排序、
智能指针和受检查的文件操作，绘制逻辑表面后请求可选显示服务，再等待 F6／ON/C。
服务不可用时保留原厂周期刷新；其他错误清理后返回。最低 ABI 仍为 1.4。
退出时才调用原厂界面恢复；该调用不是屏幕提交。
完整构建步骤、
异常／RTTI／线程限制及分配失败约定见 [C++ 配置说明](../../cpp-profile.md)。
