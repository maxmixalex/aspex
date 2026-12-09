# Original update-open and fault-return evidence

The unchanged F6 diagnostic completed a natural cold start, two passes over
90 original files, and an ordinary F6 key exit in the pinned Rev 19148 model.
Each file was opened through the original `r+` path and closed without a
diagnostic content write, truncate or unlink. The independent verifier then
replayed the complete raw RSP transcript. This is model evidence for these
operations and the final diagnostic park, not complete removal, original
SAVE/OFF, pure-stock cold boot or physical-device acceptance.

| Input | SHA-256 |
|---|---|
| Original Rev 19148 SB | `1eed3bed373d8721d7ba79aa9d217a18fe40e475dff5395ccf532e0d15b26cc5` |
| F6 diagnostic SB | `0818c9ec497c2d4e31f129fe44cd4cdac43ec41da2ebb4f8b1b13b0a8c032f50` |
| Diagnostic addon, 2,880 bytes | `efa8aaa504f7c22317726594e4f35b7fd19a427c029122bd68892d2baf0811f0` |
| Frozen observation bindings | `373150c9024d2609016b2b6082a3b4977689854c6daf6c6d79712b8b83240b80` |
| Model executable | `e5f85c1528b1110a0fbb04e19ac80c650c72a0edb58a4a132e05eef4bf27085d` |

The original updater had written and read back the exact SB on all three
system drives before the cold runs. The successful second run started from
that stopped updater result, not the incomplete first run. The first run
reached the existing event-journal byte bound before completing its second
pass; its incomplete logs and NAND are retained. Lossless stop references and
adjacent-event encoding reduced host journal duplication. Both trials used
identical guest SB bytes and the same 500,000-record / 128-MiB journal limits.
The second run additionally bound the original exception, pager and task-list
observations; it did not change guest exception handling or MMU ownership.

The second run contains 474,733 encoded records and 126,876,597 uncompressed
journal bytes. Independent decoding reconstructs 507,860 semantic events.
The raw RSP transcript has 10,309,460 contiguous records, 563,799,738 bytes,
and SHA-256
`f5cb80af693f7b5ea983d39e5cfbaf3840e1b3f760ce26418a7c401c98686434`.
All 169,299 recorded stops were checked against the original wire transcript.

Each pass preserves all 242 raw directory slots, including 151 LFN slots,
and binds all 90 opened handles to the exact slot, first cluster and length.
Both raw-directory and selected-entry stream hashes equal the earlier F5
full-content capture. The original end-of-directory marker is independently
observed, and all 180 file closes plus both directory closes return success.
All 180 update-close length comparisons take the equal-length branch; the
captured 32-byte directory metadata has zero differences. The observed
logical-sector write set is empty. Original close-update, cache-flush and
drive-flush calls each occur 180 times and return. This does not enumerate
every possible original writer or prove global writer exclusion.

The selected original PrefetchAbort occurs at instruction `0x1022a4` while
thread `0xa3c4` owns the FS mutex and does not own the NAND mutex. The raw
IFSR, exception entry, first/nested association and original defer path are
retained. The pager's two 2-KiB reads, two NAND take/give pairs, exact physical
code-page bytes, original pool unlock and natural execution at the original
instruction are independently verified. FS ownership remains with the same
thread at that resume, and NAND is not held. There are eight observed aborts
and 25 handler points in total. No direct handler-return instruction is hit:
the selected path defers to scheduling and later resumes naturally. This
single observed chain does not establish arbitrary paging under an FS or
NAND lock, nor authorize a transaction to call paged code while holding NAND.

The separate added immutable-data page also fills naturally and matches its
exact expected bytes. No added-page instruction executes. At diagnostic
entry and before arena release, the original created-task circular lists
contain eight and seven objects respectively. Every 156-byte TCB, magic,
next/previous link and exact count is independently read back and checked.
Current and execute pointers are recorded separately from the list head.
These snapshots enumerate created tasks; they do not enumerate interrupt or
deferred owners and cannot establish a global storage lease.

The actual 16-KiB independent stack retains its canary. Its observed overwrite
depth is 1,440 bytes, which is measured use rather than a worst-case bound.
All diagnostic file owners and callbacks are closed before assembly restores
the retained entry stack, releases the arena through the original allocator
contract and enters the nonreturning diagnostic park. The model closes with
exit status zero and all three transport ports closed. No original OFF is
claimed. The final NAND hash differs from the updater seed, so media-wide
immutability is not claimed; it equals the separately preserved first-run
stopped NAND hash. Source files and the updater seed remain unchanged.

The remaining removal path must synchronize live original objects and saved
settings coherently, preserve every unselected raw file identity and byte,
retire only independently verified owned storage, and complete original
firmware restoration plus a fresh pure-stock cold boot and normal OFF.
These diagnostics do not replace any of those gates.
