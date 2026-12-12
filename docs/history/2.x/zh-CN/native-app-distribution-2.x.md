> Historical Aspex 2.x format and migration reference. Normal Aspex 3.0 applications are ordinary FAT AXFs launched by the resident Shell. See [native-app-distribution](../../../zh-CN/native-app-distribution.md) for the current contract.

# 原厂 App 分发与工作区

Aspex 可以把独立构建的 AXF 程序放进原厂 App 对象，连同应用元数据、初始工作区、
Note 和关联 Program 一起传输。计算器仍然通过原厂 Apps Catalog 管理和启动应用。

这条分发路径需要 **Bootstrap ABI 1.2 和 Runtime 2.2 或更新版本**。升级 Bootstrap
后，旧 Runtime 会暂时不可用；安装匹配的 AXRT 后再导入或启动原生 App。已有 AXF
应用仍按 SDK 的 ABI 兼容性规则加载。

## 文件导入与原厂 USB 传输

原厂 USB App 接收、Windows Connectivity Kit 的文件导入、实体计算器运行是三项
不同的能力。已恢复的 2013-11-11 版 CK 没有 App 文件导入入口：它自带帮助第 3–5 页
列出的 File 菜单只有检查更新、语言和退出，对象树只有实数、复数、列表、矩阵、程序、
备注。已有 Windows 界面记录与这份官方帮助一致。

计算器上的 **Apps Library** 就是原厂应用目录，负责选择、启动、保存命名副本和原厂
收发操作。在已分析的 Rev 19148 中，原厂类型化文件接口使用计算器内部的 `A:\data`
目录：App 主体是 `.hpapp`，Note 和关联 Program 分别是 `.hpappnote`、`.hpappprgm`。
这不是 Windows 上由 CK 监视的文件夹。

CK 可执行文件确实注册了带 `.hpapp` 扩展名的文档模板，但这些模板同时用于 Function、
Real、Complex、List、Matrix、Note、Graphics 等编辑视图，共用文档类；它们包含视图名、
筛选器文字、扩展名和文档注册名。二进制中存在模板，不能证明有可用的 App 文件导入入口。
其中的 `Application Library` 英文文字位于计算器词汇表，与 START、RECV、SEND、RESET、
SAVE 相邻，原厂固件也有相同文字。现有帮助、界面和静态分析没有证实一个读取或保存
App 文件的 PC Apps Library，也没有确定其 Windows 存储目录或实际执行的导入路径。
具体模板编号、原厂接口地址及文件校验值见[英文开发文档](../../../development/native-app-distribution.md)。

Aspex 的完整分发文件使用 `.axapp` 扩展名。把它复制到交换卷后，在计算器的 **Files**
应用中选择“确认安装”。Files 会验证完整 App 并完成代码提交，再到原厂 Apps Catalog
选择 START。该文件保留原始名称、工作区、数值设置、
Note、关联 Program 和独立 AXF，不需要 CK 提供 App 文件导入功能。实体机兼容范围仍以
发行说明中的实际验收结果为准；原厂 Rev 17818 未安装适配平台时不能接收 class-15 App。

## 应用、程序文件和工作区

| 内容 | 用途 |
| --- | --- |
| AXF 文件 | 应用的 ARM 程序和元数据；由 SDK 独立构建 |
| 原厂 App 工作区 | 原厂目录中的一个名称、数值设置、Note、关联 Program 和工作区私有文件 |
| 应用共享数据 | 同一应用的多个工作区共同使用的数据 |
| App 分发对象 | 在工作区中附带一份待安装的 AXF，供接收方验证和安装 |

原厂 USB 接收的 App 在首次从 Apps Catalog 选择 **START** 时验证并安装附带的 AXF；
Files 导入则在“确认安装”时完成同一事务。只有代码提交和目录同步成功后，才释放
工作区中的运输副本。已安装的多个工作区共享同一个应用及其恢复代码库，不必各自
长期保存一份相同的 ARM 程序。

## 日常操作的含义

| 原厂操作 | Aspex 的处理方式 |
| --- | --- |
| START | 必要时先安装附带程序，再启动应用；退出后返回原厂界面 |
| SAVE | 创建另一个有独立名称和私有数据的工作区，继续共享应用代码 |
| DELETE | 删除选中的工作区；删除最后一个工作区时卸载对应应用 |
| SORT | 使用原厂目录排序 |
| Info | 显示原厂 Note，应用更新保留用户对 Note 的修改 |
| SEND | 从已安装程序重建完整分发对象，包含当前工作区、Note 和关联 Program |
| 导入同名、同 ID 的分发对象 | 更新应用代码，保留接收方工作区的数据和设置 |
| 同名但 ID 不同，或与原厂 App 冲突 | 拒绝导入，不删除已有 App |

如果要把别人的工作区数据导入自己的计算器，并与已有工作区并存，请选择一个新的
App 名称。同名更新保留本机数据；它不会把发送方的初始数据覆盖到已有工作区。
原生 F7 新名称还会检查原厂 App、Note 和 Program 文件：即使目录中没有对应条目，
残留文件也不会被覆盖。查询出错时拒绝导入，只有确认文件不存在才允许创建。

应用更新保留接收方已有的启用或禁用状态。首次启动一个携带程序但显示 OFF 的新
工作区时仍可安装程序；全新安装采用应用管理器默认的启用状态。

SEND 需要兼容的 Runtime。程序缺失、校验失败或 Runtime 不兼容时，会显示错误，
不会悄悄发送一个缺少 ARM 程序的工作区。旧版的纯工作区备份仍可用新名称导入，
但需要接收方已经安装相应应用。

## 开发者：生成 App 分发文件

先按 [Hello World 教程](../../../zh-CN/hello-world.md) 独立构建 AXF，然后执行：

```sh
poetry run python catalog/tools/hpapp.py dist/hello/hello-1.0.0.axf \
  --name "Hello World" --output dist/hello/Hello_World.axapp
```

普通应用构建会为每个 GUI 应用同时生成 `.axf` 和 `.axapp`。`.axapp` 的内容就是已有
原厂 F7 消息，没有另创可执行格式。显式使用 `--output 文件.hpapp` 可生成仅含类型化
主体的兼容文件；它不包含名称、Note 或 Program。Files 导入这种文件时使用文件名，
并根据应用元数据生成初始 Note。`--wire-output 文件.f7` 还可保存传输测试副本。

可用 `--note 文件.txt` 或 `--program 文件.ppl` 指定 UTF-8 初始文本。
`--workspace 旧备份.f7` 会保留备份中的名称、设置、私有文件、Note 和 Program，
并嵌入新构建的同 ID AXF；`--name` 可以为它指定另一个工作区名称。
显式名称必须符合原厂 31 个 UTF-16 单元限制。未指定名称时，工具会替换显示名称中的
保留字符，并在完整 Unicode 字符处截短；AXF 中的元数据保持原样。

可选 Manager 支持在已验证的模拟器环境中直接传送完整 App：

```sh
poetry run python -m aspex_manager --model private/model.json send-app \
  dist/hello/Hello_World.axapp --out build/send-hello
```

此操作通过原厂 USB 接收器创建新工作区，随后用 START 安装代码；它拒绝已有名称，
同名更新请使用 Files。`--name` 可选择另一个新名称。它与 Manager 的 Program
备份恢复不同，也尚未作为实体机 App 发送功能开放。

打包工具没有另外定义可执行格式：附带的 AXF 与原始独立构建产物逐字节相同。
实际启动仍然使用已有加载器、ABI、资源回收和应用生命周期。

## 失败与恢复

Aspex 在发布代码前验证完整 AXF，使用已有双代码库和日志记录，再从原厂存储中读回
检查。代码提交或目录同步失败时保留附带的程序，便于重试或备份；只有代码提交、已有
工作区同步及其存储屏障都成功后，才在一次验证并同步的写入中更新目标元数据、移除运输
副本。重试会识别已经提交的代码并修复目录，不会重复发布代码库。同名更新的目录写入
失败后，普通 START 也能触发修复。

相同 ID、相同版本但内容不同的程序会被拒绝。导入旧版本不会自动降低已安装版本。
工作区写入出错时保留原内存对象，并尝试恢复原文件。这里不意味着原厂每一种对象写入
都具备独立的断电原子性；安装期间仍应保持供电，并遵循发行说明中的备份流程。

应用大小由实际 RAM、存储余量和原厂文件计数范围共同决定。接收、导出和显示包详情
时，共享只读检查器仍验证完整头部、元数据、CRC、重定位位置和目标，但不会提前申请
执行 image、BSS 和栈。对齐检查只复制固定的 32 字节头部，TLV 借用经过完整边界检查的
原始字节，不再额外分配整个 App 主体。

Files 仍需读入一份完整容器。新对象先经原厂类型化文件接口写入、读回验证和同步，
再登记为可按需加载的原厂对象；AXF 暂存完成后，Files 释放自己持有的传输副本，
然后由 SEAL 检查真正执行所需的 image、BSS 和栈。完整的原厂待安装文件和交换卷
源文件仍保留，供失败后重试。原厂 START 继续持有自己的待安装工作区，F7 继续持有
原厂接收器的消息；这些必要的同时占用仍可能造成正常的内存不足错误。NAND 剩余
空间不能单独决定可安装程序的大小。

详细封装约定和回归测试见
[英文开发文档](../../../development/native-app-distribution.md)。模拟器、Windows CK 和
实体机的实际结果分别列在对应发行版本的验收记录中。
