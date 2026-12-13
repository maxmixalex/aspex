# Windows：只读检查

目前仍在首次实机适配阶段，尚未作为正式硬件安装流程发布。只使用为你的计算器和
当前步骤提供的配套测试包。[English](../user/windows-readonly.md)

## 开始

1. 解压配套测试包。
2. 双击 **Start.cmd**。
3. 按屏幕提示连接计算器。
4. 等待 Manager 显示**本次加载结果已选定**。
5. 只读检查点击**读取并保存系统映像**；安装前的只读准备点击**检查并准备安装**。

配套启动器会选定本次加载结果。无需安装 Python、找结果目录、复制校验码或编辑配置。
如果没有出现预期的已选定提示，停在该页面反馈，不要选择旧结果。
使用期间关闭其他计算器 USB 工具。

## 屏幕要求进入 ROM 模式时

1. 卸下所有电池。
2. 按住 **ON/C**。
3. 保持按住 **ON/C**，插入 USB。

这是由 USB 供电的 ROM／SRAM 加载阶段，不是普通计算器 Home 界面。
以上仅引用[已确认的 ROM 进入步骤](https://github.com/ExistOS-Team/ExistOS-For-HP39GII#安装)，
不使用该项目另行刷写系统或格式化的步骤。

## 不安装，直接结束

准备成功且 Manager 提供**取消准备并返回计算器**时，可点击它取消尚未写入的原厂
系统初装事务。旧任务不能再用于写入；这不会安装或卸载 Aspex。开始写入后，或处于
卸载／还原准备阶段时，不提供此操作。若页面没有结束操作，保留结果并取得该工具包的
配套结束说明；不要换用旧工具包来显示这个按钮。

等 Manager 确认返回操作和后台 USB 进程均已结束后：

1. 断开 USB。
2. 在计算器关闭的状态下装回电池。
3. 按 **ON/C** 启动原厂系统。

返回请求完成不等于已经显示 Home。未装电池时，USB 供电加载与装电池后的正常开机
是两个步骤。换电池和开机方式见
[HP 手册印刷第 316 页](https://hpcc.org/calculators/hp39gii/HP_39gII_User_Guide_EN_NW249-90001_Edition_2.pdf)。

若 Manager 报错或后台进程状态不明，保持连接和 Manager 开启，不要重复操作。
保留自动保存的结果。只读检查或准备成功，本身不代表获得安装许可。

<details>
<summary>维护参考：普通原厂系统下的 HID 对象备份</summary>

以下旧源码工具用于普通原厂系统，不用于 ROM 或 SRAM 更新器。此前 Rev17818
实机记录覆盖 USB 探测和 58 个原厂对象。这是范围较小的独立备份方式，不能据此
认定原生安装或完整用户数据保全已经通过。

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

另经准入的 Aspex 环境提供[原厂文件与 FAT 逻辑树归档](../../migration/ARCHIVE_USER.md)，
通过受控启动 helper 和 USB Mass Storage 捕获已保存数据，其凭据不能授权转换或删除。
完整卸载和纯原厂恢复仍有独立维护门禁，本备份与诊断 fence 均不执行这些操作。
[历史 Manager 文档](../history/2.x/zh-CN/windows.md) 记录旧 2.x 工具，其中 Program 传输与恢复操作不属于
本只读流程。

</details>
