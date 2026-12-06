# Startup archive diagnostics / 启动归档诊断

This contract supports an archive-only diagnostic helper. It does **not**
authorize native-file conversion or complete uninstall. Normal stock OFF/save
followed by an independent cold startup is the intended operational sequence,
but its original-OS boundary acceptance is still pending. The firmware's retry
value is not a hardware cold-boot flag. A successful original SAVE return is not
proof that all changed RAM objects reached persistent storage.

此接口只运行只读归档诊断工具，不授权转换原厂文件或完整卸载。预期流程是先回到
原厂界面，通过正常 OFF 保存，再进行独立冷启动。原厂执行边界仍须实际验证；启动
重试值不是硬件冷启动证明，原厂 SAVE 返回也不证明 RAM 中的改动已全部持久保存。

## Exact original-OS boundary

The profile is limited to the identity-checked Rev 19148 image with SHA-256
`7ffc5ddfa8990b8e282c660f5dd42f14eb00a956493e29a99a7d8493e0d0d602`.
The authoritative complete-image value is `STOCK_HVMI_SHA256` in
[`catalog/tools/build_hooks.py`](../catalog/tools/build_hooks.py); the builder
checks that identity and every displaced byte before producing firmware patches.

| Address | Observed static role |
|---|---|
| `0x13A8B0` | Only located pointer to primary-thread entry `0x13B10F` |
| `0x13B15C` | Calls the original filesystem initialization wrapper |
| `0x13B196` | Calls complete manager/settings/object restoration `0x10A8FD` |
| `0x13B1FC` | Invokes the optional saved-view restore callback |
| `0x13B20C` | Stage A, after restoration and before the first event dispatch |
| `0x13B212` | Displaced original call to event-queue dispatcher `0x1A79AF` |
| `0x13B24C` | Original creation of the `OTG_DET` USB monitor timer |
| `0x13B25E` | Stage B, after USB monitor creation and before initial `key_wait` |
| `0x13B260` | First explicit startup `key_wait(0)` call; this is later than event dispatch |
| `0x13B2C2` | Enters the primary main event loop |

The ten displaced bytes at stage A are `296a6b4a10686cf0ccfb`; at stage B
they are `0020fff7adfa2e2802d0`. Both Thumb veneers preserve the original
frame and callee-saved registers. With no actionable intent, A calls the
original dispatcher exactly once and continues at the original scheduler-pointer
load `0x13B216`; B only replays `key_wait(0)`, its comparison, and the matching
ESC/non-ESC continuation. The scheduler wait loop at `0x13B22E` branches back
to `0x13B216`, which must remain unpatched. The ARM regression executes this
back edge, including a clobbered R2 after the wait callback. No key driver or
SAVE call is replaced. An independent original-OS startup observed SP `0x1142C`,
aligned to four bytes. Both veneers dynamically align their new C calls to
eight bytes and restore the exact incoming SP.

A valid ARMED request is held in one 196-byte status-returning allocation at A.
No intent is consumed yet. The allocation saves the original R4, manager,
queue, handler, retry value and exact intent, with a CRC. A skips the initial
queue dispatch and scheduler drain but executes the original USB monitor setup
once. R4 carries a tagged allocation pointer; the otherwise untouched stock
`SP+12` slot independently carries its untagged owner. Before dereferencing it,
B checks both values, then the complete context, globals and original frame.
B requires worker 0, the original USB platform, no pending shutdown and the
exact active `OTG_DET` timer. It reopens the journal and helper, verifies them
again, and only then consumes ENTERED and invokes diagnostics. After the tool
returns, B frees the context, restores R4 and the retry slot, performs the
deferred original queue dispatch and scheduler drain, and calls the original
initial key wait. Ordinary no-intent call order is unchanged.

The tag check relies on this identified firmware's ordinary RAM/heap addresses
having their high bit clear. Stock's last R4 definition is the saved-view pointer
load at `0x13B1A4`, with no later R4 write before B. Manager construction initializes
that slot to zero; the typed Settings reader supplies an allocated payload pointer
through `0x165798` and callback `0x10A529`, which stores it at `0x10A600`. It is not
a pointer copied directly from serialized data or an error status. A nonzero
value has already been dereferenced by stock before A. This is a profile-specific
normal-state premise, not a guarantee after arbitrary memory corruption.

Mode 5, failed timer creation, allocation failure, changed intent/helper or
failed durable synchronization refuse diagnostics without inventing USB
initialization. Damaged context contents with a matching independent owner
are cleared and freed. A mismatched tag/owner is never dereferenced or freed;
the gate clears the tag, diagnoses the failure and retains any unprovable
196-byte allocation until OS restart. This avoids freeing an unrelated object.
On that exceptional path R4 and the retry slot become zero. The subsequent
original ioctl 44/43 getters overwrite the retry slot before its next read;
their fixed RTC descriptors and stores were checked in the identified image.

两阶段分别承担“暂停首个队列分发”和“等待原厂 USB 定时器完成初始化”。无待执行
意向时保持原分发、调度、定时器和按键调用顺序。有意向时，在第二阶段重新校验完整
记录与工具后才消费请求；定时器失败、内存不足或状态变化都不会绕过 USB 保护。
独立指针所有权不匹配时不释放未知地址，也不把带标记的 R4 交回原厂代码。
无意向路径中的 R4 来源已追至原厂 Settings 类型读取器分配的保存视图缓冲或零值；
最高位标记依赖已识别固件的正常 RAM/堆地址范围，不承诺任意内存损坏后的恢复。

`0x10A475` is only builtin App normalization in the middle of restoration.
It is not a safe replacement for this boundary. `0x13B212` already dispatches
queued events, so an arbitrary hook before the later first key wait would be too
late. The static call graph is not proof that all physical wake/reset variants
have the same lifecycle; separate original-OS cold and OFF→ON observations must
establish that distinction before making a cold-start acceptance claim.

## Intent and fixed helper banks

The permanent shim owns two fixed helper banks, `AXMH0.axf` and `AXMH1.axf`,
and two fixed intent slots, `AXMI0.dat` and `AXMI1.dat`. These are original
filesystem files, separate from public FAT paths. Ordinary application paths
cannot select an original name through this interface. With no ownership
journal, a pre-existing helper-name file is treated as a conflict and retained.

The 160-byte little-endian intent contains magic/format/length, a monotonic
sequence, phase, archive-only mode, revision, helper length/version/bank,
minimum Runtime, zero flags, a 16-byte nonzero operation nonce, helper SHA-256,
a zero expected-manifest field, status, reserved zeros and CRC32 over bytes
0–155. SHA-256 binds exact tool bytes; it is not a signature. The nonce and
sequence correlate a request and its receipt; the nonce is not an authentication
secret or a claim of secure randomness. Sequence exhaustion and ambiguous
equal-sequence records are rejected.

| Phase | Value | Meaning |
|---|---:|---|
| ARMED | 1 | Validated helper requested for the next primary restore |
| CANCELLED | 2 | Request cancelled; no automatic execution |
| ENTERED | 3 | Request durably consumed before invoking Runtime |
| COMPLETE | 4 | Diagnostic invocation returned success; host archive proof remains separate |
| FAILED | 5 | Runtime loading or diagnostic invocation failed |
| PREPARING | 6 | Owns an interrupted helper copy; never executable |

Arming accepts a synchronous bounded source reader. It validates the AXDG
identity, writes PREPARING, copies to the inactive helper bank in at most
512-byte chunks, closes it, reads it back, verifies SHA-256 and exact EOF,
flushes original caches/media, reopens and verifies the helper again, and only
then publishes ARMED through the other slot with exact write/readback/close,
successful synchronization and reopened readback checks. Loaded intent records
also require a successful barrier and reopened comparison before they grant
ownership, idempotent cancellation or execution. The prior bank remains intact.
The source callback is not retained. A later cancellation or rearm detected
after the source copy prevents stale publication.

At startup, absent slots cause no writes or Runtime loading. Damaged/ambiguous
records, missing or changed helpers, unsupported modes, short I/O, close errors
and failed synchronization prevent automatic invocation. ENTERED and interrupted
PREPARING records do not automatically retry. The user can re-arm through a new
explicit Shell operation. A valid ARMED request becomes ENTERED durably before
the private Bootstrap dispatch grants its startup capability. A pre-mutation
cancel becomes CANCELLED; other returns become COMPLETE or FAILED. Bootstrap
loading failures remain distinct from same-valued helper status codes.

双槽记录只保护 Aspex 的意向与工具文件。ARMED 必须经过工具完整读回校验；启动前先
持久写入 ENTERED，因此中断后的下一次启动不会自动重复运行。记录损坏、工具缺失、
写入或关闭失败时保留原数据，并显示诊断信息。取消和重新准备是明确操作；任何字段、
阶段或散列值都不能授予原厂文件转换权限。

## ABI and read-only limit

Bootstrap ABI 1.4 keeps the 32-byte ABI 1.3 prefix and appends `maintenance_arm`
and `maintenance_cancel`, for a 40-byte API. The Shell checks the full new
length before using these callbacks. Successful arming closes its FAT source
and returns to the original UI; it does not call the destructive stock SAVE
routine inside a live Runtime invocation.

The private startup request is operation 7, kind ARCHIVE_ONLY, with capability
16 present only for this invocation. Its 96-byte `ax_boot_cold_context` states
origin PRIMARY_RESTORE and phase ENTERED, plus the stock retry value, consumed
sequence, helper bank/length/version, nonce and SHA-256. Runtime validates the
context, rechecks the fixed bank and complete AXF, and closes those files. It
passes a private `ADG1` wrapper as borrowed `ax_call.context` with zero arguments;
the wrapper retains the 96-byte startup context and synchronous bounded archive
callbacks. The supported helper has no ordinary file or update API in this
invocation. Its Runtime-owned FAT writer and USB lease must finish cleanup
before the helper/Runtime can be unloaded and deferred stock dispatch resumes.
See the [MSC archive contract](../migration/MSC_ARCHIVE.md). The archive
helper identity is AXDG (`0x41584447`), distinct from historical AXUN tools.

The dedicated archive build omits conversion and purge paths. No live-state
expected manifest has yet been established. Even with a normal OFF and a fresh
startup, a short original SAVE write could have lost RAM changes; an external
archive of only the later files cannot establish those missing bytes. Future
conversion must define the accepted preservation point precisely. It may take
normal stock OFF plus independently observed cold startup as an explicit
prerequisite and preserve the complete resulting persistent-file state; that
does not prove every preceding RAM edit survived stock SAVE. A stronger claim
about all pre-OFF RAM changes would require a verified live-state expectation
and cold-read comparison. Startup writes, background SAVE, exclusive access and
non-return after mutation still need separate checks before any apply mode is
enabled. This implementation rejects nonzero manifest/flag fields rather than
silently treating them as future authorization.

## Evidence and remaining acceptance

[`check_startup_gate.py`](tests/check_startup_gate.py) executes the production
ARM code and the exact replacement Thumb veneer with bounded service fixtures.
It checks both real veneers, their original intervening timer instructions,
ESC/non-ESC continuations, both incoming stack alignments, original scheduler
back edges, no-intent call order, USB failure branches, ownership faults,
allocation failures, SHA-256 padding and
streaming, bounded inactive-bank copying, short reads/writes, close/sync errors,
record ambiguity, helper changes, one-shot consumption, interruption, cancellation
and rejection of ordinary dispatch pretending to be startup dispatch.

An independent original-OS model startup also observed all four registration,
restore, pre-dispatch and initial-key-wait points. The expected manager/queue/
handler register relations matched; the pre-dispatch surface had the expected
256×127 geometry, 86-byte stride and original vtable, and the scheduler was
empty. A later independent startup also observed worker 0 and the default USB
platform at both boundaries, an absent monitor before the first dispatch and
the correctly initialized active monitor before the initial key wait. This
observes the original boundaries; it does not establish successful execution
of the new two-stage gate and archive helper in the original OS. Warm OFF→ON,
independent physical cold boot, original SAVE durability and physical power-loss
tolerance remain separate acceptance gates. Private firmware bytes and traces
are not part of the public source/package.
