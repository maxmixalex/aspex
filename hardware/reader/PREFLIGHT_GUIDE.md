# HP 39gII Windows HID inspection / Windows 接口检查

This package records Windows HID descriptors needed to review a future read-only
Rev17818 acquisition workflow. It does **not** dump NAND or identify the firmware
revision. It contains no calculator payload or ROM downloader.

此工具只记录 Windows 可见的 HID 属性，为后续审阅 Rev17818 只读导出方案提供依据。
它不读取 NAND，也不能通过 USB 身份判断固件版本。包内没有计算器程序、固件或下载器。

## Run / 使用

Use native Windows and CPython 3.12 or later. No third-party Python packages,
administrator rights, HP updater, Connectivity Kit, libusb, WinUSB or driver
replacement are required. Python 3.12 tests ran on Linux with mocked Windows
calls; native Windows execution and a physical calculator remain untested.

需要原生 Windows 和 Python 3.12 或更高版本，无需第三方 Python 包、管理员权限
或替换驱动。当前验证为 Linux/Python 3.12 离线测试与 Windows 调用替身；尚无本
工具在 Windows 或实体计算器上的执行验收。

1. Extract the complete ZIP to a normal folder. Keep all five files together.
2. Leave the calculator in its current mode for the first inspection. This
   tool does not require installing Aspex or flashing candidate firmware.
3. Double-click `run-preflight.cmd`. It checks the interpreter and package,
   then creates a new `aspex-hid-preflight-<UTC>.json` in the extracted folder.
   The command window stays open so the result can be read.
4. Inspect the report. `complete` with an empty `devices` list means Windows
   exposed none of the three known HID identities. It is not successful NAND
   acquisition. `partial` or `failed` records the failed metadata step.

首次检查保持计算器当前状态即可。双击 `run-preflight.cmd`，读取窗口状态和新生成
的 JSON；文件不会被覆盖。没有匹配设备、描述符不符或调用失败时，不会尝试其他
传输方式。后续切换 ROM 模式应依据单独确认的操作流程；此包不要求切换模式，
也不发出切换命令。

Equivalent explicit commands:

```powershell
py -3 -I preflight.py --self-check
py -3 -I preflight.py --out current-mode.json
```

`--self-check` is entirely offline, including package hashes when packaged.
The hashes check member consistency; they are not a digital signature.
Inspection has a 20-second deadline, followed by at most two seconds waiting
for child-process termination. A new report is reserved before inspection;
choose a new output name if one already exists. `--timeout` accepts 1–30 seconds.

## Descriptor meaning / 描述符含义

| VID:PID | Inspection result | What it does not establish |
| --- | --- | --- |
| `03f0:d507` | Original HP candidate; compare usage `ff00:0001`, input/output lengths `64/64` with the existing native manager | USB release is not firmware Rev17818/Rev19148; feature length is observed, not assumed |
| `066f:3770` | ROM candidate; record all collection capabilities | No verified physical Windows ROM report profile exists yet; no transport is authorized |
| `1209:0001` | Private reader candidate; compare usage `ff00:0001`, release `0100`, input/output/feature maxima `2/0/2145` | This shared private-testing identity does not prove a reader build or firmware identity |

Lengths are the HID collection's maximum Windows buffer lengths, including a
report-ID byte where Windows requires one. A maximum feature length does not
prove the length of every individual feature report on the USB wire. This
package does not test that transfer behavior.

长度是 Windows 集合描述符中的最大缓冲区长度，不能直接推断每个 report ID 在线路
上的传输长度。尤其不能把其他模式的旧日志当作 `066f:3770` ROM 接口证明。
`transport_authorized` 始终为 `false`；描述符匹配只表示已列字段相符。

Full device paths and serial suffixes are omitted. A SHA-256 of the normalized
path distinguishes collections locally. The tool reads VID/PID/release, usage,
report lengths and capability counts; it does not request manufacturer strings
or read calculator objects.

## Implementation boundary / 实现边界

The native layer is a minimal read-only subset of `aspex_manager/windows.py`.
It loads System32 DLLs, filters exact known path identities before opening a
handle, rechecks HID attributes, and opens with **desired access zero**. It
binds no stream-read/write, HID report transfer or device-control function.
Native calls execute in an isolated Python child with bounded interface counts,
descriptor sizes and elapsed time. Windows itself may obtain standard device
descriptors while servicing metadata requests.

There are no BLTC commands, SRAM downloads, NAND reads/writes/erases, driver
changes, resets or firmware-update steps. The original updater is not used as
a backup method. A successful report is descriptor evidence, not reader acceptance.

References: Microsoft [HIDP_CAPS](https://learn.microsoft.com/en-us/windows-hardware/drivers/ddi/hidpi/ns-hidpi-_hidp_caps),
[HidD_GetPreparsedData](https://learn.microsoft.com/en-us/windows-hardware/drivers/ddi/hidsdi/nf-hidsdi-hidd_getpreparseddata),
[HidP_GetCaps](https://learn.microsoft.com/en-us/windows-hardware/drivers/ddi/hidpi/nf-hidpi-hidp_getcaps),
[SetupDiGetDeviceInterfaceDetailW](https://learn.microsoft.com/en-us/windows/win32/api/setupapi/nf-setupapi-setupdigetdeviceinterfacedetailw).
