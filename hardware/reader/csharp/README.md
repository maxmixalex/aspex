# Windows HID inspection — C# edition / C# 只读接口检查

解压后双击 **Aspex.HidPreflight.exe**，或双击 **run-preflight.cmd**。无需 Python、
.NET SDK、管理员权限、HP 更新器或更换 USB 驱动。程序使用 Windows 10/11 自带的
.NET Framework 4.x；发布 ZIP 内含已经编译好的 AnyCPU EXE，64 位 Windows 上以
64 位运行，32 位 Windows 上以 32 位运行。

第一次检查请保持计算器当前模式。不需要安装 Aspex、刷新固件或切换 ROM 模式。
程序只读取 Windows 提供的 HID 集合描述符，约 20 秒内返回；不会发送 HID report、
ROM 命令或计算器载荷。它不能读取 NAND，也不能从 VID/PID 判断固件 Rev17818。

## Run / 使用

1. 将完整 ZIP 解压到你可以写入的普通文件夹，保留包内文件在一起。
2. 双击 EXE 或 `run-preflight.cmd`。命令窗口会保留结果，按 Enter 后关闭。
3. 同一文件夹产生新的 `aspex-hid-preflight-<UTC>.json`。将该 JSON 交回审阅即可；
   完整设备路径与序列号后缀不会写进报告，只保存路径的本地 SHA-256。
4. 若 `devices` 为空，表示本次没有发现已知身份，保持计算器状态并检查普通 USB
   连接即可。`partial`/`failed` 会记录失败的元数据步骤；不会尝试其他传输方式。

`timed-out` 表示子进程超过期限。程序尝试结束子进程，并最多额外等待 2 秒；
`worker_exit_observed` 表示是否观察到它退出。可保留 JSON 后关闭窗口；本工具无需
对计算器执行任何恢复或刷写操作。需要再次检查时重新运行，文件名含毫秒且始终
使用“新建”，已有报告不会被覆盖。若所在目录不能写入，将完整文件夹移到普通
可写目录后重试。

Double-click the supplied EXE or command file on native Windows 10/11. The
program uses in-box .NET Framework; Python, an SDK, administrator rights and
driver replacement are unnecessary. Keep the calculator in its current mode.
Each run creates a new JSON report beside the EXE. A complete report with no
devices means **no known HID collection was found**, not successful acquisition.

Explicit command-line options are also available:

```powershell
.\Aspex.HidPreflight.exe --self-check
.\Aspex.HidPreflight.exe --out current-mode.json --no-pause
.\Aspex.HidPreflight.exe --timeout 20 --no-pause
```

`--self-check` validates managed layouts and the package member hashes without
calling a native device API. Hashes establish member consistency, not a digital
signature. Inspection accepts a 1–30 second deadline, default 20, plus at most
two seconds waiting for worker termination. Output is bounded while the worker
is running. Output paths must be ordinary new JSON files; device namespaces and
reserved DOS device names are rejected.

## Report meaning / 报告含义

The acquisition fields and `aspex.windows-hid-preflight.v1` schema match the
Python edition. `host.implementation` is `csharp-netframework`, `host.dotnet`
records the CLR version, and `host.python` is null. Path hashes use invariant
lowercase UTF-16LE; for the ASCII Windows HID paths this matches the Python
edition. No actual path, serial suffix or manufacturer string is emitted.

| VID:PID | Comparison | Limit |
| --- | --- | --- |
| `03f0:d507` | Usage `ff00:0001`, input/output maximum Windows buffer lengths `64/64` | USB release is not a firmware revision; feature length is observed |
| `066f:3770` | Records collection capabilities | No verified physical Windows ROM report profile; no transport authorization |
| `1209:0001` | Usage `ff00:0001`, release `0100`, input/output/feature maxima `2/0/2145` | Shared private identity does not prove a reader build or firmware identity |

Lengths describe the Windows HID collection, including report-ID space where
Windows requires it. They do not establish every report's USB wire length.
`transport_authorized`, `rom_transport_acceptance` and
`physical_nand_read_acceptance` remain false. No Rev17818 firmware is included
or assumed to have been supplied.

## Build and validation / 构建与验证

The distributed ZIP includes the EXE, C# source, project, manifest, local build
command, license and member hashes. `build.cmd` can rebuild into a separate
`rebuilt` subdirectory using Windows' existing Framework compiler, then run an
offline layout check. It does not install an SDK or inspect a device. A source
rebuild does not overwrite the supplied EXE or its package receipt.

CI uses the Framework `v4.0.30319/csc.exe` with C# 5 and warnings as errors. It
compiles the same implementation for x86/x64 test executables, exercises native
call substitutes and real bounded child processes, and compares managed
`Marshal.SizeOf`/`OffsetOf` against a separately compiled Windows SDK header
probe. The checks cover exact native imports, path filtering, access zero,
size/terminator/UTF-16 limits, identity changes, failure cleanup, output limits,
timeout termination and existing-report preservation. A final run invokes the
metadata enumerator on the Windows CI host. `build-receipt.json` records exact
compiler/source/EXE hashes and observed results. This is Windows process and
ABI validation, **not a physical calculator acceptance test**.

### Observed calculator descriptors

On 8 December 2026 the owner ran the distributed C# tool on 64-bit Windows 10
19045 with the stock calculator previously identified as Rev 17818. Ordinary
mode reported `03f0:d507`, release `0001`, usage `ff00:0001`, and maximum
input/output/feature lengths `64/64/0`. After the documented battery-free
ON/C + USB entry, ROM mode reported `066f:3770`, release `0001`, the same usage,
and lengths `65/49/0`. Both enumerations completed with access zero and no
input, output or feature reports sent. The owner then confirmed ordinary
original-system startup and the continued presence of existing data.

These are Windows collection lengths, not the wire length of each report ID.
The reports do not identify firmware, authenticate the executed EXE, test a ROM
download or read NAND. The return observation is the owner's confirmation,
not a full data hash comparison. The delivered preflight still labels the ROM
transport unverified; no report match authorizes a transfer. See the compact
[observation record](../../../docs/hardware/windows-hid-observations.json).

| Native object | x86 bytes | x64 bytes | Selected offsets |
| --- | ---: | ---: | --- |
| `GUID` | 16 | 16 | — |
| `SP_DEVICE_INTERFACE_DATA` | 28 | 32 | `Reserved` 24 |
| `SP_DEVICE_INTERFACE_DETAIL_DATA_W` fixed `cbSize` | 6 | 8 | `DevicePath` 4 on both |
| `HIDD_ATTRIBUTES` | 12 | 12 | VID 4, release 8 |
| `HIDP_CAPS` | 64 | 64 | reserved 10, link-node count 44, final count 62 |

The native boundary declares exactly twelve exports: `GetLastError`,
`CreateFileW`, `CloseHandle`, `HidD_GetHidGuid`, `HidD_GetAttributes`,
`HidD_GetPreparsedData`, `HidD_FreePreparsedData`, `HidP_GetCaps`,
`SetupDiGetClassDevsW`, `SetupDiEnumDeviceInterfaces`,
`SetupDiGetDeviceInterfaceDetailW`, and `SetupDiDestroyDeviceInfoList`.
DLLs are restricted to System32. Last-error values are read from the CLR's
`SetLastError` snapshot with `Marshal.GetLastWin32Error`. `BOOLEAN` is marshalled
as one byte, `BOOL`/`NTSTATUS` as four bytes, and handles as `IntPtr`.
Device handles use desired access **0**, sharing **3**, `OPEN_EXISTING` **3**,
flags **0**. Enumeration is capped at 4096 interfaces/64 known matches, detail
buffers at 65536 bytes, and each captured worker stream at 262144 bytes.

The program has no report transfer, stream I/O or device-control native
binding. It sends no BLTC command, SRAM download, NAND read/write/erase,
calculator object request, reset or firmware update. Windows itself may obtain
standard descriptors while servicing its metadata requests.

Primary references: Microsoft
[CreateFileW](https://learn.microsoft.com/en-us/windows/win32/api/fileapi/nf-fileapi-createfilew),
[SP_DEVICE_INTERFACE_DATA](https://learn.microsoft.com/en-us/windows/win32/api/setupapi/ns-setupapi-sp_device_interface_data),
[SP_DEVICE_INTERFACE_DETAIL_DATA_W](https://learn.microsoft.com/en-us/windows/win32/api/setupapi/ns-setupapi-sp_device_interface_detail_data_w),
[SetupDiGetDeviceInterfaceDetailW](https://learn.microsoft.com/en-us/windows/win32/api/setupapi/nf-setupapi-setupdigetdeviceinterfacedetailw),
[HIDD_ATTRIBUTES](https://learn.microsoft.com/en-us/windows-hardware/drivers/ddi/hidsdi/ns-hidsdi-_hidd_attributes),
[HIDP_CAPS](https://learn.microsoft.com/en-us/windows-hardware/drivers/ddi/hidpi/ns-hidpi-_hidp_caps),
[HidD_GetPreparsedData](https://learn.microsoft.com/en-us/windows-hardware/drivers/ddi/hidsdi/nf-hidsdi-hidd_getpreparseddata),
and [DefaultDllImportSearchPathsAttribute](https://learn.microsoft.com/en-us/dotnet/api/system.runtime.interopservices.defaultdllimportsearchpathsattribute?view=netframework-4.8.1).
