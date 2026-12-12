# Original environment to primary FAT

`ax_environment_migrate` is the bounded native writer for a read-only inventory
provided by the original-OS adapter. Its `next(index)` callback must be repeatable
from index zero, assign stable unique source IDs, and keep original files and
Catalog objects unchanged until verification completes. `read` accepts arbitrary
bounded offsets and returns zero at the declared EOF; `finish` closes the current
original source. The writer holds two 4096-byte buffers and one file at a time
apart from a manifest stream during the final read-only verification pass.

The adapter chooses exact destination paths. Executables are ordinary AXFs under
`/Apps`; stable private files belong under `/Data/<app-id>/`. Distinct original
workspaces require separate explicit `Legacy/<workspace-identity>/` paths where
private filenames conflict. Raw original App, Note, Program and settings backups
can be placed under `/System/Migration/Legacy/`. The writer does not guess which
conflicting workspace is the user's canonical data and never replaces an
existing target whose complete bytes differ from the source.

Each pending copy gets a per-source claim binding its original ID, byte count,
source CRC and destination path. Only a matching claim permits truncating the
owned staging file. The source is streamed, the completed stage is byte-compared
with the current original, and FAT rename publishes it only if the destination
is absent. A full-volume write can leave a claimed partial stage; after space is
made available, a retry replaces that stage and resumes the inventory. Existing
verified destination files are matched without being rewritten. A damaged or
incomplete claim is retained for explicit recovery rather than trusted as
permission to overwrite another file.

After all items exist, a second pass byte-compares every original and destination
and writes the complete ordered inventory to a pending manifest. Records include
source ID, exact path, byte count, content CRC and path CRC; the footer commits the
record count, total bytes and aggregate CRC. The manifest is closed before it is
renamed to `/System/Migration/manifest.bin`. An existing manifest must match the
actual inventory; it is never silently replaced. Managed claims, stages and the
pending manifest are implementation files in `/System/Migration`.

`ax_environment_verify` re-enumerates the current originals, byte-compares each
actual FAT destination, verifies every manifest record and footer, and rejects
trailing manifest bytes. Original Catalog retirement is a separate adapter
operation and is permitted only after this verification succeeds for the exact
inventory that will be removed. The writer itself has no original delete,
rename, install or registration callback. A receipt is evidence of verified
copies, not a substitute for validating a typed original object's deletion API.
CRCs detect accidental damage; they are not authentication. Exact byte comparison
establishes source/target equality while the originals remain available.

`ax_environment_verify_receipt` validates the complete committed manifest and
every current FAT target without re-enumerating original objects. It checks
path bounds, exact file lengths, content and path CRCs, record totals, footer,
and absence of trailing bytes, and returns the aggregate receipt CRC. The native
adapter compares that CRC with its protected original-file READY journal before
resuming an interrupted Catalog retirement. This is read-only recovery after an
earlier exact source verification; it must never replace that first verification
or authorize retirement using an arbitrary unbound FAT manifest. A missing,
modified or corrupt destination blocks recovery. A committed DONE journal is
independent of later intentional user changes to FAT files.

## Destructor rewrites and resumable retirement

The Rev 19148 original App destructor can recreate an App-specific Program after
the typed deletion routine has reported success. The recreated compiled bytes
can differ from the pre-retirement file. The native adapter therefore retains
both versions; it does not ignore address fields or treat a successful delete
return as proof that the final filename is absent.

Before READY, `/System/Migration/retire.bin` joins the ordinary verified
inventory. It records every exact UTF-16 original name and application ID in
sorted order. Its record count, canonical names and identities are bounded and
checked. The protected READY receipt binds this file, and the receipt verifier
requires exactly one matching inventory record. On retry, live Catalog objects
must match that plan. Names already removed from the Catalog remain in the plan
so orphan companions cannot disappear from the cleanup inventory. Current raw
App, private and in-memory workspace archives are compared before any remaining
object is removed. Immediately before each App's own destructor, its current
companions get separate `retiring.hpappnote` / `retiring.hpappprgm` snapshots and
protected receipts. This preserves a remaining App's companion even if a prior
destructor rewrote it and the session stopped between those two destructors.
An already committed pre-destructor snapshot is never overwritten; another
unexplained change to its source stops retirement with the source retained.

All original App destructors finish before final companion cleanup begins. Each
remaining `.hpappnote` or `.hpappprgm` is copied to the corresponding
`Legacy/<name>/retired.hpappnote` or `retired.hpappprgm` destination. A separate
receipt under `/System/Migration/Retirement/` verifies the complete final bytes.
The base manifest remains immutable. Base inventory IDs use the low 31 bits;
pre/final companion IDs use a stable high-bit namespace derived from the
persisted plan index, companion kind and phase. Duplicate IDs still cause a
closed failure.

Alternating original-filesystem `AX3RET0.DAT` and `AX3RET1.DAT` records bind every
committed final receipt to the base READY receipt. Each generation retains all
prior entries, is closed and synchronized, and is independently reread before
typed deletion is allowed. Previously loaded READY and ledger records also
require a successful sync and another identity read: a same-boot retry must not
trust a complete record still cached after a failed durability barrier. After
deletion, typed lookup must confirm absence and the original filesystem is
synchronized again. App removal must detach both its pointer and its exact name
from the live Catalog. DONE requires every planned App, App Note and App Program
to be absent. The original ordinary `.hpnote` and
`.hpprgm` namespaces are not these companions and are not removed here.

A torn first ledger can be retried while the original remains. A valid older
slot is usable only with its complete retained receipt set. If an original is
already absent but an unbound final archive, receipt, pending file, claim or
stage exists, recovery stops; falling back must not forget the identity of a
previously authorized deletion. Changed originals, missing/corrupt backups,
unexpected Catalog identities and ambiguous records also stop cleanup. No
metadata repair or receipt regeneration silently grants deletion permission.

The component tests use real FatFs and inject destructor rewrites, later
destructors rewriting an earlier companion, scope restart after partial
retirement, torn ledger writes, failed sync/unlink, changed originals, missing
final backups, damaged retirement plans and older-ledger fallback. They observe
the final byte-for-byte FAT backup at the typed unlink boundary and check handle
and allocation ownership. Original-OS runs and physical-device acceptance are
separate evidence; these tests do not claim either.

## Independent receipts

`ax_environment_migrate_to` and `ax_environment_verify_at` accept a separate
receipt path. `ax_environment_verify_receipt_at` also accepts an optional
required destination, which must occur exactly once in that receipt. Existing
APIs retain the default manifest behavior. The default pending name remains
`manifest.pending`; a custom receipt uses its full pathname plus `.pending`.
Receipt paths and item destinations are checked for metadata collisions using
the filesystem's Unicode case mapping. Relative/dot components, metadata
directories and ambiguous short-alias syntax are rejected. Claims and staging
files still require stable disjoint source IDs; independent receipt names alone
do not give them a new namespace.

## 析构重写与中断恢复

Rev 19148 的原厂 App 析构流程可能在类型删除接口成功返回后，重新写出 App
专属 Program；其中的编译字节也可能改变。迁移器会分别保留删除前和析构后的
完整文件，不忽略地址字段，也不将删除接口的返回值视为文件已消失的证明。

首次删除前，`retire.bin` 将全部精确 UTF-16 名称和应用 ID 纳入已校验的基础清单，
再由原厂文件系统中的 READY 记录绑定该清单。重试时，仍在 Catalog 内的对象
必须匹配原计划；已经删除的对象名称仍然保留，用于查找遗留附属文件。当前原始
App、私有文件和内存中的工作区备份必须一致。每个 App 析构前，还会独立保存
此刻的附属文件为 `retiring.*`，防止前一个 App 的析构改写了尚存对象的文件。

所有 App 析构完成后，剩余的 `.hpappnote`、`.hpappprgm` 分别保存为
`retired.hpappnote`、`retired.hpappprgm`，每个文件具有独立校验清单。
交替写入的 `AX3RET0.DAT`、`AX3RET1.DAT` 保留全部已经提交的清单身份，并绑定
最初的 READY 清单。必须完成关闭、同步、独立读回和逐字节核验后，才调用类型
删除接口；重试时也必须重新同步并核验已读记录，避免信任上次同步失败后仍在
缓存中的内容。删除后再次确认文件不存在、Catalog 中不存在该指针或名称并同步。
只有全部计划对象均不存在，才能
提交 DONE。普通原厂 `.hpnote`、`.hpprgm` 文件属于另一命名空间，不在此处删除。

如果回退到较旧的有效清理记录后，源文件已经不存在，却发现未被该记录绑定的
备份、清单、临时文件或复制声明，流程会停止，不会将遗漏当成已完成。源文件
变化、备份缺失或损坏、对象身份变化，以及不能确定的新旧记录同样会阻止清理。
组件测试覆盖这些故障及中断后的重新挂载；原厂系统运行和实体机验证另行记录。

`storage/check.py` includes the production writer with real FatFs and exercises
3 MiB streaming migration, full-volume failure and retry, empty and UTF-8 files,
idempotence, complete receipt verification, source changes and target conflicts.
These tests establish the writer contract. They do not establish that a specific
Rev19148 Catalog enumeration or deletion binding is correct; that adapter needs
its own original-OS and cold-restart evidence.
