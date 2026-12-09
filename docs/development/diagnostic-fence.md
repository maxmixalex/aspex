# Immutable diagnostic fence / 不可变诊断入口

This is an isolated maintenance target for the pre-deserialization boundary of
the exact Rev 19148 firmware. It is **not a complete uninstaller or a user
recovery release**. Normal platform builds and installation packages continue
to use the existing Bootstrap and Runtime. The diagnostic image has neither.

这是针对精确 Rev 19148 固件、在原厂对象反序列化之前运行的独立维护目标。
它**尚不是完整卸载器或面向用户的恢复发行版**。正常平台及安装包继续使用
既有 Bootstrap 和 Runtime；诊断映像不包含这两个组件。

## Boundary / 边界

The entry receives the original filesystem initialization status and the
primary thread's stack. It validates and retains that SP/LR, uses the original
status allocator and guard to own a 20 KiB arena, and switches to its separate
16 KiB descending stack. The first 4 KiB holds persistent diagnostic state.
The entry never returns to original object restoration. Failed prerequisites remain
visible diagnostic states; they never authorize deletion or stock restoration.
The core has no mutable static data, file write, journal, or application loader.
The private firmware adapter requests the working directory, display setup,
keyboard queue/timer, boot reason, and a raw read-only root inventory. F5
opens each validated ASCII 8.3 file alias in original mode `r`, reads its exact
declared size and a separate one-byte EOF request, then closes it. It repeats
the entire inventory and content capture once. Those original
services still have their own resource and hardware dependencies.

入口验证并保留原厂主线程 SP/LR，通过 status allocator 和 guard 取得 20 KiB
独立 arena；前 4 KiB 放诊断状态，后 16 KiB 为独立下降栈。初始化失败不会触发
删除或恢复原厂固件。核心没有可写静态数据、文件写入、事务日志或应用加载器。
私有适配层只读遍历原始目录项；F5 以原厂 `r` 模式打开经过严格验证的
ASCII 8.3 别名，读取声明长度，再通过独立的一字节读取确认 EOF，然后关闭。
目录及全部内容共读取两遍。原厂服务的资源和硬件前提仍须实际验证。

The screen uses an owned 48-byte flat surface and the original pixel buffer.
It does not dereference the heap-owned G0 pointer or call the complete graphics
object constructor. The ASCII recovery font is intentionally small. The
original display request returning does not prove LCD/DMA operation. A keyboard
queue failure parks permanently; a timer failure does not start the scanner.
No diagnostic key dispatches a mutation. Ordinary F6 finishes the diagnostic:
after every synchronous directory and file handle is closed and the stack canary remains
intact, assembly switches back to the retained, aligned entry stack and calls
the matching raw release. This private allocator pair never increments the
public allocation count. Failed allocation output is never treated as owned;
failed close or a damaged canary retains the arena. Every outcome enters a
permanent diagnostic park, without original SAVE/OFF or manager continuation.

诊断界面使用自持的 48 字节平面绘图表面和原厂像素缓冲区，不读取堆上的 G0
对象指针，也不调用完整图形对象构造器。最小 ASCII 字体仅用于恢复界面。
显示初始化返回不代表 LCD/DMA 已通过验证。键盘队列失败时入口保持停驻，
计时器失败时不启动扫描器。普通 F6 只结束诊断：目录及文件句柄全部成功关闭、栈保护字
完整后，汇编先切回已保留的入口栈，再按私有 allocator/raw-release 契约释放 arena。
close 失败或保护字损坏时保留 arena。所有结果最终保持诊断 park，不进入 SAVE、
原厂对象恢复或正常 OFF，因此不能称为完成卸载。

The inventory preserves each original 40-byte result, including the 16-byte
short alias, ordinal and both location words. It accepts only the exact original
directory-end status and closes each successfully acquired directory once.
Unexpected status, a non-increasing index or the diagnostic entry bound ends
inspection with an error. It calls no LongName, repair-open, source write,
unlink or typed object loader. The file probe accepts bounded ASCII 8.3 aliases
and file attributes only. A failed open is never treated as an acquired handle;
a failed close retains ownership and prevents arena release. File errors do not
substitute for the separately observed raw directory EOF. Returned EOF alone
cannot distinguish the original wrapper's collapsed low-level errors.

## Reproducible checks / 可复现检查

```sh
poetry run python -m unittest discover -s tests -p 'test_finalizer*.py' -v
poetry run python -m finalizer.build --output build/fence
poetry run python -m finalizer.tests.check_arm --build-dir build/fence --out build/fence/arm-contract.json
```

The host contract exercises readiness failures and all 65,536 diagnostic key
values. The ARM boundary fixture executes the built target, including its
entry, stack handoff, owned-surface painting, close uncertainty and release from
the retained entry stack. Unmapping the arena at raw release catches later
use in the fixture. Original service returns
are fixtures; the G0-pointer page is unmapped. These are component and ARM
boundary tests, not original-OS or physical-device acceptance. The normal C
quality task builds this target and includes every C source in Clang analysis.

主机契约测试覆盖初始化失败和全部 65,536 个诊断按键值。ARM 边界测试执行
实际构建的入口、栈对齐及自持绘图表面，并刻意不映射 G0 指针所在内存页。
原厂服务返回值由测试夹具提供，因此这些测试属于组件及 ARM 边界验证，不是
原厂系统运行或实机验收。既有 C 质量任务会构建此目标并分析其全部 C 源文件。

`finalizer.image` additionally requires the owner's exact original firmware
and a matching source/build receipt. A target that fits the original gap preserves
the original size and pager bounds. F4 may extend the fixed image by exactly one
4 KiB page, within the same six coarse tables. Both copies of the original pager
bound literals, affected SB section sizes/offsets, LOAD integrity fields and SB
headers/hashes must match the explicit expansion. The complete decrypted host
and HVMI sections are read back and compared, including an allowlist of every
changed original byte; the resource section remains exact. Its other patches
are the early fence and the two existing media corrections.
It cannot install an image. Original firmware and generated images are private
inputs and outputs and must not be committed to the public repository.

`finalizer.image` 还要求用户持有的精确原厂固件及匹配的源码、构建记录。
放得下原始间隙时保留文件大小及分页边界；F4 只允许在相同六张 coarse table 范围内
增加一页 4 KiB，并精确更新两处 pager 边界副本、SB 节大小/偏移及完整性字段。
工具逐字节比较完整解密回读的 host/HVMI 与所有原始改动白名单，资源节保持一致。
其他补丁只有提前进入诊断流程和两个既有介质修正。该工具不能安装映像。原厂固件及生成映像属于
私有输入、输出，不得提交到公开仓库。

## Natural model observation / 自然模型观察

`finalizer.observe` verifies the complete candidate SB and its exact instruction
fingerprints before starting a model. The required input is the stopped NAND
from `tools.model_install`, with all three system replicas written and read back
against this exact F image. Passing a new SB to the panel alone does not prove
that its paged instructions came from that image. The input seed is copied.

```sh
python -m finalizer.observe --candidate-dir build/fence-image --inspect-only
python -m finalizer.observe --candidate-dir build/fence-image \
  --binary /path/to/qemu-system-arm --binary-receipt /path/to/build-receipt.json \
  --seed /path/to/stopped-f-installed-nand.bin --install-receipt /path/to/install/run.json \
  --library-path /path/to/model/lib --out /path/to/new-observation \
  --observe-raw-directory --observe-file-identity --execute
```

Without `--execute`, the second command only verifies inputs. The observer uses
hardware breakpoints, ordinary stepping and reads. It matches original call
returns by source-bound return PC, thread and SP. Exact metadata-read `E14` is
recorded before a normal step and rechecked on a later natural arrival; other
read errors or instruction mismatches fail the observation. Original manager
continuation is always a failing stop.

The observer retains flat original handle records and every raw directory entry
in a bounded, closed gzip journal. F6 uses ordinary QMP input; only an explicit
paused-VM rejection may be retried, under both virtual and host time bounds.
Exactly one real down/up trace is required. The proved immutable self-loop's
terminal breakpoint is retired after park so original timer/input interrupts
can finish the ordinary release interval. No arena read occurs after release.
This is diagnostic completion; source mutation, normal OFF, full uninstall and
physical-device acceptance remain false in its report.

Add `--observe-raw-directory` to observe three additional pinned original
instruction boundaries without changing the guest. The original `0x108d34`
call's actual 32-byte buffer and `r1:r0` token are associated with its enclosing
find call, exact thread and stack frame. Every selected entry must match the
raw SFN slot's index, token, attributes, size and original byte-copy alias rule.
LFN slots retain their exact raw bytes. These location words are directory
position tokens, not first-cluster identifiers.

The optional mode accepts directory EOF only after the same find call reads a
successful zero slot, reaches the exact `0x3b0c14` branch with its actual Z flag,
steps naturally to `0x3b0cfe`, and returns the original EOF value. A low-level
error folded into EOF, an absent branch or a mismatched owner cannot satisfy
this check. The additional contract tests are
`python -m unittest tests.test_finalizer_raw_directory tests.test_finalizer_observer`.
The raw directory mode proves only that association and termination. File
identity is a separate required mode for F5: `--observe-file-identity` binds the
actual read-only open and original constructor at `0x3b119c`, its copy boundary
at `0x3b11b8` and return at `0x3b0b66`. The same live handle's original directory
position is copied into its saved position, while the first cluster must match
the selected raw SFN slot. Thread, exact nested SP/LR, active flag, drive,
read-only mode, final handle and successful close are checked independently.
Matching content or equal cluster numbers alone never prove directory identity.
LFN slots are still retained as raw records. The F5 host classifier checks their
adjacency, ordinal, checksum and terminal padding. Embedded `U+FFFF` code units
are preserved under a separate `opaque-utf16-sfn-open-only` classification;
the existing archive-v2 name parser remains strict. This classification does
not claim that the original long-name API can resolve the name. Source files
are opened through the independently bound SFN, and host filenames are numeric
ordinals, never untrusted original names.

The 3072-byte content buffer is in the arena prefix at offset 244; it does not
consume the separate stack. Each actual `read_original` call must use the live
constructor-bound handle, that buffer, and at most the remaining declared
length. Short positive reads make progress; early EOF, an impossible count,
negative return or a byte beyond the declared size fails capture. Every owned
file still takes its original close path. Failed close retains its owner.
Files are bounded to 64 MiB and each host pass to 128 MiB. The observer preserves
partial output and never promotes it to a completed capture.

Both passes must have identical complete raw directory streams, entry bytes,
slot tokens, first clusters, raw names and byte-for-byte contents. File EOF and
raw directory EOF have separate proofs. First-pass host files are flushed and
fsynced. The second pass reopens those host files, compares every returned
buffer and checks their tail. The observation has a declared 1200-second
capture deadline. Its source and candidate fingerprints must be frozen before
running, just like the installer and pager evidence.

If an ordinary single-step returns at the same PC, the observer records that
reply and rereads every core register and the current thread. Only an identical
state permits another ordinary step, with the breakpoint still removed and a
limit of eight attempts. It does not replay the ownership event or supply an
execution address. Changed state or repeated lack of progress stops the run
with outstanding owners retained. The independent verifier checks these extra
snapshots and each actual step/PC pair against the wire.

```sh
python -m finalizer.verify_capture --run /path/to/stopped-observation \
  --candidate-dir build/fence-image --out /path/to/new-independent-receipt.json
```

This separate offline verifier does not import the observer accumulators. It
streams the complete RSP gzip, checks sequence continuity and actual register
replies, reconstructs original constructor/handle ownership and each read/EOF/
close, rereads all ordinal files, and matches their contents to both raw RSP
buffer passes. It also checks raw zero-directory EOF, source instructions and
the observed owner/canary state before release. A completed two-pass capture is
evidence of stable bytes during those reads; it does not establish exclusion
of every original writer, authorize conversion, replace an uninstall journal
or prove a pure-stock cold boot. The old mutable AXUN path remains disabled.

`finalizer.plan_capture` runs that independent verification and then prepares
the existing reversible converter archive and an exact typed removal plan:

```sh
python -m finalizer.plan_capture --run /path/to/stopped-observation \
  --candidate-dir build/fence-image --stock-image /path/to/original-rev19148.sb \
  --out /path/to/new-private-converter-plan
```

It preserves every original body and raw UTF16 name, reopens and reclassifies
the archive, and keeps the original slot/name evidence in a new capture receipt.
Opaque names are not truncated or guessed. Unresolved or case-ambiguous names
prevent planning. This command performs no original-file writes and does not
issue an old mutable-helper or original-image-restore authorization. Its output
lists the actual remaining blockers and the before/after bytes needed by a
future separately verified transaction adapter.

For a one-page F4 expansion, the observer also pins the original abort entries,
pager sector path, completion and NAND mutex field instructions. Only a natural
data fault for the added immutable page (glyph tail and constant callback tables)
can establish its provenance.
The faulting caller must not own the NAND mutex. Actual pager-worker take/give
frames and counts must balance around every sector read. The complete physical
4 KiB page must equal the exact candidate, and its original allocator lock bit
must change from locked to unlocked. Physical-memory debug mode is restored
after the read. No guest mapping, lock, register or return is supplied by the
observer. This records one natural data-page lifecycle, not safe paging under
arbitrary held locks or complete exception-return coverage.

自然观察必须绑定三副本完整读回后的停止 NAND、精确 SB、实际代码指纹以及原厂
调用的返回 PC、线程与 SP。观察器保留全部原始目录项和原厂句柄平面记录；普通 F6
必须有真实按下／松开事件，QMP 的空成功回应不能替代输入证据。失败启动也会关闭
已创建的观察器和 gzip；每次运行必须使用新的输出目录。

## Remaining gates / 尚待完成

Original-OS startup and independent cold boot, display and keyboard behavior,
pre-existing writers and callbacks, backup transport, complete filesystem
attributes, durable redo/apply, interrupted replica updates, external terminal
receipts, and physical Rev 19148/17818 recovery remain separate gates. See
[the uninstall transaction design](uninstall-transaction-v2.md). An offline
image, a diagnostic screen, or a successful component test grants none of the
later destructive transitions.

原厂系统启动及独立冷启动、显示和键盘行为、既有写入任务及回调、备份传输、
完整文件属性、持久化重做与应用、中断后的固件副本更新、外部终态凭据，以及
Rev 19148/17818 实机恢复均须分别验收。参见[卸载事务设计](uninstall-transaction-v2.md)。
离线映像、诊断画面或组件测试通过，均不能授权后续的数据删除及原厂恢复步骤。
