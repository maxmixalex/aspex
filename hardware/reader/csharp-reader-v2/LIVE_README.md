# Windows SRAM reader candidate / Windows SRAM 只读备份候选

This is a review candidate, not a physically accepted backup tool. CI checks the actual C# executable on Windows x86/x64, the documented Windows ABI, child-process cancellation and the linked reader ARM code under register fixtures. It does not connect to a calculator. ROM acceptance, SRAM handoff, NAND electrical timing and return to the original OS still require the separately coordinated first-device trial.

这是供审阅和协调实体试验的候选工具，不是已完成实体机验收的备份工具。CI 中的 Windows 执行、寄存器夹具和协议合同都不替代 ROM、SRAM 交接、NAND 时序或恢复原厂系统的实体确认。首次设备试验应先选仅 INFO 模式。

## What is included

`Aspex.NandBackup.Candidate.exe` runs on .NET Framework 4.5.2 or later. Double-click it; Python, administrator rights and driver replacement are not required. The console uses English and Chinese. The manifest requests normal user privileges. `--self-check` and `--release-check` are entirely offline. The program does not accept external firmware, SB files, arbitrary addresses or user-entered hashes.

The reader binary and canonical SB are embedded. Their SHA-256 values, build ID, BSS interval and full 8 KiB stack reservation are compiled into `ReaderImagePin.cs` by the release packager. The packager checks the ARM-contract inputs against this checkout and checks the exact binary/SB/ELF identities. At execution, the program hashes both embedded resources and reconstructs the canonical SRAM LOAD/JUMP image byte for byte. Editing the adjacent JSON or replacing the adjacent `.bin`/`.sb` cannot change what the executable loads.

内嵌程序只接受固定 SRAM LOAD/JUMP，原厂 firmware 不包含在包内。NAND 端只实现 RESET、READ_ID、READ 和 STOP，无 program/erase、任意寄存器或任意内存操作。相邻 JSON/二进制文件供复核和源码重建，不是运行时可替换的固件输入。

## One reviewed attempt

1. Use the already reviewed ROM-entry procedure and connect exactly one calculator. No original-OS interface or existing reader may coexist. Opening the program does not download code. Pressing Enter first performs descriptor and physical-port inspection only.
2. Choose **1** for SRAM load, INFO and STOP only, or **2** for two complete raw NAND passes. The second choice checks available output space first. Inspect the displayed embedded build/hash, then type the complete confirmation phrase. No transfer occurs without this explicit step.
3. The program sends one canonical SB image using one Windows API route. It accepts only the exact 14-byte BLTS status with the expected tag, zero residue and success. A 65-byte completion is recorded and rejected even if its leading bytes resemble BLTS. It never retries or switches APIs.
4. After accepted BLTS, the ROM handle closes. A bounded read-only enumeration waits for the exact reader on the **same physical USB port**, derived from the USB device's Windows location paths. Ambiguous devices, missing topology, a different port, wrong descriptors, wrong build or unknown NAND geometry stop the attempt. The private VID/PID is not treated as authentication.
5. INFO mode reads no NAND pages and acknowledges STOP. Full mode reads all 65,536 pages twice, preserving each 2,048-byte main area and 64-byte spare area. It compares raw/main/spare/block hashes, flushes and closes both files, reads them back, and commits `nand/receipt.json` last. Each raw pass is 138,412,032 bytes. No ECC correction or bad-block removal occurs.

启动和首次 Enter 仅检查元数据。输入确认短语后才会单次发送 SRAM 程序。任何错误都不会自动重试。两遍备份保留原始 spare 和坏块页，只有完整读回及哈希验证后才生成最终 `receipt.json`。`.partial` 文件或仅有 `run.jsonl` 都不是成功备份。输出位于“文档/Aspex backups/时间-随机号”；不会覆盖已有备份。

## Cancellation, records and recovery

Ctrl+C requests cancellation. The worker checks it between complete commands and before file commit. The parent gives it 500 ms to close cleanly, then closes a Windows kill-on-close Job if necessary. This terminates the process owning blocked synchronous HID calls; it does not free a live native buffer under a continuing worker thread. An overlapped ROM read retains its buffer/event/OVERLAPPED until cancellation completion, or until the owning process is terminated. No hidden STOP, fallback API or new attempt is sent after failure.

Per-stage silence is bounded to 15 seconds, ROM status waits 5 seconds, reader re-enumeration is bounded to 15 seconds, and final file verification gets 120 seconds. The full attempt has a two-hour outer bound. Slow/failed media can therefore stop a run. Logs retain every completed page counter, native error, raw ROM status buffer and actual completion count. Existing partial files remain for review. Cancellation after the file commit point cannot undo an already committed backup; the parent still records the cancelled overall attempt. Verify the final receipt and files independently before treating such output as usable.

STOP is a latched reader state. It **does not reboot or resume the original OS**. After success or failure, disconnect USB, keep batteries removed until the calculator has fully lost power, then restore batteries and start normally. The observed metadata-only ROM return does not prove this post-payload recovery path. Confirm normal boot and data independently during the coordinated trial. If worker exit is reported unconfirmed, retain the log and do not reconnect or retry while that process remains active.

Ctrl+C 取消后，不自动补发 STOP，也不重试。保留本次目录内日志和所有 partial 文件。STOP 不会自动返回原厂系统；结束后拔下 USB，保持电池取出直至完全断电，再装回电池正常开机。此加载后恢复路径仍待实体确认，不能把此前“仅元数据 ROM 进入/返回”当作证明。若报告 worker 退出未确认，先保留日志，不要在该进程仍活动时重新连接或重试。

## Rebuild and evidence boundaries

`build.cmd` rebuilds this extracted package using the in-box Framework compiler and the included pinned resources. `ReaderLive.csproj` is the equivalent project. `kit.json`, `reader-build.json`, `reader-arm-contract.json` and the CI build receipt bind source, payload and executable identities. The embedded image is executable application code assembled from public MIT reader source, not an original firmware dump.

The separate `Aspex.ReaderV2.Contracts.exe` package remains offline and contains no embedded SRAM payload. Neither the contract package nor this candidate claims Windows HID electrical wire lengths, ROM policy acceptance, physical NAND correctness or power-loss durability from API/fixture checks alone. See `ROM_PROTOCOL.md` for the exact API/protocol distinction and primary references.
