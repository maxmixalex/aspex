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

The optimized example has [separate original-OS evidence](../../../docs/acceptance/cpp-30106.md):
AXF SHA-256 `1ef5c0cb614a5f0c394f2d3e2930b94ac582c1f620dffd4975551e2cc392f5dc`,
17,172 file bytes and a 33,847-byte (9-page) initial loader request. On the exact
Runtime `0x30106 / c0e42652…`, two consecutive launches in a fresh process showed
the real LCD and returned through local destructors, scope cleanup and image
unload. The private file is exactly `C++17: 1 2 5 7 9` plus LF (17 bytes).
Working allocations are additional to the initial request. This bounded result
does not repair the retained 17-page pressure failure or establish physical-device
acceptance; compare rebuilt artifact bytes before citing the record.

普通文件 `cpp-hello.txt` 保存在该应用稳定 ID 的私有目录。示例展示容器、排序、
智能指针和受检查的文件操作，绘制逻辑表面后请求可选显示服务，再等待 F6／ON/C。
服务不可用时保留原厂周期刷新；其他错误清理后返回。最低 ABI 仍为 1.4。
整数用 C++17 `to_chars` 转换，文件通过受检查的 `fwrite` 写入，内容保持不变。
正常返回先完成局部 RAII 析构，再由 Runtime 执行退出清理。
加号字形仅在本示例中补充，不改变公共 SDK 字体；减小示例成本不等于修复了
Runtime 退出顺序或所有原厂内存压力问题。
完整构建步骤、
异常／RTTI／线程限制及分配失败约定见 [C++ 配置说明](../../cpp-profile.md)。

上面精确哈希的优化示例为 17,172 字节，初始加载申请 33,847 字节（9 页），工作分配另计。
[独立原厂记录](../../../docs/acceptance/cpp-30106.md) 使用精确 `0x30106 / c0e42652…`
Runtime，在新进程连续启动两次，核对真实 LCD、局部析构、scope 清理及映像卸载。
私有文件恰为 `C++17: 1 2 5 7 9` 加 LF，共 17 字节。该结果不等于修复已保留的
17 页压力失败，也不代表实体机通过；引用前应比对重新构建的产物字节。
