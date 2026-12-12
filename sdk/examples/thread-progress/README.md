# Background calculation / 后台计算

This optional example requires the experimental thread service. Two original
scheduler workers compute deterministic integer checksums while the foreground
displays their progress using the optional UI kit. F6 or ON/C requests
cooperative cancellation. The completion screen appears only after both joins
have consumed their retired original tasks and the mutex and argument owner
have been released.

Workers use only integer arithmetic and the thread table's stop, sleep and
mutex operations. Allocation, drawing, key input and UI-kit calls remain on
the foreground thread. This example does not claim worker newlib reentrancy.
The progress count represents completed chunks, not calibrated performance.

本示例需要实验线程服务。两个原厂调度任务进行整数运算，前台显示各自进度。
F6 或 ON/C 请求协作取消；两个任务完成 join 并释放互斥锁及参数内存后，
才显示完成页面。后台只调用线程表中的停止查询、休眠和互斥锁操作，
分配内存、绘图和键盘操作均在前台进行。进度表示已完成的工作块，不表示计时。

Original-OS execution and physical-device acceptance must be recorded against
the exact Runtime and AXF build before this example is advertised as supported.
