# Original read-only handle binding

The optional `ax_archive_binding` component joins an existing raw-directory identity, the exact recorded original open attempt and its actual returned descriptor. It does not infer that association from a displayed name, equal content, equal length or a shared first cluster. The new opt-in `archive-v3` helper (`0x30003`) emits that evidence in a versioned stream. Previously accepted format-one and format-two archives retain their `raw-observed-open-binding-unproven` result; neither this source integration nor its controlled ARM execution upgrades their original-model receipts.

The native sampler requires the caller to own exactly one original filesystem mutex level. It reads the original descriptor-table pointer and count, verifies both descriptors are in the original resident table and active, and copies the complete 44-byte file record. Two original raw-slot reads are surrounded by three complete table/handle/owner samples. Each raw buffer starts with a different fill (`A5` and `5A`); all 132 bytes of the samples, including both raw tokens/slots, must agree. This rejects an unwritten buffer or matching short writes. It does not detect every possible asymmetric short write. The sampler neither acquires nor releases the outer mutex, reads file content, closes a descriptor nor links a write/delete operation. Failure leaves the caller's real file, directory and mutex responsibilities intact.

The Rev19148 table is pinned to `0x1A704`, with exactly eight 44-byte records and an exclusive end of `0x1A864`. The original FS initializer passes the fixed RAM pool `0x1A6B4`, one drive and eight handles; its pool assignment computes `pool + 80 * drive_count` and publishes that table pointer. The independently replayed 94-file, two-pass trace agrees with this geometry. The earlier 64 MiB debugger observation bound is not a valid native memory contract and is no longer accepted. These table copies cannot address an HVMI page. The original raw-slot API can still perform normal directory-media I/O; this interface does not claim that the entire original call is free of paging or storage access.

Rev17818's intact original image independently gives the same pool geometry:
its initializer at `0x3B1344` publishes the table through `0x1F87C`, using the
original loaded drive/handle counts at `0x24064` and `0x24068`. Native admission
still requires the initialized owner and actual original-system execution.
The selected C target writes and checks its exact revision in directory-scope
and handle records. The desktop reader requires every such record to match the
archive BEGIN revision; mixed-revision streams are rejected. Existing Rev19148
wire bytes and historical summary hashes remain reproducible.

The pure codec decodes the exact existing v2 identity and open records before accepting the snapshot. The descriptor must be the successful long-name or permitted alias-open result, distinct from the directory descriptor. The real file record must be active and read-only, have both initial cluster fields equal to the SFN's first cluster, have both initial position fields zero, preserve the exact sector/within-sector/drive token and contain the recorded file length. A different directory entry is rejected even when its cluster and content could be identical. Unknown handle bytes are preserved rather than assigned guessed semantics.

The fixed 224-byte `AXHNDL01` record carries the original table geometry, filesystem owner, actual handle bytes, raw SFN and token, and hashes of both input records. Its independent Python decoder repeats the joins. This is evidence validation, not producer authentication or a global writer lease. It also does not prove FAT-chain ownership, directory EOF or complete uninstall. No existing host receipt is upgraded by the presence of the standalone codec.

The format-three producer takes the original filesystem mutex before a read-only open, samples the new descriptor before the first content read, and releases the mutex through its checked native owner. It emits the unchanged OPEN record followed immediately by a fixed 224-byte kind-13 binding, before DATA. A normal rejected binding releases its healthy owner and closes the actual opened file once. Uncertain acquisition, ownership or release enters the resident `ax_archive_owner_uncertain` park: it retains the file, directory and USB quiet responsibilities and does not close, transfer, draw through original services or return to Core. A model observer must independently follow the actual original open/constructor return, raw-slot calls and copied table bytes before a new helper can claim this stronger guarantee. The currently proven finalizer constructor trace establishes the Rev19148 layout; it is not a substitute for that new helper's execution evidence.

The C and independent Python consumers require kind 13 immediately after every nonexcluded OPEN. Their bounded join owns the identity fingerprint and open-record hash rather than retaining pointers into the producer's reusable frame. A rejected binding leaves the writer unchanged; successful binding clears the pending join, and stream completion requires matching open and bound counts. This extends the optional maintenance writer by 108 bytes; the general Core does not gain the codec.

Host checks cover redirected descriptors, equal-size alternate slots, drive/token disagreement, changed raw bytes, writable modes, nonzero initial positions, relocated tables, recursive/foreign filesystem owners, malformed records and unchanged outputs on failure. The C codec runs with AddressSanitizer and UndefinedBehaviorSanitizer, and an independent Python fixture round-trips through the C implementation. ARM926EJ-S tests execute the native sampler, native owner and the whole compiled format-three helper with controlled original filesystem and USB boundaries. The producer test covers a complete three-file stream, five ordinary rejection paths and three ownership-uncertainty paths. It verifies exact release/close ordering, independent format-three replay and the retained-owner park. These tests run no original OS or device; the newly combined helper still requires its own original-model execution, USB readback and normal-exit evidence.


## Format-four child directory binding

Root files continue to use `AXHNDL01`, including root files in a format-four
stream. A nonroot file uses `AXHNDL02`, version 2, with the same 224-byte layout.
The new marker describes a specific original read-only opener behavior; it is
not a fallback when a version-one binding fails.

The original successful nonroot lookup seeks to `SFN index * 32`. The read-only
opener then seeks backwards by one 32-byte directory entry before the handle
conversion copies the directory cursor sector and offset into handle words
`+28` and `+32`. Root lookup follows a separate path and retains the existing
SFN-token check. This was checked in the original code windows below; the
private images and executable bytes are not distributed with the repository.

| Revision | Code window | Virtual address | Length | SHA-256 |
| --- | --- | --- | --- | --- |
| 17818 | Directory lookup | `0x108a00` | `0x350` | `1b4557ec9f5bbec06750ac0143e85d4fef02bf02edbecf642316d8aa10a363ea` |
| 17818 | File open | `0x3b0990` | `0x200` | `cc75359a805029dafbcfd165db03a3f12626cd925977343e21f8027a06c29642` |
| 17818 | Handle conversion | `0x3b116c` | `0xc4` | `092ddd54e1b35fd4ba3910c3731ab9cf1ee37cf9f52fac0ab055cbaf5f5dae9d` |
| 19148 | Directory lookup | `0x108a00` | `0x350` | `a7016848e6cff91c8e3fcf0ab0a8fd8434163531bbf085f8e9fe9b0080609efd` |
| 19148 | File open | `0x3b09c0` | `0x200` | `71559996e4dfa136e789d17396b4f68991f10b9827ccce27f6129a394463e6fc` |
| 19148 | Handle conversion | `0x3b119c` | `0xc4` | `976e381cca3971ee590e7b7c905767348219bfcb1d7d157a0529b03d4e4b817d` |

The Rev17818 windows are bound to original SB SHA-256
`a4173914004ca01b8104bda81a83042d4a3e4f8b036bc9384e23e040763bd934`.
The Rev19148 windows were read from unchanged original sections in the retained
integrated SB SHA-256
`b0a55896af6352840d4e6e49217dcd7b7314461e378ec069227317f3e053417b`.
The nonroot backwards seek and conversion calls occur at
`0x3b0b16..0x3b0b32` and `0x3b0b46..0x3b0b62`, respectively.

A child binding requires a nonroot format-four scope, its actual directory
descriptor, and the immediately preceding raw slot carried by the identity.
The identity already contains this nearest slot, so no extra wire frame is
introduced. Its index must be `SFN index - 1`. The independent host consumer
also joins its raw bytes and complete sector/offset/drive token to the same
complete census. The bounded native sink checks scope/order/counts and the
before/after census hashes; it does not retain a full raw-slot map. Host
verification remains required before an archive can support later migration
or removal admission. Neither producer nor consumer derives the preceding
token by numerical subtraction. All checks of the
current SFN, identity and open hashes, file cluster, size, read-only mode,
initial position and filesystem owner remain in force. Root and format-three
consumers reject version two. Child format-four consumers reject version one.

The boundary tests use noncontiguous sector tokens and reject both the current
SFN token and a guessed previous-sector token. The model-only subtree trial
also rereads the previous slot with complementary buffer fills before opening
the file and exposes it for an independent same-census join. Its trial output
is a read-only subtree observation, not a complete archive or physical-device
admission.
