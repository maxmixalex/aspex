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
primary thread's stack. It validates and retains that SP/LR, uses the original
status allocator and guard to own a 20 KiB arena, and switches to its separate
16 KiB descending stack. The first 4 KiB holds persistent diagnostic state.
The entry never returns to original object restoration. Failed prerequisites remain
visible diagnostic states; they never authorize deletion or stock restoration.
The core has no mutable static data, file write, journal, or application loader.
The private firmware adapter requests the working directory, display setup,
keyboard queue/timer, boot reason, and a raw read-only root inventory. Those original
services still have their own resource and hardware dependencies.

入口验证并保留原厂主线程 SP/LR，通过 status allocator 和 guard 取得 20 KiB
独立 arena；前 4 KiB 放诊断状态，后 16 KiB 为独立下降栈。初始化失败不会触发
删除或恢复原厂固件。核心没有可写静态数据、文件写入、事务日志或应用加载器。
私有适配层增加了只读原始目录项遍历；原厂服务的资源和硬件前提仍须实际验证。

The screen uses an owned 48-byte flat surface and the original pixel buffer.
It does not dereference the heap-owned G0 pointer or call the complete graphics
object constructor. The ASCII recovery font is intentionally small. The
original display request returning does not prove LCD/DMA operation. A keyboard
queue failure parks permanently; a timer failure does not start the scanner.
No diagnostic key dispatches a mutation. Ordinary F6 finishes the diagnostic:
after every synchronous directory handle is closed and the stack canary remains
intact, assembly switches back to the retained, aligned entry stack and calls
the matching raw release. This private allocator pair never increments the
public allocation count. Failed allocation output is never treated as owned;
failed close or a damaged canary retains the arena. Every outcome enters a
permanent diagnostic park, without original SAVE/OFF or manager continuation.

诊断界面使用自持的 48 字节平面绘图表面和原厂像素缓冲区，不读取堆上的 G0
对象指针，也不调用完整图形对象构造器。最小 ASCII 字体仅用于恢复界面。
显示初始化返回不代表 LCD/DMA 已通过验证。键盘队列失败时入口保持停驻，
计时器失败时不启动扫描器。普通 F6 只结束诊断：目录句柄全部成功关闭、栈保护字
完整后，汇编先切回已保留的入口栈，再按私有 allocator/raw-release 契约释放 arena。
close 失败或保护字损坏时保留 arena。所有结果最终保持诊断 park，不进入 SAVE、
原厂对象恢复或正常 OFF，因此不能称为完成卸载。

The inventory preserves each original 40-byte result, including the 16-byte
short alias, ordinal and both location words. It accepts only the exact original
directory-end status and closes each successfully acquired directory once.
Unexpected status, a non-increasing index or the diagnostic entry bound ends
inspection with an error. It calls no LongName, file open, repair-open, source
write, unlink or typed object loader. These metadata are observations: returned
EOF alone cannot distinguish the original wrapper's collapsed low-level errors,
and this target has no opened-file-handle-to-raw-slot proof.

## Reproducible checks / 可复现检查

```sh
poetry run python -m unittest tests.test_finalizer_fence tests.test_finalizer_probe tests.test_finalizer_observer -v
poetry run python -m finalizer.build --output build/fence
poetry run python -m finalizer.tests.check_arm --build-dir build/fence --out build/fence/arm-contract.json
```

The host contract exercises readiness failures and all 65,536 diagnostic key
values. The ARM boundary fixture executes the built target, including its
entry, stack handoff, owned-surface painting, close uncertainty and release from
the retained entry stack. Unmapping the arena at raw release catches later
use in the fixture. Original service returns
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

## Natural model observation / 自然模型观察

`finalizer.observe` verifies the complete candidate SB and 21 instruction
fingerprints before starting a model. The required input is the stopped NAND
from `tools.model_install`, with all three system replicas written and read back
against this exact F image. Passing a new SB to the panel alone does not prove
that its paged instructions came from that image. The input seed is copied.

```sh
python -m finalizer.observe --candidate-dir build/fence-image --inspect-only
python -m finalizer.observe --candidate-dir build/fence-image \
  --binary /path/to/qemu-system-arm --binary-receipt /path/to/build-receipt.json \
  --seed /path/to/stopped-f-installed-nand.bin --install-receipt /path/to/install/run.json \
  --library-path /path/to/model/lib --out /path/to/new-observation --execute
```

Without `--execute`, the second command only verifies inputs. The observer uses
hardware breakpoints, ordinary stepping and reads. It matches original call
returns by source-bound return PC, thread and SP. Exact metadata-read `E14` is
recorded before a normal step and rechecked on a later natural arrival; other
read errors or instruction mismatches fail the observation. Original manager
continuation is always a failing stop.

The observer retains flat original handle records and every raw directory entry
in a bounded, closed gzip journal. F6 uses ordinary QMP input; only an explicit
paused-VM rejection may be retried, under both virtual and host time bounds.
Exactly one real down/up trace is required. The proved immutable self-loop's
terminal breakpoint is retired after park so original timer/input interrupts
can finish the ordinary release interval. No arena read occurs after release.
This is diagnostic completion; source mutation, normal OFF, full uninstall and
physical-device acceptance remain false in its report.

Add `--observe-raw-directory` to observe three additional pinned original
instruction boundaries without changing the guest. The original `0x108d34`
call's actual 32-byte buffer and `r1:r0` token are associated with its enclosing
find call, exact thread and stack frame. Every selected entry must match the
raw SFN slot's index, token, attributes, size and original byte-copy alias rule.
LFN slots remain uninterpreted raw bytes. These location words are directory
position tokens, not first-cluster identifiers.

The optional mode accepts directory EOF only after the same find call reads a
successful zero slot, reaches the exact `0x3b0c14` branch with its actual Z flag,
steps naturally to `0x3b0cfe`, and returns the original EOF value. A low-level
error folded into EOF, an absent branch or a mismatched owner cannot satisfy
this check. The additional contract tests are
`python -m unittest tests.test_finalizer_raw_directory tests.test_finalizer_observer`.
This proves only the observed raw-directory association and termination. It
does not open files, resolve an ambiguous LFN, or authorize conversion.

自然观察必须绑定三副本完整读回后的停止 NAND、精确 SB、实际代码指纹以及原厂
调用的返回 PC、线程与 SP。观察器保留全部原始目录项和原厂句柄平面记录；普通 F6
必须有真实按下／松开事件，QMP 的空成功回应不能替代输入证据。失败启动也会关闭
已创建的观察器和 gzip；每次运行必须使用新的输出目录。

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
