# No-repair container inspection / 不修复的卷检查

This internal path supports future maintenance inspection. It is not connected
to Runtime UI, an uninstall executor or a firmware entry. Existing ordinary
`ax_exchange_stock_open()` keeps its selector and growth recovery behavior.
The new functions in `include/ax_exchange_inspect.h` never call that opener.

本接口供未来维护检查使用，尚未接入 UI、卸载执行器或固件入口。普通打开路径仍保持
既有恢复行为；新接口独立检查，不先调用普通 open 再取得只读 lease。

## Pure control-record checks

| Input | Accepted state | Refusal |
|---|---|---|
| Selectors at original anchor offsets 1024 and 3072 | Both all-zero: explicit legacy bank 0; otherwise both CRC/format/reserved fields valid, same bank, nonzero strictly adjacent generations | A single valid record, damaged record, bank disagreement, equal/skipped/wrapped/ambiguous generations; no older-bank fallback |
| Headers at selected backing offsets 0 and 2048 | Both CRC/format/reserved fields valid; strictly adjacent nonzero generations; converged version/geometry/rollback fields; newest clean | Newest dirty/growing, mismatched geometry or rollback fields, single/damaged/ambiguous pair; no resize-abort or dirty-marker write |
| Older dirty header followed by newest clean header | Accepted with unchanged geometry | This is a normal completed ordinary mutation, not an incomplete volume |
| Legacy v1 geometry | Exact original file length | Nonzero reserved extension fields or extra bytes |
| v2 geometry | File length includes all logical sectors and may contain an aligned allocated tail within the declared limit | Overflow, non-sector-aligned length, short logical capacity or bytes beyond limit |

Each report preserves both slot states and decoded dimensions, the selected
generation when selection is meaningful, and a distinct refusal reason. Initial
I/O failures mark that slot IO and leave unread slots UNKNOWN. These reports are
diagnostic, not ownership authorization. Only the two all-zero selector records
are a special legacy case; zero headers are invalid.

每个报告保留两槽状态、已读字段、选中代际及拒绝原因。未读是 UNKNOWN，读取失败是
IO，不会被当作“不存在”。最新 dirty/growing 直接拒绝；旧 dirty→新 clean 是普通
完成事务，允许在几何完全一致时检查。两槽全零 selector 是唯一旧格式例外。

## Lifetimes and write boundary

`ax_exchange_open_readonly()` copies the source callbacks and reserves the one
FatFs namespace before any callback, including size/allocation. It reads the
headers, validates them, syncs, rereads both records and rechecks the file size.
It creates an inspection-owned volume with a permanent rejecting `write_at`.
It never invokes the normal opener or automatic recovery. Active/staging volumes
and another inspection reservation are rejected before acquiring a source.

The volume allows `ax_exchange_read_begin()` / `ax_exchange_read_end()` for
trusted direct FatFs readers, including AXMSTRE2. Normal file/path mutation,
format, copy, capacity changes, MSC ownership and ordinary sync remain blocked;
status is memory-only. `disk_status()` is write-protected before mounting and
after the lease ends, `disk_write()` refuses, and FatFs `CTRL_SYNC` refuses.
Failed read-only mounting may mark the in-memory volume as recovery-owned but
does not write a dirty header. Releasing a read lease never makes it writable.

The generic close unregisters read-only FatFs, attempts the source barrier and
releases its owned volume even if that barrier reports an error. The caller
still owns the raw backend context. No generic raw-handle-close guarantee is
invented. A temporary namespace guard survives through allocation release, so
reentrant callbacks cannot create or mount another volume during cleanup.

`ax_exchange_stock_open_readonly()` reserves that namespace before any original
file open, uses only mode `r`, checks the anchor selector pair, performs a
successful sync and separate close/reopen/selector comparison, then opens the
explicit selected bank. It supplies the protected backend to the new opener.
Its barrier closes/reopens the selected original file and checks its length.
`ax_exchange_stock_close_readonly()` must be used to release this adapter's raw
file ownership; generic volume close alone does not own that original handle.

If an original close reports an error, its consumption contract is unknown.
The adapter does not retry that handle or assume it remained open/was closed.
It reports `CLOSE_UNCERTAIN`, retains the namespace reservation and refuses
further ordinary/inspection opens until restart. Tests exercise both underlying
outcomes. The caller must keep the adapter/module and this retained state alive
until restart; unloading or reinitializing it does not resolve the unknown handle.
A known-closed handle followed by a failed sync reports I/O failure
without claiming successful media persistence.

只读保护从最初读取之前开始，并持续到关闭结束。原厂 adapter 只用 `r`，不创建或
修复 selector/header。原厂 close 报错时无法证明 handle 是否已消费，因此既不重试，
也不声称“已关”；保留 namespace 和恢复责任直到重启。测试同时覆盖“失败但已消费”
与“失败且仍存活”两种底层结果。调用方必须保持 adapter/module 和恢复状态存活，
不能通过卸载或重新初始化模块假定未知句柄已被处理。

This guarantees **zero calls to the supplied source `write_at` through this
inspection layer**, not zero NAND activity. Original filesystem open/read/close
and sync may perform internal cache, mapping or media operations. The early
finalizer's heap, filesystem, pager and USB quiescence preconditions remain
separate original-OS/physical validation work.

这里证明本层对 source `write_at` 的调用为零，不宣称 NAND 零写。原厂文件系统内部
缓存、映射或 sync 行为另有边界；早期 F 的服务可用性与真实硬件仍未由这些测试证明。

## Verification

- `python -m unittest tests.test_exchange_inspection` runs the production parser
  and real FatFs lifecycle under ASan/UBSan, including every observed read/sync
  failure, allocation failures, mount corruption, active-owner rejection,
  callback reentry and reachable mutation/MSC/capacity APIs. Source writes stay
  zero and all owned allocations are released.
- `tests.test_msc_tree_native` also runs the real AXMSTRE2 verifier from the new
  no-repair opener and compares the complete emitted canonical tree to the
  independent Python implementation, including Unicode, empty files/directories
  and exact control slots.
- `storage/tests/check_stock_backing.py` executes production ARM adapter and
  pure selector code with bounded original-call fixtures. It checks exact names,
  `r` mode, original missing versus I/O status, independent selector reread,
  no source writes/format/fallback, and unknown-close ownership. Its core mount
  boundary is a fixture; it is not original-OS or physical execution.

These tests complement, rather than replace, the existing ordinary storage,
capacity, scope and USB regressions.
