# Original allocation-chain adapter

`finalizer/transaction/stock_chain.c` supplies the allocation evidence needed
before and after an eventual original-filesystem unlink. It borrows a healthy
`ax_stock_journal` filesystem lease; it does not create a journal, delete files,
restore objects or authorize removal. The native boundary is fixed to the
Rev 19148 drive-zero FAT reader at `0x108721`.

The original reader normalizes the exact format-specific end marker to
`0xF0305008`. Zero is a free cluster. `0xF0305017` means an invalid FAT kind,
and every other error remains a failure. In particular, accepting an arbitrary
negative result as end-of-chain would turn a failed read into false proof.
The first natural model trial exposed the initially mistaken `0xF0305017`
interpretation and stopped with the filesystem owner retained. Static review
of the original branches and a subsequent complete run established the exact
`0xF0305008` boundary. The earlier failed evidence remains separate.

The adapter validates the actual original drive table, sector/cluster geometry
and allocation bounds. It checks the same thread, zero restored manager, one
owned filesystem mutex level, no caller-owned NAND mutex, and unchanged
geometry immediately before and after each FAT-reader call. A fixed bitmap
rejects cycles. Collection requires the complete chain and enough allocated
bytes for the file; a truncated output buffer cannot succeed. A zero-length
file with an allocated first cluster still has its entire chain collected.

The postcondition checker accepts the previously collected ordered chain.
For a retained file every next link, including the exact final marker, must
still match. For a removed file every captured cluster must be zero. A cluster
reused for a different file therefore fails the free-chain check. Errors
poison both this adapter and the borrowed journal owner, preventing a later
healthy-looking journal release from discarding an uncertain native owner.

## Natural model census

An explicit `--stock-chain` build selects a separate immutable, read-only
trial entry. The normal transaction entry and the journal-only trial remain
distinct. The census acquires the original filesystem lease, opens the root
directory, visits every raw slot through the first zero slot, collects every
file chain, closes its one directory handle, and performs the original cache
and media barriers before releasing the lease. Its 8,192-link trial buffer
fits the tested volume; the generic adapter retains the 65,536-cluster bound.

The model image uses normal original-OS boot and original updater writes to
all three system replicas, followed by complete readback. After entry the
observer rejects guest memory/register writes, software breakpoints and
forced resume addresses. It traps file open/write/unlink and original manager
restoration as forbidden census operations. Native call arguments, returns,
actual raw slots, volume bytes, chain arrays, resident relocations, stack
guards and the final filesystem mutex are retained in the private full wire.
Nested original FAT calls are distinguished from direct census calls by
their actual return address.

`python -m finalizer.verify_chain_trial` independently replays that complete
wire without importing the live observer or executing the model. It checks
the original instruction bytes, all native call/return frames, complete
directory termination, exact chain links and absence of overlap between
files, and successful release and process closure.

The completed model census contained **89 files, 240 raw directory slots and
2,162 allocated clusters**. Independent replay checked 51,748 exact replies
in 180,298 wire records. Every file's raw slot, token, first cluster and size,
every retained long-name slot and the complete directory digest matched the
separately verified two-pass content capture of 34,009,800 bytes. The source
seed remained unchanged. This comparison establishes that the allocation
evidence describes that exact captured inventory; it is not a Program UI
health check.

Host ASan/UBSan fixtures cover cycles, early-free and out-of-range links,
insufficient capacity, short chains, wrong EOF values, native read failures,
lease/geometry changes, altered retained links, reused freed clusters and
poisoned-owner reentry. The default ARM entry regression still passes its
40 stack/return/retention cases. These are component checks; they do not
replace the actual original-boundary run.

## Remaining transaction boundaries

The filesystem lease alone does not exclude USB callbacks, IRQ/DMA or direct
NAND writers. That global exclusion remains an independent prerequisite.
The current native adapter has no unlink implementation. Verified external
backup and typed transformations, exact owned-resource selection, durable
intent, retained-inventory rechecks, unlink plus free-chain verification,
terminal continuation and pure-stock cold-boot acceptance must still be bound
by the actual transaction. The census and its comparison grant none of those
permissions. No physical device was used.
