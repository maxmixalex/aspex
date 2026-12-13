# USB 端口只读诊断 / Read-only USB path diagnostic

`Aspex.UsbPathDiagnostics.exe` is a standalone C#/.NET Framework 4.5.2 Windows tool. It reads HID descriptors and Windows device-tree properties with desired handle access 0. It contains no ROM/feature transport, reader session, SRAM image, download or NAND command code. No Python, administrator rights or driver replacement is required. CI runs offline checks only; a green build does not mean a physical device was inspected.

Only run this specific diagnostic when the diagnostic collection has been agreed. Extract the complete ZIP to a normal local directory and double-click `Aspex.UsbPathDiagnostics.exe`. It performs one metadata inspection in a job-owned worker with a 30-second total deadline and no automatic retry. It writes one fresh `.jsonl` under **Documents → Aspex diagnostics**, shows its exact name, and pauses before closing. `--no-pause` performs the same inspection without the final pause. `--self-check` runs offline checks without native device calls. There is no `info`, `backup`, image override or transport option.

将 ZIP 完整解压后，双击 **Aspex.UsbPathDiagnostics.exe**。本工具只读取 Windows 元数据，不下载 SRAM，不发送 ROM、INFO、STOP 或 NAND 命令，不需要 Python、管理员权限或更换驱动。等待一次检查结束，将窗口所示 **文档 → Aspex diagnostics → usb-path-时间-随机号.jsonl** 原样交回复核。`partial` 也有诊断价值；不要为了得到 `complete` 重复运行或改动设备。设备连接和 ROM 模式沿用已确认的诊断安排。

The report contains exact `DEVPKEY_Device_LocationPaths` bytes as UTF-16LE/base64, decoded normalized paths, property types/sizes, Windows return codes, hashed parent instance IDs and HID metadata. Raw interface paths and device instance IDs/serial suffixes are not written. USB location strings reveal host topology: keep this report private, outside public source control. Location failure does not discard independently readable HID metadata. Failed or malformed property bytes are evidence, never authorization.

The location parser accepts exactly one complete PCI-root/controller/USB-root/USB-port path, including a hub chain. Additional ACPI aliases do not need a `USB(` component and do not affect its versioned hash. More than one canonical USB path, a root-only path, USB interface suffix, no usable canonical path, duplicate entries, invalid UTF-16 or malformed/bounded MULTI_SZ data still stop selection. ACPI-only topologies are reported but cannot authorize a reader. The interactive reader retains exact HID identity/descriptor checks, physical parent matching and unique same-port ROM-to-reader transition checks.

Earlier inspection failures and metadata reports did **not** capture raw LocationPaths. These tests use Microsoft's documented PCI/USB example and clearly labeled ACPI compatibility fixtures; they do not establish the format on an uninspected machine. This diagnostic supplies the missing evidence before another INFO/STOP candidate is considered.

`build.cmd` recompiles the extracted explicit source list with the in-box Framework compiler. `UsbPathDiagnostics.csproj` is equivalent. `kit.json` and the CI receipt bind source, executable and scope. The diagnostic self-check verifies that transport types and embedded resources are absent. The corrected INFO/STOP candidate is a separate artifact and still requires a separate approved physical trial.

Primary Windows references:

- https://learn.microsoft.com/en-us/windows-hardware/drivers/install/devpkey-device-locationpaths
- https://learn.microsoft.com/en-us/windows-hardware/drivers/install/devprop-type-string-list
- https://learn.microsoft.com/en-us/windows/win32/api/cfgmgr32/nf-cfgmgr32-cm_get_devnode_propertyw
- https://learn.microsoft.com/en-us/windows-hardware/drivers/install/container-ids-generated-from-a-removable-device-capability-override


Direct compiler builds use `/nostdlib+` and explicit .NET Framework 4.5.2 reference assemblies. Rebuilding requires the 4.5.2 targeting pack, or `ASPEX_NET452_REFERENCE_DIR` pointing to those reference assemblies. CI downloads the SHA-256-pinned `Microsoft.NETFramework.ReferenceAssemblies.net452` 1.0.3 package and verifies that the unsupported `String.Split(char, StringSplitOptions)` overload cannot compile. Runtime and Mono assemblies are not a reference fallback. Normal users run the packaged EXE and do not need the targeting pack.
