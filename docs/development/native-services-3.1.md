# Native services for 3.1 / 3.1 原系统服务边界

Integration baseline: `3935b5d64fd66de76e7ae93e8fcdb31997602a18`.
This document separates shipped source contracts, gated development providers
and proposed original-OS bindings. Aspex remains hosted by the original HP 39gII OS; this work adds no
second RTOS, MMU owner, FTL, interrupt handler or hardware driver.

## Implemented first slice

`sdk/include/aspex_unicode.h` and `sdk/src/unicode.c` provide bounded UTF-8 and
UTF-16 scalar decoding/encoding and complete-string conversion. The code has
no heap, mutable global state, firmware calls or runtime capability bit.
Consumers link only the requested optional archive with their application.
The standalone SDK package includes its source, builder, example and guide.

- Lengths count bytes or native 16-bit code units. No implicit NUL is read or
  written. Embedded NUL, BOM, noncharacters and unassigned scalars survive.
- Invalid or truncated input is an error. Scalar decoding consumes nothing
  on error; applications select their own recovery/replacement policy.
- Conversion validates and sizes the complete immutable input before writing.
  A malformed suffix or insufficient capacity leaves output and result counts
  unchanged. Buffers and result pointers must not overlap.
- `output == NULL, capacity == 0` validates and measures. Empty conversion is
  valid. A one-scalar decoder requires nonempty input.
- UTF-16 here is a code-unit array, not a wire byte order or a promise about
  every original OS object. Pointer extent and validity remain caller duties.

The host harness checks fixed boundary vectors, exact-sized truncated inputs,
all isolated surrogates, invalid UTF-8 forms, capacity/error atomicity and all
1,112,064 Unicode scalar values. Aggregate UTF-8 and UTF-16LE checksums come
from Python's independent strict encoders. ASan/UBSan run the actual C source;
these checks do not execute original OS services.

## ABI and capability policy

`struct ax_api` appends ABI 1.8 discovery at byte 132 and is now 136 bytes on
ARM. The complete earlier prefixes, offsets and capability numbers remain
unchanged. `AX_CAP_SYSTEM_SERVICES` advertises the discovery function only.
The application-side helper checks major/minor, containing size, capability
and pointer before touching that field. Each returned table has its own
size/version prefix, and exact-version lookup leaves output unchanged on
failure. The loader continues to accept ABI 1.7 with a 132-byte API and requires
136 bytes only for an application declaring ABI 1.8.

Text and batch graphics have implementations, not just declarations. They are
available only under the explicit `--experimental-services` build option,
which is recorded in the AXRT build receipt. Default builds return unavailable.
Both providers are marked experimental and foreground-only. Shell receives the
same scoped text implementation through its private operation tail; it keeps
an English ASCII fallback when that implementation is unavailable. No ordinary
AXF gains a private original address or persistent callback through discovery.
The [SDK service guide](../../sdk/native-services.md) documents the callable
contract, checks and limits. This source increment is not completed original-OS
or physical-device acceptance.

| Area | Present contract | Gate for a new public capability |
|---|---|---|
| Unicode codec | Pure application code | Host and target compilation; no firmware negotiation |
| Text drawing | Gated original-font adapter; measured UTF-8, clipping, missing-glyph policy and scoped draw | Final original-OS sessions and physical display acceptance |
| Current language | Gated copied language tag; exact original getter/setter and ID mapping traced | Original-OS setting changes and cold-start acceptance |
| Batch graphics | Gated Gray8/Mono1 blits into trusted ordinary G0 | Original-OS redraw/lifecycle and physical display acceptance |
| Original values | Borrowed arguments; `type`, `read_u31`, existing numeric addition | Proven argument origin, type-specific bounds and copy semantics |
| Worker, queue, timer | Internal USB-specific adapters only | Cancellation, quiescence and loader ownership; exact backend identity |
| Battery/RTC | No contract established here | Verified units, validity and semantics; unavailable is never a fabricated value |

Discovery is distinct from provider availability. Candidate addresses and
experimental declarations do not establish a stable service. A default build
must not return an unaccepted provider simply because its public header exists.
Required missing capabilities still fail negotiation before application work;
optional lookup errors leave ordinary application behavior available.

## Text and read-only object direction

Keep encoding, layout/rendering, font coverage and locale as separate concerns.
The gated text service accepts bounded UTF-8, returns measured dimensions and
consumed bytes, and reports missing glyphs. Font identifiers and copied
metrics are preferable to exposing firmware font pointers. The existing
fallback helper is not a Chinese or general Unicode font. Codec support does
not establish glyph coverage, shaping, normalization or grapheme layout.

Current-language access should return a verified language identifier and a
copied label/tag only when the original ID mapping is known. An application's
explicit language preference can be a separate fallback; it must not be
reported as the OS language. A G0 shape check is not a proof that an arbitrary
pointer is readable. Do not resolve the outstanding pointer bound by inventing
a broad RAM range.

New read-only value accessors should be scoped to an invocation and argument
index, not arbitrary `ax_value*` addresses. Validate the index and borrowed
argument identity, then copy validated contents into caller-owned storage.
`integration/stock_value.c` documents one used type-2 string layout (u16 length
at +4, data at +6); that alone does not establish a universal object API or
arbitrary-pointer safety. Preserve exact original numeric values rather than
silently converting them to binary `double`.

`numeric_add` already creates an original result and hands it immediately to
the dispatcher. It is not a read-only accessor. Its count-zero/constant
ownership rule remains unchanged. Generic evaluation, CAS access, object
construction and original UI error unwinding require separate evidence.

## Original scheduling direction

`storage/src/usb_msc19148.c` provides useful narrow evidence: zero-wait
submission to original worker 0, a known OTG timer lease, short interrupt
guards and foreground retention of callback memory. Its worker callback
avoids allocation and filesystem calls. Its completion wait has no timeout.
Those properties do not establish a generic thread, queue or timer API.

The current allocator and service scope assume the main interpreter thread.
The recovered exit path originally unloaded an application after cleanup even
when cleanup returned busy. The integration now retains the launch frame, image,
scope and API until repeated cleanup confirms quiescence. Fault-injected child,
maintenance and root-scope tests cover multiple busy returns and reject reentrant
launch/maintenance attempts while ownership is retained. Terminal I/O errors
after ownership is consumed remain distinct from busy. This barrier is necessary
but does not by itself implement threads, callbacks or newlib thread reentrancy.

The final original-UI redraw now follows stream/directory closure, volume release
and application-block cleanup. It must not compete with allocations whose owner
has already returned. A busy volume retains the display, and explicit redraw
rejects live child scopes. A bounded allocator regression exhausts the available
budget, retains resources across child/volume busy responses, then proves the
redraw callback can allocate only after those resources are released. This is a
host ownership check; original-OS memory-pressure acceptance remains separate.

Child and maintenance completion also defer that callback until the AXF image
has actually been unloaded. A caller-owned native-frame ticket contains only
the original G0 pointer and Runtime callback value; no scope, backend, AXF data
or switched-stack pointer survives in it. Busy cleanup does not fill the ticket,
and busy unload retains the ticket and native frame. Terminal I/O cleanup errors
still proceed through unload and restoration. The ticket is cleared before
calling the original UI, with ordinary launch kept busy until the call returns.
Root Shell cleanup consumes its immediate restoration while AXRT is still live;
a Runtime-owned callback must never escape past Runtime unload. Host tests keep
a fake loaded image within the exhausted budget: scope cleanup alone cannot
fund redraw, whereas releasing the image can. They also cover repeated busy
returns, error completion, empty surfaces and maintenance caller ownership.

Consumed file and directory close errors are retained in invocation state while
a later volume-end operation returns busy. Once ownership drains, cleanup still
returns the original I/O failure; it never retries an already consumed handle.
Both immediate and deferred restoration contracts exercise three busy retries
after a consumed close failure. A newly initialized scope starts without a stale
error. This internal scope field does not change the public application ABI.

This is an extension constraint, not a reproduced fault in normal synchronous
AXF launch. That child cannot create child scopes or enter USB through the
public table; its borrowed-volume `end` detaches without closing the parent.
Existing file/directory closes finish ownership even on I/O error, USB transfer
waits for callback detachment, and archive teardown already retries busy.
Root-scope cleanup can genuinely return busy for child scopes, read/inspection
leases or host ownership; `storage/tests/scope_storage_test.c` covers retained
parent ownership. A minimal integration hardening must retain the same launch
frame, image, child scope and callback owners while its backend drains. Merely
skipping `axl_unload` and returning busy would still invalidate stack ownership.
Terminal I/O errors after complete cleanup remain different from busy.

The first useful scheduling adapter should deliver copied events to the
foreground. Original-worker/timer callbacks may enqueue an owned token through
a Runtime trampoline; they must not retain a borrowed app stack, `ax_call`,
surface or object pointer. Generic app worker bodies are a later contract.

An asynchronous owner must track queued, running, cancelling and quiescent
states. Stop new submissions, invalidate stale-generation delivery, request
original cancellation where verified, and drain acknowledgements before
releasing either scope or application code. A deadline or cancellation request
does not prove quiescence. If completion cannot be proved, retain ownership;
the retained exit frame cannot be discarded. Queue-full submission
must return busy without invoking the callback inline. Timeouts remain in
documented firmware units until a real timebase conversion is established.

## Primary references and provenance

- [Ndless syscall list, commit 37d61aa](https://github.com/ndless-nspire/Ndless/blob/37d61aa22762171ffc9b0abf2565f13d09aec70f/ndless-sdk/include/syscall-list.h)
  and [libndls.h](https://github.com/ndless-nspire/Ndless/blob/37d61aa22762171ffc9b0abf2565f13d09aec70f/ndless-sdk/include/libndls.h)
  expose stable numbered entries plus revision/availability checks. This is a
  useful discovery-contract pattern, not an HP firmware binding.
  [The include-directory licence](https://github.com/ndless-nspire/Ndless/blob/37d61aa22762171ffc9b0abf2565f13d09aec70f/ndless-sdk/include/LICENSE.txt)
  says “All the files in this directory and its sub-directories are in the public domain.”
  That statement is directory-specific; it does not describe all Ndless code.
- [HPGCC3 revision policy](https://hpgcc3.org/projects/hpgcc3/downloads)
  requires newer libraries for newer binaries while preserving older binaries.
  [sat3.h](https://hpgcc3.org/documentation/html/sat3_8h_source.html) separates
  typed numeric conversions and object creation. These are API design lessons
  for a different calculator and object model.
  [HPGCC3's own licence](https://hpgcc3.org/projects/hpgcc3/licensing)
  is a custom agreement and states “The Software is NOT PUBLIC DOMAIN.”
  No HPGCC3 implementation or assets are imported.
- [gint's author describes its architecture](https://silent-tower.net/projects/gint)
  as a kernel that “bypasses the OS to run bare-metal”. That ownership model
  is outside this project's scope. The author's
  [project announcement](https://www.planet-casio.com/Fr/forums/topic13572-1-gint-un-noyau-pour-developper-des-add-ins.html)
  and architectural article describe fxconv's build-time font/image conversion;
  asset preparation is a useful independent design idea. No gint/fxSDK source,
  font or licence assumption is imported; the upstream forge could not be read
  during this review.
- [Bernard Parisse's HP39 page](https://www-fourier.univ-grenoble-alpes.fr/~parisse/hp39/hp39.html)
  states that the HP39gII internally uses Giac/Xcas and discusses GPL3
  ExistOS/KhiCAS downloads. It does not specify a callable original-firmware
  Giac ABI, ownership rules or safe entry points. No replacement OS or GPL
  implementation is used for this slice.
- [RFC 3629, section 4](https://www.rfc-editor.org/rfc/rfc3629#section-4)
  and [Unicode 17.0 chapter 3, D91/D92](https://www.unicode.org/versions/Unicode17.0.0/core-spec/chapter-3/)
  supply the encoding definitions. The small codec is independently written
  from those definitions, without copied upstream implementation.

## 中文说明

当前集成以 `3935b5d` 为基础。Unicode、软件图形、数学排版作为可选静态库随
SDK 提供源码、构建器和实例，不成为所有应用的常驻成本。UTF-8/UTF-16 编解码
有完整长度边界和错误原子性；有效编码不等于字体覆盖、复杂整形或原厂对象编码。

ABI 1.8 仅在原有 132 字节之后追加服务查询，ARM 表为 136 字节，旧前缀和
能力编号不变。查询能力位不保证具体提供程序存在；嵌套服务表另有大小、版本、
标志和当前调用范围内的上下文。ABI 1.7 应用可保留原有最低要求并做可选查询。

原厂文字和批量图形已经具有实现与组件／ARM 指令验证，但默认构建不开放。
开发构建显式指定 `--experimental-services` 才返回实验性、前台线程限定的
提供程序，构建记录保留此选择。Shell 使用同一文字作用域实现，缺少提供程序时
回退到英文 ASCII。原厂当前语言通过已核对的原始字段和枚举映射返回复制标签，
与 Shell 独立设置分离。最终原厂系统会话、冷启动和实体机验收仍需另做。

文字先完整校验 UTF-8，再借用受信任的原厂前台 G0，临时修改的子表面字段在
每次调用后恢复。批量图形校验图像范围、步幅、裁剪与别名，使用原厂 3/3/2 位
像素分组布局；8 位逻辑图像不等于物理 256 级灰度。没有接管 LCD、DMA、中断。
查询、测量和字体／语言元数据读取不申请 G0。公开 ABI 不暴露固件字体地址。

原系统工作队列和 OTG 定时器只有局部使用证据。当前加载器在同步清理后会卸载
应用，公开异步能力前必须建立取消、完成确认、代码与栈保留规则；返回忙或超时
不能证明回调已经停止。普通同步应用没有公开后台资源，当前限制不能误报为已经
复现的同步应用故障。未来工作优先考虑前台复制事件，再研究通用线程。

原厂变量、矩阵、CAS、数学输入、RTC、电池和调频仍需独立研究。不能从现有
整数参数或单一字符串布局推断通用对象访问接口，也不能让应用访问任意原厂地址。
本增量没有替代原厂调度、MMU、分页器或 FTL；参考项目的设计和许可分别评估，
未把其他操作系统的实现直接引入 Runtime。
