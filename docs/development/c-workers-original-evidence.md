# Original-system C worker acceptance

The unchanged independent C worker AXF passed two consecutive invocations on
original Rev 19148 firmware in the pinned EmuGII model. The 29-step run ended
with application, Shell and Core release, an original HID handshake and normal
SAVE/OFF. It is not a physical Rev 17818 result or Aspex 3.1 release approval.

The same AXF and 29-step assertions also passed on the fifteen-page Core30124.
Its separate [maintenance-module acceptance](maintenance-module-evidence.md)
records the exact newer candidate, three-image cleanup, USB readiness and
independent raw replay; the original Core30123 evidence below is preserved.

## Exact inputs

| Input | SHA-256 |
|---|---|
| Core `0x30123` AXRT | `07362483ad0eb0fed5268afe5ecbbabfcf299df6ceac6370d9a029f2f555242c` |
| Core ELF | `4564be9bf11691e77212e12603dd64f01f48ec3e48232eb6206b262da0f0d3bb` |
| Independent C AXF | `730f6d426c80686392fdcc63d82464d461a88c1ad636dcd862449209340d41a1` |
| Independent C ELF | `809805c75b4ae02811aa61733a2da7beb75abd2463063344578742db277710fe` |
| Dynamic-newlib dependency receipt | `1643779de40a058cbd3cbd2301ad63d92913fd34d57441aeca1488b405d32fa8` |
| Model executable | `e5f85c1528b1110a0fbb04e19ac80c650c72a0edb58a4a132e05eef4bf27085d` |
| Paired Bootstrap/immutable recovery firmware | `b0a55896af6352840d4e6e49217dcd7b7314461e378ec069227317f3e053417b` |

Core was installed through ordinary Shell USB/update, followed by a complete
21-step exit/HID/OFF run and an independent cold start. No observer memory or
register writes occurred after the acceptance commands began. The original
immutable recovery image remains paired Bootstrap/Core30122; the active bank
is Core30123. Firmware, NAND and private raw logs are retained outside GitHub.

Core's exact stock request is 74,831 bytes: 74,432 initialized bytes, 328 BSS,
the 64-byte module header and seven alignment bytes. This remains 19 pages.
The application uses 40,960 initialized bytes, 984 BSS and its declared 16-KiB
foreground stack; the actual loader request is 58,359 bytes. It separately
reserves 8-KiB foreground and two 4-KiB C arenas, and declares an 8-KiB native
stack for each simultaneously active task. None of these budgets was reduced
to obtain the result.

## Original failure and correction

The same AXF previously failed on Core30122. Both original task entries had
SP modulo eight equal to four. The raw stack contained the correct integer
and double arguments, but `snprintf` produced an incorrect 19-digit integer
and `0.000`; the application correctly failed its numeric assertion. The
foreground error state remained intact. A separate first-run observer mistake
confused the application's 64-tick retirement request with Runtime's zero-tick
cleanup query; both failed runs and that correction are preserved.

The Runtime's ARM entry gate now saves incoming SP/r4/LR, aligns SP to eight
before C and restores exact original state on return. Original task control,
priority and stack declarations stay unchanged. The extra stack use is at
most twelve bytes. Real ARM fixtures independently cover incoming zero/four
modulo eight and both return instruction states. The actual original-system
run observes the gate, C body and application wrapper separately.

## Completed behavior

Each invocation creates and retires eight original tasks. The first two run
concurrently with independent `errno`, `strtol`, `strtod`, `snprintf` and
allocation state. A producer publishes 96 bytes after join; its retained live
allocation correctly blocks slot restart, and another task checks and frees
that buffer. The conversion-OOM task runs beside a healthy numeric job, then
its slot is reused successfully. A final cooperative task remains active when
`main` returns; SDK retirement stops it before the foreground finalizer runs.

| Check | Complete two-invocation result |
|---|---|
| Original gate / aligned C body / application callback | 16 of each |
| Original incoming SP modulo eight | Four in all 16 tasks |
| C entry alignment and exact original SP/r4–r11 return | All verified |
| 64-bit integer/double formatting | 256 exact `1234567890123/0.125` results |
| Numeric jobs returning their identity | Eight; four `111`, four `222` |
| Isolated real newlib conversion OOM | Two, each `AX_E_RESOURCE`, `ENOMEM` |
| OOM arena / peak / failed requests / last raw request | 4,096 / 4,008 bytes / one / 551 bytes |
| Application retirement and later Runtime cleanup | 64 and zero ticks respectively; both successful |
| Foreground finalizer / original error state | Two successful finalizers; `errno` stays 79 |
| Application image erase and release | Two × 58,359 bytes |

Both `main` results are zero. Scope-owned blocks, files, directories, child
scopes, mutexes and threads are zero at image release. This computation-only
application acquires no display surface, so its cleanup ticket is zero and no
original redraw callback is claimed. The subsequently reloaded Shell and the
entire Core also exit before the original HID and OFF steps.

## Independent raw-wire audit

The audit verifies journal lengths, hashes and fsynced completion; decodes
783,998 contiguous RSP records; and matches 6,572 entry/return register
snapshots against the raw register replies and original current-task counter.
It independently checks 296 task-stack, numeric-output, report and foreground
error observations. All 116,718 erased application bytes are reconstructed
from their exact consecutive original memory-read responses and verified zero.
Task IDs are matched with multiplicity because the original allocator may
reuse a retired control-block address.

The wire's uncompressed SHA-256 is
`8347c9311aceec9c712ea4538f8650e224fc29d85c65ca1cd576fc768995c1d3`.
The healthy final NAND SHA-256 is
`9267d992139abc6ec8889138c8a33d070495d456f251c9f41df7b21969f4d007`;
its gzip is `957b1648801b35d86090c4b2a6e212468509c06115845feeaa4bffc0a30ace3e`.
The observer's maximum pending-call count is 23 and full records stream to
bounded journals. Failed earlier runs are not promoted to startup seeds.

## 中文说明

相同 C 应用在修复后的 `0x30123` Core 上完成两次连续原厂模型运行。16 个原厂
任务的入口均只有 4 字节对齐，Runtime 将 C 调用栈对齐到 8 字节，并在返回时
完整恢复原栈。256 次 64 位整数和浮点格式化全部正确；真实 newlib 内存不足
只终止对应任务，其他任务和前台错误状态保持，失败槽随后可再次使用。

验收还包括跨任务释放、保留对象时拒绝重用槽、退出时协作取消、前台终结函数、
完整资源清理、原厂 HID 和正常保存/OFF。独立审计直接核对原始通信记录和实际
清零后的映像内容。该记录适用于指定 Rev 19148 原厂模型，不能代替 Rev 17818
实体机、任意 newlib 并发接口或最终组合 Runtime 的验收。
