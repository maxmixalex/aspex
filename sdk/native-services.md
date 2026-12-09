# Optional native services / 可选原生服务

This is the **3.1 development contract**, not a claim of a completed 3.1 release.
The default Runtime build keeps the new original-font, batch-graphics and display-request
providers unavailable. An explicit `--experimental-services` Runtime build
enables them for original-OS acceptance. The build receipt records that choice.
No application needs these providers to use the existing basic API.

## Discovery and compatibility

ABI 1.8 appends `query_service` at byte 132 of `struct ax_api`; its new ARM
size is 136 bytes. Every older prefix and capability keeps its existing value.
`AX_CAP_SYSTEM_SERVICES` means that discovery is implemented, not that every
service exists. An absent provider returns `AX_E_UNAVAILABLE`; an unsupported
version of a known provider returns `AX_E_ABI`. The result remains unchanged
on failure. Initialize its `size` before querying an exact service version.

An application requiring only ABI 1.7 can keep that manifest minimum and use
`aspex_query_service()` from `aspex_services.h` for an optional enhancement.
The helper checks the ABI prefix before reading its appended member. Continue
using the application's declared prefix for its ordinary startup check; do
not replace it with the newest `sizeof(struct ax_api)`.

```c
#include "aspex_services.h"
#include "aspex_graphics_service.h"

struct ax_service service = {.size = sizeof(service)};
ax_status status = aspex_query_service(api, AX_SERVICE_GRAPHICS,
                                       AX_GRAPHICS_VERSION, &service);
if (status == AX_OK && service.table_bytes >= sizeof(struct ax_graphics_api)) {
    const struct ax_graphics_api *graphics = service.table;
    if (graphics && graphics->size >= sizeof(*graphics) &&
        graphics->version == AX_GRAPHICS_VERSION && graphics->describe) {
        struct ax_graphics_info info = {.size = sizeof(info)};
        status = graphics->describe(service.context, &info);
        /* Use only returned capabilities; handle unavailable/error here. */
    }
}
```

Inspect the descriptor's flags. Text, batch graphics and display requests are marked
`AX_SERVICE_EXPERIMENTAL | AX_SERVICE_UI_THREAD`: call them synchronously on
the original foreground invocation. Table, context, file handles and surfaces
cannot escape that invocation. A parent suspended by a child cannot draw.
These are native ownership contracts; there is no isolated address space or
validation of arbitrary application pointers. Buffers must designate valid,
immutable input or caller-owned output as specified in each header.

## Text and language

`aspex_text_service.h` defines `AX_SERVICE_TEXT`, version 1:

| Operation | Contract |
|---|---|
| `font_info` | Copied font identifier, line height and baseline; no font pointer |
| `measure` | UTF-8 width, half-open ink bounds, missing count and bounded prefix |
| `draw` | Clipped single-line text, selected logical shade and optional ellipsis |
| `current_language` | Copied original-OS BCP 47 tag; independent of Shell preferences |

The current adapter uses fonts already in the original firmware. The small
and large font IDs are `AX_TEXT_FONT_SMALL` and `AX_TEXT_FONT_LARGE`; query
their metrics instead of assuming heights. No HP font data is in the SDK or
Runtime package. Current-language tags are `en`, `zh-Hans`, `fr`, `de`, `es`,
`nl` and `it`; an unknown setting is unavailable, never a guessed language.

Each call accepts at most 255 scalars / 1,020 UTF-8 bytes. Text has an explicit
length; C0/C1 controls, embedded NUL, tabs and newlines are rejected. Perform
paragraph layout and tab expansion in the application. Invalid UTF-8 never
paints. Missing glyphs either return an error or use `?`, according to the
style. The missing count covers the complete input even when the visible
prefix is shorter. A supplementary Unicode scalar can be valid UTF-8 while
its glyph is unavailable in the original fonts.

Pixel width and ellipsis respect UTF-8 boundaries. This service supplies no
normalization, grapheme editing, bidirectional algorithm or shaping. Do not
report those as supported merely because a name decodes. The separate
`libaspex_unicode.a` provides bounded UTF-8/UTF-16 conversion without a Runtime
provider. It does not establish any particular original object's encoding.

Querying, measuring and reading font/locale metadata do not acquire G0.
Drawing obtains the trusted ordinary foreground surface only after text
validation, saves its temporary child field and restores it before returning.
An unexpected backend failure may leave a painted prefix; errors still restore
the borrowed state. Applications can request display transfer through the separate
display service below. Scope teardown restores the original display context.

## Batch graphics

`aspex_graphics_service.h` supplies `describe` and `submit`. Applications own
their logical image buffers; the Runtime owns the destination surface. No
caller-supplied stock pointer or LCD register is accepted.

- Gray8 uses 0 for white and 255 for black. Mono1 uses MSB-first packed bits,
  with 1 for black. Dimensions, stride, source extent, clipping and overlap
  are checked before a write.
- The current ordinary surface reports 256 × 127 drawable pixels. That is
  separate from the 256 × 128 physical LCD specification.
- Gray8 is quantized to the current Rev19148 packed mode's four LCD levels.
  Inputs 0–42, 43–127, 128–212 and 213–255 become panel codes 0, 2, 4 and 7.
  The 3/3/2 bits across each group describe storage, not eight output levels.
  All three positions display the same shade; the third stores the code's
  upper two bits. Inspect the returned mapping and precision.
- Eight-bit source samples are **not a claim of 256 physical LCD gray levels**.
  No new LCD mode, DMA owner, interrupt handler or double buffer is installed.
- Version 1 performs opaque copy. Alpha blending, drawing primitives, sprites
  and image composition belong in optional application libraries such as
  `libaspex_softgfx.a`; submit the resulting image or region in one call.
- Empty clipped regions do not borrow G0. A failed `describe` leaves its
  output unchanged. An unsupported original surface returns unavailable.
- The batch call does not present implicitly. Use `aspex_display_present(api)`
  after composing the intended frame. Legacy `redraw` and `managed_redraw`
  restore the original UI and must not be used to present application pixels.

Direct `pixel`/`line` and text styles keep their logical 0–7 input range.
The Rev19148 output adapter maps those values to `0,0,2,2,4,4,7,7`; values
outside that range do not paint. This avoids reserved panel codes without
changing application image buffers or the original display mode. The legal
packing follows [ST7586S v1.1a, Fig. 3, page 18](https://www.topwaydisplay.com/sites/default/files/2020-04/ST7586S.pdf).
This is a contract for the supported original-OS packed mode, not a claim
about every controller variant or possible drive mode.

## Display request versus UI restoration

`aspex_display.h` defines service ID 5, version 1. Its `present(context)` operation
requests transfer of the current ordinary G0 backing through the original display
service. It retains the invocation's managed surface and the original active
refresh interval. Disabled, suspended or alternate display configurations are
unavailable. It does not select another buffer, pixel format, gray mode or clock.

```c
#include "aspex_display.h"

/* Compose a complete frame using the managed surface or drawing services. */
ax_status status = aspex_display_present(api);
if (status != AX_OK && status != AX_E_UNAVAILABLE) {
    /* Return through the application's normal error/cleanup path. */
}
/* On older Runtimes, unavailable leaves the existing periodic refresh path. */
```

`AX_OK` certifies that the original request returned. It is not a DMA fence or
proof that an LCD frame has appeared. Keep the application invocation alive while
waiting for input. Never use legacy redraw as a fallback for unavailable: it
reconstructs the original calculator view and can overwrite the application.
Normally return from the application and let Runtime restore an outstanding
managed surface after cleanup. In C++, a `return` expression is evaluated before
local destructors: calling `managed_redraw` in that expression keeps the local
containers and owned buffers alive during original UI reconstruction. Explicit
restoration should follow their release, and it returns busy while the scope has
live children. Runtime cleanup releases streams, directories, the volume owner
and application allocations before requesting restoration; a busy owner retains
the scope, display and execution image. The restoration itself can allocate or
page in original code, so allocation success alone does not prove sufficient
memory for an entire application session. On normal AXF return, Runtime keeps
only an original-surface/Runtime-callback ticket on its native launch frame,
unloads the quiescent AXF, then consumes that ticket before returning to Shell.
Terminal cleanup I/O errors still restore the display; busy cleanup or unload
retains its owners. Explicit legacy `managed_redraw` remains an immediate call
while the AXF is loaded and is not changed into deferred presentation.
Model acceptance checks the request,
unchanged G0 contents, actual LCD pixels and subsequent original-OS operation.

## Other scoped providers

| Service ID | Version | Scope |
|---|---|---|
| 3, transient files | 1 | Exclusive temporary files owned by this invocation; used by the optional paged-memory library |
| 4, system information | 1 | Read-only Aspex and original storage information; no storage-management capability is granted |
| 6, original computation tasks | 1 | Experimental foreground-owned workers, finite joins and original mutexes; no worker C-library or UI access |
| 7, hardware observation | 1 | Experimental read-only configured clocks, nominal 1 MHz counter, raw RTC and chip ID; no battery validity, epoch, clock or voltage writes |
| 8, executable memory | 1 | Experimental cache publication restricted to a span inside the current invocation's owned allocation |
| 9, original objects | 1 / 2 | Version1 copied live values; version2 adds a scope-owned read-only stream for current lazy fixed lists. No original pointers or writes |

IDs3/4/7/8/9 carry `AX_SERVICE_UI_THREAD`; the experimental rows also carry
`AX_SERVICE_EXPERIMENTAL`. The task table does not carry the blanket UI-thread
flag because some of its methods are worker operations. Creation and lifecycle management remain
foreground operations; only the explicitly documented worker methods may run
on workers. Read the individual headers and the
[paged-memory guide](paged-memory.md) for ownership and error contracts.
The [overlay guide](overlays.md), [original task contract](../docs/development/original-threads.md)
and [original object contract](../docs/development/original-objects.md) describe
their independent build flags, restrictions and acceptance scope.
The [hardware contract](../services/HARDWARE.md) and [standalone probe](examples/hardware/README.md)
describe the read-only ID7 observations and their validity bits.

## Evidence and limits

Host ASan/UBSan exercises bounds, malformed descriptors, clipping, aliasing,
expired contexts and ownership restoration. ARM instruction fixtures execute
the compiled text and graphics code with synthetic buffers; separate private
fixtures compare original font/pixel instructions with immutable firmware.
These are not original-OS session acceptance, physical brightness calibration,
frame-rate measurements or proof of safe advanced LCD modes. The optional task
provider uses original OS tasks and keeps callbacks inside invocation ownership;
the optional object provider copies current values without evaluating an
expression or allocating an original object. These are separate contracts from
text/graphics acceptance. Hardware exposes raw RTC counters without a calendar
epoch; battery measurement and clock-control providers remain unavailable.

The independent [SDK math/graphics original-OS record](../docs/media/3.1-sdk/README.md)
adds exact-binary LCD evidence for text, batch graphics and presentation in its
recorded development Runtime. It does not turn a default build's disabled
providers on, certify all inputs, expose original math objects, or establish a
physical-device result. The [9-page C++ record](../docs/acceptance/cpp-30106.md)
separately covers its normal cleanup and display-restoration sequence.

## 中文

本文描述 **3.1 开发中的接口**，不代表 3.1 已完成发行。默认 Runtime 不开放原厂
文字、批量图形和显示请求提供程序；只有显式使用 `--experimental-services` 构建的开发候选
才提供它们，构建记录会保存此选择。基础 AXF 不依赖这些能力。
独立[SDK 数学图形记录](../docs/media/3.1-sdk/README.md)已对其中精确开发 Runtime 的
字体、批量图形与显示请求核对真实 LCD；这不启用其他构建的提供程序，也不证明全部
输入、原厂数学对象接口或实体机。[9 页 C++ 记录](../docs/acceptance/cpp-30106.md)
另行覆盖该示例的正常清理与显示恢复顺序。

ABI 1.8 在原有 132 字节表之后追加 `query_service`，新表为 136 字节，旧前缀与
能力编号保持不变。能力位仅表示支持查询；缺少提供程序返回 `AX_E_UNAVAILABLE`，
已知服务的不支持版本返回 `AX_E_ABI`，失败不改写输出。初始化描述符 `size`，
查询准确版本，再核对返回的表大小、版本、标志和函数指针。

只将新能力作为可选增强的应用可继续声明 ABI 1.7，用 `aspex_query_service()`
检查新增字段是否存在。正常启动仍检查应用自己声明的旧前缀，不能改成最新表大小。
所有返回的表和上下文都只在当前同步调用范围内有效；当前服务标记为实验性并限定
原厂前台线程。父作用域在子应用运行期间不能绘图。原生应用没有独立地址空间，
指针范围有效性仍由调用者负责。

文字服务提供原厂字体度量、UTF-8 测量、裁剪绘制和原厂当前语言标签。字体与字号
应通过查询获得，包内不携带原厂字库。原厂语言与 Shell 独立偏好分别处理，未知值
返回不可用。单次限 255 个标量、1,020 字节，拒绝无效编码、嵌入 NUL 和控制字符；
换行、制表、段落布局由应用负责。缺字可选择报错或问号回退，截断保持 UTF-8 边界。
它不包含正规化、组合字符编辑、双向算法或复杂文字整形。Unicode 编解码静态库
可单独链接，但有效编码不等于原厂字体含有对应字形。

批量图形使用应用自己的 Gray8 或 Mono1 图像，目标 G0 由 Runtime 取得。服务检查
尺寸、步幅、缓冲区、裁剪和别名，不接受应用给出的原厂地址。当前普通可绘制区域
为 256×127；Gray8 在输出边界量化到当前打包模式的四级灰度，编码为 0/2/4/7。
三像素组的 3/3/2 位说明存储布局，不代表八级物理灰度；三个位置输出相同色阶。
像素、线段和文字保留逻辑 0–7 输入，适配器统一映射为 0/0/2/2/4/4/7/7。
这不能证明物理 LCD 具有 256 级灰度。此接口不接管 LCD、DMA 或中断，也不自动
刷新；应用完成合成后可调用 `aspex_display_present(api)`。Alpha、图元、精灵等软件功能优先链接
可选静态库，再批量提交结果。

显示服务 ID 5、版本 1 与旧 `redraw` / `managed_redraw` 有不同用途：新 `present`
请求原厂显示服务传输当前 G0 内容，保留当前作用域的表面借用及原有活动刷新间隔；
旧接口重建原厂界面，只用于退出恢复。不可将旧接口作为新服务不可用时的刷新回退。
旧 ABI 可继续使用原厂已有的周期刷新。`AX_OK` 只表示原厂请求返回，不是 DMA 完成
屏障或 LCD 已显示的证明；真实验收需核对 G0、实际 LCD 及返回原厂后的行为。
通常直接从应用返回，由 Runtime 在完成清理后恢复仍借用的表面。C++ 的 `return`
表达式先于局部对象析构执行，不应在表达式中调用 `managed_redraw` 而让容器和缓冲区
继续占用内存。显式恢复前应释放这些资源；存在活动子作用域时返回 busy。Runtime
先关闭流、目录及卷所有权并释放应用分配，再恢复界面；清理仍忙时保留作用域、显示
和执行映像。原厂恢复本身可能分配内存或调入代码，因此成功加载并不代表整个会话
具有足够内存。
普通 AXF 返回后，Runtime 将原厂表面及自己的恢复回调按值保留在原生调用帧中，
卸载已静止的 AXF 后再消费这一恢复记录，最后返回 Shell。已完成清理的 I/O 错误
仍会恢复显示；清理或卸载 busy 时继续保留所有权。旧 `managed_redraw` 仍是映像
存活期间的立即调用，没有被改成延迟显示提交。

服务 ID 3 提供作用域所有的排他临时文件，供可选分页内存库使用；ID 4 提供只读
双卷容量信息，不把存储管理权限重新交给普通应用。两者都是前台作用域服务。

查询、字体度量和语言读取不申请 G0。文字与图形调用只临时借用原厂表面，并恢复
临时字段；作用域结束负责原厂界面恢复。宿主检测和合成 ARM 指令测试分别验证
边界与契约，原厂像素／字体对比也仅为隔离指令夹具。它们不替代原厂系统会话、
实体机亮度、帧率或高级显示模式验收。独立实验提供程序支持 ID6 的受限计算任务、
ID7 的只读配置时钟／原始 RTC 计数和 ID9 的原厂对象复制读取；不提供 worker 的
C 库／UI、电量测量、RTC 日历纪元、调频或原厂表达式求值。
