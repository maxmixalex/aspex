# C++ synchronization on Core 30121

One continuous original-OS model run completed both normal completion and early
cancellation of the C++ synchronization example, followed by Shell/Core release,
original HID restoration and normal SAVE/OFF. The two independent audits agree
on this exact run. This is functional model acceptance, not a physical-device or
performance measurement, and does not transfer to later builds automatically.

## Exact artifacts

| Artifact | Identity or allocation |
| --- | --- |
| Runtime | `0x30121`; SHA256 `5ca7abd45fa5d32f0298cd106bd08b014bb2778f8d7c9bfec96a2db7353fa1be` |
| Core allocation | 74,575 bytes; 19 ordinary 4 KiB pages |
| C++ AXF | SHA256 `1060b8da748fc59e3f794ae2d868abf0a88289aed66c2054af28238c2f0c7887` |
| Application allocation | 32,791 bytes, including its declared 16 KiB foreground stack and loader overhead |
| Worker stacks | Three separate 4 KiB stacks per invocation: two computing tasks and one periodic notifier |
| Evidence | 40 steps; 3,591 complete calls; 14,758 events; 831,030 continuous RSP records |

The source is [`sdk/examples/cpp-sync`](../../sdk/examples/cpp-sync/README.md).
The [machine-readable summary](cpp-sync-30121.json) binds these artifacts,
screenshots and both audits. Full wire records, original firmware and NAND stay
in the private recovery increment `Aspex31_CPP_Sync_CAS_Capacity_Home_20261209`;
its archive SHA256 is
`f003595894c9d32d880807d9d9e725b0d760d404efd238100554e97986c956dd`.

## Actual work and ownership

| Invocation | Observed work | Result |
| --- | --- | --- |
| Complete | Each producer published 128 independently recomputed xorshift results; the foreground consumed all 256 FIFO items | Final checksums `c69479f8` and `aa03e4b6`; completed frame |
| Cancel | Both workers entered and each produced one item; the foreground still showed 0/128 when F6 requested cancellation | Cancelled frame before normal completion; no fabricated 128/128 result |

Both invocations use actual original task identities. Every created task
returned, was deleted and was joined; the periodic notifier retired too. The
scope contained no remaining resources before the complete application image
was erased and released. Only then did the unique original display callback
run, and the launch owner return to its idle state. The final sequence unloaded
Shell, released Core, restored HID and completed original SAVE/OFF.

![Actual model LCD after both tasks completed](../media/3.1-cpp-sync/completed.png)

![Actual model LCD after early cancellation](../media/3.1-cpp-sync/cancelled.png)

These unmodified front-panel captures are static functional records. They are
not timing demonstrations. The observer also compared each selected original
G0 frame with the LCD at the same stopped boundary and found zero pixel
differences.

## Independent review and retained failure

The full audit replayed 7,182 entry/return register snapshots from the raw RSP
responses, recomputed each producer's arithmetic and verified the cleanup and
checkpoint hashes. A separate agent repeated the FIFO oracle, task ownership,
compiled display ownership, release order and final checkpoint checks. Neither
audit found a post-command guest memory/register write. Recording remained
bounded: the observer's peak pending calls were 17, with call batches of one and
event batches of five.

The preceding run remains a failure record. Its observer incorrectly demanded
zero bytes in an abandoned stack slot before display restoration. In the exact
linked Core, LTO loads the live ticket into `r6/r5`, releases the application,
checks those registers, calls the original redraw and then clears the launch
owner. It emits no dead-slot zero stores. The replacement observer binds the
exact ELF and live instruction bytes, saved registers, stack/return address,
unique callback and subsequent idle state. It retains the scope-drain and full
image erasure/release checks. No product binary changed between those runs;
the failed record was neither edited nor promoted to a healthy checkpoint.

This example's workers perform computation and synchronization. These results
do not claim general newlib reentrancy, `std::thread`, compiler TLS, worker UI or
worker filesystem access. The separate optional C-library worker profile needs
its own precise artifact and original-OS acceptance.

## 中文验收范围

准确的 19 页 Core 与 C++ 同步示例完成一次连续、40 步原厂模型运行：先正常完成两项
后台任务，再实际提前取消第二次运行，随后两次应用资源清理、Shell 恢复、Core 释放、
原厂 HID 和正常保存关机全部完成。两份独立审计均逐条核对了原始记录。

第一次前台完整消费两线程共 256 条、由独立算法复算的 FIFO 结果；第二次在前台仍为
0/128 时取消，两线程各已产生一条结果。每轮还有周期通知线程，三个原厂任务及独立
4 KiB 栈均完成退出、删除和 join。上述图片是原始模型 LCD 静态记录，不代表响应速度
或实体机通过。工作线程内 C 库、TLS 与高级 C++ 线程库也不由这项验收推定通过。

此前观察器把 LTO 后已失效的栈副本误当作活动所有权而停止；新观察器针对精确机器码
核对真实寄存器所有权，完整保留资源清理、映像擦零释放、唯一原厂显示回调与后续退出
要求。旧失败及停止介质独立保留，没有修改为通过结果。
