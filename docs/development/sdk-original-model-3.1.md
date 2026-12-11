# SDK applications on the Rev 19148 original-OS model

## Current Core33 maximum-data run

The final 29-command run on 2026-12-11 passed the maximum-size
[paged CSV analysis example](../../sdk/examples/paged-analysis/README.md), ordinary
USB transfer and complete readback, safe eject, a subsequent read-only remount
with an empty temporary directory, full owner release, original Home/HID and
normal saved OFF. The model closed with exit code zero, no finalization errors
and an unchanged source seed. This is original-OS model evidence, not a
physical-device measurement.

This run used Core `0x30133` and the updated 1 KiB input reader. Import polls
after each input block; analysis polls after eight 512-byte blocks. The same
403,762-byte CSV described below produced all 65,535 records and the exact
count, minimum, maximum, sum and above-mean results. It retained 131,070 record
bytes in a 131,072-byte logical store. The store used **2,240 RAM bytes**: two
512-byte frames and 1,216 bytes of metadata. The final counters were 768 misses,
766 evictions, 512 backing reads and 256 backing writes; 262,144 bytes were read
and 131,072 written, with no I/O or busy errors and no pinned or dirty pages.

| Current measured interval | Guest seconds |
|---|---:|
| Complete analysis operation | 80.984682 |
| Import | 77.343121 |
| Analysis | 2.435867 |
| Explicit cleanup after the operation | 0.404915 |

These intervals come from the model's DIGCTL guest counter, backed by
`QEMU_CLOCK_VIRTUAL`. They include the instrumented original-OS execution;
they are neither host wall time nor physical calculator timings. The old run
below used a different executable and host conditions, so this is not a
controlled speedup comparison. Import remains the dominant cost.

The 2,503-byte importer allocation was erased and released before the
1,527-byte analyzer loaded. The modules did not overlap. Their descriptors
were cleared, and final scope counters for owned bytes, files, blocks,
directories, threads, mutexes and cleanup errors were all zero. The 2,240-byte
store figure is not a total application or original-OS memory peak; no new
whole-system peak is inferred by adding selected allocations.

| Current artifact or receipt | SHA-256 |
|---|---|
| Core `0x30133` AXRT | `aa828d3575393a13b73089a38492fc5e5e4cb61dd358a1838d9559badbb8c8f3` |
| `paged-analysis-0.1.0.axf` | `970639f4c35b282a1cbaf9f9d76310497b46dc26b086ccc4dda20a3148df45e4` |
| `import.axrt` | `7398bd72f6919932a5d73ae8920f9e1d1d9852f61893411152e57309890c50f2` |
| `analyze.axrt` | `0241adb1a96649878ceceb00c21dde26640fc99fcb7d32c9d9fc8800e69fec79` |
| SDK build receipt | `e10257e051bf4557daf64d30fd2c3739b417d097090a08486d024a066dbc9f84` |
| 29-command report | `3b99c410a77c5fdc8545cdcccfb7ce8a75cf85d01e662f5561d4a8406cc58ab9` |
| Completed-call trace | `e2c34d0dfae3a8aa35e4f94a40895f3491b376bf55c211d6e8ace19804d9080b` |
| Result summary | `bf040f2ae00a7593da90977d776753a2a025bb633f795e798b143a80bc7672ec` |
| Normal-OFF raw NAND | `b2874cbce8eb68beaf5cec37a6b74379f4ef2197c41f0427f55e0d99b57d9553` |

中文摘要：当前 Core33 的新版分页分析示例已完成 29/29 步原厂系统模型验收，
最大输入为 65,535 个数，分页库占用 2,240 字节 RAM，实际 Guest 总耗时
80.984682 秒。完整文件读回、安全弹出、临时文件清理、资源释放及正常关机均通过。
这是模型实测；旧版的 87.686858 秒记录保留在下文，不作为跨宿主的严格提速对照。

## Current independent C++ artifact identity

The successful [C++ profile workflow for `97bb3b3`](https://github.com/maxmixalex/aspex/actions/runs/48827361192)
records `standalone_byte_identical=true` for the extracted SDK. Its sample AXF
SHA-256 is
`1f863967abfd5fdb6aa16e24ca41b25850ef3b25a2eca5e9b06f217c36576791`,
identical to the 17,160-byte AXF already used by the Core33 original-OS observer.
The workflow's four ARM cases use that same identity. Its retained `check.json`
hash is `0a89e82c16e095a66897fcbdd4a66e865ebd6ad602c400ab8e465c8b050a92bd`.
CI supplies build and ARM-contract evidence; it explicitly does not claim
original-OS execution or LCD publication.

The separate Core33 original-OS run verified the C++ example's exact LCD,
F6 interaction and return value zero within its completed 29-command prefix.
The host observer subsequently reached its CPU limit; the 46-command run
remained incomplete and did not reach normal OFF. Its completed-prefix hash is
`552b47706c5e14385cf0d0ce9dd1a85085f4cd4324df6d685935033a6128b167`,
and its report hash is
`b965629b8b0be82e0f83950481bfb7b2045f059de0a8d196b50b24316e2c4245`.
These exact bytes support reuse of the C++ application-body result; the current
29/29 maximum-data lifecycle above is a separate run, not a renamed C++ pass.

## Earlier Core32 workload

The maximum-size [paged CSV analysis example](../../sdk/examples/paged-analysis/README.md)
ran through ordinary Shell launch and the original model's storage services on
2026-12-11. The executable and its two code modules match the earlier standalone
ARM contract byte for byte. That unchanged contract was reused; the original-OS
run added real files, directory traversal, executable publication, UI and cleanup.
This is model evidence, not a physical-device result.

The installed Runtime was Core `0x30132`, SHA-256
`6566edb7acb46c5e805a8227507105115efa5374b67cba169f04acbdf034ed36`.
It was installed through the ordinary Runtime updater before these runs. The
application, phase resources and CSV arrived through normal Shell USB transfer,
with independent complete file readback and safe eject. The observer did not
write guest state or substitute native services.

### Earlier maximum-data measurements

The input contained 65,535 signed 16-bit values generated by
`(i * 257) % 65536 - 32768`, for `i = 0..65534`. Its 403,762 CSV bytes have SHA-256
`ea92c2c433b959f940ddf0149efdc040b95d4ef81ce2d7cbc1f260834b8dc494`.
An independent host calculation checked every displayed result:

| Result | Actual value |
|---|---:|
| Count | 65,535 |
| Minimum / maximum | -32,768 / 32,767 |
| Sum | -65,279 |
| Strictly above the exact mean | 32,767 |

The store retained 131,070 record bytes in a 131,072-byte logical allocation.
It used two 512-byte cache frames; the complete paging-library allocation was
2,240 bytes, including 1,216 bytes of metadata. The successful workload recorded
262,144 backing bytes read, 131,072 written and no I/O or busy errors.

Actual modeled guest time was **87.686858 seconds**, including 81.032619 seconds
in the import phase and 5.975376 seconds in the analysis phase. Explicit cleanup
took 0.340094 seconds. These are guest-counter measurements, not host wall time
or estimates of physical calculator speed.

The maximum simultaneous dynamic API allocation was **3,847 bytes**: the store
and the 1,607-byte importer. The importer returned, its whole allocation was
erased and released, then the 1,527-byte analyzer loaded. The two executable
phases never overlapped. The supervisor separately declares 26,688 image, BSS
and stack bytes; loader, filesystem and original-OS owners are additional.

Both stopped phase-entry samples showed 35 locked and 40 unlocked pages in the
original 75-page physical pool. After explicit store cleanup the sample showed
34 locked and 41 unlocked pages. These observations are not a continuous peak
or an allocator-capacity promise. Explicit cleanup returned zero with no owned
bytes, file handles, blocks, directories, threads, mutexes or cleanup errors.

| Exact artifact | SHA-256 |
|---|---|
| `paged-analysis-0.1.0.axf` | `a1011f77f946854ee59d81f9762506169bd45b598f4f93b7be5a6146c86d3e00` |
| `import.axrt` | `dd6fd81ae8a0c12b0667ff8935dd9580d37e50edd960579fa43e51ad35120ba6` |
| `analyze.axrt` | `0241adb1a96649878ceceb00c21dde26640fc99fcb7d32c9d9fc8800e69fec79` |
| Completed-call trace | `03d2be1530ba41e7d308358e160dd3c0dab8e73ed0bf97586f7a6d55d1695ed7` |

## Separately retained bounded polling on Core33

This separately retained supervisor groups eight work chunks between keyboard polls. Its
maximum-input run used Core `0x30133`, SHA-256
`aa828d3575393a13b73089a38492fc5e5e4cb61dd358a1838d9559badbb8c8f3`,
and the same 403,762-byte CSV identified above. The independently checked
results were unchanged. The phase resources are byte-identical to the table
above; the current supervisor AXF is
`6596077f1f7efe218c03b98e0ac40ab560f4ebdf5d4251d79c9c48a32e839f20`.

| Completed operation | Modeled guest time | Actual `key_wait(0)` calls |
|---|---:|---:|
| Import phase | 111.205547 s | 395 |
| Analysis phase | 3.077606 s | 64 |
| Whole analysis operation, including phase transitions | 115.257928 s | — |
| Explicit cleanup | 0.757637 s | — |

Every phase keyboard call has a corresponding original keyboard-service call.
The completed phase boundaries and returns belong to the same foreground
thread. The dynamic owner count at import entry was 3,847 bytes and at analysis
entry was 3,767 bytes. Explicit cleanup returned zero and left zero owned bytes,
files, blocks, directories, threads, mutexes and cleanup errors. The independent
application invocation and outer Shell launch both returned zero, and the trace
subsequently reached Shell's keyboard loop.

The overall observer run remains incomplete: its cold one-launch command plan
mistakenly waited for three completed launches. That counter mismatch occurred
after the successful application return; it is not a guest file-open deadlock.
The completed-call trace has uncompressed SHA-256
`66754be59719ff7414f3fb6f24e82b452dbe4f9daf0500f122766cd0ea234891`.
It proves this completed application prefix, not subsequent Core release or
normal OFF. The earlier Core32 result used a different Runtime and starting
state, so these timings do not establish a before/after speedup.

The current standalone ARM contract separately checks cancellation in both
phases, a poll before work starts, at most 1,024 requested CSV bytes or 4,096
logical analysis bytes between polls, no phase I/O after cancellation, and
complete owner cleanup. These are work bounds, not measured physical-device
cancellation latency.

## Earlier natural mathematical UI validation

Visual inspection found that the Natural Math example could clip the numerator
of a fraction that fit its pane. The editor's documented scroll operation
follows the caret; the example had not positioned the complete root box. The
example now keeps a fitting root inside the viewport and retains caret scrolling
for larger expressions. The shared editor library and CAS were unchanged; CAS
already positions a fitting root.

The new check rejects the old executable at the first fraction: root ascent 12,
descent 11 and baseline 0. The corrected executable passes 12 ARM scenarios,
54 root-bound checks, two relocation addresses, C++ linkage and allocation/error
cleanup. A subsequent cold original-OS run passed all 63 steps: thirteen template
pages, field movement, root and square edits, undo/redo, return to Shell, a
read-only USB remount, full file hashes and an empty temporary directory. Actual
fraction, limit and rectangular-matrix frames show the complete fitting root.
The app returned zero and restored the borrowed screen; its traced dynamic API
peak was 7,808 bytes and all those allocations were released.

The same run verified complete Core release, preserved the original Home edit,
exercised HID, completed the original save path and shut down normally. The
model session closed with exit code zero, no finalization errors and an unchanged
source seed. The natural example's declared image/BSS/stack total is 67,624 bytes;
this is separate from its dynamic API peak and from original-OS owners.

| Exact artifact or receipt | SHA-256 |
|---|---|
| Corrected `natural-math-0.1.0.axf` | `297632088ca176df7c51159da5a5c811d80851c12c11e788304e3a6e9e526c34` |
| Linked Natural Math ELF | `0f6f4843ca5190ee8b906041d0f28ada6f9a08f43e69429d476f2d4b61796f85` |
| Focused ARM viewport receipt | `b7ea47354c1412450d60eb3dad4de228a83eadf2cfdfd85ef4d77923fbf7f582` |
| Final original-OS report | `c7ecbd5eaa0e44bfe2b582c843d262cde5089ecdee07f0ac47a5ca9d23532b65` |
| Combined trace audit | `166eb5c1703cd1c9d6569efcd500b1cd1563b41667f5ce4ec473863a7335e46c` |
| Final normal-OFF raw NAND | `8153c3669e198ec261c8a63d6b9213681f6c2bba2f0bee1451f9faf19868ee30` |

## Evidence boundaries of the earlier runs

The first maximum-data run returned successfully to Shell, then a private
observer required an optional `axui_begin` symbol absent from the separate
Natural Math app. That run remains failed overall and has no normal-OFF claim.
A cold continuation of its exact closed NAND verified unchanged files, an empty
temporary directory, full Core release, preserved original Home, HID and normal
OFF; its report hash is
`bc2098beb1e5c6f21094f36a598515d73d8829e61c33214a30baf0b697ac77be`.
That earlier natural app still had the viewport defect, so its successful
lifecycle is not visual acceptance. Updating the corrected AXF through ordinary
USB succeeded, but a second private-observer error rejected its invocation
against an old independent AXF registry. That update run also remains failed,
without normal OFF. Its complete file readback and safe eject were retained;
the final 63-step run cold-booted those exact closed NAND bytes after fixing and
negatively checking the observer's identity gate. Neither the successful
maximum-data computation nor the completed AXF transfer was repeated.

Original typed-object interoperability retains its separately pinned
[cold saved-object evidence](original-objects.md). It is not relabeled as a new
Core32 cold-object run. These SDK examples use explicit paged data and
synchronous ordinary-RAM code overlays. They do not implement transparent
`malloc`/`new` paging or native HVMI demand loading.
