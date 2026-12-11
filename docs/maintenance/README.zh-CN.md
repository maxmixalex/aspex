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

原厂更新程序的私有检查包可在既有独立许可中额外绑定
`fixed_updater_loader_sha256`。此模式下，在 Manager 中选择所附加载器完成后保存的
运行文件夹，包含 `load-receipt.json` 和 `run.jsonl`。Manager 先核对固定原厂程序、
审定的加载器、最终后台进程正常退出记录及同一物理 USB 端口，再打开存储读取会话。
两个原始文件会与本次读回结果一并保留。加载结果不授予权限，不代表物理验收或可安全
断开。未使用此绑定的旧检查包保持既有路径；没有独立加载器绑定时，不接受外加回执。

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

已保存的原厂文件及 FAT 逻辑树使用既有[归档 helper 与 copy/verify](../../migration/ARCHIVE_USER.md)，
保留构建身份、完成标记和备份凭据。v1／v2 解码器存在不提升原始文件名归属或启动
来源保证；[v2 协议](../development/original-archive-v2.md)保留其边界。
[独立 v2 原厂模型验收](../acceptance/archive-v2-3.1.md)已对精确构建核对原始槽、实际
原厂读取、外部 MSC 备份及普通 OFF；不提升目录完整性／句柄绑定保证，也不自动替换
默认维护 helper。

完整卸载尚未完成。[诊断 fence](../development/diagnostic-fence.md)已有独立源码、构建
与镜像工具，可阻止普通恢复，但没有已链接 journal、原生备份传输或 apply。
[事务契约](../development/uninstall-transaction-v2.md)与[工作载荷设计](../development/finalizer-build-layers.md)
记录剩余早期内存、无修复文件系统、备份／确认及纯原厂恢复门禁，不能把 AXDG 或宿主
journal 分类改称完整卸载。

## 只报告观察到的结果

[3.1 媒体](../media/3.1/README.md)保留精确源 PNG、摘要及可复现脚本。它们是按操作
采集并固定停留的模型帧，不是实体机画面或实时 FPS。结论必须对应确切镜像、Runtime、
应用与输入状态；后续源码变更有自己的门禁，中断或失败运行仍保留为失败。

技术参考集中在[开发文档](../development/README.md)，[2.x 历史](../history/2.x/README.md)
与当前操作流程分别存放。
