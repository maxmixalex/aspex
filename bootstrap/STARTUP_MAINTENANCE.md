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
| `0x13B20C` | New gate, after restoration and before the first event dispatch |
| `0x13B212` | Displaced original call to event-queue dispatcher `0x1A79AF` |
| `0x13B260` | First explicit startup `key_wait(0)` call; this is later than event dispatch |
| `0x13B2C2` | Enters the primary main event loop |

The ten displaced bytes at `0x13B20C` are `296a6b4a10686cf0ccfb`.
The Thumb veneer preserves the original frame and callee-saved registers,
passes the restored manager in R5, loads its final handler into R1, and takes the stock retry
value from `[SP+12]`. It resolves the queue through `0x91AC`. After the gate
calls the original dispatcher exactly once, the veneer continues at the original
scheduler-pointer load at `0x13B216`. That instruction must remain unpatched:
the scheduler wait loop at `0x13B22E` branches back to it when its deadline is
negative. The ARM regression executes that original back edge, including a
clobbered R2 after the wait callback. It does not patch the key driver or call SAVE.
An independently started original-OS model observed SP `0x1142C` here, aligned
to four bytes. The veneer dynamically aligns the new C call to eight bytes and
then restores the exact original SP; the ARM test covers both incoming alignments.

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
context, rechecks the fixed bank and complete AXF, closes all files, then passes
the context as borrowed `ax_call.context` with zero arguments. The archive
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
It checks preservation/continuation, no-intent behavior, SHA-256 padding and
streaming, bounded inactive-bank copying, short reads/writes, close/sync errors,
record ambiguity, helper changes, one-shot consumption, interruption, cancellation
and rejection of ordinary dispatch pretending to be startup dispatch.

An independent original-OS model startup also observed all four registration,
restore, pre-dispatch and initial-key-wait points. The expected manager/queue/
handler register relations matched; the pre-dispatch surface had the expected
256×127 geometry, 86-byte stride and original vtable, and the scheduler was
empty. This observes the original boundary; it does not establish successful
execution of the new gate and archive helper in the original OS. Warm OFF→ON,
independent physical cold boot, original SAVE durability and physical power-loss
tolerance remain separate acceptance gates. Private firmware bytes and traces
are not part of the public source/package.
