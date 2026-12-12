# Complete calculation history

The UI keeps the last eight successful calculations as complete expression,
answer and replayable variable-definition records. Selecting History then Recall
restores the expression and its complete result. Vars explicitly restores the
variable snapshot from that calculation as well. Repeated identical expressions
remain separate records, so different answers and variable snapshots can be
recalled independently. The same shared math input and result renderer displays
recalled values; no second mathematical widget implementation is involved.

Each expression, answer and definition snapshot has a 4,096-byte buffer, including
its terminating zero, and therefore holds at most 4,095 bytes of text. History
recall never truncates a record. Result text can be paged in full; copying a
selected result into the editor still requires that selected source span to fit.
This is eight complete calculations, not an unbounded notebook or an increase in
the Eigenmath working heap.

The UI writes `history2.0.cas` and `history2.1.cas` in the app-private directory.
The older `history.0.cas` and `history.1.cas` names remain a read-only migration
source; new saves do not overwrite them.
Each slot has an independent generation, exact record and byte counts, a CRC
over its header and complete payload, and a CRC over each record's header and
three zero-terminated strings. The newest fully valid slot wins on the next
entry or launch; a truncated or corrupt newer slot falls back to the older one.
Saving truncates the inactive slot and buffers its invalid header together with
the first payload bytes in a 1,024-byte write buffer. The new slot's valid header
is written at offset zero only after its complete payload and checksums succeed.
A write, seek or close failure does not advance the live generation. This does
not claim physical power-loss durability or stronger filesystem flush semantics.

Current session definitions retain their separate dual-slot save policy. Recalling
history leaves current variables untouched unless the user presses Vars. Saving
the current session after Vars makes those restored variables the launch state.
If complete history cannot be written, the current answer and variables remain
available, and the UI says that history is unavailable. The original bounded
command-history path remains usable when the optional storage services are absent.
An unsuccessful calculation does not become a successful-result history record.

Only the unloadable UI module contains notebook and SDK paging code. At each
entry it reconstructs an explicit page store from the checked persistent record;
all record addresses are integer offsets. The logical extent is 115,200 bytes:
eight committed 12,800-byte slots and one separate staging slot. The cache normally
holds nine 512-byte pages (4,608 bytes); only a resource refusal with no retained
owner may retry with one 512-byte page. Both sizes support complete records longer
than the cache and retain the same logical capacity. The lazy store opens its
temporary backing file only when a dirty page must spill. Appending writes only
the staging slot and commits its index after every staged write succeeds,
preserving the old entries on partial I/O failure. Dirty cached pages remain valid
owned data; append does not flush them. Persistent save, rather than this temporary
store, commits recoverable history. A recall reads and checks the complete record
into a bounded temporary allocation before changing the visible input, result or
variables.

Before creating this page store, the UI requires known FAT free space for
the full logical extent plus 16 sectors of margin. Before appending or saving,
it checks the corresponding additional byte requirement and margin again.
Unknown space, a dirty volume, host ownership, unavailable services, insufficient
capacity and I/O errors all fail this optional feature. These checks do not
reserve space or guarantee later writes. The first spill still uses the real
transient-file open and its ownership and capacity checks; an open failure does
not create a valid backing handle. The two maximum persistent files occupy at
most 98,520 bytes each, excluding FAT and container metadata.

Every UI return destroys the cache and closes/deletes any invocation-owned
temporary file. A store that never spilled owns no file and releases only its
RAM. A failed cleanup is retried once; continuing to the engine is
forbidden if cleanup still fails. The runtime retains its final scope ownership.
The supervisor keeps only its existing expression/result/session buffers and two
plain flags; no notebook code, cache, file handle, page view or callback remains
for the calculation phase. USB ownership therefore follows the existing scoped
file contract, and the normal supervisor return leaves no temporary history file.

The maintained host and actual ARM926/Thumb contracts execute the same notebook
failure assertions. They cover 4,095-byte values, page eviction and readback,
48 failing page-write positions, 64 failing persistent-write positions, close
errors, whole-record rollback on recall failure, generation/CRC fallback,
insufficient/unknown space, host ownership, and 16 repeated open/close lifecycles.
Nine production UI entries and returns verify complete-result recall, distinct
repeated expressions, explicit variable restoration, fresh-launch recovery, low
space with the current answer preserved, and failed temporary cleanup blocking
evaluation. Each successful UI return has zero remaining allocation and file
owners. Ordinary named-file close consumes its handle even on failure, matching
the public scope contract; transient cleanup retains its explicit retry owner.
The host provider uses real temporary files with ASan/UBSan. ARM uses bounded
synthetic files, the production SDK pager and the exact 16 KiB guarded stack.
Neither contract is original-OS or physical-device acceptance.

```sh
python companions/eigen-cas/compact/check_notebook.py
python companions/eigen-cas/compact/check_notebook_arm.py --out build/cas-notebook-arm
```

中文：历史保存最近八次成功计算的完整算式、结果及变量快照，包含重复输入的不同
计算。历史页“调出”只恢复算式和结果；“变量”会明确恢复该次计算后的变量状态。
下一次保存会话后，恢复的变量才成为启动状态。历史采用双槽、递增代次、长度与CRC
校验；新版记录损坏时回退到完整旧版。新写入使用 `history2.0.cas` 和
`history2.1.cas`，旧 `history.0.cas` 和 `history.1.cas` 只用于读取迁移。
每条算式、结果及变量快照各最多4,095字节，另留一个字节结束符；八条已提交记录
加一个暂存槽，共115,200字节逻辑容量。缓存通常为九个512字节页（4,608字节），
只有分配失败且已完全回滚时才退回单页，逻辑容量不变。首次脏页溢出才打开真实临时
文件；仅在缓存中使用的记录不创建临时文件。追加成功不强制刷新临时缓存，持久保存
使用1,024字节写缓冲合并无效头与正文，完整正文及校验成功后才发布有效头，关闭
成功后才推进代次。每份持久文件最多98,520字节。分页代码、缓存和实际临时句柄
都归UI覆盖层，进入计算前全部释放，不增加常驻计算页或把裸AST指针当作可分页对象。
无法写完整历史时保留当前计算结果并显示原因。
