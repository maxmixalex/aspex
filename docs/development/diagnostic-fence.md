# Immutable diagnostic fence / 不可变诊断入口

This is an isolated maintenance target for the pre-deserialization boundary of
the exact Rev 19148 firmware. It is **not a complete uninstaller or a user
recovery release**. Normal platform builds and installation packages continue
to use the existing Bootstrap and Runtime. The diagnostic image has neither.

这是针对精确 Rev 19148 固件、在原厂对象反序列化之前运行的独立维护目标。
它**尚不是完整卸载器或面向用户的恢复发行版**。正常平台及安装包继续使用
既有 Bootstrap 和 Runtime；诊断映像不包含这两个组件。

## Boundary / 边界

The entry receives the original filesystem initialization status and the
primary thread's stack. It aligns that stack, records the incoming SP/LR, and
never returns to original object restoration. Failed prerequisites remain
visible diagnostic states; they never authorize deletion or stock restoration.
The core has no mutable static data, heap allocation, file write, journal, or
application loader. The private firmware adapter may request the working
directory, display setup, keyboard queue/timer, and boot reason. Those original
services still have their own resource and hardware dependencies.

入口接收原厂文件系统初始化结果及主线程栈，完成栈对齐并记录原始 SP/LR，
随后保持在诊断流程中。初始化失败不会触发删除或恢复原厂固件。核心没有可写
静态数据、堆分配、文件写入、事务日志或应用加载器。私有固件适配层仅请求工作
目录、显示初始化、键盘队列及计时器和启动原因；这些原厂服务仍有自己的资源与
硬件依赖。

The screen uses an owned 48-byte flat surface and the original pixel buffer.
It does not dereference the heap-owned G0 pointer or call the complete graphics
object constructor. The ASCII recovery font is intentionally small. The
original display request returning does not prove LCD/DMA operation. A keyboard
queue failure parks permanently; a timer failure does not start the scanner.
No diagnostic key dispatches a maintenance action.

诊断界面使用自持的 48 字节平面绘图表面和原厂像素缓冲区，不读取堆上的 G0
对象指针，也不调用完整图形对象构造器。最小 ASCII 字体仅用于恢复界面。
显示初始化返回不代表 LCD/DMA 已通过验证。键盘队列失败时入口保持停驻，
计时器失败时不启动扫描器；任何诊断按键都不会执行维护操作。

## Reproducible checks / 可复现检查

```sh
poetry run python -m unittest tests.test_finalizer_fence -v
poetry run python -m finalizer.build --output build/fence
poetry run python -m finalizer.tests.check_arm --build-dir build/fence --out build/fence/arm-contract.json
```

The host contract exercises readiness failures and all 65,536 diagnostic key
values. The ARM boundary fixture executes the built target, including its
entry, stack alignment and owned-surface painting. Original service returns
are fixtures; the G0-pointer page is unmapped. These are component and ARM
boundary tests, not original-OS or physical-device acceptance. The normal C
quality task builds this target and includes every C source in Clang analysis.

主机契约测试覆盖初始化失败和全部 65,536 个诊断按键值。ARM 边界测试执行
实际构建的入口、栈对齐及自持绘图表面，并刻意不映射 G0 指针所在内存页。
原厂服务返回值由测试夹具提供，因此这些测试属于组件及 ARM 边界验证，不是
原厂系统运行或实机验收。既有 C 质量任务会构建此目标并分析其全部 C 源文件。

`finalizer.image` additionally requires the owner's exact original firmware
and a matching source/build receipt. It preserves the original file size,
resource section, pager bounds, encrypted-host alignment bytes, and boot-command
destinations and sizes. Its explicit
patch set comprises the early fence and the two existing media corrections.
It cannot install an image. Original firmware and generated images are private
inputs and outputs and must not be committed to the public repository.

`finalizer.image` 还要求用户持有的精确原厂固件及匹配的源码、构建记录。
它保留原始文件大小、资源节、分页边界、加密主机节的对齐字节，以及启动命令的
目标地址和大小，仅允许提前进入诊断
流程的补丁和两个既有介质修正。该工具不能安装映像。原厂固件及生成映像属于
私有输入、输出，不得提交到公开仓库。

## Remaining gates / 尚待完成

Original-OS startup and independent cold boot, display and keyboard behavior,
pre-existing writers and callbacks, backup transport, complete filesystem
attributes, durable redo/apply, interrupted replica updates, external terminal
receipts, and physical Rev 19148/17818 recovery remain separate gates. See
[the uninstall transaction design](uninstall-transaction-v2.md). An offline
image, a diagnostic screen, or a successful component test grants none of the
later destructive transitions.

原厂系统启动及独立冷启动、显示和键盘行为、既有写入任务及回调、备份传输、
完整文件属性、持久化重做与应用、中断后的固件副本更新、外部终态凭据，以及
Rev 19148/17818 实机恢复均须分别验收。参见[卸载事务设计](uninstall-transaction-v2.md)。
离线映像、诊断画面或组件测试通过，均不能授权后续的数据删除及原厂恢复步骤。
