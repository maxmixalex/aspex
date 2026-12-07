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
| TLS and threads | Unavailable. TLS sections reject each input object before section GC; thread/atomic runtime helpers reject the surviving linked image. |
| Static initialization guards | Thread-safe guards are disabled. This is one synchronous foreground invocation, not a concurrent C++ runtime. |
| Background work, POSIX processes and arbitrary standard-library facilities | Not supplied or implied by the C++17 language mode. Validate a library's actual target dependencies. |

Terminal paths use the target C adapter's `setjmp`/`longjmp` escape. That is a
platform-specific terminal mechanism, not portable C++ exception semantics or
a destructor-unwinding guarantee. Automatic/global destructors and user cleanup
callbacks must not be relied on after that escape. The C adapter still flushes
streams and closes descriptors; the Runtime then reclaims invocation-owned
memory. Prefer `nothrow` and explicit returns where recovery or RAII cleanup is
required. Do not move borrowed pointers or objects beyond the invocation.

The profile uses the pinned nano libstdc++/libsupc++ archives with
`-fno-exceptions -fno-rtti -fno-threadsafe-statics -fno-use-cxa-atexit`.
This is not a complete hosted C++ implementation. The ELF audit permits only the
existing C adapter's exact ARM EHABI failure stub, not a real unwinder. Normal
AXF architecture, relocation, section and import checks remain in force.

## Validation

After installing both pinned input sets, run the independent C++ gate:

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

The repository's explicit contract is built separately from the normal app set:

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

## 中文

`cpp17-sync-v1` 是显式选择的同步 C++17 应用配置，不向常驻 Runtime 加入 C++ 库、
线程或永久堆。清单必须同时声明 `standard_c: true`、配置名和 C++ 源文件。
普通 C 构建不需要下载 C++ 包。安装器和构建器核对包、选定文件、编译器及默认
ARM/soft-float 多库的哈希；不会使用其他目标架构的库。
安装完成后可运行 `poetry run python tools/check_cpp_profile.py --out build/cpp-profile`。
独立 CI 门禁检查源码质量、实际 ARM 指令执行、SDK 解压后的隔离构建和普通 C 的
依赖独立性；结果与源码身份记录在新建输出目录中。

已验证范围包含自动对象 RAII、智能指针、数组、vector、排序，以及普通／数组／
对齐分配和释放。零长度分配至少请求一个字节。`nothrow` 失败返回空指针，应用
可以显式返回并正常析构；普通 `new` 失败则以 **125** 终止当前应用，库契约失败
的 `abort` 路径返回 **134**。终止逃逸采用目标 C 适配器的 `setjmp/longjmp`，
不是可移植的 C++ 异常展开，不能依赖此时执行自动对象、全局析构或用户清理。
C 适配器仍刷新流并关闭描述符，随后由 Runtime 回收调用作用域内的内存。

异常、RTTI、TLS、线程和线程安全静态初始化均不提供；对象和链接映像审计会拒绝
相关不支持的依赖。C++17 模式不代表完整宿主 C++ 标准库。独立 ARM 夹具验证了
正常 RAII、可恢复失败、终止失败、文件关闭、内存归属、逻辑绘图及退出时恢复原厂界面；`managed_redraw` 不是显示提交，
但不替代原厂系统会话、真实 LCD 或实体机验收。独立 SDK 带齐构建源码、`.hpp`
及依赖锁，工具链和库归档仍单独获取。
