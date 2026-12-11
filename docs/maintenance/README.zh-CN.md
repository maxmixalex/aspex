# 平台维护

本页用于构建和验收环境。日常使用从[用户指南](../zh-CN/README.md)开始，第三方应用
作者从 [SDK](../../sdk/README.zh-CN.md) 开始。普通应用更新是复制 AXF，Runtime 更新
是在 Shell 选择 AXRT，两者都不是 Bootstrap 系统部署。[English](README.md)

## 按一个源码身份构建与打包

先完成[宿主准备](../building.md)，再选择新输出目录：

```sh
poetry sync
poetry run python toolchain/install.py --download
export PATH="$PWD/toolchain/sysroot/usr/bin:$PATH"
poetry run poe check
poetry run python reproduce.py --out build/platform-31
poetry run python tools/bundle_platform.py --build-dir build/platform-31 --out dist/platform-31
```

默认流程分别链接永久 Bootstrap、常驻 Runtime、六个普通 AXF 与 SDK，并绑定嵌入
Bootstrap 的精确恢复 AXRT。公开包不带原厂固件、预置 NAND、完整模型日志、编译器归档
或模拟器二进制。构建目录不等于发行，准备发布时仍需[版本与发布门禁](../development/releasing.md)。

| 检查 | 用途 |
|---|---|
| `poetry run poe python-check` | 锁定的 Python lint、格式、类型及宿主／工具测试 |
| `poetry run poe cpp-check` | 原有 native C 编译、格式／静态分析和合约；历史任务名不表示默认引入 C++ 库 |
| `poetry run python tools/check_cpp_profile.py --out NEW_DIR` | 独立 C++ 质量、真实 ARM 合约及解压 SDK 构建；先用 `toolchain/install_cpp.py --download` 安装其固定输入 |
| 精确原厂 OS 模型运行 | 当前候选实际启动、原厂调用、LCD、正常输入／退出、存储与 OFF |
| 实体机验收 | 独立设备部署、持久化及恢复证据 |

native 门禁记录前后源码身份，运行中变更会使结果失效。可选 C++ 与独立 GPL companion
各有依赖和 CI 门禁，普通 C 构建不得暗中获得这些依赖。

## Windows 维护包预选入口

审核后的私有启动器可传入四个既有输入，直接打开 Manager 的“安装或更新 Aspex”。
启动只填写选项，不打开 USB，也不开始准备。四个输入必须完整，维护、只读检查和
卸载结果读取包只能选择一种；不能与模型模式或命令行子命令混用。

| 启动参数 | 既有输入 |
|---|---|
| `--deployment-config` | 精确部署配置及证明文件路径 |
| `--deployment-admission` | 独立审定的读取或写入许可文件 |
| `--deployment-admission-sha256` | 独立选定的许可文件摘要 |
| `--deployment-backup` | 保留的原始系统备份 |

平台包只提供公开 Bootstrap 程序而不含 HP 系统时，点击“从平台包准备安装文件”，
选择匹配版本的平台 ZIP。Manager 使用保留的 `original.sb`、精确的 Bootstrap／ELF
及源码快照，在本机重建目标，再核对既有审核记录和独立选择。此步骤不运行 ARM 编译器，
也不访问设备。更新需要较新的基础系统时，先点击“选择已保存的系统读取结果”；Manager
只选择与审核摘要完全匹配的实际读取文件。原始系统文件缺失时，也可以从该设备绑定的
读取结果恢复。准备成功后，原有安装页面会自动填入本地文件。

打包者可用 `tools/bundle_platform.py --build-dir ... --image-receipt ...` 保留已有的
精确候选证明及重建输入；这不会生成审核结论。公开包仍不含 HP 固件。缺少证明、版本或
源码不符、重建结果不同都会停止准备。Rev17818 还必须通过独立审定的资格验证。

用户点击“检查并准备安装”后，才会核对输入、读取系统副本并保存本次操作，随后清除
当前选择中的读取许可。继续时，打开包含独立写入审核文件的启动器，再点击
“打开已保存的操作”选择上次保存的 `result.json`。Manager 核对许可与该次操作
精确匹配后，会自动填入原有字段。“安装、更新或继续”仍会重新打开不可变日志，并在
设备命令前核对设备、备份、候选及审核记录。准备新选择不会删除已保存的操作文件。

候选资格或启动器匹配不代表已完成实体机验收，也不证明可以安全断开。请将维护包的
设备进入、返回说明与原始备份一并保留。Manager 不会生成审核结论或写入权限。

审定的原厂更新程序检查包可以在独立许可中绑定 `fixed_updater_loader_sha256`，
并为其 Rev17818 返回路径指定 `return_command: "c031"`。请使用完整匹配的 Windows
工具包；替换零散 Python 文件不会更新可执行程序及其审核身份。

1. 按该工具包的说明进入 ROM 模式，运行所附的固定原厂更新程序加载器。
   保留已有备份，使用已选定的物理 USB 端口。
2. 在 Manager 中选择加载器已完成的运行文件夹，其中应有 `load-receipt.json`
   和 `run.jsonl`。Manager 会先核对固定程序、加载器、后台进程已确认退出及端口，
   再打开读取会话。
3. 只启动一次所附检查。Manager 保存驱动表及三份系统映像读回。若映像头无法确认
   有界长度，会保留该头部和错误；部分读取不会被记为完整副本。
4. 使用经过审核的 `c031` 选择时，Manager 随后发送一次固定的原厂返回请求。
   请求被接受后，请保持 USB 连接，等待计算器正常主界面，将保存的结果、日志及
   实际画面情况一并反馈。若意外断开、超时或未返回，不要重复发送请求。

此流程读取系统映像，不重新读取整份 NAND，也不发送固件写入命令。原厂更新程序在
初始化和退出时仍可能维护闪存映射，因此不能把整个过程称为零 NAND 写入。返回请求
被接受、Windows 后台进程已退出，都不单独证明原厂重启或可安全断开。若 Manager
正在等待状态未知的后台进程退出，请保持 Manager 运行及设备连接；关闭浏览器标签页
不等于后台进程已停止。保留不完整结果供审核。没有明确返回选择的工具包继续遵循其
原有返回说明，读取成功不会自动增加退出命令或写入权限。

## 卸载程序预选与本地继续准备

发行启动器可成对预选 `--finalizer-program PATH` 和
`--finalizer-review-sha256 SHA`。程序证明文件与 `component/`、`template/` 目录相邻。
独立摘要由发行审核者选定，不能从所选证明里读出后当作权限。启动只做本地核对，不能
混用只读检查专用模式或模型模式，可以配合现有维护或卸载结果读取启动器。

平台打包器成组接受 `--finalizer-component`、`--finalizer-template` 和
`--finalizer-program`，在 `finalizer/` 中保留精确的已有程序资格、公开 AXRT／ELF、
空白模板与源码快照，不打包原厂固件或用户自己的 admission。Manager 中选择匹配平台包
仍受启动器的独立摘要约束；缺少资格或程序不匹配时停止。

打开先前保存的安装操作并采集第一阶段 USB 结果后，点击“准备继续完成卸载”。Manager
持有完整归档，验证本机控制证明，再免编译器重建继续阶段 SB，并根据新映像自动填写既有
部署配置、保留原始备份选择。先前操作许可会清空，新操作仍需匹配的精确读取／写入许可。
程序资格和本地重建都不声称本用户事务已在模型运行，也不代表实体验收。第一阶段 admission
仍需实际导出的分配链与启动证据；普通归档负载不能代替这些缺失的设备记录。

## 可选服务候选

[服务契约](../../sdk/native-services.md)保留旧 ABI 前缀。可显式构建文字、批量图形与
显示请求的开发 Runtime：

```sh
poetry run python integration/build_runtime.py --experimental-services \
  --version 0x00030101 --out build/runtime-services-31 --dist dist/runtime-services-31
```

不同包字节应选择新的准确版本，上例不是覆盖已发布身份的授权。此命令只构建 AXRT，
不改 Bootstrap。保留 feature flags、头文件、源码身份与精确 SHA 再执行模型验证；
ABI1.8 只保证查询存在，不保证提供程序可用。显示请求成功仍需独立 LCD 证据。
这些接口没有提供线程、CPU 调频、日期时间／电量或原厂数学对象服务。

## 模型部署、备份与恢复

[部署指南](../zh-CN/deployment.md)包含完整模型初始安装、检查点与审计命令。
正常停止的输入保持不可变，每次操作使用 NAND 副本。经原厂 updater 写入后核对
全部系统副本，再验证独立的新启动与普通 OFF。检查点只能恢复其原有数据时刻。

已保存的原厂文件及 FAT 逻辑树使用包内 `maintenance/aspex-original-archive.axf`，
并遵循匹配的[电脑端 copy/verify 说明](../../migration/ARCHIVE_USER.md)。这个稳定文件名
现在对应 `archive-v4` helper、协议格式 4；以 `maintenance/build.json` 和包清单核对
精确固件版本、源码及产物身份。构建器分别支持 Rev17818 与 Rev19148 目标，两者不能
混用，构建成功也不等于完成实体机验收。

Archive-v4 记录原厂目录树、包含中文名的原始长文件名身份，以及经过明确验证的空目录。
原始名称字节会被保留，不会为不支持的名称猜测替代名。新主机解码器能读取旧捕获，
也不会升级旧捕获的协议或保证。

在 Shell 选择 helper，确认启动归档请求，返回原厂系统并完成普通 OFF 保存。
下次启动选择 **EXPORT**，完成后记下精确的 `System/Maintenance/<序号>-<nonce>`
目录，再进入 USB。在 Manager 的“完整原厂文件与共享卷归档”中，复制到另一文件系统
的新目录，然后使用 Copy 报告的收据摘要执行“验证已保存的备份”。Windows 等价命令为
`AspexManager.exe archive-copy --mount PATH --capture CAPTURE --out NEW` 和
`AspexManager.exe archive-verify BACKUP --receipt-sha256 HASH`。保留 `native.axs`、
`complete.axc`、外部副本和凭据，核验完成后再安全弹出。此归档覆盖已保存文件，不包括
未保存的 RAM 编辑，也不等于裸 NAND 备份。

完整卸载仍是单独准入的流程。已接入的 journal、原生证明输出及 Manager 继续阶段准备，
不会让归档凭据或一次检查成功自动成为删除文件、还原固件的权限。
[事务契约](../development/uninstall-transaction-v2.md)与[工作载荷设计](../development/finalizer-build-layers.md)
规定候选所需的精确备份、启动、分配链和恢复条件。模型证据只适用于其记录的产物，
本页不宣称完整实体卸载流程已通过验收。

## 只报告观察到的结果

[3.1 媒体](../media/3.1/README.md)保留精确源 PNG、摘要及可复现脚本。它们是按操作
采集并固定停留的模型帧，不是实体机画面或实时 FPS。结论必须对应确切镜像、Runtime、
应用与输入状态；后续源码变更有自己的门禁，中断或失败运行仍保留为失败。

技术参考集中在[开发文档](../development/README.md)，[2.x 历史](../history/2.x/README.md)
与当前操作流程分别存放。
