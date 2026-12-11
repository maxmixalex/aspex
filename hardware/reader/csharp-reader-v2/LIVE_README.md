# Windows SRAM INFO candidate / Windows SRAM 信息试验候选

This first-device candidate only loads the pinned SRAM reader, verifies INFO and acknowledges STOP. It has no backup choice or accepted backup worker request. It reads zero NAND pages and is not a backup. The underlying two-pass acquisition code remains covered by offline contracts for a later, separately reviewed trial.

本次实体候选仅加载固定 SRAM reader、核对 INFO、确认 STOP；没有备份选项，worker 也会在枚举设备前拒绝 `backup` 请求。不读取 NAND 页面，不生成备份。简洁操作步骤见 [INFO_TRIAL.zh-CN.md](INFO_TRIAL.zh-CN.md)。

CI checks the executable on Windows x86/x64/AnyCPU, the official Windows ABI, child-process cancellation and the linked reader ARM code under register fixtures. It does not connect to a calculator. ROM acceptance, SRAM handoff and return to the original OS require the separately coordinated first-device trial; NAND page-read timing remains outside this INFO trial.

If read-only inspection cannot resolve the physical port, the separate [USB path diagnostic](USB_PATH_DIAGNOSTICS.md) captures the Windows property and native return codes without including transport code or an SRAM payload. The reader selects exactly one complete PCI/USB path from LocationPaths, ignores alternate ACPI aliases for the versioned port hash, and refuses ambiguous or unsupported topologies. Its ordinary logs include path hashes and classification; only the separate diagnostic records raw topology.

## Included program

`Aspex.ReaderInfo.Candidate.exe` runs on .NET Framework 4.5.2 or later. Double-click it; Python, administrator rights and driver replacement are not required. The console uses English and Chinese, with normal user privileges. `--self-check` and `--release-check` are entirely offline. The program accepts no external firmware, SB files, arbitrary addresses or user-entered hashes.

The reader binary and canonical SB are embedded. Their SHA-256 values, build ID, BSS interval and full 8 KiB stack reservation are compiled into `ReaderImagePin.cs` by the release packager. The packager checks the ARM-contract inputs against this checkout and the exact binary/SB/ELF identities. At execution, the program hashes both resources and reconstructs the canonical SRAM LOAD/JUMP image byte for byte. Editing adjacent JSON or replacing adjacent `.bin`/`.sb` files cannot change what the executable loads.

内嵌程序只接受固定 SRAM LOAD/JUMP，包内不含原厂 firmware。NAND 端无 program/erase、任意寄存器或任意内存操作。相邻 JSON 和二进制文件供复核、源码重建，不是运行时可替换的固件输入。

## One INFO attempt

1. After the trial has been coordinated, use the already reviewed ROM-entry procedure and connect exactly one calculator. No original-OS interface or existing reader may coexist. Opening the program sends no device command. Pressing Enter performs descriptor and physical-port inspection only.
2. Check the displayed embedded build/hash and type the complete phrase `LOAD SRAM INFO`. This is the only operation choice. No transfer occurs before confirmation.
3. The program sends one canonical SB image through one Windows API route. It requires the 14-byte BLTS status with the expected tag, zero residue and success. A 65-byte Windows completion is also accepted only when every remaining byte is zero; other lengths and any nonzero padding fail. The actual API count remains in the log. It never retries or switches APIs.
4. After accepted BLTS, the ROM handle closes. Bounded read-only enumeration waits for the exact reader on the **same physical USB port**, derived from the USB device's Windows location paths. Ambiguity, missing topology, a different port, wrong descriptors, wrong build or unknown NAND geometry stops the attempt. The private VID/PID is not authentication.
5. INFO verifies reader/build/geometry and that the NAND page-read count is zero, then acknowledges STOP. It does not create raw NAND files or a backup receipt. `reader-info-and-stop-accepted` means only that this protocol sequence completed; it does not mean the calculator has returned to the original OS.

启动和首次 Enter 仅检查元数据；输入完整确认短语后才单次发送 SRAM 程序。任何错误都不自动重试。记录位于“文档/Aspex backups/时间-随机号”，保留整个目录，包括 `run.jsonl`、`release.json` 和可能的 `failure.txt`。目录名称沿用记录位置，不表示已做备份。

## Cancellation, records and recovery

Ctrl+C requests cancellation. The parent gives the worker 500 ms to close, then closes a Windows kill-on-close Job if necessary. This terminates the process owning a blocked synchronous HID call; it does not free a live native buffer under a continuing thread. An overlapped ROM read retains its buffer/event/OVERLAPPED until cancellation completion or owner-process termination. No hidden STOP, fallback API or new attempt is sent after failure.

Per-stage silence is bounded to 15 seconds, ROM status waits 5 seconds, reader re-enumeration is bounded to 15 seconds, and the whole INFO attempt has a two-minute outer bound. Logs retain bounded descriptors, native errors, the raw ROM status buffer and actual successful completion count. An API output buffer length is not a physical USB wire-length measurement.

STOP is a latched reader state. It **does not reboot or resume the original OS**. After success or failure, disconnect USB, remove the batteries until the calculator is fully off, then restore batteries and start normally. This post-payload recovery still needs physical confirmation; the earlier metadata-only ROM return does not prove it. Confirm normal boot and existing data during the coordinated trial. If worker exit is reported unconfirmed, preserve the logs and do not reconnect or retry while that process remains active.

Ctrl+C 取消后不补发 STOP，也不重试。结束后拔下 USB、取出电池直至完全断电，再装回电池正常开机。请交回完整日志，并报告是否正常进入原厂系统、原有数据是否仍可见。若提示 worker 退出未确认，先保留日志，不要在该进程仍活动时重新连接或重试。

## Rebuild and evidence

`build.cmd` rebuilds the extracted package using the in-box Framework compiler and pinned resources. `ReaderLive.csproj` is the equivalent project. `kit.json`, `reader-build.json`, `reader-arm-contract.json` and the CI build receipt bind source, payload, executable and the INFO-only scope. The release packager checks this scope on x86/x64/AnyCPU and the isolated rebuild. Real child-process contracts verify that a `backup` request is rejected before payload loading or enumeration.

The separate `Aspex.ReaderV2.Contracts.exe` remains offline and has no embedded SRAM payload. Neither package claims physical ROM acceptance, NAND correctness or successful return to the original OS from API/fixture checks. See `ROM_PROTOCOL.md` for the API/protocol distinction and primary references.


Direct compiler builds use `/nostdlib+` and explicit .NET Framework 4.5.2 reference assemblies. Rebuilding requires the 4.5.2 targeting pack, or `ASPEX_NET452_REFERENCE_DIR` pointing to those reference assemblies. CI downloads the SHA-256-pinned `Microsoft.NETFramework.ReferenceAssemblies.net452` 1.0.3 package and verifies that the unsupported `String.Split(char, StringSplitOptions)` overload cannot compile. Runtime and Mono assemblies are not a reference fallback. Normal users run the packaged EXE and do not need the targeting pack.


The separate `Aspex.ReaderBackup.Candidate.exe` uses the same supervised worker and fixed SRAM image for one full two-pass raw acquisition, followed by STOP and file readback verification. It is produced only with `build-live-ci.ps1 -Backup` in its own artifact and never replaces the INFO-only entry. Its physical trial requires a successful INFO/STOP review for the same image and a separate admission; see `BACKUP_TRIAL.zh-CN.md`. The input phrase is `READ NAND TWICE`, the output is a fresh `nand` subdirectory of the run directory, and all 65536 pages are read twice with no resume or retry. The existing INFO-only executable continues to reject `backup` before image loading or device enumeration.


The INFO trial retains the complete 64-byte response as `reader-info-response` after frame/CRC checks and before identity admission. A following `reader-info-fields` record contains the observed NAND ID, build, geometry, page counter and transport values. Both are explicitly observations, not accepted identities. A rejected NAND ID or field names its actual value and required value; the session remains faulted and sends no page read, hidden STOP or retry. This addresses the Rev17818 trial on 2026-12-11: the pinned image reached the same-port SRAM reader and valid INFO response, but the former generic identity rejection lost the NAND details. It does not broaden the accepted NAND profile or change the SRAM image.
