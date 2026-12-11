# C# reader v2 — local protocol contracts

This development executable runs **offline contracts only**. It contains no command-line path to enumerate/open a calculator, load SRAM code, send ROM download commands, or read physical NAND. The older twelve-API C# preflight and the metadata-v2 program remain separate and unchanged. The session/acquisition implementation and Windows adapters are also used by a separately named interactive review candidate; neither establishes physical-device acceptance.

The separate [USB path diagnostic](USB_PATH_DIAGNOSTICS.md) contains only metadata/device-tree inspection and its bounded supervisor, with no transport code or embedded reader. Its tests distinguish documented Windows path formats and compatibility fixtures from actual device evidence.

The [ROM codec review](ROM_PROTOCOL.md) describes the separate pure managed canonical SRAM image and BLTC serializer. Its five synthetic cross-language vectors check whole-image and complete-report hashes against the maintained Python encoder/host. The codec checks the full 8 KiB stack reservation, exact LOAD/JUMP form, image ownership, status correlation and capacity versus completion length. The separate live candidate adds the native ROM adapter and explicit entry described below.

The actual Rev17818 ROM report observed earlier had collection maximum input/output/feature sizes 65/49/0. Those collection maxima do not establish individual report-ID wire lengths, ROM BLTC padding behavior, ROM-policy acceptance, available SRAM or the MMU/cache handoff. The separate interactive candidate now implements the documented Windows API buffer policy without asserting a physical wire length; see `LIVE_README.md` and `ROM_PROTOCOL.md`. A reader payload still requires independent physical entry/handoff acceptance; its existing startup continues to refuse MMU/data-cache handoff.

The optional `--windows-feature-v2` payload build selects an explicit new protocol and USB descriptor while leaving the default v1 ABI in place:

| Field | v1 default | Windows feature v2 |
|---|---:|---:|
| Protocol version | 1 | 2 |
| Private-test VID:PID | 1209:0001 | 1209:0001 |
| bcdDevice | 0x0100 | 0x0200 |
| Feature ID 1 command, including ID | 33 B | 2145 B |
| Feature ID 2 response, including ID | 2145 B | 2145 B |
| Input ID 3, including ID | 2 B | 2 B |
| Command header | 32 B | 32 B |
| Required command zero padding | none | 2112 B |

The private-test VID:PID is not globally unique and is not device authentication. Before feature I/O the developer adapter rechecks attributes, usage, aggregate lengths and per-ID value-capability shapes. Before any page read the C# session requires the exact expected build ID, known NAND ID/geometry and v2 transport fields from INFO. This is still software identity matching, not a physical trust attestation.

Microsoft specifies `FeatureReportByteLength` as the user-mode feature buffer length and includes the report ID. V2 gives both feature IDs the same length so the firmware does not depend on unverified Windows shortening of a collection-sized buffer. The C driver requires that exact setup/data length and rejects every nonzero command-tail byte before a NAND callback. The Windows API contract does not, by itself, prove what this device/driver pair sends on a physical USB wire.

The protocol exposes only INFO, bounded READ_PAGE and STOP. It has no arbitrary address, register, generic NAND opcode, program or erase operation. Host and target check version, page, declared lengths, CRC and zero padding as applicable to commands and responses. The target echoes the sequence; the host checks exact operation/sequence/page correlation. The target does not implement authentication or replay prevention. The C# session uses one owning thread, refuses reentry, busy/cross-thread disposal and sequence wrap, latches transport/protocol failure and never retries silently. It owns a copy of every returned payload and the native adapter freezes a validated command before the native call. A monotonic per-command response deadline (5 seconds by default, configurable from 1 to 60000 milliseconds internally) rejects late Set/Get results and a clock reversal. This is late-response rejection, not interruption of a blocked synchronous native API or an approved physical-device timeout. STOP remains latched across USB reset. Unknown geometry is never guessed. The NAND layer still issues only RESET(FF), READ_ID(90), and READ(00,30).

`Acquisition.TwoPass` performs two independent sequential raw reads into separate streams, checks counters/identity between passes, hashes the whole raw image, each page's raw `[0,2048)` / `[2048,2112)` slices and each group of 64 pages, and requires equality before returning a content-match receipt. It preserves all physical serial bytes and bad-block pages; it does not correct ECC or deinterleave data/parity. Receipt schema v2 names the slice hashes `raw_prefix_2048_sha256` and `raw_suffix_64_sha256` and records `logical_page_decoded: false`. Legacy v1 `main_sha256` / `spare_sha256` described the same raw slices, not decoded data/OOB; see [physical serial format](../NAND_PROFILES.md#physical-serial-format). Partial ranges never claim a complete NAND image. A mismatch, stream error or cancellation produces no successful receipt. Cancellation is checked before the first command, between complete commands, after the final page, around final identity/STOP checks and before output commit. Stream `Flush` is not a claim of durable storage; the basic stream receipt explicitly leaves file verification to the file layer. Disposal sends no hidden device command.

`FileAcquisition.Run` adds a local file transaction without opening a device. It requires a fresh absolute directory under an existing parent, rejects reparse-point traversal, claims each output with `CreateNew`, and never overwrites or silently removes existing files. Both raw passes receive `Flush(true)` and are closed, independently read back for length/SHA-256, then renamed without overwrite. The JSON receipt is flushed and renamed last; only this final `receipt.json` is the completed-output marker. A failure can leave either raw/partial files or a `.partial` receipt, but returns no success and preserves them for review. Windows accepting flush and readback is recorded; physical power-loss durability remains explicitly unproven. A later consumer must verify the final manifest and its current file hashes, and must not accept a `.partial` file as completion. The offline contracts exercise real local temporary-file commit, tampering, destination collision and failed rename paths.

`WindowsFeatures.OpenInReviewedWorker` is an internal adapter used only by the separate live candidate's job-supervised worker. It opens only an explicit private-reader HID path with desired access 0, rechecks the descriptor on the same handle, and permits only validated ID1/ID2 feature operations. Its `HidD_SetFeature`/`HidD_GetFeature` calls are synchronous; the live candidate isolates them in a parent-owned kill-on-close Job with per-stage deadlines and cooperative cancellation before process termination. The offline executable never invokes them. No Python, administrator rights or driver replacement is required to run the Windows contract EXE.

Local native validation builds the exact linked ARM926 payload in a bounded register fixture and exports its real request/response bytes. It tests boundary pages including page 65535, non-FF spare data, bad lengths and padding, v1 refusal, unknown NAND and STOP after reset. ASan/UBSan exercises the actual C driver, including all 2112 padding positions and existing bounded NAND/USB faults. This is an instruction/register contract, not STMP3770 silicon, real NAND timing, ROM or Windows-wire acceptance. The 8 KiB stack reservation is retained.

The dedicated CI passes those linked-ARM vectors to both x86 and x64 C# executables, compares serialized commands byte-for-byte, validates responses and uses official Windows SDK headers to check BOOLEAN/ULONG/pointer ABI and the two native feature signatures. It does not call a physical device. The **offline** artifact still contains no embedded SRAM payload and its default entry never opens a device. A separately named **review candidate** artifact contains a pinned reader and an explicit interactive entry. Both are tested without HID device calls; neither claims physical acceptance. The candidate also tests real Windows child-process completion, timeout, cancellation and malformed output, and validates the SDK layouts for overlapped I/O, Job ownership and device-tree correlation.

Primary references:

- https://learn.microsoft.com/en-us/windows-hardware/drivers/ddi/hidsdi/nf-hidsdi-hidd_setfeature
- https://learn.microsoft.com/en-us/windows-hardware/drivers/ddi/hidsdi/nf-hidsdi-hidd_getfeature
- https://learn.microsoft.com/en-us/windows-hardware/drivers/ddi/hidpi/ns-hidpi-_hidp_caps

These contracts are the next reviewable implementation boundary. Physical reader entry, ROM report lengths, supervised blocking-call cancellation, physical storage durability, repeated physical acquisition and recovery remain separate gates.


Direct compiler builds use `/nostdlib+` and explicit .NET Framework 4.5.2 reference assemblies. Rebuilding requires the 4.5.2 targeting pack, or `ASPEX_NET452_REFERENCE_DIR` pointing to those reference assemblies. CI downloads the SHA-256-pinned `Microsoft.NETFramework.ReferenceAssemblies.net452` 1.0.3 package and verifies that the unsupported `String.Split(char, StringSplitOptions)` overload cannot compile. Runtime and Mono assemblies are not a reference fallback. Normal users run the packaged EXE and do not need the targeting pack.
