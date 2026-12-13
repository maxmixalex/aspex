# Application synchronization / 应用同步

Select `"sdk_libraries": ["sync"]` to link `libaspex_sync.a`, and include
`ax_sync.h`. This optional C library uses the existing ID6 task, recursive mutex
and sleep service. It installs no scheduler, interrupt handler, resident
registry or background task at initialization. The public `ax_sync_init`
validates the service descriptor, table extent and every required callback.
Missing or malformed providers fail without changing its output.

C++17 clients can include `aspex_sync.hpp` for borrowed semaphore, typed queue,
event and timer views. Their backing objects and lifecycle are exactly the C
contract below; a temporary view's destructor does not release any native
resource. See the [C++ example](examples/cpp-sync/README.md) for cancellation,
join and retained ownership with the synchronous C++ library profile.

All library objects and queue storage belong to the caller. On 32-bit ARM,
`ax_sync` is 8 bytes, a semaphore 20, a queue 32, event bits 16, and a timer 36.
Each semaphore, queue or event object owns one native mutex; a timer owns its
own control event mutex. The library does not allocate payload storage. Native
mutex and task descriptors use the Runtime's existing scoped allocator, and
starting a timer explicitly requests its native task and independent stack.
Linking the library alone creates neither task nor resident allocation.

## Ownership and operations

1. On the foreground, obtain `ax_sync`, allocate all application storage, and
   initialize every synchronization object before creating **any** worker.
2. Start computation workers and any explicitly requested timer. Objects,
   buffers and library code stay at their original addresses until every worker
   using the invocation has joined. Do not copy or reinitialize live objects.
3. Request cancellation with `*_close` or `ax_sync_timer_stop`. Retry BUSY within
   the caller's own finite policy. Runtime stop is also checked by every wait.
4. Join every task. A BUSY or failed join leaves its handle, arguments and code
   owned. Only a successful join consumes the public task handle.
5. Destroy objects on the foreground, then release application storage. ID6
   refuses mutex destruction while **any** task handle in the scope remains,
   even if that task no longer uses this particular object.

| Object | Operations | Boundary behavior |
|---|---|---|
| Counting semaphore | Give/take a positive amount | Taking waits for enough permits; giving beyond the configured limit returns RANGE without changing the count |
| Fixed-item FIFO | Put/get one complete item | Full/empty waits; checked capacity multiplication; caller's item buffers must be disjoint from queue storage |
| Event bits | Set, clear, wait for any/all, optionally consume | Consume clears the matching bits atomically; repeated sets coalesce and do not count occurrences |
| Periodic notifier | Init, start, stop, join, destroy | One explicitly created original task sets destination event bits; no arbitrary user callback |

Close is idempotent. After close, all normal operations return CANCELLED;
queued data is not drained. Timeout and cancellation preserve output buffers
and payload state. Provider failures are returned. An unlock failure can occur
after a state change has committed, so callers must not blindly repeat a
non-idempotent operation after such an error. A failed destroy retains its
handle for retry or normal invocation cleanup.

The API exposes no worker allocator, file, UI or C-library facade. Worker paths
use only integer operations, bounded byte copying and the existing ID6
stop/sleep/mutex calls. This does not provide `pthread`, C++ `std::thread`,
thread-local newlib `_reent`, worker `malloc`/`new`, stdio or background callbacks
after application return.

## Finite waiting and notifications

Every `wait_ticks` is a **cumulative requested sleep budget in original
scheduler ticks**. Zero performs one nonblocking attempt; UINT32_MAX is
rejected. Mutex acquisition uses a nonblocking try. A failed lock or unmet
condition sleeps one tick and spends the same remaining budget. Switching from
mutex contention to an empty queue never resets it. There is no busy spin.

The verified ID6 table has no worker-readable monotonic clock or wake primitive.
Consequently the budget is not an absolute deadline, calibrated milliseconds
or an upper bound on elapsed wall time under preemption. Close and stop are
observed after the current one-tick sleep returns and the next lock succeeds.
No fairness among competing waiters is promised.

A timer's first delay is positive; period zero selects a one-shot notification.
For a periodic timer, the next delay begins **after** posting the event. There
is no phase locking, missed-period catch-up or precision-time claim. Event sets
coalesce: ten unconsumed notifications can remain one set bit. Use a queue or
semaphore when the number of occurrences must be retained.

Posting to the destination has a one-tick retry budget. A closed destination or
provider error ends the timer, and sustained contention returns BUSY as its
worker result; `join` exposes the failure. A stop request can race with an
already in-flight post. Only successful join proves no further notification is
possible. The destination must remain alive until that point.

The existing native create operation can fail while retaining an internal task
whose public handle was never returned. Therefore a failed timer start marks
the timer as retained: do not restart it or release its destination. Successful
destroy proves all native tasks are gone; only then may it be reinitialized.
If destroy remains BUSY, keep the argument owner until invocation cleanup.

## Build and checks

```sh
python -m sdk.build_libraries --library sync --out build/sync
python apps/build.py --manifest sdk/examples/sync-progress/manifest.json \
  --out build/sync-progress --dist dist/sync-progress
```

The standalone source kit includes the host fixtures. With a POSIX C compiler:

```sh
cc -std=c11 -O1 -g -pthread -fsanitize=address,undefined -fno-omit-frame-pointer \
  -Isdk/include -Iservices/include sdk/src/ax_sync.c sdk/tests/sync_test.c \
  -o sync-test
./sync-test
```

Use `-fsanitize=thread` in a separate build for the race detector. The complete
repository also maintains `python -m unittest tests.test_sdk_sync
tests.test_sdk_sync_arm -v`. The ARM fixture executes the actual application,
scoped allocator and ID6 ownership code with synthetic task boundaries. It
measures requested bytes and every allocation-failure unwind, and retains
arguments across a BUSY return. It does not load original firmware or emulate
the original scheduler. Actual display, original allocator overhead and device
free-memory acceptance belong to a separately identified Runtime/AXF run.

## 中文

在清单中选择 `sync`，包含 `ax_sync.h`，即可使用调用者持有的信号量、固定项
FIFO、事件位和周期通知任务。初始化不启动后台任务；每个对象使用一个原厂
互斥锁，timer 使用独立控制锁。ARM 对象大小依次为上下文 8 字节、信号量 20、
队列 32、事件 16、timer 36；队列缓冲由调用者提供。启动 timer 才申请原厂任务
及其独立栈。库本身不分配堆，也不增加 Runtime 常驻成本。

C++17 可包含 `aspex_sync.hpp` 使用借用视图和类型化队列，参见
[C++ 后台任务示例](examples/cpp-sync/README.md)。临时视图析构不销毁原厂对象；
底层状态仍遵循同一 C 生命周期，全部任务退休并显式销毁成功后才能释放。

前台先初始化全部对象，再创建 worker。关闭会取消等待，队列不自动排空；
全部 worker 成功 join 后才能销毁锁和释放缓冲。BUSY、创建失败或清理失败不代表
所有权已释放，仍须保留参数与代码。timer 创建失败后必须先成功销毁并重新初始化，
才能重试，避免复用仍可能由原厂内部任务引用的参数。

等待值是累计请求的原厂 sleep tick 预算，不是毫秒或绝对截止时刻。所有锁只尝试
非阻塞获取；失败后休眠一个 tick，互斥竞争与条件重试共用同一剩余预算。关闭和
停止在下一次休眠返回并取得锁后被观察，没有忙自旋或立即唤醒保证。

timer 只向事件位投递通知，没有任意用户回调。周期从上一次投递结束后开始，
受调度延迟影响，不补发错过的周期。重复事件会合并；需要保留次数时使用队列或
信号量。目标关闭、服务错误或投递竞争耗尽预算会结束 timer，join 返回其结果。
成功 join 才能确认不会再投递通知。

后台权限保持不变：只允许整数计算、用户缓冲区和 ID6 停止／休眠／互斥操作，
不提供后台 newlib、malloc/new、文件或 UI。宿主竞争与 ARM 分配夹具都是独立
测试；原厂 LCD、内存余量及完整实际运行须按具体组合另行验收。
