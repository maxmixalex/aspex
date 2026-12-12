# MSC archive and host backup / MSC 归档与主机备份

The host tool uses an explicitly selected mounted USB Mass Storage filesystem.
It needs Python 3.12 or newer and the repository's Python sources; this path has
no debugger, vendor USB protocol, original firmware input, or third-party Python
dependency. It performs no writes to the mounted calculator volume. The Runtime
must first create a completed archive through its separate startup maintenance
flow. This source implementation and its synthetic host/ARM contracts do not
establish physical-device acceptance.

主机工具读取用户明确选择的普通 USB 大容量存储挂载目录，不使用调试器或私有 USB
协议，不需要原厂固件输入，也不向计算器卷写入数据。设备端必须先通过受控启动维护
生成完整归档。当前软件与合成数据测试不等同于真机验收。

## Device archive lifetime

The dedicated AXDG helper is armed from Shell for the protected startup flow;
it is not launched as an ordinary application. At its explicit EXPORT action,
Runtime acquires the original USB worker's [quiet lease](../storage/USB_QUIET.md)
before opening the existing FAT volume or enumerating original files. It never
creates or formats a replacement volume for an archive. The selected original
backing-file identity is read from the active descriptor, and only that exact
file is excluded from raw enumeration. Other original files, including an
inactive container, remain in the stream.

The helper borrows a private synchronous callback context. Ordinary application
file/update services are absent from that invocation. Runtime owns the writer,
its scoped allocation and every FAT handle; the helper owns its original-file
read handles and closes them before completion or USB transfer. This is an
ownership contract within the shared address space, not process isolation.
The writer submits one validated frame per FAT write, bounded to 4,656 bytes
(560-byte header plus at most 4,096 payload bytes), without allocating a second
frame buffer. This keeps the exchange layer's synchronous commit at the frame
boundary; it does not remove its dirty marker or flush barrier. Short or failed
writes are fatal, including a durably committed prefix. The writer independently reopens and
hashes its output before publishing completion.

F1 opens the normal Mass Storage interface only after a successful completed
capture. Safe eject returns to the quiet lease, so the original HID interface
does not resume between host transfer and final cleanup. Runtime first closes
FAT, then restores original USB ownership, then releases the archive scope.
An incomplete callback/timer restoration returns BUSY and keeps Runtime live.
A finished capture that was refused as busy is reported as unavailable after
cleanup; it cannot request a retry through an already released context.

A failure before completion leaves partial files. A failure in the final sync
or readback after the completion rename can leave a candidate `complete.axc`;
the device still refuses transfer success for that invocation. Its existence
alone is never sufficient: the host independently verifies the entire stream
and all copied payloads. No failure path grants conversion or deletion.

设备端只在启动维护工具的明确 EXPORT 操作后获取 USB 静默所有权，再打开已有 FAT
卷并读取原厂清单；不会为了归档新建或格式化卷。原厂活动容器根据实际打开句柄的
名称、大小和代际精确排除，非活动容器仍完整归档。每次原厂读取句柄都在完成或进入
USB 前关闭。最终先关闭 FAT，再恢复原厂 USB，最后释放调用资源；恢复仍忙时保持
Runtime 驻留。完成记录改名后的最后同步或读回若失败，文件可能已存在，但此次操作
仍失败，必须由主机独立验证内容，不能把文件存在当成完成或转换授权。

## Copy and independently verify

Create an empty parent directory on the computer or another storage device,
then select the exact directory shown by maintenance. The backup directory
itself must not already exist and must be on a different filesystem from MSC:

```sh
python -m migration.msc_archive copy \
  --mount /media/user/ASPEX \
  --capture System/Maintenance/0000000d-0102030405060708090a0b0c0d0e0f10 \
  --output /home/user/AspexBackups/capture-001
python -m migration.msc_archive verify /home/user/AspexBackups/capture-001 \
  --receipt-sha256 THE_EXACT_HASH_PRINTED_BY_COPY
```

On Windows, use the mounted drive, for example `--mount E:\`, and an output
such as `C:\AspexBackups\capture-001`. The parent must already exist. Names in
the original filesystem are retained as UTF-16 metadata, never used as Windows
output filenames. The mounted FAT tree is also stored under numeric filenames.
An inaccessible, unsupported or ambiguous source path stops the operation;
hidden files and empty directories are not silently skipped.

主机备份使用全新的外部目录。原厂文件名以原始 UTF-16 元数据保存，实际输出为数字
索引文件，避免 Windows 保留名与路径穿越。FAT 逻辑树中的隐藏文件和空目录也包含
在内；无法读取、名称歧义或不支持的路径会使操作失败，而不是静默遗漏。

Each source file is copied in 64 KiB chunks, flushed with `fsync`, closed,
reopened and SHA-256 checked. A second complete source enumeration and hash pass
must match. The startup sequence/nonce, exact native completion, native file
manifest and FAT logical manifest are bound in `receipt.json`. The printed
receipt SHA-256 can be retained separately. Verification re-flushes the external
backup through writable handles before independently rereading its files; it
does not promote readable cached bytes after a failed flush. POSIX directory
flushes are recorded separately from platforms without that interface.

No receipt authorizes conversion or deletion. `conversion_authorized` is always
false. After a successful copy and verification, use the operating system's
normal safe-eject function before leaving MSC mode. This tool does not infer a
successful eject, a successful original SAVE, or a hardware cold reset.

每个文件采用有界缓冲区复制、刷新、关闭和重新哈希，之后再次枚举并重读整个源卷。
回执绑定启动序号、nonce、原厂归档及 FAT 逻辑清单，仍明确不授权转换或删除。成功
后应通过操作系统安全弹出，再离开 MSC 模式；工具不推断安全弹出、原厂 SAVE 或硬件
冷复位已经成功。

## Guarantee and failure boundary

- `native/` contains every observed original-file payload except the one active
  FAT backing file, plus its exact reported name, attributes and byte hash.
  The inactive old container and selector anchor are ordinary original files
  and are included whenever they are not the active backing file.
- The active container's exclusion is bound to the Runtime's selected original
  filename, exact allocated byte length, inner sector capacity and observed
  volume/selector generations. Its logical contents are backed up under `fat/`,
  including the native archive itself. There is no recursive device self-copy.
- `guarantee_level: logical-tree` means host-visible paths and file contents,
  with observed host metadata. It is not an image of FAT directory entries,
  deleted/slack clusters, the original NAND map, or physical media.
- A short-alias observation produces `native_name_proof: alias-unresolved`.
  The bytes remain exportable diagnostic evidence, but exact original LFN
  identity is unproved; future conversion must refuse it without separate raw
  LFN evidence. Equal contents alone cannot establish filename identity.
- Space exhaustion, short I/O, failed flush/readback, source mutation, missing
  completion, bad hashes, symlinks, special files or inconsistent records stop
  the operation. Partial external files are retained. Existing output paths
  are never reused or overwritten. Original device files remain untouched.

第一版不分批删除原件来腾空间。设备端或主机端空间不足均应保留原件和已有部分输出，
且不产生转换授权。逻辑文件树备份不能冒充原始 FAT/NAND 镜像。短文件名回退仅证明
读取了对应内容，不能替代原始长文件名链证明。

The parser bounds each native read to 4096 payload bytes plus its 560-byte frame
header, accepts at most 65,536 original records, and retains no whole large file
in memory. The host tree has limits of 262,144 entries, 128 levels and 8192 UTF-16
path bytes. Exceeding a bound fails explicitly. These are tool limits, not FAT
capacity claims. The JSONL manifests have at most 65,536 bytes per record.

## Native binary contract

The exact C definitions are in `include/ax_msc_archive.h`. All integer fields
are little-endian. Both fixed records end in IEEE CRC32. Hashes are integrity
bindings, not signatures or device authentication credentials.

The directory is `/System/Maintenance/<8hex-sequence>-<32hex-nonce>/`. Existing
directories or files cannot be reused. The host derives and checks this name
from the binary begin/context; a directory name alone is never trusted.

`native.axs` starts with the 256-byte `AXMSCAP1` begin:

| Offset | Field |
|---:|---|
| 0 | Eight-byte `AXMSCAP1` magic |
| 8, 12 | Format 1; begin size 256 |
| 16, 20 | Frame header 560; maximum payload 4096 |
| 24, 28 | Archive-only flag 1; original revision 19148 |
| 32, 36 | Exact original backing-file bytes; inner MSC sectors |
| 40, 44 | Observed volume generation; selector generation |
| 48, 52 | Selected backing bank 0/1; exclusion reason 1 |
| 56, 60 | UTF-16 name byte length; reserved zero |
| 64 | Exact 96-byte startup context in ENTERED phase |
| 160 | Selected original name in 64 bytes; unused bytes zero |
| 224 | Seven reserved zero words |
| 252 | CRC32 of the preceding 252 bytes |

The original backing byte length includes its 4096-byte integrity area. It must
be at least `4096 + sectors * 512`, within the signed original-file I/O range.
A sector-aligned larger allocation is allowed after safe geometry rollback.
The active name must match the selected `ASPEXUSB.DAT` or `ASPEXALT.DAT` exactly,
with no NUL/FFFF code units or nonzero unused bytes.

Frames follow the existing observer layout: ten 32-bit scalar fields (40 bytes),
260 UTF-16 name units (520 bytes), then exactly `frame.bytes` data bytes. Never
write the full 4656-byte in-memory structure for a short frame. Sequence numbers
start at zero and are contiguous. File ordinals and per-file offsets are also
contiguous; zero-length files still have a file frame.

| Type | Meaning |
|---:|---|
| 6 | First frame: 400-byte original Function template, attributes 2 |
| 7 | Second frame: the same 96-byte startup context, attributes 1 |
| 4 | Optional observed short alias before that original file |
| 1 | File bytes, at most 4096 per frame |
| 8 | Exactly one active-container exclusion; name/size equal begin, no data |
| 2 | Last frame: successful complete directory scan; index is the total count |

Type 8 occupies its normal original directory ordinal. Its offset, payload
length and status are zero. The final count includes that exclusion. An active
container cannot also appear as ordinary file data.

Only after the full native stream is closed, synced, reopened and SHA-256 checked
may the device publish `complete.axc`, then close/sync/read it back too:

| Offset | Field |
|---:|---|
| 0 | Eight-byte `AXMSEND1` magic |
| 8, 12 | Format 1; record size 96 |
| 16, 20 | Entire native stream bytes including begin; frame count |
| 24, 28 | Original file count including exclusion; archive-only flag 1 |
| 32 | SHA-256 of every native stream byte |
| 64 | Startup sequence |
| 68 | Sixteen-byte nonce |
| 84 | Two reserved zero words |
| 92 | CRC32 of the preceding 92 bytes |

## Maintenance-file ownership

`maintenance.py` recognizes the exact fixed names `AXMI0.dat`, `AXMI1.dat`,
`AXMH0.axf` and `AXMH1.axf` only after validating their complete contents.
Intents require the full 160-byte AMI1 identity, supported fields and CRC.
Banks require a valid complete AXF with the reserved AXDG identity, GUI entry
and maintenance capability set. A current intent reference must also match
length, version and SHA-256. Damaged/unknown files are retained as unrecognized.

After repeated rearming, both current journal slots can refer to the new bank.
A still-valid unreferenced old AXDG bank may be explicitly selected only with
its complete external archive; its manifest states that historical journal
ownership was not proved. Recognition never creates a deletion selection, and
no prefix-based cleanup exists. This is structural ownership evidence, not a
cryptographic signature proving the origin of arbitrary executable code.
