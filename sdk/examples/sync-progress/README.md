# Background tasks / 后台任务

This separate example keeps `thread-progress` available as a smaller comparison.
Two original computation workers calculate the same 128 deterministic chunks
and final checksums. A counting semaphore releases them after setup; a four-item
FIFO carries each progress record to the foreground. Data-ready and periodic
refresh notifications use event bits. A third original worker supplies the
periodic event, with an explicit 4096-byte stack and start/stop/join lifecycle.
If an event post exhausts its short contention budget, the foreground first
joins that returned notifier, then restarts it at most eight times. The FIFO
retains every progress record; a coalesced refresh hint is not the data owner.

Only the foreground allocates, presents completed frames and reads keys. F6 or
ON/C closes the queue and startup gate, requests timer stop, and joins all three
tasks before destroying any mutex or releasing the shared argument. Provider
errors and finite join failures retain the owner for Core's existing return
barrier. The completion/cancellation page is shown only after cleanup succeeds.

Events intentionally coalesce. The timer is a delayed periodic notification,
not elapsed-time measurement; neither the progress counts nor host run duration
are device performance figures. The extra task has a real stack/control cost.
The public ARM ownership fixture compares all requested allocations against
`thread-progress`, including application data, Runtime descriptors, native
control blocks and stacks. Original allocator metadata and available device
RAM require a separate original-OS acceptance run.

With the pinned ARM GCC 14.2.1 profile, the public ownership fixture and AXF
builder give the following requested-byte comparison. The last row adds the
AXF loader's declared memory plus its 31-byte alignment allowance to the
fixture's dynamic peak; it is not whole-device RAM usage.

| Requested ownership | `thread-progress` | `sync-progress` |
|---|---:|---:|
| Shared application data | 48 B | 184 B |
| Tasks / mutexes | 2 / 1 | 3 / 4 |
| Dynamic peak, including Runtime/native task controls and stacks | 8,737 B | 13,377 B |
| AXF image + BSS + main stack | 29,304 B | 32,736 B |
| Total known application request peak | 38,072 B | 46,144 B |

The dynamic increase is 4,640 bytes: one task request (4,303), three mutex
requests (201), and larger application state (136). All 12 allocation-failure
positions across the two examples release their owned allocations. A separate
BUSY-return case keeps the new example's argument owner and three tasks until
the real Runtime cleanup barrier has stopped and joined them. These checks use
synthetic native callbacks, not original scheduler execution.

```sh
python apps/build.py --manifest sdk/examples/sync-progress/manifest.json \
  --out build/sync-progress --dist dist/sync-progress
```

本独立示例保留原有 `thread-progress` 作为较小基线。两个原厂任务计算各自的
128 个工作块；启动信号量统一放行，四项 FIFO 把每条进度交给前台，事件位合并
数据与刷新通知。第三个任务显式占用 4096 字节栈，只发送周期事件。

F6 或 ON/C 关闭等待对象并请求 timer 停止，全部三个任务完成 join 后才销毁锁、
释放参数和显示完成／取消页面。失败时保留所有权，交由既有 Core 返回屏障处理。
后台不分配内存、不调用文件或界面。周期通知存在调度延迟，不能当作精密计时；
宿主测试时长也不表示设备速度。实际 LCD 与原厂内存接受度需按候选组合另行记录。

上述固定工具链测得动态申请峰值从 8,737 增至 13,377 字节，增加 4,640 字节；
连同 AXF 映像、BSS、前台栈及装载对齐余量，已知应用申请峰值从 38,072 增至
46,144 字节。该数字不包括原厂分配器内部元数据，也不代表整机 RAM 占用。
