# Optional synchronous C++17 profile

`cpp17-sync-v1` builds independent ARM AXFs with a deliberately limited C++17
runtime. It is an application-side option: the resident Runtime gains no C++
library, scheduler or permanent heap. Ordinary C manifests need no C++ packages.

## Build the standalone example

Install the existing pinned ARM GCC/newlib toolchain first, then the separate
C++ input set:

```sh
poetry run python toolchain/install.py --download
poetry run python toolchain/install_cpp.py --download
export PATH="$PWD/toolchain/sysroot/usr/bin:$PATH"
poetry run python apps/build.py --manifest sdk/examples/cpp-hello/manifest.json \
  --out build/cpp-hello --dist dist/cpp-hello
```

The manifest must include `standard_c: true`, `cxx_profile: "cpp17-sync-v1"`, and
an explicit `.cpp`, `.cc`, `.cxx` or `.C` source. Mixed C and C++ sources compile
in their own language. The C entry remains `axf_app_entry`; the C++ `main()` is
called by the existing newlib adapter. The example declares the unchanged ABI
1.4 prefix and works independently of optional ABI 1.8 text/graphics providers.

The installer verifies full package hashes and extracts only the pinned headers
and default ARM/soft multilib archives into `.cache/cpp-sysroot`. The archived
package download is large because upstream bundles all multilib variants; other
variants are neither extracted nor accepted. `--packages` and `--destination`
allow an existing verified cache; the builder accepts `--cpp-dir` for that path.
It rechecks the selected file inventory, each file digest, compiler/cc1plus,
libgcc, libc, exact GCC 14.2.1 version and default multilib before using C++.

## Supported and excluded behavior

| Feature | Current contract |
|---|---|
| Automatic RAII, `unique_ptr`, arrays, vector and algorithms | Exercised in the packaged ARM example/contract; normal scope exit and `main` return run automatic destructors. |
| `new` / `delete`, arrays and aligned forms | Allocate through the existing invocation-owned C allocator. Zero-byte requests allocate at least one byte; successful simultaneous allocations remain distinct. |
| `new (std::nothrow)` | Returns null on failure; explicit error handling can leave the scope normally and run RAII cleanup. |
| Ordinary `new` failure | Terminal application exit value **125**; it does not throw `std::bad_alloc` or unwind C++ frames. |
| Library contract failure routed through `abort` | Terminal exit value **134**; not a process signal or operating-system shutdown. |
| Exceptions and RTTI | Disabled by compiler flags; forbidden runtime dependencies reject the linked image. |
| Compiler TLS and standard-library threads | Unavailable. TLS sections reject each input object before section GC; thread/atomic runtime helpers reject the surviving linked image. Explicit original ID6 computation callbacks use the separate SDK contract below. |
| Static initialization guards | Thread-safe guards are disabled. Complete lazy initialization on the foreground before starting an original computation worker. |
| Background work, POSIX processes and arbitrary standard-library facilities | Not supplied or implied by the C++17 language mode. Validate a library's actual target dependencies. |

Terminal paths use the target C adapter's `setjmp`/`longjmp` escape. That is a
platform-specific terminal mechanism, not portable C++ exception semantics or
a destructor-unwinding guarantee. Automatic/global destructors and user cleanup
callbacks must not be relied on after that escape. The C adapter still flushes
streams and closes descriptors; the Runtime then reclaims invocation-owned
memory. Prefer `nothrow` and explicit returns where recovery or RAII cleanup is
required. Do not move borrowed pointers or objects beyond the invocation.

## Explicit original-OS computation workers

[`aspex_sync.hpp`](include/aspex_sync.hpp) provides borrowed C++ views for the
existing semaphore, typed queue, event and timer objects. The independent
[C++ background tasks example](examples/cpp-sync/README.md) uses two original
ID6 workers and one explicitly owned periodic notifier. Its workers use only
integer operations, existing buffers and permitted synchronization calls;
the C/C++ library remains a synchronous foreground service. This adds no
standard-library threading runtime or resident Core code.

The views do not allocate or destroy native resources. The application retains
their backing state until every worker has joined and explicit destruction
succeeds. BUSY or failed cleanup retains its argument block and AXF. A typed
queue accepts trivially copyable elements, derives capacity from its real array
and rejects a view with the wrong element size. Worker `malloc/new`, newlib,
stdio, files, compiler TLS and lazy local-static construction are not enabled
by including the header. The C++ build receipt keeps `threads: false` for the
standard runtime and separately records the explicit ID6 callback contract.

The profile uses the pinned nano libstdc++/libsupc++ archives with
`-fno-exceptions -fno-rtti -fno-threadsafe-statics -fno-use-cxa-atexit`.
This is not a complete hosted C++ implementation. The ELF audit permits only the
existing C adapter's exact ARM EHABI failure stub, not a real unwinder. Normal
AXF architecture, relocation, section and import checks remain in force.

## Validation

In the **full repository**, install the development dependencies (`poetry sync`)
and both pinned input sets, then run the independent C++ gate:

```sh
poetry run python tools/check_cpp_profile.py --out build/cpp-profile
```

The output directory must be new. This gate checks formatting, lint, strict Python
types, target Clang analysis and the packaged ARM cases below. It also creates and
extracts the actual SDK ZIP allowlist, builds the C++ sample with isolated Python
imports, compares its bytes, and builds ordinary C apps with no C++ input directory.
It records commands, source identity and exact output hashes. The dedicated
`cpp-profile.yml` CI workflow runs it for relevant source changes and manual
dispatch; the existing Python, C/ARM and desktop jobs remain independent.

The following contract commands also require the full repository. The standalone
SDK contains the example and its build inputs; it does not include this repository
quality runner, synthetic C++ contract or its fixture dependencies.
The explicit contract is built separately from the normal app set:

```sh
poetry run python apps/build.py --manifest sdk/tests/cpp-contract.json \
  --out build/cpp-contract --dist dist/cpp-contract
poetry run python sdk/tests/check_cpp_profile.py \
  --sample dist/cpp-hello/cpp-hello-0.1.0.axf \
  --contract dist/cpp-contract/cpp-contract.axf --out build/cpp-arm-contract.json
```

It executes packaged ARM AXFs with an explicit ABI 1.4 synthetic API. Additional
API 1.8 sample cases cover optional display service success, unavailability and
error cleanup without raising the sample's minimum ABI. The sample
must sort and save the exact result, compose its logical pixels before waiting,
and restore the original UI only on exit. `managed_redraw` is that restoration
operation, not a framebuffer flush. Optional presentation unavailability retains
the original periodic refresh; other errors clean up and return normally. The
fixture makes no LCD publication claim. The
contract checks zero-size/aligned allocation, containers, RAII file output,
recoverable allocation refusal and terminal OOM. The terminal case proves that
the automatic destructor did **not** run, while the descriptor closed and scope
cleanup reclaimed retained memory. Register and stack restoration are checked.
These are ARM instruction tests, not original-OS sessions or LCD/device evidence.
The standalone SDK includes all C++ build sources, `.hpp` headers and installer
metadata; pinned compiler/library archives remain separate downloads.

The optimized sample also has a separate
[original-OS model record on Runtime 0x30106](../docs/acceptance/cpp-30106.md):
the exact 17,172-byte AXF requires a 33,847-byte (9-page) initial allocation and
completed two launches, checked 17-byte output, local RAII and resource/image
cleanup. This does not cover the retained 17-page pressure failure or physical
hardware. Rebuilt bytes must be compared to that record before reusing its scope.

## 中文

`cpp17-sync-v1` 是显式选择的同步 C++17 应用配置，不向常驻 Runtime 加入 C++ 库、
线程或永久堆。清单必须同时声明 `standard_c: true`、配置名和 C++ 源文件。
普通 C 构建不需要下载 C++ 包。安装器和构建器核对包、选定文件、编译器及默认
ARM/soft-float 多库的哈希；不会使用其他目标架构的库。
在**完整仓库**安装开发依赖（`poetry sync`）后，可运行
`poetry run python tools/check_cpp_profile.py --out build/cpp-profile`。
独立 CI 门禁检查源码质量、实际 ARM 指令执行、SDK 解压后的隔离构建和普通 C 的
依赖独立性；结果与源码身份记录在新建输出目录中。
上述质量 runner、合成 C++ contract 及其 fixture 依赖不在独立 SDK 内；解压包提供
示例、完整构建源与依赖锁，使用本页开头命令即可构建。

已验证范围包含自动对象 RAII、智能指针、数组、vector、排序，以及普通／数组／
对齐分配和释放。零长度分配至少请求一个字节。`nothrow` 失败返回空指针，应用
可以显式返回并正常析构；普通 `new` 失败则以 **125** 终止当前应用，库契约失败
的 `abort` 路径返回 **134**。终止逃逸采用目标 C 适配器的 `setjmp/longjmp`，
不是可移植的 C++ 异常展开，不能依赖此时执行自动对象、全局析构或用户清理。
C 适配器仍刷新流并关闭描述符，随后由 Runtime 回收调用作用域内的内存。

异常、RTTI、编译器 TLS、标准库线程和线程安全静态初始化均不提供；对象和链接映像
审计会拒绝相关不支持的依赖。可选 [`aspex_sync.hpp`](include/aspex_sync.hpp) 为原厂
ID6 计算回调提供信号量、类型化队列、事件和 timer 的借用视图；独立
[C++ 后台任务示例](examples/cpp-sync/README.md) 展示完整取消、join 与资源保留。
后台仍限整数、已有缓冲和 ID6 同步，不能因此使用 newlib、malloc/new、stdio 或
懒初始化静态对象。视图不自动释放原厂资源，BUSY 时必须保留底层状态和代码。
C++17 模式不代表完整宿主 C++ 标准库。独立 ARM 夹具验证了
正常 RAII、可恢复失败、终止失败、文件关闭、内存归属、逻辑绘图及退出时恢复原厂界面；`managed_redraw` 不是显示提交，
但不替代原厂系统会话、真实 LCD 或实体机验收。独立 SDK 带齐构建源码、`.hpp`
及依赖锁，工具链和库归档仍单独获取。

精确 17,172 字节、初始加载申请 33,847 字节（9 页）的优化示例另有
[Runtime 0x30106 原厂模型验收](../docs/acceptance/cpp-30106.md)：两次启动、17 字节
文件、局部 RAII 和资源／映像清理均有独立记录。它不覆盖保留的 17 页压力失败或实体机，
重新构建后应先比对精确产物再引用该证据。
