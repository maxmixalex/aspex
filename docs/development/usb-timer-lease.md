# Original USB timer ownership / 原厂 USB 定时器所有权

The Rev19148 USB adapter must exclude an original OTG callback that has already
started. Pausing its periodic timer does not wait for that callback to return.
This page records the original instruction contract and the corresponding
adapter checks. The original scheduler, a live race and physical hardware are
not simulated by the instruction fixtures. A combined Runtime still requires
its own original-OS acceptance.

## Original lifecycle

The original `0x27788` constructor creates a 44-byte timer. Offset 8 contains
remaining ticks, offset 12 the period, and offset 32 an active-list head pointer.
Offsets 36/40 belong to the separate created-object list. The active-list pointer
can refer to a wheel slot or a temporary list on the timer worker's stack; it is
not an ownership token or a callback-retirement receipt.

The original timer worker moves an expired periodic timer to its stack list
before enabling interrupts and invoking the callback at `0x281D8`. Only after
the callback returns does it reenter its critical section, compare the saved
list marker and reinsert the timer into the wheel. The original pause operation
can remove that marker during a callback. A zero marker therefore does not
independently establish that the callback finished. Resuming such a paused timer
can also put it back in the wheel before the old callback has returned.

Original instruction checks establish a host-disconnect callback branch that
can reach an indefinite semaphore wait. The GPIO, earlier controller/power calls
and IRQ primitives in that fixture have explicit substitutes, and the scheduler
is not executed. This is a reachable instruction-level waiting path under the
declared inputs, rather than an observation of a live model race.

A separately preserved, stopped original-model task list binds priorities and
preemption thresholds of 4/4 for the timer thread, 15/15 for worker 0 and 20/20
for the foreground. These values do not make the callback nonblocking; they do
not eliminate page faults or waits in its call tree.

## Adapter behavior

The adapter validates the original wheel start/end/current pointers under its
short IRQ guard. A nonzero monitor pointer outside an aligned slot in that
verified wheel returns `BUSY` **before calling pause or changing the marker**.
This also conservatively rejects a timer still held in an expired worker list.

An already zero pointer is accepted only for an existing owned pause or for the
USB session borrowing its established quiet lease. A foreign zero cannot create
a pause receipt. A possible callback in flight during configuration, stop,
quiet release or timer restoration retains the applicable session, code, DMA,
stack and restoration obligation. The adapter does not forcibly clear the
original marker or extend a timeout to manufacture quiescence.

A new start must also discharge an earlier session's pending timer restoration
before allocating or resetting its session structure. An uncertain restoration
returns `BUSY`, preserving the old owner. An established quiet lease continues
to own the paused timer across its successive USB sessions.

The original controller initialization creates the MSC task; that task later
waits for its configuration flag before calling the platform `task_init` hook.
The original task ignores that hook's return value. A rejected configuration
therefore sets the adapter's stopping/error state as well: subsequent commands
cannot start backend I/O merely because the original task continues executing.
Likewise, the original initialized byte alone does not prove that every
controller, semaphore or task initialization operation succeeded.

## Evidence and limits

The public [USB/DMA instruction checker](../../storage/tests/check_usb_dma.py)
retains its 46 existing groups and adds seven groups for timer binding, callback
in-flight rejection, retained stop/configuration/quiet/resume ownership and
retry after an unfinished restoration. All 53 groups pass using the production
adapter and ARM completion entry. Original timer/controller/scheduler boundaries
in that checker remain explicit substitutes.

Private checks execute unchanged original firmware instructions separately:

| Contract | Cases | Established scope |
| --- | ---: | --- |
| Timer construct, activate, pause and resume | 58 | Exact 44-byte structure, rings, stack/return ABI, inactive construction and duplicate-construction damage |
| Expiry and callback in flight | 20 | Stack marker, deliberately interleaved pause/resume, post-return rearm and the specified waiting branch |
| OTG callback dependencies | 14 | Connection branches and deferred manager references with declared leaf substitutes |
| Controller/MSC task initialization | 16 | Task construction versus later platform-hook invocation, configuration wait and ignored return boundaries |

The 58-case report SHA-256 is
`27687dff45663bed9aeb9181e64a27703d7d001b9d4a24d66c76020614d5c61d`;
the 20-case report is
`8631013585d17aefef4147b4d61dd39fdc4148059e9b242fea049681c87b21c0`.
The earlier failed restoration-retry fixture is preserved separately; the
53-group checker includes the corrected public-start regression.

These checks do not establish early finalizer USB initialization. Its original
OTG timer is absent before the object-restoration fence, and its later callback
can reach objects that have not yet been restored. Creating the timer active,
moving the fence or manually changing its fields is not an accepted shortcut.
The fixed RAM capsule protocol and its missing early physical adapter remain
separate, as documented in [the finalizer channel](finalizer-capsule-channel.md).

## Combined candidate budget

The `0x30129` combined candidate requests 61,039 bytes for Core (15 pages),
55,247 bytes for the resident Shell prefix (14 pages), and 20,463 bytes for
the optional maintenance module (5 pages). These are loader requests including
their respective ownership/alignment overheads, rather than AXRT file sizes.
Shell and maintenance are not permanently resident during an ordinary app.

The maintenance module has only 17 bytes left within its fifth page. Its size
must therefore be recalculated after future changes; five pages is not a reserved
growth budget. Combining the fixed 32-slot wheel's unsigned range and alignment
check removes 24 bytes of ARM code while preserving exactly the same allowed
addresses and all lease checks. No stack, DMA buffer or failure protection is
reduced. This build still needs its original-OS archive and USB lifecycle run.

## 中文说明

原厂周期定时器暂停不等于回调已经结束。其 44 字节对象的 `+8` 是剩余 tick，
`+32` 是活动链表头指针；回调执行期间，这个指针可以指向定时器线程的栈。
原 pause 能清除此标记，却不会等待正在执行的回调。再次 resume 还可能在旧回调
尚未返回时重新入轮。因此，仅看非零、暂停返回成功或暂停后的零值都不足以交接 USB。

适配器先在短 IRQ 临界区核对固定 wheel 配置、当前槽和指针对齐。遇到非 wheel
的非零指针，先返回忙，并保留原标记和代码、DMA、栈等所有权。原本为零的指针
只有在已有暂停所有权或合法 quiet 借用关系下才可接受。配置被拒绝时同时禁止后续
后端 I/O，因为原厂 MSC 线程会忽略 `task_init` 的返回值。

新会话不能通过清零结构遗忘旧会话的恢复义务。若上次启动失败后定时器尚未恢复，
必须先恢复，或继续返回忙；quiet 所有者跨多次传输保留的暂停则保持原有生命周期。

生产适配器的 53 组 ARM 合约与原厂指令专项记录分别保留。专项可以证明指令语义、
给定状态下的等待路径和错误交错结果，不能宣称已观察到原厂模型竞争或通过实体机验收。
早期恢复入口的 USB 初始化、最终组合候选的完整运行及纯原厂恢复仍须分别完成。

`0x30129` 的实际加载请求为 Core 61,039 字节（15 页）、Shell 驻留部分 55,247 字节
（14 页）、按需维护模块 20,463 字节（5 页）。维护模块距下一页仅剩 17 字节，后续改动
必须重算页数。槽范围与对齐的等价合并减少了 24 字节 ARM 代码，没有压低栈、DMA 或
可靠性保护；普通应用运行时也不会永久保留 Shell 和维护模块。
