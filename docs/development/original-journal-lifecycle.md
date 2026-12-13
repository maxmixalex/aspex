# Original-filesystem journal lifecycle

The Rev 19148 adapter now executes the existing v2 codec, journal and retained
owner through the actual original filesystem. A separate immutable model
image completed creation of both PREPARING slots, an inactive-slot checkpoint,
durable readback and a new cold boot that inspected the same generation 3/2
pair without writing. This is a completed journal component lifecycle. It is
not a complete uninstall, an authorization receipt or physical-device evidence.

The public implementation consists of `finalizer/transaction/stock_journal.c`
and its fixed original-ABI bindings. Only `AXUR0.DAT` and `AXUR1.DAT` are
addressable. It acquires one original FS mutex level in the pre-manager
foreground and checks the same thread and ownership around each journal backend
operation and after complete directory scans. Raw-slot/name iterations and the
internal reread/seek sequence share that surrounding lease check; they do not
resample ownership at every individual native call. The caller must not hold
the NAND mutex while invoking this paged original code. This
excludes users of the FS mutex; it does not establish global USB/IRQ/DMA or
direct-media writer exclusion.

Absence requires complete raw root traversal through the real zero entry and
a successful directory close. Negative open is never treated as absence.
Every control must have an exact uppercase SFN and matching original LongName.
The original Unicode creation path emits a single same-name LFN even for an
uppercase 8.3 name. Its ordinal, type, SFN checksum, zero cluster, all 13 UTF-16
units and NUL/FFFF padding are checked. General LFN chains, different-SFN
aliases, duplicate controls, case variants and protected attributes remain
conflicts. The returned 44-byte handle is bound to the actual directory token,
drive, first cluster, length, zero initial position and exact mode byte.

The original `w` mode is 2 and can truncate an existing file. Consequently it
is used only after freshly proving absence; after creation, the actual new
raw entry and handle are rebound before the first record write. Existing
512-byte records use `r+` (mode 3), are reread with EOF and decoded for the
bound transaction, and are then sought to offset zero. Read mode is 1.
There is no existing-file truncation path, arbitrary pathname or function
address supplied by the host.

A short write, uncertain open/close, namespace conflict, changed lease or
failed cache/media barrier latches recovery state. The actual handle, mutex
lease and resident arena survive uncertainty. An already attempted close is
not retried, and reinitialization cannot erase the retained owner. The pure
journal still requires a complete reopened, cross-synchronized pair before
reporting a publication as successful.

## Natural original-model execution

The separate `--stock-journal` component entry publishes only conspicuously
synthetic `MODEL-JOURNAL-01` PREPARING records. Its binding fields contain
`MODEL-ONLY`; they cannot be used as a real backup, consent, active-install or
finalizer-image witness. No typed apply, purge, unlink or manager-resume entry
is present in the trial path. Existing F5/F6 schemas and admission remain
unchanged.

The immutable loader enters at the original pre-deserialization hook, uses
the original status allocator and guard, copies and relocates the whole ARM
module into one owned resident arena, zeros its BSS, publishes instruction
cache coherency through the original resident routines, and retains the arena
at its nonreturning park. The module has a separate guarded 16-KiB stack.
Its 18,712 initialized bytes and 18,736 BSS bytes total 37,448 resident bytes;
all 50 relocations and initial bytes were independently read back.

| Exact input or result | SHA-256 |
|---|---|
| Original firmware | `1eed3bed373d8721d7ba79aa9d217a18fe40e475dff5395ccf532e0d15b26cc5` |
| Original updater | `471915a767d1cbe4f9c1f0f919fef84984862eeb3568094c3173d09280c062b2` |
| Resident component ELF | `a54f0ad9617a76f9129706be35dfe039d5faa498c080febcc1637b453d2acfc0` |
| Resident AXRT | `22102b4ae01fc8d17ce94a05749a2622cbdf3c06607d55c590de4f174430971c` |
| Separate model image | `ebc16371a11e3882994f2f975bc9134eafeca22d5657dae00b15248d96bb2c9b` |
| Model ELF | `e5f85c1528b1110a0fbb04e19ac80c650c72a0edb58a4a132e05eef4bf27085d` |
| Complete first-boot wire | `be9c3f0c0140f4764706699a84dd97e13e241cc0b029b69caba3aef7661c5220` |
| Complete cold-inspection wire | `4c60fc3be151e31fc0beacfb820282fcbdd4a807e91eaf11dccb282573eb6d80` |

The original updater wrote and read back the exact trial image on all three
system drives of a new disposable copy of a healthy stopped model. The first
natural boot executed two `w` opens, one `r+` open, twelve `r` opens, three
512-byte writes, 26 reads, 41 file/directory closes and seven paired cache/media
barriers. Generations 1, 2 and 3 were independently decoded and checked in
publication order. The final reopened pair is exactly generation 3/2.

The stopped first-boot NAND then supplied a fresh cold model boot of the same
image. It performed four `r` opens, eight reads, eight file/directory closes
and two paired barriers, with zero `w`, `r+` or write calls. Both boots reached
the natural park with manager pointer zero, FS mutex count zero, intact stack
guards, process exit zero and unchanged input seeds. Normal original OFF was
not invoked by this component experiment.

`finalizer.verify_journal_trial` independently checks the complete original
RSP stream without importing the live observer. The first run contains
1,083,230 wire records / 60,349,647 bytes and 321,770 checked exact replies.
The cold run contains 2,940 records / 821,005 bytes and 599 checked replies.
Checks bind actual registers, original instructions, resident code, handles,
record transfers, call/return PCs and stacks, EOF, final mutex and stack guards.
Post-entry memory/register writes or forced resume addresses are rejected.
Private wire, firmware, NAND and original directory contents are not public
repository artifacts.

The ASan/UBSan ABI fixture additionally checks failures at every occurrence of
each native I/O boundary, stale/foreign transactions, torn restart, aliases,
canonical-LFN corruption and retained failed owners. The original-model trial
found and fixed the Unicode-created LFN assumption that this fixture initially
missed. The default purge entry's 40 ARM guard/stack/return checks still pass.

## Remaining complete-removal contracts

The next transaction must bind a real verified archive and active installation
to the immutable finalizer, quiesce all original writers and USB owners,
perform typed redo through original I/O with exact pre/postconditions, retire
only independently proven owned files and allocated chains, and durably seal
the terminal inventory before removing control records. It must then restore
the exact original firmware and prove a fresh pure-stock boot, retained user
Apps/Programs/Notes and values, calculation, USB and normal OFF. This journal
result does not supply any of those external proofs or allow deletion based
solely on an Aspex filename or removed menu entry.
