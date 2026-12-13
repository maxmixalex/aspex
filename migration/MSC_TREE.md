# Deterministic FAT semantic tree, AXMSTRE2

This is a read-only input contract for future device recomputation. The shipped
`migration.msc_tree` module can build, inspect and compare this format. It does
not authorize conversion, rewrite original files, eject a volume or restore
firmware. Its reports always contain `conversion_authorized: false`.

The existing `AXMSCAP1`/`AXMSEND1` archive, AXDG helper and v1 backup receipt remain
archive-only. Changing a JSON boolean or presenting an AXMSTRE2 file cannot
enable apply. A future apply protocol needs its own protected authorization and
must independently check native-name proof, the external backup, device state,
the plan and the tree after safe host eject.

这是主机与设备可共同重算的**只读逻辑树契约**，不是卸载授权。旧 v1 归档永远只读；
该工具不会删除、转换或覆盖原厂数据。它也不证明设备身份、真实硬件冷启动或原厂
RAM 中的未保存数据已经持久化。

## Meaning and limits

The tree describes exact root-relative UTF-16 names, kinds, topology, file sizes
and SHA-256 content. It includes hidden files, empty files, empty directories and
an explicit root. It does not encode FAT allocation, short aliases, directory
entry order, volume labels, timestamps, DOS attributes, host permissions or
inode numbers. The v1 external backup retains its separate original-file and
host metadata. A semantic tree is not a raw FAT image or physical recovery copy.

The following are limits of this maintenance format, not restrictions on normal
FAT file management. Exceeding a limit fails; the tool never truncates a tree.

| Quantity | Limit |
|---|---:|
| Records, including root and control files | 262,144 |
| Depth, with root at zero | 128 |
| Direct children of one directory | 1,024 |
| Filename component | 255 UTF-16 code units |
| Root-relative path, including `/` separators | 4,096 UTF-16 code units |
| Single ordinary FAT file | `UINT32_MAX` bytes |
| Sum of ordinary and control file sizes | `volume_sectors * 512` |
| Volume sectors | 1 through `floor((INT32_MAX - 4096) / 512)` |
| Entire manifest | `INT32_MAX` bytes |
| Exact predeclared control files | 0 through 6 |
| One control file | 512 through 65,536 bytes, multiple of 512 |
| Sibling traversal work budget per scan | 16,777,216 |

All size, count and offset arithmetic must use checked wide intermediates before
narrowing. Count sums cannot wrap. Every reserved field and unknown flag is
rejected. All fields are little-endian. There is no padding between records;
native code must decode fields rather than cast potentially unaligned records.

Names use valid UTF-16LE without a terminator. No normalization is performed.
Reject malformed surrogate pairs, NUL, U+FFFE/U+FFFF, C0 controls, `\ : * ? " < > |`,
empty components, `.`/`..`, and components ending in space or dot. `/` is the only
path separator, with no leading or trailing separator. Only the root path is
empty. Windows reserved basenames are not renamed; a host unable to open such a
mounted path fails rather than substituting a different object.

Within each directory, children are in strictly increasing **unsigned UTF-16
code-unit lexicographic order**. This is not byte order on UTF-16LE, Unicode code
point order, locale collation or casefold order. Emit a directory before all its
descendants, then the next sibling: true depth-first preorder.

Reject sibling names that compare equal after the frozen FatFs `ff_wtoupper`
conversion applied to each 16-bit code unit. The mapping is taken from FatFs
R0.16 patch2, revision `ab992fcf2926b8a1ee3f0a8f9cefb6584174100d`, whose
`ffunicode.c` SHA-256 is
`86cd4710c0968f0335e631ad440f90f5d3e92aa10d9bac6981533a32fd8e87c2`.
The Python port retains its license. Concatenating all 65,536 mapped units as
little-endian uint16 produces SHA-256
`d882b158e0ef06d39d74dc438e0b520f986dadae472fcfe63c7be8570948a97e`.
The test compiles the pinned original C function and compares every unit; no
Python Unicode database, `upper()` or `casefold()` determines wire semantics.

## Header: exactly 192 bytes

| Offset | Type | Field |
|---:|---|---|
| 0 | byte[8] | ASCII `AXMSTRE2` |
| 8 | u32 | format version, 2 |
| 12 | u32 | header bytes, 192 |
| 16 | u32 | tree record header bytes, 64 |
| 20 | u32 | control descriptor header bytes, 16 |
| 24 | u32 | flags, zero |
| 28 | u32 | nonzero startup sequence |
| 32 | u32 | logical MSC capacity in 512-byte sectors |
| 36 | u32 | record count, including root |
| 40 | u32 | directory count, including root |
| 44 | u32 | ordinary file count |
| 48 | u32 | control file count; also control descriptor count |
| 52 | u32 | reserved, zero |
| 56 | u64 | sum of FILE and CONTROL record sizes |
| 64 | u64 | exact total manifest bytes, including this header |
| 72 | byte[16] | nonzero nonce, unchanged bytes from the independent context |
| 88 | byte[32] | nonzero SHA-256 of the associated complete native capture stream |
| 120 | byte[32] | SHA-256 of the canonical control descriptor table |
| 152 | byte[32] | SHA-256 of all bytes after this header: table plus tree records |
| 184 | u32 | reserved, zero |
| 188 | u32 | IEEE CRC32 of bytes 0 through 187 |

`directory_count + file_count + control_count == record_count` and at least one
directory must exist. The native capture SHA and context bind inputs; neither
their existence nor their being nonzero authenticates a device or establishes
that the native archive is complete.

The report's `semantic_sha256` is **SHA-256 of this complete canonical 192-byte
header**, transitively binding the body and table hashes, context and counts.
It is distinct from SHA-256 of the entire external manifest file. A future
authorization must explicitly name the digest it binds. Neither digest is an
authorization by itself.

## Exact control descriptors

Immediately after the header are `control_count` descriptors, in strict
`(role, bank)` order, without duplicate pairs:

| Offset in descriptor | Type | Field |
|---:|---|---|
| 0 | u16 | role: 1 request, 2 authorization, 3 result |
| 2 | u16 | bank: 0 or 1 |
| 4 | u32 | preallocated file size, 512-aligned and at most 65,536 |
| 8 | u16 | path byte length, nonzero/even/bounded |
| 10 | u16 | flags, zero |
| 12 | u32 | reserved, zero |
| 16 | byte[path bytes] | exact UTF-16LE path, no terminator |

The path is completely determined by context and role/bank:

```text
System/Maintenance/<sequence:8-lowercase-hex>-<nonce:32-lowercase-hex>/control/<role-name><bank>.axc
```

For example, role 2/bank 1 ends in `control/authorization1.axc`. Arbitrary paths,
case aliases or a different capture directory are not accepted. Every declared
slot must already exist as a regular leaf of the exact size before the first
snapshot. Missing files are not virtual placeholders and are never created by
this host module. With zero slots the table is empty and its hash is SHA-256 of
the empty byte string.

Only the contents of those exact leaves are outside the semantic content hash.
Their names, topology, size, role and bank remain bound by the table and CONTROL
records. A future role-specific parser must validate their control record
contents; this exception is not permission to accept arbitrary control bytes.

All parents and every other file under `System/Maintenance` are included normally.
An undeclared filename that looks like a control slot is an ordinary FILE.
Full typed plans, tree files, receipts, archives and other user data cannot be
added to the ignored set. A host cannot extend the declaration after snapshot;
future native authorization must compare it to independently protected state.

控制槽的目录来自完整 sequence/nonce，不能只凭目录前缀忽略整个 Maintenance。
槽必须预先存在且大小固定；其内容仍要由未来独立控制协议检查。主机声明文件仅是
这套只读工具的输入，不能用它自行证明获得了设备授权。

## Tree records: 64-byte header plus path

Records follow the table. The fixed header is `<IIHHHHII32sQ`:

| Offset in record | Type | Field |
|---:|---|---|
| 0 | u32 | ordinal, exactly 0, 1, 2, ... |
| 4 | u32 | parent directory ordinal; root uses `0xFFFFFFFF` |
| 8 | u16 | kind: 1 DIRECTORY, 2 FILE, 3 CONTROL |
| 10 | u16 | depth, root zero |
| 12 | u16 | UTF-16LE path byte length |
| 14 | u16 | flags, zero |
| 16 | u32 | file size, zero for directories |
| 20 | u32 | direct child count; zero for leaves |
| 24 | byte[32] | FILE content SHA-256; all zero for DIRECTORY/CONTROL |
| 56 | u64 | absolute byte offset immediately after the entire subtree |
| 64 | byte[path bytes] | exact root-relative UTF-16LE path |

The first record is DIRECTORY ordinal 0, depth 0, empty path, zero size/hash,
parent `0xFFFFFFFF`, and subtree end equal to total manifest bytes. With no
controls and no files, the empty tree is exactly a 192-byte header plus this
64-byte root record, or 256 bytes.

For a leaf, subtree end is exactly the offset after its own path. A directory's
subtree ends after its last descendant; an empty directory ends after its own
path. End offsets are actual file byte offsets, not ordinal counts or virtual
offsets. They must be record boundaries.

A parser keeps the open ancestor stack. On each subtree boundary it closes
directories and checks the observed direct child count. Each nonroot entry must
name the current open parent, have parent depth plus one, and have exactly that
parent path plus one valid component. Its subtree must fit inside its parent's.
Sibling order must be strict. It must never re-enter a closed directory. EOF
must coincide with all subtree ends and total bytes, with no remaining child
counts, unseen slots, extra records or trailing byte.

## Bounded host and native processing

The host walker keeps a depth stack and only one directory's bounded scan at a
time, discarding the directory list before descending. It does not retain the
whole tree or file contents. File hashing uses 65,536-byte chunks. The parser
keeps ancestor state and bounded sets of folded sibling-name hashes. Hash
collisions in those sets can only cause a conservative refusal.

For each directory with `n` direct children, charge `2*n*(n+1)` sibling steps;
the sum must not exceed 16,777,216. The format rejects a tree whose canonical
cardinality already exceeds this budget. The host's repeated directory scans
fit within that bound. Native code can scan for the next UTF-16 sibling, compare
case aliases, and use validated `subtree_end` links to skip descendants while
checking same-directory records; it need not repeatedly scan the whole tree.
Any additional native metadata/subtree-size passes must also have an explicit
global work budget and stop on exhaustion. Native implementations must not use
an unbounded fallback when a faster method exhausts memory.

A future native recomputation can obtain record/path lengths and subtree sizes
in bounded metadata passes, then emit exactly the same canonical bytes while
hashing ordinary files. It can receive an expected header and the small exact
slot table through the fixed control records, without copying the entire new
manifest back into the active FAT volume.

`build_tree` creates a new **external** manifest exclusively, patches subtree
ends, hashes the final body, publishes its header, flushes/fsyncs, closes, reopens
and validates the wire. It then compares two complete source walks against the
manifest. Thus ordinary file content is read three times during a successful
build. `verify_tree` validates the complete wire before two complete file-tree
comparisons. Each pass has the same finite counts and sibling budget; a build
hashes at most three times the declared logical payload bytes. These are work
and byte bounds, not a guarantee that a faulty I/O device will answer by a wall
clock deadline.

The module refuses symlinks, reparse points, hard-linked regular files and
special files. It checks file identity before/after reading and directory
fingerprints during DFS. It detects additions, deletions, renames, content/size
changes and manifest changes. Host metadata changes *between* complete snapshots
do not change semantic bytes. The volume must nevertheless be quiescent: this is
not an atomic filesystem snapshot or a sandbox against a malicious host OS
changing and restoring directory ancestors during individual system calls.

On any short write, fsync failure, structural mismatch, unexpected read error or
change, no successful report is returned. An exclusive partial output is left
for diagnosis and is not reused automatically. A syntactically valid partial
artifact or a successful old report cannot authorize any device mutation.

The external manifest cannot be inside the source tree. Putting a newly built
manifest into the tree it describes either changes that tree or creates a
self-reference; there is no directory-wide or manifest-specific exception.
Existing tree/plan files in the source are ordinary covered files.

The production `build` CLI additionally requires the output parent's filesystem
identity (`st_dev`) to differ from the mounted source. This rejects a second
mount alias of the same volume before creating the file. The directory-oriented
Python `build_tree` API permits sibling directories on one filesystem for
synthetic fixtures and offline logical-tree processing; it checks resolved
containment, and does not claim an independent external backup. The read-only
`verify` and `inspect` commands do not require different filesystems. Actual MSC
callers must supply the entire volume root, not a selected subdirectory.

## Host interface and validation

Python entry points are `scan_manifest(stream, expected_context=..., expected_slots=...)`,
`build_tree(root, output, context, slots=())` and
`verify_tree(root, manifest, context, slots)`. A scan visitor may observe entries
for read-only comparisons; a prefix is never validated authorization.

```sh
python -m migration.msc_tree build /external/tree.axt \
  --mount /mounted/aspex --declaration /external/predeclared-context.json
python -m migration.msc_tree verify /external/tree.axt \
  --mount /mounted/aspex --declaration /external/predeclared-context.json
python -m migration.msc_tree inspect /external/tree.axt
```

The bounded declaration has exactly `sequence`, `nonce_hex`, `sectors`,
`native_sha256` and `slots`. Each slot has only numeric `role`, `bank`, `size`.
Unknown/duplicate fields, supplied paths, an authorization boolean and declarations
over 8192 bytes are rejected. `inspect` checks structure, not the live volume.

`tests/test_msc_tree.py` uses independent wire fixtures, repairs CRC/SHA fields
before malformed-structure checks, exercises real temporary directory races,
fsync failure, control exclusions, invalid DFS boundaries and resource limits,
and cross-checks all 65,536 case-map entries against the compiled pinned C code.
These are host contract tests. They are not physical-device or native apply
acceptance evidence.
