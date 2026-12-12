# Maintenance-only finalizer build / 维护专用 finalizer 构建分层

The isolated diagnostic fence is now implemented under [`finalizer/`](../../finalizer):
it has its own source allowlist, ARM entry, linker, boundary tests and checked
offline image builder. It blocks ordinary object restoration and offers status
and key diagnostics, a guarded 20 KiB arena with a 16 KiB stack, raw directory
metadata inspection, and a non-returning F6 cleanup/park path. Its natural model
observer binds an exact three-replica installation and independent cold start.
It has no backup transport, linked journal, original-file
replacement/deletion or complete-removal operation. A built image is not evidence
of installation or original-OS execution; those require an exact-build model run.
The remaining embedded working-payload, raw file identity and transaction layers
below are design work. The current inventory neither opens original files nor
proves that the original directory-end status came from a raw zero terminator.
The approved transaction and firmware states remain in
[uninstall-transaction-v2.md](uninstall-transaction-v2.md). Existing original-OS
model evidence for the ordinary environment does not establish early-finalizer
service availability.

`finalizer/` 已有独立诊断 fence 的源码、ARM 入口、linker、边界测试与离线镜像构建器。
它阻止普通对象恢复，只提供状态与按键诊断；没有备份传输、已链接 journal、文件替换／
删除或完整卸载操作。构建成功不等于已安装或通过原厂系统验收。以下工作载荷与事务层
仍是后续设计；普通环境已验证过的服务，不等于在早期维护入口也可直接使用。

## The dedicated image must have its own build roots

The current [Bootstrap build](../../bootstrap/build.py) explicitly links normal
gateway, Runtime bank/factory loading, archive maintenance, platform entry,
shortcut and Catalog shim modules. Its patch set comes from
[`catalog_build_hooks`](../../catalog/tools/build_hooks.py): class-15 tables,
Apps factory ensuring the Aspex entry, UI/event callbacks and the two **post**
restore archive veneers. The [image builder](../../firmware/build_image.py)
also unconditionally constructs identifier/rebind veneers before optional
Catalog patches. Omitting one source or passing an empty patch list therefore
does not make either existing build a maintenance-only finalizer.

F needs a separate source allowlist, entry/linker contract and image-patch
manifest. It should consume the pinned original image and explicitly preserve
the stock command descriptors and Catalog tables. It must not derive its
patches from `catalog_build_hooks`, load installed AXRT banks, ensure Aspex,
invoke Shell/native migration, or have a fallback to ordinary object restore.
Its embedded code remains available after the active FAT and last journal are
removed. The image builder's checked SB parsing, bounds, host-LOAD resolution,
hashes, checksums and changed-offset audit can be factored into shared low-level
helpers without sharing the normal application's patch policy.

F 需要独立 source allowlist、入口、linker 和精确补丁清单；不能以普通 Bootstrap 加
模式宏代替。公共 SB 封装/校验可以共用，Catalog/快捷键/Runtime fallback 的补丁
策略必须分开。缺失或损坏 journal、内存不足、设备状态不明都留在 F 恢复诊断中，
没有正常 restore/Shell 返回路径。

## Immutable fence and mutable working payload

[`integration/layout.ld`](../../integration/layout.ld) currently asserts zero
`.data` and `.bss`. This is appropriate for the immutable paged Bootstrap, but
`storage/src/exchange.c` has `active`/`staging` globals; the stock adapter has
mutable descriptor/selector state; FatFs and MSC also need mutable state.
Linking all those modules into the present immutable addon cannot satisfy that
contract without a new memory design.

| Layer / 层 | Minimum responsibility / 最小职责 | Restrictions / 限制 |
|---|---|---|
| Immutable F fence | Exact pre-deserialization veneer; retain original filesystem-init result; validate the narrow startup context; enter recovery diagnostics on every failure | No manager, Catalog, typed-reader, saved-view, Runtime bank or ordinary main-loop continuation. Small bounded old-stack use only. |
| Memory/stack handoff | Prove early status-allocator availability; own and bounds-check a separate stack/work arena; align SP; establish cleanup/non-return policy | Do not use the throwing allocator, an unproved fixed RAM hole, or the old helper's nominal 8 KiB stack. No full journal/tree call before handoff. |
| Immutable embedded working payload | Private entry and initialized mutable RAM/BSS, loaded only from bytes bound to F's own image | No external AXF/AXRT/helper-bank search, no factory Runtime fallback, no public App API. A separate private envelope can reuse reviewed relocation/code-publication mechanisms. |
| Read-only inspection core | Abstract boot evidence, journal inspect/classification, raw native inventory identity and no-repair active-container inspection | No creation or selector/growth repair. No default-directory initialization. Dirty or ambiguous inputs remain recoverable evidence. |
| Later transport adapter | Establish early USB quiescence and a bounded recovery channel independent of the active FAT | Existing late `OTG_DET`/manager preconditions must first be recreated or replaced through a separately proved lifecycle. |
| Later transaction adapter | Verify capture/backup/ACK/tree evidence before calling the already-tested pure transition/journal core | Not part of the first fence/inspection build. No receipt-boolean authorization and no v1 promotion. |

The working payload need not initially include FatFs or MSC: a small first
fence can test reachability and diagnostic failure behavior before those
dependencies are added. When they are added, use an embedded, self-contained
payload rather than a removable file dependency. Reusing relocation algorithms
does not mean calling `bootstrap/src/runtime.c`, whose normal bank/factory
selection policy is inappropriate here.

The pure AXURJNL2 core currently has a 7,456-byte conservative internal stack
path under pinned ARM GCC `-Os`, before caller/backend/IRQ frames. AXMSTRE2 has
a separate bounded heap workspace. Neither number is a complete F memory
budget. The final link must measure every entry, original callback path,
interrupt stack and permitted reentrant failure path before selecting an arena
size; allocation failure must keep the immutable fence active.

不可变 fence 与可变工作区要分层：现有 exchange/FatFs/MSC 的静态状态不能放进
禁止 `.data/.bss` 的普通 Bootstrap linker。先证明早期受限分配器，再切换到独立
有界栈/工作区；内置 payload 从 F 镜像加载，不依赖待删除的 FAT 或 helper 文件。
7,456 字节只是 journal 内部保守调用链，不能直接当成完整栈预算。

## Original call reachability

The already documented late archive gates require a restored manager, handler,
event queue and display surface. Their second stage also requires a live
`OTG_DET` timer. Static candidates `0x13B160` (after filesystem wrapper, before
keyboard-queue creation) and `0x13B17E` (after the apparent FS/CWD/display/key
setup, before manager allocation/restoration) remain **candidates**. They are
not exported as accepted entry addresses by this proposal. Original early USB
workers/HID may already exist even though `OTG_DET` does not.

| Original operation / 原厂调用类别 | F first-stage policy / 初版策略 | Needed evidence / 所需证据 |
|---|---|---|
| Exact raw file open/read/seek/size/close, directory enumeration | Potential narrow read-only adapter, each call individually gated | Successful original FS initialization; real missing/I/O distinction; no manager callback; close/handle lifetime; raw SFN and reported LFN proof retained separately. |
| Cache/media sync | Potential explicit barrier, not a SAVE substitute | Early availability, complete call chain and worker/pager dependencies; no source mutation as a hidden recovery side effect. |
| Status allocator/release | Potential arena/stack provider | Allocation pool and accounting initialized; main-thread restriction holds; failed allocation has no UI unwind; nonoverlap and error paths at this exact boundary. |
| G0 pixel/line/redraw and bounded key wait | Potential minimal maintenance UI only | Real surface dimensions/vtable and queue exist; no saved-view/event-manager dispatch; key-wait side effects and timeout path are understood. |
| Worker queue/timer/USB handoff | Separate early lifecycle implementation required | Worker ownership, pending shutdown and controller state; timers created exactly once; no callbacks using unconstructed manager; bounded quiet/cleanup paths. |
| Typed loader/writer, manager restore, Catalog remove/destructor, settings SAVE | Unreachable from first F build | Future pure converters operate on archived raw bytes; original object/destructor flows must not be reintroduced as a convenience. |
| Existing Bootstrap Runtime/maintenance dispatch and public services table | Unreachable | These expose ordinary bank fallback, manager assumptions or application mutation APIs. Use a private explicit context instead. |
| Existing raw unlink / updater transitions | Not linked or called in the first build | Separate plan/ownership/precondition proof and later original-OS/physical acceptance. |

Only profile-owned adapter translation units may contain original absolute call
targets. Other F modules receive narrow callbacks; none receives the entire
`ax_api`, stock manager, compiled-value object or arbitrary host pointer. A link
map and relocation/callsite audit should enumerate every reachable external
target and every callback table. Symbol-name absence alone cannot prove safety:
original absolute calls and indirect callbacks also need a small allowlist and
target ABI tests.

早期调用逐项验证，而非把普通服务表整体交给 F。绝对原厂地址应只存在于专用 adapter；
其余模块拿窄回调，不拿 manager、编译对象、公开 `ax_api` 或任意 host 指针。链接符号
检查还不够，需要审计绝对调用、间接回调及失败分支，证明没有 restore/SAVE 路径。

## Existing open(0) is not a no-repair inspection API

Two source-level mutation paths matter before a read lease can be obtained:

1. `storage/src/stock19148.c:read_selection()` calls `publish_selection()` for
   a torn first selector, one valid selector, or disagreeing banks. The existing
   `open_backing()` opens the original file as `r+`.
2. `storage/src/exchange.c:ax_exchange_open()` calls
   `ax_exchange_resize_abort()` when a valid header records interrupted growth;
   that can restore BPB/header bytes. Normal path mounting may also publish a
   dirty header after a failed mount.

These are intentional normal-environment recovery behaviors. They are not
changed by this proposal, but `ax_exchange_stock_open(0)` therefore cannot be
used as proof of read-only F inspection. The future F adapter needs a strict
raw-read selector/header path and a no-repair volume opener. Interrupted growth,
bad or unconverged selector state and dirty volumes must be reported without
altering those bytes. The final raw backend must reject `write_at` during the
whole inspection, including failed open/mount/close paths; guarding only the
later AXMSTRE2 read lease is too late.

原厂 raw file 名称完整性与活动 FAT 逻辑树完整性仍是两个保证。已观测到两个不同 SFN
却报告同一 U+EEEE LFN 且内容相同的实例；F 不能去重或按内容匹配所有权。未解决的
名称证明只能诊断归档，不能成为转换/删除依据。

## Minimal next increments and tests

| Increment / 增量 | New surface / 新模块范围 | Reviewable acceptance / 可审查验证 |
|---|---|---|
| 1. Pure F boot policy | Abstract boot-evidence validator and non-return policy, no addresses | Missing/failed FS, all journal classes, missing identity/witness, unsupported wake reason and allocation failure stay recovery-only. |
| 2. Exact veneer fixture | Separate F entry assembly/profile and standalone ARM harness | Both original SP alignments; preserved registers/status; no fallthrough/return to manager restore, even after injected helper failures. Addresses require independent original evidence first. |
| 3. Independent build/patch roots | Dedicated source/linker allowlist and fixed manifest schema | No Catalog/identifier/hotkey/runtime patches; no external bank references; immutable fence has no writable section; explicit payload/stack ownership; allowed changed offsets only. |
| 4. No-repair source inspection | Read-only raw adapter and strict selector/header inspection | Every read/close/sync fault; growing/dirty/mismatched selectors; zero source `write_at` calls on success and all failures; no silently created FAT. |
| 5. Early service reachability | Dedicated early read-only original-OS probe | Before any user-source mutation, establish heap/key/display/FS/worker preconditions and watchdog/error behavior at the actual F boundary. |
| 6. F-owned transport | RAM-backed control/result channel with early quiet lifecycle | User data absent, active FAT removed, cable already attached, abrupt removal and interrupted restart remain diagnosable without restoring manager or saving stale objects. |

Only after these increments should a separately reviewed adapter publish v2
mutation intent or execute a plan. F installation readback of all system
replicas and an independent F startup witness are distinct acceptance records.
The final O restoration still requires the external durable terminal plan and
fresh device verification; neither no-journal F nor a host `flashed` statement
authorizes it. Physical boot/power-loss acceptance remains outstanding.
