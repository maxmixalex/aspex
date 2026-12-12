# Complete removal transaction v2 / 完整卸载事务 v2

**The pure codec, abstract journal and isolated diagnostic fence are implemented;
complete removal is not.**
The reviewed wire layout below has independent C/Python contract tests. The
diagnostic fence has separate build roots and an offline image builder in
[`finalizer/`](../../finalizer), with no linked journal or apply operation. Its
working payload, original-filesystem transaction adapter and apply workflow remain
design work, with no complete-removal or original-OS acceptance claim. Existing archive and
semantic-tree code remains unchanged.

**纯 codec、抽象 journal 与独立诊断 fence 已实现，完整卸载尚未实现。** 二进制布局
已有独立 C/Python 合约测试；诊断 fence 有独立构建与离线镜像工具，但未链接 journal
或 apply。工作载荷、原厂事务适配及 apply 流程仍在设计中，没有新增删除入口，不能
代表完整卸载、原厂模型或真机验收。现有 v1 归档和 AXMSTRE2 保持原样。

The strict removal path uses a dedicated, identity-pinned **finalizer firmware
F**, installed through the original updater. Its startup fence is independent
of every user-filesystem file. With no valid transaction journal it enters
diagnostics/recovery only: it never ensures an Aspex Catalog entry, restores a
Runtime bank, restores ordinary user objects or dispatches their normal UI.
Restoring the pinned original firmware **O** finally removes this fence.
Keeping a disable journal under the ordinary Aspex firmware **S** is a separate
logical-disable operation and cannot be called complete removal.

严格卸载采用经原厂 updater 安装并锁定身份的 finalizer 固件 F。其启动隔离不依赖
任何用户文件：journal 缺失或损坏时只能诊断/恢复，不能自动创建 Aspex 入口、恢复
Runtime、反序列化普通用户对象或进入原厂交互。最后刷回锁定原厂固件 O 才移除该隔离。
在普通 Aspex 固件 S 下保留停用 journal 的路线只能叫逻辑停用。

## Why the existing path cannot authorize apply / 现有路径的边界

- AMI1 records accept only ARCHIVE_ONLY and require `expected_manifest` and flags
  to be zero. AXDG builds contain no conversion or purge implementation. Preserve
  both restrictions permanently; do not reinterpret an old reserved bit.
- AXMSCAP1 embeds ACM1 provenance from PRIMARY_RESTORE. A finalizer before object
  restoration has a different origin and needs a new v2 proof/capture envelope.
  Existing bounded payload framing and hashing can be reused, not a false v1
  startup identity. A v1 receipt can be archived as evidence; changing
  `conversion_authorized` never makes it an authorization.
- The current stage A/B gate follows object restoration at `0x13B196`. A torn
  replacement of `calc.settings` could reach the original loader before that
  gate. Apply needs an independent fence **before deserialization**.
- The existing USB quiet lease concerns the original USB worker. It does not
  prove that every earlier startup writer or background SAVE is suppressed.

AMI1、AXDG、AXMSCAP1 和旧 JSON 回执永远只读。v2 使用独立 magic/schema/context，
不能通过翻转字段把旧归档升级成授权。当前晚期 gate 也不足以恢复中断的类型文件写入；
早期反序列化隔离和独立 USB/写入静默边界是新前置条件。

Static research identifies `0x13B160` after the filesystem wrapper and
`0x13B17E` after keyboard/display preparation but before manager restoration as
**candidates**, not validated hooks. At the first point a keyboard queue is not
yet available; OTG_DET has not been created at either point, while an earlier USB
worker/HID path may exist. The implementation should consume abstract boot
evidence, not accept those addresses or an unproved status bit as permission.

静态候选是“捕获 FS 返回状态”与“早期可交互 fence”两个点；必须分别验证原函数时序、
返回值、队列、USB worker、DMA 和写入静默，不能直接套用现有晚期 quiet 检查。

## Preservation point and boot evidence / 保存边界与启动见证

The first supported preservation claim should be the complete persisted state
observed after the user's normal original-OS OFF and an independent startup.
It must explicitly avoid claiming that every earlier RAM edit survived stock
SAVE. The original typed writer can ignore a short write. Tests of dirty
Home/Ans/App/Program/Note state remain necessary evidence for the intended
procedure; a stronger all-RAM guarantee would require a live expected manifest.

第一版保存承诺应明确限定为：正常原厂 OFF 后独立启动所观察到的完整已持久化状态。
不能承诺所有先前 RAM 改动都绕过了原厂短写问题。dirty 状态实际保存测试仍是操作流程
的证据；若要保证所有 RAM 状态，则还需独立 live expected manifest。

Before the first replacement or purge, require **both**:

1. Original-updater readback of all three system replicas equals exact F.
2. A separate startup actually executes F's pre-deserialization fence, reports
   its exact build identity and transaction-bound boot challenge, and establishes
   filesystem/input readiness plus independently validated quiescence. The host
   records the independent restart separately from the flash receipt.

设备不得把主机的“flashed=true”当作第二项。新的设备端执行路径生成启动见证；主机
保存独立重启的操作证据并校对挑战。sequence、nonce、固件哈希和挑战用于关联与完整性，
不是设备身份认证、签名或密码学冷启动证明。当前原厂 retry 值仍不解释为冷启动标志。

F must remain bootable and self-contained after every Runtime/helper/container
file is removed. Its executor and minimum diagnostics therefore live in the
system image; loading the old mutable AXUN artifact is not a shortcut.

## Firmware identity allowlist / 固件身份允许表

Every concrete job binds exact complete-image hashes, original revision and
system-drive geometry. `S` and `F` below are placeholders for approved artifacts,
not filenames, version ranges or an arbitrary image supplied by the host. O is
the pinned original Rev19148 image from the compatibility profile. The current
diagnostic-only fence image cannot perform this transaction; no transaction-capable
F artifact has been built or accepted by this proposal.

| Observed replicas / 当前系统副本 | Permitted operation / 允许操作 | Required gate / 必要门禁 |
|---|---|---|
| All S | Install exact F; no original data mutation / 安装 F，原数据不变 | Normal OFF, verified job/backup preparation, original updater |
| S/F mixture during installation | Resume that exact S→F update or stop / 仅续传同一更新或停止 | Full replica inventory; never apply while any S replica may remain |
| All F, no independent F startup witness | Diagnose or restart / 诊断或独立重启 | Flash readback alone is insufficient |
| All F, witnessed early fence, healthy job | Capture/verify; later explicit transaction operations / 捕获校验及事务 | Fresh native inventory, AXMSTRE2, external backup, local confirmation |
| F with no/damaged journal | Recovery diagnostics only / 仅恢复诊断 | Absence is not success or permission to restore O |
| F/O mixture during final restoration | Resume exact F→O; no more data mutation / 仅续传恢复 O | Externally retained terminal plan, fresh terminal-state check, accepted updater session |
| All O, not yet independently booted | Verify firmware and cold boot / 校验并冷启 | Do not claim completed user-data acceptance yet |
| All O plus independent stock boot, ordinary save, second cold boot | Completion evidence / 完成证据 | Retained user objects work; platform artifacts remain absent |
| Any other image, geometry, unknown replica state | Stop / 停止 | Reviewed recovery procedure; no guessed fallback |

The finalizer is installed and independently witnessed **before any original
user data changes**. Consequently, later power loss during F→O can leave only F
or O boot choices. F stays fenced; O sees already verified stock-compatible data.
A surviving ordinary Aspex S replica is forbidden at that point.

首次原数据变更前先完成 F 的三副本校验和独立启动。最后恢复中断时只能留下 F/O 组合：
F 继续隔离，O 只读取已经验证为原厂兼容的数据，不能残留会重新 ensure Aspex 的 S。

The default `tools/model_deploy.py` preflight still requires every replica to
match the complete base image. Its opt-in [model journal V1](model-deploy-journal-v1.md)
now implements a bounded host continuation protocol for positively recognized
Bootstrap builds with matched image/build receipts: exact complete drive table and replica preimages, derived changed-sector
batches, external durable intent before each C123 batch, and complete target
readback. Only the recorded pending extent may contain torn bytes. Synthetic host
fault contracts cover the implementation; actual original-model acceptance is
still separate. V1 explicitly refuses exact-stock targets and Bootstrap removal,
so mixed F/O restoration in the table above remains a required future gate with
immutable terminal-state and user-data proofs. The existing exact-stock migration
receipt requirement is unchanged.

默认 updater 主机流程仍要求三个完整 base 副本。可选 model journal V1 只允许同一已绑定
任务的非原厂目标续传：精确 drive 表与各副本前像、推导的变更扇区、每批写前外部持久
intent、完整目标读回。仅当前 pending 范围可含撕裂字节。现有验证为合成主机故障测试，
原始模型组合验收仍需单独完成；V1 明确拒绝恢复原厂及移除 Bootstrap，不能用来放行
上表 F/O 混合状态或代替用户数据和 terminal 证明。

## Device state machine / 设备状态机

Errors preserve the last durable phase and cursor. A diagnostic error field is
not a new grant. Once AUTHORIZED is durable, cancellation means stopping inside
the fence; it never returns to the old Shell, ordinary event dispatch or SAVE.

| Phase | Meaning and next condition / 含义与下一门禁 |
|---|---|
| NO_JOB / 无事务 | F's immutable fence. May begin diagnostics or prepare a new exact job; never infer completion from absent slots. |
| PREPARING / 准备 | Own only newly created, exact transaction-control files. Verify firmware/witness; reserve space; no typed replacement or purge. |
| CAPTURED / 已捕获 | Complete v2 native capture, strict name identity, immutable plan/redo files and predeclared MSC slots exist and pass sync/reopen checks. |
| BACKUP_VERIFIED / 外部备份已校验 | Host copied all native data and the active logical FAT tree to another filesystem, fsynced/reopened/hashed it, and durably retained the v2 job. |
| AUTHORIZED / 已确认 | After safe eject, device crosses back into its quiet boundary, independently rechecks current native sources and AXMSTRE2, validates v2 request, and receives local confirmation of the exact plan. Publish this grant durably. |
| APPLYING / 应用中 | One action has a durable pending descriptor before its first write. Complete exact write/close/sync/reopen/content+attribute verification before advancing the cursor. |
| DATA_VERIFIED / 原数据已校验 | Every retained original file equals its planned result; no native class or bound command remains; canonical entry and settings name/count agree. Active FAT and recovery material still exist. |
| FINAL_PURGE_READY / 终态清理准备 | Host has fsynced ACK, J0, the exact capsule and expected J1. Device revalidates after safe eject and durably publishes J1 binding the expected capsule SHA **before** creating that capsule. Missing/partial capsule may be reconstructed from the still-available exact bytes; no cleanup starts here. |
| FINAL_PURGING / 终态清理中 | Apply the bounded remaining exact allowlist, with active FAT and capsule late. Every unlink requires durable intent, exact identity or authorized already-absent postcondition, sync and reopened absence. |
| TERMINAL_SEALED / 终态已封存 | All planned user-filesystem changes are verified; only the two new transaction slots remain. Mirror the complete terminal record, then remove those exact slots. |
| NO_JOB after terminal deletion / 终态后无事务 | Same immutable F fence as initial NO_JOB. External terminal evidence plus a fresh read-only inventory establishes which case this is. Then restore O. |
| CANCELLED / 已取消 | Only before AUTHORIZED, and only after proving original user data is unchanged. F remains fenced. A separately reviewed exact-S rollback is recovery, not complete uninstall. |

Proposed serialized values are PREPARING=1, CAPTURED=2, BACKUP_VERIFIED=3,
AUTHORIZED=4, APPLYING=5, DATA_VERIFIED=6, FINAL_PURGE_READY=7, FINAL_PURGING=8,
TERMINAL_SEALED=9 and CANCELLED=10. NO_JOB is an observation of absent slots,
not a serialized phase or completion result. Error status never changes the
underlying phase into a safe-to-return state.

The operation plan must classify every observed original file. It has a stable
order and exact UTF-16 name, attributes, size and before/after digest for every
replacement or ordinary unlink. Canonical `Aspex.hpapp` removal is the narrow
60-byte structural exception already documented in PLATFORM_REMOVAL.md; its
settings name/count transform must also match. User Notes and Program source
remain preserved unless independently and explicitly selected under a supported
policy. No prefix cleanup exists.

计划覆盖完整原文件清单，按稳定顺序逐项绑定名称、属性、长度及前后散列。标准入口
仅允许既有精确结构例外，并同时验证 settings 修改。不得用 Catalog 析构或普通 SAVE
代替原始文件事务，也不能删除用户源码文本来假装清除已编译绑定。

## Per-file interruption semantics / 单文件中断恢复

The old helper's sequential raw `"w"` replacements are not an atomic transaction.
Reuse its typed/value converters, but not its apply loop as the recovery engine.
Before-images and exact redo bytes stay in the verified active FAT archive/plan
and external backup until DATA_VERIFIED. A durable pending action is written
before truncation. The early F fence prevents an interrupted file from reaching
the original deserializer.

| Target after restart / 重启后目标 | Recovery / 处理 |
|---|---|
| Exact before-image, no pending action | Still unmodified; no implicit write grant |
| Exact before-image, matching durable pending action | Revalidate plan/redo/source and perform only that action |
| Exact planned after-image, matching pending action | Sync and independently reread, then record completion; do not transform twice |
| Partial/absent replacement, matching pending action | Redo from the exact verified postimage under F; preserve the archived before-image |
| Absent unlink target, matching durable pending unlink | Verify expected absence and advance; never reinterpret an arbitrary missing file as authorization |
| Different target without its pending action, changed unlisted file, unresolved name identity | Stop in recovery; never guess that it is a torn write |

Supporting redo requires proven original-file creation/attribute semantics as
well as exact writes and EOF checks. If the available primitive cannot restore
the specified attributes after an interrupted creation, that action is blocked.
Do not rely on typed writer success alone; it may ignore short writes.

原始文件重做还需验证“中断新建后恢复属性”的真实契约。没有足够 primitive 时必须
阻塞该操作，不以写入返回值代替内容、长度、属性与刷新后的独立读回。

The v2 journal/capsule are themselves generated original files. Their changes
must be an **explicit exact control transition set**: fixed names, transaction
ID, format, length, previous bytes and newly committed bytes. The initial raw
archive retains their initial bytes. All other original files still compare
exactly. Ignoring an `AX` prefix or treating the old native stream SHA as a
current inventory would miss real mutations.

### Original-file identity is more than a reported LFN / 原文件身份不等于 reported LFN

A current original-OS capture observed source ordinals 158 and 175 both reported
as UTF-16 `eeee` (U+EEEE), while successful reads used two distinct short aliases,
`îÿ~1.HPA` and `îÿeOE_~1.HPA`. Both payloads were 30 bytes with equal SHA-256. The
current host parser refused the duplicate reported name. This is a name-identity
blocker, not permission to deduplicate equal content or discard one ordinal.

The v2 native identity record must preserve the capture ordinal/enumeration
evidence, exact reported UTF-16 name and status, raw observed short alias and
actual opened name, attributes, length, content digest, and an explicit name-proof
classification. Where raw LFN/SFN evidence exists, bind the complete chain and
its checksums/entry identity. Treat ordinals and raw entry locations as capture
evidence, not stable lookup keys after deletions. A short alias can also be
reused, so it is not sufficient by itself to authorize a replacement.

Names must be re-resolved and independently compared against the complete
manifest at each relevant mutation boundary. An unresolved reported-LFN collision
or missing original-name proof blocks typed transformation and purge, even when
the two aliases identify distinct readable payloads. No filename-keyed map may
collapse these records. A separately reviewed identity format is required before
any such case can become eligible for mutation.

实际捕获已出现“相同 reported LFN、两个不同 SFN、相同内容”的情况。v2 必须绑定枚举
证据、SFN/实际打开名称及名称证明，不能只用 LFN 或内容 SHA 建字典去重。ordinal 和
目录位置仅是本次捕获证据，删除后不保证稳定；SFN 也可能重用。身份未解决时继续允许
保留诊断材料，但不得转换或删除。

## Terminal deletion and power loss / 最后删除与掉电

The last journal cannot serve as both the only boot fence and a file that must
disappear. F provides the independent durable fence. Before active FAT deletion,
the device must have all remaining instructions in an independently checked,
bounded original-filesystem capsule or in RAM with a durable capsule-backed
pending action. F's code must not depend on a Runtime/helper bank slated for
deletion. The active container is closed/unmounted and no USB/DMA/file handle
may still reference it.

Active-container identity is the exact selected original name, size, bank,
volume/selector generations and AXMSTRE2 header. Its external guarantee remains
**logical-tree**, not a raw FAT/NAND image. A physical/slack-byte restoration
claim would require a separate raw image. The inactive container and selector
anchor remain ordinary explicitly archived purge items.

The captured descriptor is immutable evidence, but its volume generation cannot
be required to stay literally unchanged: ordinary FAT writes and host begin/eject
advance it. Current name, allocated size, bank, logical capacity and selector
ownership must remain the permitted identity. Record and check generation
changes against the known ownership lifecycle, then independently recompute
AXMSTRE2 after safe eject. A generation match alone is never a content proof;
an unplanned selector/capacity change invalidates the job.

活动卷删除前关闭所有 FAT、USB、DMA 引用，且后续执行不再依赖待删的 Runtime/helper。
活动容器的备份承诺仍是逻辑树；不能用名称/容量/语义根冒充原始 FAT/NAND 全字节镜像。
正常写入和 MSC 交接会改变 volume generation，不能误要求它始终等于捕获值；必须
核对稳定身份、明确记录代际变化，并在安全弹出后重新验证内容树。

| Power-loss point / 掉电位置 | Restart behavior / 重启语义 |
|---|---|
| During S→F | User files untouched. Resume/recover that firmware installation; no data apply. |
| After flash readback, before independent F witness | F stays diagnostic; no replacement/purge grant. |
| During an original-file replacement | F fences before deserialization; repair only the journaled pending action from verified redo. |
| During journal publication or failed sync | No new action grant. Reopen after a successful barrier; damaged/ambiguous slots enter recovery. |
| After active FAT unlink, before progress commit | Pending action plus retained terminal capsule proves the allowed absent postcondition; no attempt to create a replacement FAT volume. |
| After capsule unlink | A durable self-contained terminal continuation must already describe the only remaining journal removals. |
| Between deleting journal 0 and journal 1 | Remaining terminal seal identifies the final cleanup; F stays fenced. |
| After deleting both journals, before O update | F still stays fenced with no automatic Catalog/Runtime creation. External terminal job plus fresh read-only verification permits O restoration. |
| During F→O | Only F/O replicas may exist. F remains fenced; O reads already verified stock-compatible files. Resume updater separately. |
| All O written, before first independent stock boot | Firmware result only; user-data cold-start acceptance is still pending. |

NO_JOB is deliberately ambiguous. It can mean F has just been installed with
native objects still present, or that final cleanup finished. **Never permit O
merely because the journal is absent.** A no-journal restoration needs the
external terminal plan/result and a fresh full retained-file/absence check plus
zero-native-dependency classification. Without those, diagnose; do not flash.

无 journal 不能直接刷 O：它也可能是尚未处理原生对象的新 finalizer。只有外部终态
计划/结果与设备重新完整只读核对一致，且无原生依赖，才进入原厂恢复。回退 S 是独立
恢复路线，不能被记作完整卸载。

After the active FAT disappears, its ordinary MSC channel is gone. A complete
user flow therefore needs a small, independent finalizer control/result channel.
The proposed hardware-friendly implementation is a bounded RAM-backed
maintenance MSC volume: fixed control records and a read-only result, no
user-data backing file. It may also support the finalizer's no-journal read-only
inventory check. The existing file-backed MSC adapter does not provide this yet.
An external pre-final receipt is retained before deletion; a lost volatile final
message is recovered by inspecting current state, not by claiming success from
an old acknowledgment.

活动 FAT 删除后不能再向它写最终回执。后续需要独立的小型 RAM 维护 MSC 通道或另一
经过验证的真实硬件通道；这里只提出固定记录/只读结果方案，不声称现有 MSC 已支持。
最后消息掉电丢失时应重新只读核对当前状态，不能拿旧确认充当已删除的证明。

## Proposed 512-byte journal / 拟议 512 字节 journal

Suggested fixed names are `AXUR0.DAT`, `AXUR1.DAT`; the terminal capsule name is
provisionally `AXUCAP.DAT`. These names are not yet reserved by production code.
An existing file without exact ownership proof is a conflict, never a target to
truncate. All integers are little-endian; all reserved bytes must be zero.

| Offset | Bytes | Field / 字段 |
|---:|---:|---|
| 0 | 8 | `AXURJNL2` |
| 8 | 4 | Format 2 |
| 12 | 4 | Record bytes 512 |
| 16 | 4 | Monotonic generation; no wrap |
| 20 | 4 | Phase from the explicitly approved enum |
| 24 | 4 | Operation kind: complete removal only |
| 28 | 4 | Flags, zero in the first version |
| 32 | 16 | Transaction ID |
| 48 | 4 | Capture sequence |
| 52 | 4 | Bound finalizer boot sequence |
| 56 | 4 | Next/pending operation ordinal |
| 60 | 4 | Total planned operations |
| 64 | 32 | Immutable plan SHA-256 |
| 96 | 32 | Complete native capture SHA-256 |
| 128 | 32 | AXMSTRE2 canonical-header SHA-256 |
| 160 | 32 | External backup receipt SHA-256 |
| 192 | 32 | Exact active-container identity descriptor SHA-256 |
| 224 | 32 | Finalizer complete-image SHA-256 |
| 256 | 32 | Pinned original target image SHA-256 |
| 288 | 32 | Expected terminal recovery capsule SHA-256, bound before creation |
| 320 | 32 | Independent finalizer startup witness digest |
| 352 | 32 | Consumed v2 confirmation/authorization-record digest |
| 384 | 32 | Expected/verified terminal retained-inventory digest |
| 416 | 32 | Previous complete journal-record SHA-256 |
| 448 | 32 | Pending action descriptor SHA-256; zero when no action is pending |
| 480 | 4 | Last diagnostic status; never permission |
| 484 | 4 | Number of typed/canonical actions before DATA_VERIFIED |
| 488 | 20 | Reserved zero |
| 508 | 4 | CRC32 of bytes 0..507 |

Bindings become available at the following stages. Each named binding must be
nonzero from that stage onward and zero before it; once introduced it can never
be replaced. This includes the initial authorization digest, which is not
replaced by the terminal ACK. Nonzero means present, not authenticated.

| First stage / 首次阶段 | Newly fixed fields / 首次锁定字段 |
|---|---|
| PREPARING | Transaction ID, independent F boot sequence/witness, F/O image digests, initial active-container descriptor. Capture sequence, plan/counts, native/tree, receipt, authorization, terminal inventory and capsule bindings are zero. |
| CAPTURED | Capture sequence, plan/native/tree digests, total action count and typed prefix count. |
| BACKUP_VERIFIED | External backup receipt digest. |
| AUTHORIZED | Initial v2 authorization digest. |
| DATA_VERIFIED | Independently verified terminal retained-inventory digest. The immutable plan determines which retained objects this projection covers. |
| FINAL_PURGE_READY | **Expected** capsule digest, durably committed before capsule creation. |
| FINAL_PURGING | No new immutable binding. Entry requires the actual independently reopened capsule SHA to equal the expected digest. |

Generation 1 is PREPARING with zero previous-record SHA. Every subsequent
generation is exactly one higher, with SHA256 of the complete prior 512 bytes;
zero, skipped generations and wrap are rejected. Diagnostic changes and exact
checkpoints are new chained generations; they cannot change phase, cursor,
pending action or any binding as a side effect. CANCELLED is reachable only
from PREPARING/CAPTURED/BACKUP_VERIFIED and retains precisely the bindings of
that predecessor. CANCELLED and TERMINAL_SEALED permit only chained diagnostic
checkpoints, never a new job or backward transition.

Counts, ordinals and transitions are checked before publication. A pending descriptor
is a plan record, not a hash of the journal file containing that descriptor.
Terminal self-removal uses the exact terminal seal bytes and fixed owned roles;
it must not create a self-referential hash.

两个槽可含完全相同的终态 seal；同代际不同字节是冲突。相邻正常代际必须连接前一完整
记录散列。缺失、短读、I/O 错误、损坏、不同事务以及同代际冲突必须区分。损坏槽不得
通过选择较旧有效记录自动退回“可取消/可正常返回”的状态。

Recommended initial loader policy: expose a surviving valid record for
inspection, but any present damaged/ambiguous slot yields RECOVERY_REQUIRED,
not an action grant. Explicit journal repair from the externally retained exact
job is a later operation with fresh source-state validation. This trades some
automatic recovery for a smaller auditable first core. Empty slots always mean
NO_JOB inside F's fence, never normal boot or successful removal.

Loaded records require a successful original cache/media sync and independent
reopened comparison before use. Publishing compares the caller's expected old
pair, writes the inactive slot exactly, checks close/readback, syncs, reopens and
compares again, then rereads the complete pair. Reentrant/cached/stale callbacks
cannot publish over a newer state. Sequence exhaustion stops instead of wrapping.

The abstract first implementation starts only after both slots are exactly
absent across a sync/reopen comparison. It writes generation 1 PREPARING into
slot 0, verifies it, then generation 2's identical chained PREPARING checkpoint
into slot 1 and verifies the whole pair. Interruption after the first slot gives
SINGLE/inspection, not an automatic fresh-start or terminal grant. A later
explicit repair workflow is intentionally outside this core.

All publications copy the expected snapshot, next record, verifier evidence and
backend callbacks before invoking the backend. The guard is per journal object;
it is not isolation against malicious memory writes or a lock across multiple
objects. The future adapter must establish one exclusive storage lease and exact
ownership of the two files. It must distinguish exact absence from I/O failure,
and its close callback must consume the handle even when reporting an error, or
keep its own recovery-only lease. The abstract tests use no original OS API.

两槽初始化先确认两文件都精确不存在，并跨 sync/reopen 再确认；然后分别写入代际 1
与链接的代际 2 PREPARING。第二槽完成前中断只得到 SINGLE 检查状态，不自动重建或
授予清理权限。现有损坏槽、不同事务、代际跳跃和同代际非终态镜像均阻止发布。显式
修复仍需后续评审；缺失不能被解释为卸载完成。两槽一起被替换成历史上完整有效的一对
不能仅凭 CRC/链检测，最终还依赖外部终态计划、固定 F fence 与设备重新核验。

### Avoid receipt cycles / 避免回执自引用

Keep the external **backup** receipt digest immutable in the journal. Do not
replace it with a final receipt that hashes that same journal. One workable
terminal handshake is:

1. Device publishes DATA_VERIFIED J0 and exposes its exact bytes/digest.
2. Host constructs ACK binding J0, the exact terminal plan and retained result,
   then the exact capsule carrying ACK and the immutable terminal subset.
3. FINAL_PURGE_READY J1 is deterministic from J0 and the capsule SHA. Host
   fsyncs ACK, J0, capsule and expected J1 externally before sending ACK through
   the exact control slot.
4. After safe eject and fresh checks, device requires J0 unchanged and durably
   publishes exactly J1 **before creating the capsule**. J1 is write intent.
5. Only then create the exact owned capsule, sync and independently reopen/hash
   it. READY→FINAL_PURGING requires actual capsule SHA == J1's expected SHA.

ACK binds J0, **not J1**, so there is no cycle. J1 binds the capsule containing
ACK; the initial authorization digest remains unchanged. If power fails in
READY, missing/partial capsule may be rebuilt from the still-available exact
bytes. Without READY an orphan capsule is neither owned nor a grant. The terminal
record's own deletion is checked against its full current bytes without placing
its own hash inside itself.

The proposed first limits are 65,536 total planned actions and at most 64 terminal
purges. The typed/canonical prefix count must not exceed total actions. The
cursor is the next action; APPLYING is restricted to the typed prefix and
FINAL_PURGING to the remaining suffix. A zero-length prefix can move from
AUTHORIZED to DATA_VERIFIED after the same full postcondition verification.
Each action first sets a nonzero pending descriptor at the unchanged cursor;
only its verified completion clears that descriptor and advances by one.
Terminal journal self-removal is outside this cursor and uses the terminal seal.
Generated capsule self-removal refers to the exact capsule digest already bound
in the journal, rather than placing the capsule's own digest inside its plan.

首个 PREPARING 只写此时已取得的 F/O、独立启动见证和初始活动卷身份；尚未生成的
plan/native/tree/receipt 必须为零。各摘要按上表首次进入阶段时锁定，之后不能替换。
首次 pending 与完成必须占两个代际：先在同一 cursor 发布 pending，核验后清零并且
cursor 只加一。阶段变化不同时推进 cursor。诊断状态变化也必须完整连链，不能跳阶段。
READY 首先持久化的是预期 capsule 摘要；只有随后实际创建、同步、重新打开所得摘要
一致才允许进入 FINAL_PURGING。READY 中断可补做 capsule；没有 READY 的孤儿不授予
所有权。这里的 evidence 参数只是未来受信任验证器的输入，codec 本身不会验证设备、
外部备份、动作后置条件或主机权限。

## Pure modules and remaining integration / 纯模块与后续集成

The current implementation contains only the following pure protocol and
abstract-journal code. No original addresses, deletion callback,
runtime entry, real flash operation or old-receipt-to-grant adapter is included.

| Implemented module / 已实现模块 | Responsibility / 职责 |
|---|---|
| `migration/include/ax_removal_protocol.h` | Fixed constants, 512-byte wire offsets, phases, typed errors and bounded digest/count fields; no public SDK ABI change |
| `migration/src/removal_codec.c` | Explicit little-endian parse/encode, CRC, reserved/phase checks, immutable transaction binding and legal-transition validation |
| `migration/removal_protocol.py` | Independent host codec and identical transition rules; immutable v1 refusal; golden malformed-wire vectors |
| `migration/include/ax_removal_journal.h` + `src/removal_journal.c` | Abstract exact-read/write/close/sync backend, pair classification, stale-owner check and durable publication; not bound to stock APIs yet |
| C/Python tests | Cross-language byte identity, every field boundary, phase/cursor matrix, generation conflicts, torn writes, short I/O, close failures, sync failures with readable cache, reentrancy, old-slot rollback and repair-required classification |

The subsequent separately reviewed increments are: immutable plan/capsule codec
and strict native-inventory comparator; finalizer boot evidence and early fence;
RAM control/result transport; reversible per-file redo executor; terminal purge
executor; original-updater interrupted-restoration protocol; and independent
original-OS/physical acceptance. The existing typed converters, name classifiers,
SHA/CRC, AXMSTRE2 verifier and non-formatting system-update evidence are reused
within their proved scopes.

后续才逐项接入 plan/capsule、严格原清单比较、早期 fence、RAM 通道、文件重做、终态
删除以及 updater 中断恢复。每项单独评审并验证，不能因 codec 测试通过而启用卸载。

Known hard blockers remain explicit: unclassified typed roots, original
LFN/SFN alias ambiguity or duplicate observed names (even with identical payload
hashes), dirty/abnormally disconnected FAT, insufficient staging/backup space,
failed external fsync/reopen, any changed unlisted source, absent finalizer cold
witness, or incomplete system-replica readback. The active logical-tree backup
and native-name proof remain separate guarantees.

## Pure-core validation scope / 纯 core 验证范围

The current modules are linked only into host contract tests and compiled as
standalone ARM objects. They are **not** in the Runtime or any firmware entry.
`python -m unittest tests.test_removal_protocol -v` builds the C implementation
with ASan/UBSan and checks it against an independent Python encoder/parser.
The ten tests cover 16 complete phase/cursor records, all 256 fixture state
pairs with valid/invalid evidence, every one of 4,096 single-bit corruptions,
all 512 short lengths, extra bytes, CRC-recomputed field mutations, immutable
bindings, cancelled-state non-resumption, zero typed prefix, generation wrap,
old v1 identities, expected-versus-actual capsule ordering, and pair classes.
The abstract backend injects each of 34 start, 33 publish, 33 terminal-mirror
and 17 inspect callback failures; every 0..511-byte partial durable write;
independent restart from durable rather than cached bytes; continuing failed
sync with a readable candidate; changes during sync; stale snapshots; short
reads; absent/corrupt/conflicting slots; and reentrant inspection. Failure never
updates the caller's successful output snapshot or returns an apply grant.

Production C performs no allocation, recursion, user-file operation or loop over
the action plan. Per-call callback counts are bounded by 34/33/33/17 respectively;
callback latency itself belongs to the future backend and is not bounded by
this core. On the pinned GCC 14.2.1 ARM926EJ-S `-Os` compile, fixed record/slot/
snapshot sizes are 472/524/1,056 bytes; the journal object is 28 bytes on 32-bit
ARM. The largest own stack frame is publish's 3,656 bytes. Conservatively summing
the emitted static stack frames along its store/read/classify/chain/encode path
gives **7,456 bytes**, excluding backend callbacks, caller frames and interrupts.
A future firmware integration must budget those separately and rerun its exact
build's stack analysis; these figures are not an accepted firmware stack budget.

本轮只证明纯协议和抽象持久性行为，不证明原厂文件删除、F 安装/早期启动、媒体物理
原子性、真实备份/同意、真实 ACK、dirty SAVE、真实 MSC、胶囊生成或恢复原厂。证据
参数只来自未来可信验证器；调用方必须先核验对应内容再提交摘要。现有 v1 归档仍永久
只读，不能通过改回执布尔值、标志或摘要启用卸载。

This first proposal assumes an existing clean active FAT with enough staging
space. A native-only device with no active container needs a separate explicitly
defined capture/profile over the RAM maintenance channel; it must not be treated
as an empty successfully backed-up FAT, and recovery never creates a replacement
container merely to satisfy a missing-volume precondition. Until that profile
exists, that case is a stated unsupported preflight, not a complete-uninstall
success claim.

## Source basis / 依据

- [Canonical platform removal](../../migration/PLATFORM_REMOVAL.md)
- [MSC archive](../../migration/MSC_ARCHIVE.md) and [AXMSTRE2](../../migration/MSC_TREE.md)
- [Current startup diagnostics](../../bootstrap/STARTUP_MAINTENANCE.md)
- [AMI1 implementation](../../bootstrap/src/maintenance.c), especially validation,
  loaded-record barriers, publication and deferred original dispatch
- [Runtime bank protocol](../../bootstrap/src/runtime.c), including two disabled
  tombstones before bank truncation; its model is not complete removal
- [Historical helper](../../migration/src/stock19148.c), whose mutable older-API
  loop deliberately never returns after mutation
- [Original updater model driver](../../tools/model_deploy.py), whose present
  complete-base preflight is not an interrupted-update resume algorithm

No model, USB session or firmware input was modified while producing this design.
