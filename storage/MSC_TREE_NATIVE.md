# Native read-only AXMSTRE2 recomputation

`ax_msc_tree_verify()` independently recomputes the active FAT logical tree and
compares it with the 192-byte header defined in
[`migration/MSC_TREE.md`](../migration/MSC_TREE.md). It takes an already opened
exchange volume, an independently supplied context, up to six exact control
slots, and the expected header. It neither needs nor creates a manifest file
inside the volume. This is an internal storage interface, not an SDK service.

There is no Runtime/Shell entry point, apply operation or deletion in this
module. Adding its source to the Runtime build registers and compiles it; the
linker's unused-section removal can discard it until a caller is introduced.
Neither a matching tree nor `report.complete == 1` grants authorization. Existing
v1 AXDG/archive receipts remain archive-only.

这是设备侧只读重算模块，不是完整卸载入口。它不证明原厂 RAM 已保存、真实硬件
冷启动、设备身份或外部归档完整性，也不执行删除或转换。当前验证是合成介质上的
真实 FatFs 测试与 ARM 编译，不应描述成原厂系统模型或物理设备执行证据。

## Caller contract and ownership

The caller must establish original-OS and USB quiescence before calling. Context
and slot declarations must come from independently protected state; taking them
from an untrusted host header would only compare that host's chosen inputs.
The module copies the complete request before allocator, sync or observer
callbacks, then validates header widths, reserved fields, CRC, context, slot
ordering, sizes and the reconstructed slot-table SHA-256.

The exchange read lease requires a clean DEVICE-owned volume, no ordinary file
or directory handles, and no growth, staged copy or existing lease. It syncs the
backend and mounts FatFs while the write barrier is already active. During the
lease:

- Ordinary path, sync, close, capacity and host-entry operations refuse access.
- Status returns only in-memory information and unknown free space; it does not
  mount or scan the FAT.
- `disk_status` advertises write protection, `disk_write` refuses writes, and
  `disk_ioctl(CTRL_SYNC)` cannot reenter backend sync.
- Only the same access object returned by begin can end the lease. A copied or
  different descriptor cannot release it from a reentrant call.

The verifier closes every direct FatFs object, syncs the backend, releases the
LFN buffer and lease, and frees its workspace on success or failure. A mount
failure can mark the volume as requiring recovery in memory; it does not write
an on-disk dirty marker. The volume remains closable. A failed final sync keeps
`complete` false, even if all bytes matched. Backend `write_at` is never called
by a successful or failed verification.

Callbacks and raw backend access are trusted synchronous code, not a security
isolation boundary. An arbitrary in-process callback can still alter memory or
call unrelated original-OS functions. The two matching passes do not make
external writers or a malicious backend atomic; a future caller must maintain
the quiet boundary throughout verification and subsequent protected use.

## Traversal and exact names

An explicit 129-frame depth stack replaces recursive C traversal. For each
directory, bounded enumeration selects the next unsigned UTF-16 name, and a
second scan checks FatFs case aliases. No entire-directory or entire-tree cache
is allocated. Bounded metadata subtree walks compute exact byte offsets for
`subtree_end`; file content is then hashed in 512-byte pieces. Two complete
metadata/hash passes must each reproduce the supplied header. Every ordinary
file is read twice on success. Control contents alone are excluded; the exact
leaf name, topology and size are still checked in each pass.

This module bypasses the ordinary UTF-8 path service's interface limits while
remaining inside storage ownership. Its fixed UTF-16 and UTF-8 buffers support
the format's 4,096-unit root-relative paths, 255-unit components and valid
supplementary-plane surrogate pairs without byte truncation. Ordering and
collision checks call the pinned FatFs `ff_wtoupper` directly.

The pinned FatFs uses dynamically allocated LFN storage. A lease reserves one
512-byte LFN buffer; FatFs can borrow exactly that size once at a time. Free
returns the borrow without discarding its bytes. The next borrow clears it;
lease end frees it. Other sizes and nested borrows fail, rather than allocating
outside the stated memory bound.

In the pinned `f_readdir`, `get_fileinfo` runs before `dir_next`; `dir_next` does
not change the returned entry's `blk_ofs`. For an identifiable valid LFN chain,
the verifier compares the retained raw UTF-16 name, including its terminator,
with a strict decode of the returned UTF-8 name. A valid chain cannot silently
become a short alias or truncated name. Invalid UTF-8, malformed pairs and
unexplained nonempty LFN storage fail closed. No vendor source is modified.

This is still a logical view through FatFs. A wholly invalid raw LFN chain that
FatFs discards before exposing an entry is outside this module's raw-FAT
consistency guarantee. It does not validate unreachable clusters, deleted
directory slots, alternate short-name identity or physical image integrity.

## Bounded work and memory

The format's limits apply unchanged: depth 128, 262,144 records, 1,024 siblings,
4,096 UTF-16 path units and six exact control leaves. The following work bounds
are additional conservative native limits; exceeding one refuses completion.

| Work | Bound for one verification |
|---|---:|
| Canonical sum of `2*n*(n+1)` over directories | 16,777,216 |
| Actual `f_readdir` calls, including all repeated subtree walks and both passes | 16,777,216 |
| Underlying 512-byte sector reads, including mount/path/FAT-chain work | 16,777,216 |
| Ordinary payload hashing | Twice the declared ordinary-file bytes |
| One observer invocation | At most 512 bytes |

The sector counter also bounds work hidden inside FatFs traversal of a malformed
chain. There is no unbounded rescan fallback after memory or work exhaustion.
These are work bounds, not a wall-clock timeout on a backend that never returns.

With the pinned ARM GCC 14.2.1 Runtime flags (`arm926ej-s`, ARM mode, `-Os`):

| Storage | Bytes |
|---|---:|
| One verifier workspace, including frames, path buffers, `FILINFO`, `FIL`, `DIR`, hashes and request copy | 27,956 |
| Dedicated FatFs LFN allocation | 512 |
| Additional live heap during verification | 28,468 |
| New bookkeeping within the preexisting exchange volume | 20 |
| Caller-owned request / report | 332 / 276 |

The workspace has a compile-time 32-KiB ceiling. Allocation failures refuse the
operation and unwind the lease. Host tests independently account for allocation
sizes and require the additional peak to equal workspace plus 512, with every
allocation released; host ABI sizes can differ from ARM.

GCC `-fstack-usage -fcallgraph-info=su` reports a 960-byte verifier frame and a
conservative maximum of 1,496 bytes of known static frames reachable through
the verifier, exchange, SHA-256 and pinned FatFs/Unicode objects. This sum even
includes generic FatFs write branches that the read lease prevents. It excludes
caller frames, indirect backend/allocator/observer frames, compiler division
helpers and libc calls. It is a compiler-derived partial bound, not a measured
original-OS stack high-water mark or a total platform stack reservation.

## Verification and output

The optional trusted observer receives the final pass's canonical bytes only
after the first full recomputation matched. It may receive a prefix before a
later failure; consumers must discard incomplete output. In normal use it can
be null. Success reports the canonical header and SHA-256 of that header, which
is the protocol's semantic digest, not the full manifest file hash.

Run the independent interoperability and fault test with:

```sh
python -m unittest tests.test_msc_tree_native -v
```

The test compiles production C and pinned FatFs under ASan/UBSan, creates a
synthetic FAT volume in RAM, and compares native emitted bytes with the
separately implemented Python builder and parser. Cases include empty trees,
empty directories/files, UTF-16 ordering, supplementary characters, a 255-unit
name, exact control leaves, a normal file beside those leaves, long paths,
depth 128, and depth/sibling overflow refusal. Faults include changed source
content between passes, invalid/truncated/aliased names, bad headers/context,
allocation/read/sync/close failures, short reads, callback cancellation,
reentrant operations and every conflicting owner/handle state. Tests require
no backend source writes and unchanged media bytes except deliberate external
fault injections, which are restored explicitly by the fixture.

The host codec's own malformed-wire tests and all-65,536-unit FatFs mapping
comparison remain separate in `tests.test_msc_tree`. Native tests do not
substitute for later Linux VFAT, original-OS or physical-device validation of a
future invocation path.
