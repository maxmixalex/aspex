# Borrowed read-only file identity and digest

`ax_stock_file_reader` provides a new, owned read-only scan/open/digest sequence on an already active `ax_stock_fs_borrow`. It copies the requested UTF-16 component, raw directory identity, descriptor identity, cursor and SHA-256 state into one resident object. A result becomes visible only after exact content reads, an explicit native EOF observation, both certain closes and a final lease check. The helper does not acquire or release the parent's filesystem mutex level, seek, write, create, sync, remove a file or enable a model/device operation.

This is newly implemented source. An older recovery receipt recorded a missing `stock_file_proof.c` and five symbols, but neither the source nor its header was recovered. This implementation does not claim to reproduce that receipt or its bytes. It exposes `scan_exact`, `open_bound` and `read_digest`, plus explicit initialization and cleanup; it does not invent the missing `scan_created` or arbitrary-buffer `read_bytes` contracts.

## Owned lifetime

The caller supplies one fully zeroed resident reader, the existing active child and a resident output object. The reader retains no request-name or output pointers. Its public fields are implementation state, not caller assertions or reusable permission tokens; they must not be modified or discarded while ownership is retained. Every operation freezes the child address, original parent address and epoch across the native callbacks, uses the real journal lease predicate, and reserves the child's operation guard during each callback. The parent, journal and owner busy reservations remain one throughout the borrow.

| Operation | Successful state and retained responsibilities |
| --- | --- |
| `reader_init` | `READY`, bound to the existing healthy borrow; no handles opened. |
| `scan_exact` | `PRESENT` retains one directory and the complete selected identity. `ABSENT` follows raw directory EOF and a certain directory close. |
| `open_bound` | `OPEN` retains distinct directory/file descriptors, opened once with literal mode `r` and bound to the selected raw identity. |
| `read_digest` | `SEALED` publishes length and SHA-256 only after both certain closes and a final lease check. The child and parent lease remain retained. |
| `reader_end` | `ENDED` on healthy cleanup. It does not call borrow end or parent release. It can also perform allowed certain closes after failure, while retaining poison and the first error. |

Initialization and scanning reject already used child handles. A second initialized reader cannot overwrite or clean up an incumbent reader's descriptor. The reader records its own descriptor identities and compares them around each native scope. Open-attempt responsibility is published before native acquisition; a returned valid descriptor becomes live before any subsequent checking callback. Failed or ambiguous acquisition sets unknown ownership and prevents both cleanup calls. There is no retry, alternate-name open or fallback acquisition.

The first error remains in the reader, child and original parent. A certain live handle may close once after an I/O error if the exact native lease still holds. The attempt is consumed before entering native close. A failed close or changed post-close lease retains live, attempted and uncertain state; the close is never retried. Callback substitutions cannot redirect poison to a replacement parent. A changed epoch is rejected even if both the child and parent epoch fields were changed together. Cleanup never clears a poisoned borrow's publication or permits parent release.

## Directory and name boundary

The scanner observes original raw slots until a real zero entry within 65,536 slots. Each slot uses two differently filled buffers and compares both complete raw bytes and the returned token, with guarded directory-record samples around the observations. This rejects unwritten buffers and matching short fills; it does not claim to detect every possible asymmetric short fill.

Before any original LongName call, the bounded v2 parser validates at most 20 LFN predecessors, their ordinals, checksum, padding and non-LFN/directory-start stopping boundary. The native output owns 261 UTF-16 units, including the final terminator; the original return is 26 bytes per LFN slot. SFN-only names come from the validated raw alias and do not call LongName. The selected identity retains the SFN, all LFN predecessors and the outer boundary with their original slots and tokens. The same bytes are re-observed before and after opening and around content reads.

The requested formal component must match exactly. Duplicate exact names, ASCII case collisions and ASCII alias collisions fail closed. Exact non-ASCII names, including Chinese components, remain supported. Case folding is deliberately limited to ASCII: the original lookup's complete Unicode case behavior has not been established. For example, observing U+00E9 while requesting U+00C9 can yield `ABSENT`. That result is only an exact-name observation, never proof of exhaustive Unicode alias absence, a removal postcondition or permission to unlink. A present-file result additionally requires the actual opened descriptor to bind to the selected raw token, size and starting cluster.

## Qualified native record and sequential reads

The native sampler requires the pinned resident table at `0x1A704`, exactly eight records, and a descriptor in `0..7` before copying any of the 44-byte record. It rejects a moved table or changed count and leaves its output untouched on rejection.

Independent qualification of the pinned original read/seek wrappers and instructions established the following layout and behavior. Those private checks used synthetic validation/cache/sector-transition/chain-lookup seams; they did not boot the original OS, exercise a real filesystem or run a device.

| Record bytes | Reader contract |
| --- | --- |
| `0`, `1`, `2` | Active `1`, drive `0`, read-only mode `1`. |
| `4..7` | Immutable starting cluster from the selected SFN. |
| `8..11` | Absolute byte cursor, required to equal the reader's exact sequential count. |
| `12..19` | Current cluster/sector may advance. Initial current cluster must equal the starting cluster. |
| `20..23` | Sector-local cursor; it may equal 512 at a sector boundary. Initial value must be zero. |
| `24` | One-byte sector index. Original byte load/store instructions qualify this width. |
| `25..27` | Preserved exactly; these bytes are not part of the allowed mutable sector index. |
| `28..35` | Immutable original directory token, bound to the selected SFN. |
| `36..39` | Zero for each successful content read; exact `0xF0305008` for the explicit EOF probe. |
| `40..43` | Immutable byte length, bounded by `0x7FFFFFFF`. |

Other unknown bytes are preserved rather than assigned guessed meanings. A read returning zero alone does not prove EOF: the qualified original can also return zero or a short count after a cache failure. Seek returns status zero on success and clamps the requested position to the file extent; this reader does not call it.

Each read requests the exact remaining length up to 1,024 bytes, checks the returned count, absolute cursor, descriptor and raw identity, then adds successful data to its private SHA state. The final one-byte request must return zero with the exact EOF status, unchanged absolute cursor and untouched probe byte. Short, negative, early-zero, trailing-data, changed-identity or changed-cursor observations poison the reader without publishing output. The output must not overlap the reader, child or parent, and remains byte-for-byte unchanged on failure.

This digest binds the observed bytes to a process-local read sequence. It does not establish a complete allocation chain, inventory, media durability, a global writer fence, capsule validity, post-removal absence or the broader `ax_removal_purge_backend.prove` contract. The helper remains unwired to mutation paths.

## Validation

The focused suite runs the real journal and borrower with faultable native ABI seams. It covers full EOF, empty and cross-sector/cluster content, maximum LFN capacity, Chinese exact names, the explicit non-ASCII case limit, malformed name chains, duplicate/case collisions, uncertain opens, wrong mode/token/size/cursor, changed raw identity, early/short reads, failed or touched EOF probes, callback reentry and pointer/epoch substitutions, output preservation, certain close after poison, uncertain-close no retry and retained parent release boundaries. The same complete C reader fixture executes as ARM926 instructions; no original firmware is embedded in the repository test.

The fixed-pool ARM sampler additionally checks all eight valid descriptors, invalid descriptors, changed counts and substituted resident/pageable/unmapped table addresses. The six focused unittest entries (journal host, borrower host and ARM, reader host and ARM, native-pool ARM) passed together. Host fixtures use AddressSanitizer and UndefinedBehaviorSanitizer. Strict Python typing, Ruff, formatting and targeted Clang analysis cover the new source and test files, and the new native translation unit is registered in the project's analysis commands.

With pinned ARM GCC 14.2.1 and `-Os`, the reader object occupies 5,084 bytes of caller-owned resident state. Its freestanding source object has 5,512 text bytes, no data/BSS, and a largest individual compiler-reported frame of 208 bytes. The corrected borrower object has 2,300 text bytes and a largest individual frame of 40 bytes. These are source-object and individual-frame measurements, not a linked image budget or a complete call-chain stack bound. An installed candidate still requires separate integration, residency, full stack and original-model qualification.
