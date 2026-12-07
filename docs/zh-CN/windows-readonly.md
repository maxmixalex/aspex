# Windows：读取原厂 USB 信息与备份对象

这是当前面向原厂 HP 39gII 的只读流程，包括此前观察到的 Rev 17818 真机。
它使用现有 Microsoft HID 驱动与已维护的 Python 源码工具，不上传 Program、
原生应用或 Runtime，也不写固件。Rev 17818 尚无已验收的 Aspex 3.1 原生配置；
本流程的完成结果是保存在电脑上的已核验备份。[English](../user/windows-readonly.md)

此前 Rev 17818 真机记录验证了源码工具的 USB 探测和 58 个原厂对象备份，没有验证
原生部署或打包后的 Manager 可执行文件。每次新运行应保留自己的结果与对象数量。
USB 标识不能代替固件版本检测；另行记录设备版本页面，或保留已有的可靠照片。

## 执行只读流程

在 Windows 上使用源码目录与已安装的 Python 3.12 或更新版本，不需要 ARM 工具链
或 Manager。计算器保持普通原厂系统界面，使用数据线连接；工具使用该接口时关闭
Connectivity Kit，保留现有 HID 驱动。

在仓库目录打开 PowerShell，选择一个新的输出目录：

```powershell
$out = Join-Path $PWD 'aspex-usb-check-01'
New-Item -ItemType Directory -Path $out -ErrorAction Stop
powershell -NoProfile -File .\tools\windows\device-info.ps1 | Set-Content -Encoding UTF8 "$out\device-info.json"
py -3.12 .\tools\windows\usb_probe.py probe --out "$out\probe.json"
py -3.12 .\tools\windows\usb_probe.py backup --out "$out\backup.json" --backup "$out\objects.axb"
```

若安装的是其他 Python 版本，替换版本选择参数。PowerShell 收集器只读取本机
PnP／驱动信息，不打开设备；Python 探测执行原厂握手、标识与对象目录读取，备份
再逐个读取目录中的对象。发现多台设备时，使用从零开始的 `--device-index` 明确
选择。错误结果应保留并核查，后续尝试使用新的输出名称。

备份写入器核验每个对象后发布新归档，不覆盖已有文件。再独立打开归档并记录摘要：

```powershell
py -3.12 -c "import sys; from pathlib import Path; from aspex_manager.backup import read_backup; identity, objects = read_backup(Path(sys.argv[1])); print('Verified objects:', len(objects))" "$out\objects.axb"
Get-FileHash -Algorithm SHA256 "$out\objects.axb"
```

把归档、两个 JSON 报告、驱动信息和摘要一起保留在电脑上。备份报告的 `success: true`
表示对象读取已完成，不代表完整保存了以下所有类别。

| 数据 | 此 `.axb` 的范围 |
|---|---|
| 原厂 F9 列出、F8 读取的对象 | 原样传输字节、名称、身份和逐对象摘要 |
| 全部 App 工作区、原厂设置、历史／Ans、任意原厂文件 | 该对象目录不能保证覆盖 |
| Aspex FAT 文件与私有数据 | 需要另做普通文件／逻辑树备份 |
| 固件与裸 NAND | 不包含 |

兼容的 Rev 19148 Aspex 环境另有[原厂文件与 FAT 逻辑树归档](../../migration/ARCHIVE_USER.md)，
通过受控启动 helper 和 USB Mass Storage 捕获已保存数据，其凭据不能授权转换或删除。
完整卸载和纯原厂恢复仍有独立维护门禁，本备份与诊断 fence 均不执行这些操作。
[历史 Manager 文档](../history/2.x/zh-CN/windows.md) 记录旧 2.x 工具，其中 Program 传输与恢复操作不属于
本只读流程。
