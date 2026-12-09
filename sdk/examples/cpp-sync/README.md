# C++ background tasks / C++ 后台任务

This independent C++17 AXF uses `aspex_sync.hpp` and the original ID6 task
service. Two computation workers send typed progress records through a bounded
FIFO. A semaphore starts them, event bits request display updates, and one
explicitly owned timer worker posts periodic notifications. F6 cancels while
the foreground continues to handle keys and the shared UI Kit.

```sh
python toolchain/install.py --download
python toolchain/install_cpp.py --download
export PATH="$PWD/toolchain/sysroot/usr/bin:$PATH"
python apps/build.py --manifest sdk/examples/cpp-sync/manifest.json \
  --out build/cpp-sync --dist dist/cpp-sync
```

Copy `cpp-sync-3.1.0.axf` to `/Apps` using normal Shell USB mode. The Runtime
must provide the optional ID6 original task service and the UI services selected
by the application. The program reports an unavailable service normally when
the provider is absent. It has the same 16 KiB foreground stack and three
explicit 4 KiB worker stacks as the corresponding C example; C++ does not
create another scheduler or permanent background task.

The C++ classes are **borrowed views**. Their referenced synchronization state
and queue storage belong to the invocation-owned `calculation` block, allocated
and constructed on the foreground before workers start. Temporary views can
come and go without destroying native resources. `queue<Item>` accepts only
trivially copyable items, derives its capacity from the actual backing array,
and rejects a view whose item size differs from the initialized queue.

Teardown closes the objects, joins every task and destroys every mutex before
destroying or freeing the argument block. A failed or BUSY teardown preserves
that block, code and native owners for the Runtime exit barrier. A failed timer
start can retain a hidden native task, so the example never reuses or discards
its destination after that failure. No destructor silently turns BUSY into
successful cleanup.

Worker callbacks use integer computation, the provided buffers and ID6
synchronization only. C/C++ allocation, stdio, files, lazy static initialization,
compiler TLS and `std::thread` are outside this worker contract. Foreground
placement construction does not allocate another heap block. See
[the C++ profile](../../cpp-profile.md) and [synchronization](../../synchronization.md).

The repository's `python -m unittest tests.test_cpp_sync -v` runs the actual C++
application against the same concurrent adapter as the C example. It covers
completion, cancellation, all eight acquisition failures, display failure,
timer contention, BUSY join and a retained failed create, under ASan/UBSan and
ThreadSanitizer where available. The optional C++ CI also builds the real ARM
AXF, checks its linked dependencies, analyzes its target source and reproduces
identical bytes from the extracted standalone SDK. These host/build gates do
not by themselves establish original-OS or physical-device acceptance.

## 中文

这是使用 `aspex_sync.hpp` 的独立 C++17 应用。两个原厂计算任务通过类型化 FIFO
汇报进度；信号量控制开始，事件位通知前台，显式创建的 timer 任务定期请求刷新。
前台持续响应按键并使用统一 UI Kit，F6 可取消。构建后通过 Shell USB 复制到
`/Apps`；Runtime 需要可选 ID6 任务服务。前台栈仍为 16 KiB，三个独立任务各请求
4 KiB 栈，没有新的调度器。

C++ 类只借用已有 C 状态，不持有或自动销毁原厂资源。同步状态、队列数组和参数
都放在前台分配的同一作用域块中，任务运行时地址保持不变。类型化队列只接受可
平凡复制的元素，从实际数组推导容量，并拒绝与原队列元素大小不同的类型视图。

正常退出先关闭对象、join 全部任务、销毁互斥锁，再析构并释放参数。BUSY 或其他
清理失败保留整块参数和代码，交由 Runtime 的退出屏障完成；隐藏任务尚未退休时
不会重新启动 timer 或释放事件目标。临时 C++ 视图的析构不会假装完成清理。

后台仅使用整数、已有缓冲区和 ID6 同步；newlib、malloc/new、stdio、文件、延迟
静态初始化、编译器 TLS 及 `std::thread` 仍不在后台契约内。主机并发故障验证、
ARM 构建和独立 SDK 字节复现都有单独门禁，原厂完整运行及实体机结果须另行核对。
