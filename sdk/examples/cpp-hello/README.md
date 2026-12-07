# C++ Hello

An independent `cpp17-sync-v1` AXF with ABI 1.4 requirements. It sorts a vector,
formats integers with C++17 `to_chars`, writes `cpp-hello.txt` with checked `fwrite`
in its stable app-ID private directory,
and draws a logical surface before waiting for F6 or ON/C. It requests the optional
display service when available; `AX_E_UNAVAILABLE` keeps the original periodic
refresh, and other errors clean up and return. The ABI 1.4 minimum is unchanged.
Normal return runs the local RAII destructors before the Runtime performs exit
cleanup. The example does not request the original UI repaint while its C++
objects remain alive. It supplies its own small `+` glyph without changing the
shared SDK font, and checks recoverable allocation and file errors. This reduces
the example's cost; it does not establish that Runtime cleanup ordering or
original-firmware memory pressure is safe in every case.

Build it with the commands in [the C++ profile guide](../../cpp-profile.md), copy
the resulting AXF to `/Apps`, safely eject USB and run it from Shell. The normal
C example distribution does not automatically include this optional sample.

普通文件 `cpp-hello.txt` 保存在该应用稳定 ID 的私有目录。示例展示容器、排序、
智能指针和受检查的文件操作，绘制逻辑表面后请求可选显示服务，再等待 F6／ON/C。
服务不可用时保留原厂周期刷新；其他错误清理后返回。最低 ABI 仍为 1.4。
整数用 C++17 `to_chars` 转换，文件通过受检查的 `fwrite` 写入，内容保持不变。
正常返回先完成局部 RAII 析构，再由 Runtime 执行退出清理。
加号字形仅在本示例中补充，不改变公共 SDK 字体；减小示例成本不等于修复了
Runtime 退出顺序或所有原厂内存压力问题。
完整构建步骤、
异常／RTTI／线程限制及分配失败约定见 [C++ 配置说明](../../cpp-profile.md)。
