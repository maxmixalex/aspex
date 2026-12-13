# Synchronous executable phases / 同步可执行阶段

Select `"sdk_libraries": ["overlay"]` to link `libaspex_overlay.a` into an
application. The library uses the public invocation allocator, path/file API
and optional executable-memory serviceID8. It has no libc allocation, global
heap or resident Runtime component. Both direct-ABI and standardC applications
may select it. If serviceID8 is absent, loading returns `AX_E_UNAVAILABLE` before
opening a resource or allocating its executable image.

The application explicitly divides its work into phases with a versioned
application-specific call table and data layout. A phase is an AXRT-v1 resource
with an ARM entry wrapper; it is not a Shell/Core AXRT-v2 pair. The application
pins its version, file length and whole-file CRC in trusted build metadata.
Do not obtain the expected identity from the resource being checked. CRC
checks corruption and identity, not the authenticity of an untrusted publisher.

`ax_overlay_load` validates the header, exact file length, firmware identity,
alignment, extent arithmetic, strictly ordered relocation sites and every
relocation target. It computes the CRC over the original bytes, closes the
source, zeros BSS and only then requests executable-memory publication.
Relocations are streamed through a512-byte scratch buffer. Publication is
required; a missing service is never replaced by a no-op cache operation.

The resulting allocation is `image_bytes + bss_bytes + 7` bytes. The whole
currently active image and BSS must fit ordinary original-OS memory, together
with the supervisor, stacks, workspace and other live owners. Repeatedly
splitting allocations does not reduce this simultaneous physical demand.
The library does not take over the original pager, alter MMU mappings, provide
transparent code paging, resolve dynamic symbols or move executing code.

## Build a phase

The source kit includes `sdk/overlay.ld`, `tools/axrt.py` and its complete image
reader. The linker entry is named `ax_runtime_dispatch` for the AXRT packer's
existing format contract. Its C signature is the application's explicit phase
ABI; it is not called as a Runtime dispatch function by this library.

For a freestanding ARM phase with no external runtime dependencies, the generic
builder emits the AXRT resource, a trusted `<name>_identity.h`, ELF/map/stack-usage
files and a receipt binding exact inputs, commands, compiler and outputs:

```sh
python sdk/build_overlay.py --name phase --source phase.c --version 0x10000 \
  --out build/phase --toolchain-prefix arm-none-eabi-
```

Repeat `--source` and `--include` for additional C translation units and include
directories. The builder uses the validated ARM entry profile, links compiler
support with `-lgcc`, rejects unresolved imports, and preserves strict AXRT
validation. It does not resolve another module's symbols. Include the generated
identity header in the supervisor after completing the trusted phase build.

The equivalent minimal manual build is:

```sh
arm-none-eabi-gcc -mcpu=arm926ej-s -marm -mfloat-abi=soft -Os \
  -ffreestanding -fno-builtin -fno-pic -fno-pie -ffunction-sections \
  -fdata-sections -fno-merge-constants -fno-unwind-tables -fno-asynchronous-unwind-tables \
  -nostdlib -Wl,--emit-relocs,--build-id=none,--no-undefined,--gc-sections \
  -Wl,--target1-abs,-z,max-page-size=4 -Wl,-T,sdk/overlay.ld \
  phase.c -lgcc -o phase.elf
python tools/axrt.py pack phase.elf phase.axrt --version 0x10000 > phase.json
python tools/axrt.py inspect phase.axrt
```

Use the reported `module_version`, `file_bytes` and `crc32` to generate the
supervisor's `struct ax_overlay_identity`. The packer verifies the emitted
relocations; a plain flat binary is insufficient. A phase that needs newlib,
C++ or math must link its actual dependencies and respect their own lifecycle
contracts. For mixed Thumb code, an independently validated ARM entry wrapper
and the matching packer profile are required; the command above builds ARM.

## Call and unload ownership

Initialize the caller-owned `struct ax_overlay` to zero. After successful load,
call `ax_overlay_invoke(&image, caller_adapter, context)`. The resident supervisor's
adapter casts its `entry` argument only to the exact type specified by the phase
ABI and returns an `ax_status`. The loader marks this owner active until the
adapter returns; unload and recursive invoke return `AX_E_BUSY` during the call.
The guard also clears when the adapter returns an error. It is not thread
synchronization and cannot protect code that bypasses it with saved raw pointers,
escapes using `longjmp`, or leaves asynchronous users behind.
Pass caller-owned data and a bounded call table. Preserve shared session state
outside the phase allocation if it must survive unload. Pointers into a phase's
code, constants, BSS, heap-owned structures or callbacks must not survive its
retirement. C++ objects whose virtual functions/destructors live in the phase
must be destroyed before unloading it.

Return from every phase frame, complete all callbacks and join any workers
that can execute its code before calling `ax_overlay_unload`. The loader cannot
infer those application-specific call edges. A synchronous phase has no live
frame when its entry returns; that is the intended ownership boundary. The
supervisor stays loaded while switching phases. Do not unload a phase from
inside itself or save a callable address for later use.

Unload wipes the complete allocation and releases it through the same scoped
API. On a release failure, the nonempty owner remains available for a cleanup
retry, but its entry is zero and `ax_overlay_invoke` rejects it. Loading also retains a failed
cleanup owner when release fails. Inspect the returned status and `allocation`;
do not discard a nonempty owner or execute a failed image. Invocation cleanup
remains the final owner of allocations tracked by the Runtime.

## Checks and scope

The supported Linux x86-64 host can run the bundled independent C contract:

```sh
python sdk/tests/check_overlay.py
python sdk/build_libraries.py --library overlay --out build/overlay
```

The host fixture exercises 37 validation, short-read, allocation, publication,
close and cleanup cases under ASan/UBSan, using low32-bit memory for the ARM
relocation format. The maintained C gate builds the actual ARM archive and
includes both the loader and host fixture in its compile database. These checks
are separate from original-OS execution of a complete application and from
physical hardware acceptance. The explicit CAS companion has its own phase
contract and licensing; the generic overlay library contains no CAS engine.

[The two-phase pipeline example](examples/overlay-pipeline/README.md) includes
its complete builder, supervisor, independent CSV analysis and report phases,
and input resource. Its ARM execution gate runs the exact built supervisor and
AXRTs at two relocation bases, including corrupt input/resource, unavailable
publication, publication failure and retained cleanup ownership. Only one phase
allocation is live, and shared results remain in supervisor-owned plain data.
`tools/check_overlay_sdk.py` also builds and executes this example from an
extracted SDK with repository imports disabled.

For a supervisor that keeps larger data between code phases, see the
[large-application workflow](large-applications.md). It separates the paged-store
owner and offset-based records from each phase's executable lifetime and explains
the simultaneous RAM budget. The combined design needs its own application test.

## 中文

在 manifest 中选择 `"sdk_libraries": ["overlay"]`，只为该应用链接 MIT 许可的
`libaspex_overlay.a`。直接 ABI 应用与标准C应用均可使用；库通过公开文件、所属内存
与可选 ID8 代码发布服务工作，不分配额外全局堆。没有 ID8 时先返回不可用。

每个模块是版本固定的 AXRT-v1 资源，完整映像、BSS 和7字节对齐余量仍占普通 RAM。
只有在不同阶段的全部调用栈、回调和执行线程都结束后，显式卸载上一阶段才会减少
同时驻留的内存。库不接管原厂 pager，不改 MMU，也不提供透明换页或动态符号解析。

构建时将输出的版本、长度和 CRC 固定到主应用，不能从待检查文件读取“预期身份”。
通用 `sdk/build_overlay.py` 会生成该 identity 头、AXRT、ELF、map 与完整构建回执；
`examples/overlay-pipeline` 给出与 CAS 无关的可构建双阶段应用及 ARM 执行合约。
加载先完成头部、范围、全部重定位、整文件 CRC 和关闭检查，再清零 BSS 并发布代码。
CRC 用于完整性和身份检查，不是来源认证。主应用负责阶段间的数据格式与调用表。

只有模块入口返回、回调结束、相关 worker 已 join 且依赖模块代码的对象已析构后，
才能卸载。通过 `ax_overlay_invoke` 进入模块时，同一 owner 的重入和卸载返回 BUSY；
这只是同步生命周期 guard，不是线程锁，也不能保护保留的裸入口指针或 longjmp。
需要跨阶段保留的状态属于主应用，不能留下模块内部地址。卸载失败时
保留非空 owner 以重试清理；映像已擦除，不得再次执行。宿主37项合约和 ARM 构建
不能替代具体应用的原厂 OS 或实体机验收。
