# Original archive v2 / 原厂原始目录归档 v2

This is the bounded archive-only protocol for preserving original directory
identity separately from the path used to open file content. It does not grant
conversion, deletion, firmware restore or hardware-reset authority. The host
codec, pure C record codec, Runtime sink and standalone ARM producer are
implemented. Independent host/C tests and a controlled ARM ABI harness exercise
them. A separate [actual v2 original-OS model run](../acceptance/archive-v2-3.1.md)
now passes on its recorded helper/Runtime, including external host verification
and ordinary OFF; physical-device and full-removal gates remain open.

本协议分别保存原始目录身份和实际用于打开内容的路径，所有结果均仅供归档。
它不授予迁移、删除、固件恢复或实机冷启动证明。Host/C codec、Runtime sink 和
独立 ARM producer 已实现，并经过离线交叉测试；另有[原厂模型实际验收](../acceptance/archive-v2-3.1.md)
覆盖所记录构建的外部主机核验及普通 OFF，实体机和完整卸载仍需单独验收。
旧 v1 归档和旧回执不会获得新的身份保证。

The current v2 helper uses the same application-side `ax_ui` controls as SDK
examples and CAS: a compact title, bounded text, six softkeys and inherited
English/Chinese labels when the ordinary text service is available. It paints
only between file operations and uses the optional display-present service;
it never calls original redraw while borrowing the maintenance display.
Unavailable fonts fall back to the resident ASCII renderer. An uncertain source
close also selects resident ASCII, keeps the helper and quiet owner, and offers
no ordinary return or USB action. The export protocol and close discipline are
unchanged. A successful USB session is described as a session ending, not as
proof that an external backup was copied or verified.

新版 v2 助手复用 SDK UI Kit 的标题、软键及中英文标签，不在文件操作中插入绘制。
字体不可用时使用驻留 ASCII；源文件关闭状态不确定时同样退回驻留绘制，并继续保留
助手及 quiet 所有权。成功结束 USB 会话不会显示成外部备份已经复制或校验。
这项界面源码改进另需最终组合构建的实际 LCD 验收，不借用此前归档截图作为证明。

The Core30128 development path gives the cold helper a restricted service
query. Only TEXT, DISPLAY and SYSTEM_INFORMATION are discoverable; the latter
keeps its v1 layout but exposes only the scoped language read. Its storage
status and original-space slots return unavailable without calling storage.
Objects, threads, executable-memory, transient-file, graphics and hardware
queries remain unavailable, and all ordinary file/path/update API slots remain
cleared. Older Core30127 keeps `query_service` null and therefore shows the
helper's English ASCII fallback, even if the Shell preference was Chinese.

Text uses the existing foreground scope and a temporary font backend for each
call. It retains no font handle. Drawing and present use that scope's borrowed
original surface; present does not ask the original UI to redraw. A live child
or archive/quiet owner keeps cleanup busy, with the existing API, image, stack
and display lease retained. Final display restoration still follows successful
archive retirement and deferred scope cleanup. The helper's 16 KiB stack is
unchanged. Cold startup has no inherited Shell UI preference; the text service
reports the actual original-OS language, so bilingual model gates must change
that language through the normal original interface.

The production query and resource contracts cover forbidden-service output
preservation, language reads, foreground/child-scope rejection, unavailable
storage slots, borrowed display retention, deferred restore, and rejected
callbacks after scope retirement. The same synthetic C contract also executes
as ARM and mixed ARM/Thumb instructions at two independently linked addresses,
checking saved registers, exact SP restoration and the 16 KiB guard. Host/ARM
fixtures do not replace the final combined Core/maintenance/helper model gate.

## Version and enclosing records

The 256-byte begin and 96-byte completion keep their v1 layouts and CRC rules,
with magic `AXMSCAP2` / `AXMSEND2` and format 2. The 96-byte startup context is
still **context format 1**. Private AXDG helper version `0x00030000` selects
transport/disk v1; version `0x00030001` selects transport/disk v2. Unknown helper
versions fail before opening storage. A v2 helper rejects transport 1 before
`begin`. The original v1 host decoder and v1 sink remain explicit branches.

Frames retain the 560-byte header and at most 4,096 payload bytes. Magic is
`0x32434d41` (`AMC2`). Sequence is contiguous from zero; status, name_bytes and
the entire 520-byte legacy name area must be zero. No frame contains a host
pathname. All integers below are little-endian, without implicit C padding.

| Kind | Payload | Header index / size / offset / attributes |
| --- | --- | --- |
| 6 | 400-byte Function template | 0 / 400 / 0 / 2 |
| 7 | Exact 96-byte begin startup context | 0 / 96 / 0 / 1 |
| 12 | DIRECTORY_SCOPE, 67 bytes | 0 / 67 / 0 / 1 |
| 9 | IDENTITY | ordinal / original file size / 0 / original attributes |
| 10 | OPEN | same ordinal / original size / 0 / original attributes |
| 1 | DATA | same ordinal / original size / content offset / original attributes |
| 8 | EXCLUDED, no payload | same ordinal / active backing size / 0 / original attributes |
| 11 | FILE_SEAL, 64 bytes | same ordinal / original size / captured bytes / original attributes |
| 2 | END, 80 bytes | sealed count / 80 / 0 / 0 |

The first three frames occur exactly once. Each subsequent ordinal is
`IDENTITY, OPEN, DATA+, FILE_SEAL`, or `IDENTITY, EXCLUDED, FILE_SEAL` for the
single active backing file. An empty ordinary file has one zero-length DATA.
Only a valid seal advances the ordinal. END must be the final frame. Maximum
original file count is 65,536. All file extents fit signed 32-bit original I/O.

## Directory scope and completion

DIRECTORY_SCOPE has magic `AXD2` at 0, record_bytes=67 at 4, scope_id=0 at 8,
scope_kind=1 at 12, revision=19148 at 16, pattern_bytes=3 at 20, the actual
nonnegative signed FindFirst result at 24, ownership_flags=1 at 28,
read_method=1 at 32, completion_method=1 at 36, 24 zero bytes at 40, and the
three exact ASCII bytes `*.*` at 64. Scope kind 1 means the original current
directory observed using that pattern; it does **not** claim a separately
verified physical root directory. Ownership flag 1 describes one owned handle
used serially until END. The numeric handle is diagnostic, not a file identity.

END has magic `AXE2` at 0, record_bytes=80 at 4, scope_id=0 at 8, sealed_count at
12, last_sfn_slot at 16, original FindNext terminal result `0xf030501f` at 20,
directory close result 0 at 24, completion_method=1 at 28, exact scope payload
SHA-256 at 32, close_attempted=1 at 64, and 12 zero bytes at 68. This terminal
code also folds some read errors; completion method 1 is explicitly
`original-findnext-sentinel`, **not** a raw end-marker or full-directory proof.
Additional raw-tail completeness would need a new explicit completion method
and independent validation. It is not inferred from END or a valid stream hash.

## IDENTITY

The 96-byte prefix is: `AXI2` at 0, record_bytes at 4, ordinal at 8, scope_id=0
at 12, sfn_slot at 16, slot_count at 20, capture_flags=3 at 24, chain_status at
28, exact original 40-byte entry at 32, derived_name_units at 72, read_method=1
at 76, boundary_kind at 80, and 12 zero reserved bytes at 84.

Flags 3 mean complementary-prefill equal rereads (bit 0) and a serial owned
enumeration handle (bit 1). They describe producer observations, not guaranteed
atomicity or exact low-level read counts. Read method 1 uses original raw-slot
entry 0x108D35 with two 32-byte buffers prefilled A5 and 5A. Both returned
64-bit tokens and all bytes must match. The cluster path does not return the
read count, so this comparison alone cannot rule out every partial-read case.

Each following 48-byte slot is index at 0, role at 4, token low/high at 8/12,
and raw 32-byte entry at 16. The first role is SFN=1. Nearest-first LFN roles=2
follow, up to 20. If a predecessor exists, the final role is OUTER_BOUNDARY=3,
whose raw attribute must not be 0x0f. Thus at most 22 slots and 1,152 payload
bytes are accepted. Indices descend exactly by one. Boundary kind 1 means
directory start: the final recorded SFN/LFN index is zero and there is no outer
slot. Kind 2 means one non-LFN outer slot is present. An over-cap LFN chain
fails the capture; it cannot be truncated into a complete identity.

The SFN slot is `entry.next - 1`, with index at most `0x03fffffe`. Its token
must be positive as signed 64-bit and equal both entry.location words. Other
tokens must be nonnegative; none is interpreted as a physical NAND address.
Raw first byte 00/E5 and directory/volume attributes are rejected. Raw attribute
and size must equal entry.attr and entry.size. The raw 11-byte SFN, including
05, is preserved. Its space-trimmed dotted alias, with only the original leading
05-to-E5 normalization, must exactly match the zero-terminated reported alias.
Entry padding and the unassigned word are preserved as opaque bytes.

Chain status 1 is SFN-only; 2 is a bounded, valid, usable LFN component; 3 is a
bounded malformed or unusable LFN observation. The host independently derives
this classification. Valid chains have exact ordinals 1..N, only the last
0x40 marker, attribute 0x0f, type and first-cluster zero, and the raw SFN
checksum. UTF16 positions are preserved before interpretation: after one NUL,
padding must be FFFF; a full final slot need not contain NUL. The number of LFN
slots is exactly `ceil(name_units / 13)`; redundant empty slots are unresolved.
The name contains
1..255 units, no FFFF, controls below 32 or `"*/:<>?\\|`, is not `.`/`..`, and
does not end in space or dot. Surrogate units are retained, not normalized.
Malformed chains have derived_name_units=0 and may be archived through their
observed alias. They never become a resolved name merely because content agrees.

## OPEN and FILE_SEAL

OPEN has an 80-byte prefix: `AXO2` at 0, record_bytes at 4, exact IDENTITY
payload SHA-256 at 8, long_attempted at 40, signed long_result at 44,
alias_attempted at 48, signed alias_result at 52, selected_kind at 56,
long_bytes at 60, alias_bytes at 64, selected_bytes at 68, name_policy=1 at 72,
and reserved=0 at 76. Exact UTF16LE candidates follow in long/alias/selected
order, excluding their call-time NULs. Bounds are 510/30/510 bytes. Unattempted
results are zero and explicitly distinguished by attempted bits.

For status-2 LFN, the exact decoded candidate is attempted first. Success
selects kind 1 and no alias call. Only actual not-found `0xf030500c` permits
alias fallback; other errors fail the capture. SFN-only or unresolved chains
have no long candidate or long attempt and directly attempt the observed alias.
A successful alias selects kind 2. Selected bytes exactly equal the successful
argument. Returned descriptors are observed results, not an independent proof
that the opened file handle maps to the recorded directory slot.

FILE_SEAL is 64 bytes: identity SHA-256 at 0, content_bytes at 32, content CRC32
at 36, signed EOF-read result at 40, signed close result at 44, post_raw_status
at 48, post_slot_count at 52, read_method=1 at 56, and flags at 60. Ordinary
flags=7 mean EOF attempted (bit 0), content close attempted (bit 1), and all raw
slots/boundary reread and equal (bit 2). EOF, close and post status are zero;
content length/CRC match DATA. Excluded flags=12 set post-check and exclusion
(bit 3), with zero content/CRC/EOF/close fields; the zero I/O fields are explicitly
unattempted. Post slot count equals IDENTITY. The active backing's exact alias,
optional valid long component and backing size must agree with begin; ambiguous
active-name candidates fail instead of entering their own content stream.

## Bounds and evidence semantics

The device keeps only the current identity/open state, digest, CRC and offsets.
SFN indices strictly increase. The host additionally rejects a reused SFN
location token; shared outer-boundary/LFN observations are not globally deduped.
Different SFN locations and aliases with the same displayed name or payload
produce separate ordinal records and separate indexed `.dat` files.

The host reconstructs raw identity, validates all joins and close/seal state,
and hashes/fsyncs/reopens extracted payloads. Names are stored as hex and optional
display values, never used as host paths. The receipt separately identifies raw
observations, name classification, actual open arguments and the still-unproved
handle-to-slot binding. Every result contains `conversion_authorized=false`.

原始槽数据、名称解码、实际打开参数、内容读取和目录终止各自保存，不能互相替代。
同名或相同内容不会去重；别名可以用于保留内容，但不会因此取得删除权限。真正的
卸载仍需要独立的 F 维护入口、持久事务、用户数据完整备份和终态复核。

## Implementation and validation / 实现及验证

Build the separate diagnostic with:

```sh
poetry run python -m migration build-helper --mode archive-v2 --output build/archive-v2
```

The normal distribution still selects `archive` (v1); the recorded v2 model
acceptance does not silently replace that packaged helper. Its separate `archive-v2` build links only the
read-only producer, record codec and SHA-256 core. It has no LongName, original
write, unlink, typed converter or apply dependency. Runtime accepts either
known helper version through separate format branches; both host decoders
require the exact helper/disk-version pair.

| Layer | Maintained verification | Remaining boundary |
| --- | --- | --- |
| Pure C records | ASan/UBSan exact extents and failure output; independent Python acceptance, rejection and wire equality | No original calls or full-stream ownership proof |
| Runtime sink | Real FatFs output, reread hashes, sticky source/storage failures, malformed order and seal rejection; independent host parsing | Completion is a durable stream record awaiting host validation, not a verified backup |
| ARM producer | Actual compiled ARM instructions with controlled ABI stubs; 64-bit raw results, each I/O/emit fault, short prefixes, 20/21 LFN bounds and post-read changes | Stubs do not establish the real original directory ABI or physical persistence |
| Original OS model | [Exact v2 run](../acceptance/archive-v2-3.1.md): 88 content files, raw-slot/read comparison, mounted host copy/verify, original HID and OFF | No raw-directory completeness, handle-to-slot contract, typed-object reconstruction or physical-device acceptance |

If an original close fails, its consuming-close contract is unknown. The
producer retains its loaded image, application scope and quiet lease, rejects
ordinary return/USB transfer, and requests a recovery restart. It does not
retry close or free state that a possibly live original descriptor may reference.
The source error survives even if `finish` incorrectly returns zero. All partial
archive files remain available, and a failed source operation cannot publish
completion.

A deliberate repeated-token stream can pass the constant-space device checks
while the host rejects it. This is the documented division above: neither the
device's zero status nor `complete.axc` replaces `scan_native` and durable host
backup verification. No such record authorizes a later mutation.

生产构建仍保留 v1 默认归档；v2 通过独立模式构建，本次实际模型验收不会自动替换维护包。
ARM 测试执行真实编译指令，但原厂接口由受控桩提供，不能当作实机或完整目录证明。
源 close 失败时不能猜测句柄已消费：程序保留自身及资源作用域，只能进入恢复重启，
不会重复 close、回到普通 UI 或开启 USB。设备完成记录仍须经主机独立解析和落盘
校验；全局重复位置检查由主机执行，任何结果都不产生迁移或删除权限。
