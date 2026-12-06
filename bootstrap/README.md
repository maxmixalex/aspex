# Permanent bootstrap contract

The bootstrap contains the original command-name compatibility layer, persistent native App class and external Runtime loader. It is compiled separately by [bootstrap/build.py](build.py); Runtime and application object files are absent from that link. The firmware builder places its read-only sections in the original paged system image. All mutable state uses the caller's stack, original owned heap or the five named Runtime storage files.

## AXRT v1 container

The 64-byte header is sixteen little-endian `uint32_t` values. The implementation is in [aspex_boot.h](include/aspex_boot.h), [runtime.c](src/runtime.c), and the independent [packer](../tools/axrt.py).

| Byte offset | Field | Contract |
|---|---|---|
| 0 | `magic` | `AXRT`, `0x54525841` |
| 4 | `format` | 1 |
| 8 | `header_bytes` | 64 |
| 12 | `firmware_revision` | 19148 for this profile |
| 16 | `module_version` | At least `0x00020200` (Runtime 2.2.0) for Bootstrap ABI 1.2 |
| 20 | `image_bytes` | Word-aligned file-backed image length |
| 24 | `bss_bytes` | Word-aligned zero-initialized extent |
| 28 | `entry_offset` | Image-relative entry, including ARM/Thumb state bit |
| 32 | `reloc_count` | Number of following internal ABS32 relocation sites |
| 36 | `file_bytes` | `64 + image_bytes + 4 * reloc_count` |
| 40 | `crc32` | IEEE CRC32 over the complete file, these four bytes treated as zero |
| 44 | `flags` | Zero |
| 48–63 | `reserved` | Zero |

Image bytes follow the header; relocation offsets follow the image. Every relocation site is word-aligned, lies completely inside the image, and appears once in strictly increasing order. Its stored target must refer inside the image plus BSS, with a possible Thumb bit. No external symbol name is resolved by this loader. An aligned heap base is added to each validated target; the BSS is zeroed before execution.

There is no policy limit of 64 KiB. Header arithmetic is checked for unsigned overflow; file reads must fit the original signed read-count contract; allocation also depends on available original OS heap memory. CRC32 detects accidental corruption and incomplete transfer. It is not a publisher signature or an isolation mechanism.

Bootstrap ABI 1.2 advertises workspace, complete-App distribution and Runtime
update support, and requires Runtime 2.2.0 or newer. SEAL, stored-bank loading,
journal selection, fallback and rollback all apply the same minimum-version gate.
An older bank cannot become executable through a recovery path. Earlier ABI 1.1
builds had a Runtime 2.1.0 floor; that historical floor is not sufficient for the
current complete-App receive contract.
The container inspection tools can still parse older AXRT files without
granting permission to execute them. The [ARM gate regressions](tests/check_runtime_gate.py)
exercise these paths with the production Bootstrap code.

## Dispatch and lifetime

The module entry is:

```c
uintptr_t ax_runtime_dispatch(const struct ax_boot_api *api,
                              const struct ax_boot_request *request);
```

Both structures are 32 bytes in the ARM ABI. `ax_boot_api` supplies its magic, version, length, firmware revision and the permanent catalog class pointer. `ax_boot_request` carries an operation, command kind, argument count, application identity, original argument pointers and optional App/descriptor pointers. The current definitions are the contract; clients must check version and length before use.

Command dispatch returns an original OS object pointer. App activation is synchronous with zero arguments and uses a status return. App management is a separate synchronous status-return operation used by permanent original-Catalog callbacks. Runtime code must not leave pointers into its module image in any original object or callback: the bootstrap clears and frees the image immediately after the call. The permanent class proxies are the only callbacks retained by original App objects. The activation proxy establishes Home before calling a module, so a missing or disabled Runtime does not strand the original Apps view. Management callbacks preserve the active Catalog view while its rows are refreshed.

The call veneer maintains the ARM/Thumb interworking and stack-alignment contract. Code publication uses the original system cache-maintenance routine. Runtime and applications share the OS address space and execute cooperatively; there is no process isolation or preemptive recovery from arbitrary application corruption.

## Storage protocol

The bootstrap owns `AXRTSTG.bin`, `AXRT0.bin`, `AXRT1.bin`, `AXRJ0.dat`, and `AXRJ1.dat`. The 32-byte journals contain magic, format, sequence, bank, module version, module CRC, file length and a CRC over the preceding 28 bytes. Sequence wrap and ambiguous equal-sequence journals are rejected. A newest disabled tombstone suppresses automatic execution of older banks.

`ASPEXRT(1,0,0)` starts a new transfer. `ASPEXRT(2,offset,hex_string)` appends at the exact expected offset, up to 256 decoded bytes per String. A legacy unsigned 16-bit data argument remains supported. `ASPEXRT(3,0,0)` validates the complete staged module, copies it to an unprotected bank, reads that bank back and publishes a new journal. The published module version is the successful SEAL result. Failure returns the original interpreter's invalid-input object.

Staging validation, bank copying and complete post-copy validation use 512-byte
buffers. The validator checks header arithmetic, exact EOF, the CRC of the entire
file, strictly ordered relocation sites and each target through the original
seek/read operations. It does not allocate the replacement image or BSS. The
executing loader uses the same header, CRC and relocation predicates, then retains
its real allocation, relocation, BSS clearing and fallback behavior.

The ABI 1.2 `runtime_seal` callback is bound to the journal slot that dispatch
actually loaded for its synchronous caller. It rechecks that record and bank
before copying, always protects them through `commit_keep`, and reports failure
if that record is absent, disabled, damaged or inconsistent. Two immutable
callbacks encode the slot; no mutable global or retained caller pointer is needed.
Repeated updates in one invocation preserve the same running recovery bank even
if a newly installed package is complete but cannot allocate its declared BSS.
The Runtime may write and close staging before this callback; it must not modify
the protected journals or banks. Management SEAL without a running Runtime keeps
the conservative execution-load check for its recovery bank and refuses an
uncertain selection on allocation failure.

A successful install establishes package integrity and committed publication,
not enough free memory for its next invocation. Catalog status uses the complete
stream validator without a temporary execution allocation. Actual dispatch and
`ASPEXRT` queries still check execution memory and can select a loadable fallback
or report exhaustion. These states must not be described as execution acceptance.

Publication first commits the validated bank through the original filesystem/cache and NAND NSSM/mapper flush path, then writes and commits its journal. REMOVE and ROLLBACK use the same journal boundary; PURGE commits the disabled journals before truncating the payloads and commits those truncations before returning. This path leaves drives initialized and does not invoke filesystem shutdown. The original media helper does not propagate every internal merge status, so its return code and a separate cold readback are distinct evidence.

`ASPEXRT(7,0,0)` explicitly runs the same storage barrier and returns zero on success. Both trailing arguments must be zero. This operation works without an installed Runtime and does not require readable Runtime journals. It allows a controlled installer receipt to commit the ordinary Program source written after SEAL. Source-only USB imports still require no Program execution by default; only the explicit stream workflow runs its generated receipt. The immutable Rev19148 service fingerprints and [shared adapter](../integration/stock_storage.c) bind this operation to the supported firmware.

The current installer transports these commands in sequential, bounded ordinary Programs. The host's explicit `--execute-stream` mode imports each carrier through the original USB receiver, selects that Program in the original Program Catalog, verifies its exact UTF-16 source and presses **F6 RUN**. The observer checks the original RUN/evaluation path and actual native returns before replacing that Program with the next part. The entire module is sealed once at the end. There is no requirement to CHECK every carrier manually, and the carrier size is not a module-size limit. See [the deployment procedure](../firmware/README.md#install-or-update-the-external-runtime) for source generation, exact-build identity inputs and the separate cold-boot persistence check.

Management operations and the distinction between removing Runtime and removing the compatibility shim are documented in [firmware deployment](../firmware/README.md). Journal redundancy and readback protect the validated update path; a physical power-failure campaign and real flash-driver acceptance remain separate acceptance work.
