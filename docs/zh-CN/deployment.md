# Aspex 原生部署与恢复

Rev17818、Rev19148 各有独立原生配置和模型证据。目前仍在首次实机适配阶段，
尚未作为正式硬件安装流程发布。[兼容性](compatibility.md)和
[验收索引](../acceptance.md)分别记录各类结果。

## 使用配套 Windows 测试包

解压本次配套包，双击 **Start.cmd**。Manager 会选定本次加载结果，按屏幕上的操作继续。
无需源码、审查哈希、JSON 文件或手工选择事务目录。
进入 ROM 和装电池开机的具体步骤见[简短 Windows 指南](windows-readonly.md)。
只读准备后，点击**取消准备并返回计算器**即可结束本次准备，不安装 Aspex。

以下构建命令和协议说明供维护人员参考，不是使用配套包时还要执行的步骤。

原生候选配置选择 Bootstrap ABI 1.6，提供永久 Aspex 入口、ALPHA+APPS 和不可变恢复 Runtime。
构建先生成独立 Runtime，再将完全相同的 AXRT 字节作为恢复数据嵌入 Bootstrap。
正常 3.1 应用分发和内置 Shell 启用不需要 PPL 安装载体。
普通会话仍兼容 ABI 1.3 前缀；启动归档使用 ABI 1.4，拆分 Core/Shell 使用
ABI 1.5，Home 输入使用 ABI 1.6 的扩展字段。

## 无 HP 输入的构建

```sh
poetry sync
poetry run python toolchain/install.py --download
export PATH="$PWD/toolchain/sysroot/usr/bin:$PATH"
poetry run make build PYTHON=python OUT=build/aspex-3.1 REVISION=19148
poetry run python tools/bundle_platform.py --build-dir build/aspex-3.1 --out dist/platform
```

每次使用新输出目录。`make build` 和发行质量检查都选择完整的
`native-qualification` 配置，并读取 `pyproject.toml` 中的 Runtime 版本：
拆分 Core/Shell、可选维护模块，以及当前系统、多线程、对象、硬件和 Home 输入服务。
Core 分配限制为 15 页，保留原厂堆的预留额度。3.1 打包器会拒绝旧的默认配置或
混用不同固件版本的组件。流水线独立构建组件，运行主机加载器/Shell/资源/FAT 测试及
真实 ARM newlib 合约，并记录精确哈希。公开包不含旧版测试样例、HP 固件、NAND、
工具链归档或模拟器。`bootstrap/addon.bin` 是 Aspex 组件，不是可以直接交给
固件更新器的镜像。

## 本地模型镜像

按原始许可另行取得受支持的原厂固件和 updater。`--stock` 必须精确匹配
所选 `--revision`。以下维护中的 Rev 19148 流程要求 SHA-256 为
`1eed3bed373d8721d7ba79aa9d217a18fe40e475dff5395ccf532e0d15b26cc5`。
完成原厂首次初始化并正常关机的模型 NAND 是另一份独立输入；只有两个 SB 文件
不等于已经准备好的用户数据介质。

```sh
poetry run make build PYTHON=python OUT=build/aspex-3.1-model \
  REVISION=19148 STOCK=inputs/firmware.sb
poetry run python tools/model_checkpoint.py snapshot \
  --input inputs/stock-nand.bin.gz --out checkpoints/before-aspex-3.1
poetry run python tools/model_install.py \
  --firmware build/aspex-3.1-model/firmware/aspex-runtime-rev19148.sb \
  --updater inputs/updater.sb \
  --binary build/emulator/qemu-system-arm \
  --binary-receipt build/emulator/build-receipt.json \
  --seed checkpoints/before-aspex-3.1/nand.bin.gz --out runs/aspex-3.1-install
poetry run python tools/audit_model_update.py runs/aspex-3.1-install \
  --out runs/aspex-3.1-install/audit.json
```

模型安装器复制已停止的输入并调用原厂 updater。保留原检查点、回读和审计记录。
通过原厂 OFF 保存并关闭模型后，再从工作 NAND 建立下一次使用的检查点。
恢复旧检查点也会恢复旧用户数据。

## 进入与传输

从原厂单一 **Aspex** 入口或 **ALPHA + APPS** 进入。真正首次缺盘时选择并确认容量：
默认 32 MiB，可选 16 MiB、64 MiB 或自定义整数 MiB；取消保留文件／磁盘工具并阻止
RUN。已有卷不会重复询问；卷缺失但仍有迁移／退役记录时必须恢复已有数据，不能用
新建空盘替代。确认后创建 FAT 卷，并通过原生适配器迁移旧数据。迁移失败时原件保留、RUN
被阻止，Shell 文件/磁盘工具继续可用。检查空间，按需新建/扩容，或选择
**DISK → RETRY DATA MIGRATION**；成功新建/扩容也会自动重试。

通过 **DISK → USB TRANSFER** 把 AXF 放入 `/Apps`，资源放入 `/Resources`，
电脑端安全弹出后再继续设备侧文件访问。Standard C 使用包内的 `Resources/sdk.txt`
和 `Resources/sdk-large.dat`，请完整复制这两个普通文件。
AXF 可从任意可访问目录直接运行，退出后返回同一个 Shell 会话。

## 更新与恢复

在 Shell 中审阅 `.axrt` 并确认 UPDATE，验证、写非活动槽、回读与提交选择记录
完成后才发布新版本；退出再进入 Aspex 后激活。Bootstrap 的不可变恢复 Runtime
独立于公共 FAT 文件和可变 Runtime 槽保留。

Bootstrap 变更仍是特定固件版本的系统部署。USB 身份匹配或原厂对象备份成功，
不能证明原生安装安全或兼容。Rev 17818、Rev 19148 真机原生部署都需要独立完成
数据保全、安装和恢复验收。旧格式只读工具及历史 Program 工作流可供分析/迁移，
不是 3.1 正常启动或更新路径。

替换或再次启用已有维护／归档程序前，先完成
[替换维护程序前保存历史](backup-recovery.md#替换维护程序前保存历史)。
这是显式的更新前步骤，不会随 AXRT 更新或归档导出自动完成。首次部署且没有旧维护
程序时，不生成空的归属历史。

审定的历史保存启动器在已有检查包参数后增加 `--maintenance-history`：

```text
AspexManager --inspection-kit 审定历史包 --inspection-kit-sha256 审定SHA --inspection-backup 原始备份目录 --maintenance-history
```

使用包内给定的工具包和独立摘要。许可必须明确授权为所选计算器保存更新前历史；给普通
检查许可加这个选项不会获得数据卷读取权限。界面名称为**更新前保存维护历史**／
**保存维护历史**。确认新程序的启动归档提示前，保留已经完成的
`maintenance-history.json`、输出／日志文件夹和 Loader 加载结果。

审定的数据备份／卸载启动器通过
`--data-backup-history 文件 --data-backup-history-sha256 SHA` 传入配套历史，
并同时提供数据备份工具包和完整的卸载准备参数组；
直接使用 `original-data-backup` 命令时，对应选项为
`--maintenance-history-file 文件 --maintenance-history-sha256 SHA`，
且必须同时提供完整的卸载准备参数组。两种方式都要求独立的数据备份许可明确授权并绑定
这份历史，不会搜索旧文件或产生新权限。普通用户使用包内启动器即可。

## 经审定的 Windows 更新事务

Manager 的 `updater-prepare` 与 `updater-deploy` 是实体更新器入口，需要独立审定的配置和准入文件，绑定计算器、固件 profile、备份、目标字节及本次事务连接。它们不会自行进入更新模式、擦除 NAND，或接受任意 SCSI 命令；返回原厂系统使用下文另行绑定的固定 Loader 流程。实体安装仍须通过设备适配、原厂恢复证明及真实 Windows 传输验收。

复用已经保留的原始备份。用户确认已有的 Rev17818 备份目录严格包含 `provenance.json`、`Rev17818.bin`、`original.sb`、`restore-proof.json` 四个文件。程序完整读取本地 BIN 并核对独立 SHA-256；来源记录如实保留“无采集日志、无独立双遍证据”，不会补造证明。原厂 SB 必须通过完整性和固件 profile 核验。恢复证明仍为 pending 时不能授权部署。仅供模型使用的 normalized NAND 不是实体恢复材料。

首次检查已经运行的原厂 updater 时，使用独立审定的私有启动器，点击 **读取并保存系统映像**。启动器已填入检查许可、独立摘要和原始备份，不需要手输路径或哈希。Manager 在设备读取前核对完整 raw NAND 备份和精确原厂 SB；使用本次连接模式的工具包时，还会完整核验本次 Loader 结果，在该连接发现唯一原厂 updater，不会把 ROM Reader 的身份当作 updater 身份。

检查会自动保存实际 endpoint、storage identity 原始字节、逻辑盘表，以及三份实际 SB 和完整扇区读回，并分别运行 SB 完整性和固件 profile 校验。三份内容不同也会完整保留，交由独立审核，不自动修复或授予写入许可。传输或设备身份错误会立即停止，不自动重试。请保留界面显示的输出和日志目录；不要为补偿检查失败而重新获取全 NAND。后台 USB 进程尚未确认退出时，请保持 Manager 运行。

打开配套的审定启动器，在 **Reviewed Windows updater** 使用包内选定的配置、许可和原始备份。普通用户无需输入审查哈希、端口标识或编辑许可。事务目录和日志目录可以留空；点击 **Read system copies and prepare update** 后，Manager 会创建新目录并保留精确事务身份。准备阶段不会写入系统映像。

准备完成后，Manager 自动填入事务身份并清空读取准入。不继续安装时，点击
**取消准备并返回计算器**。它只适用于尚未写入的准备任务；取消记录会阻止旧任务再次写入。
等待返回操作和后台进程均已结束，再按简短指南断开 USB、装电池开机。
返回失败或状态不明时不能重发。

安装是独立操作，仍需为该任务另行提供写入许可；只有拿到配套的下一步操作后才点击
**Write or resume reviewed system update**。每次尝试都会创建新日志。日志目录中的 `result.json` 保留必要路径和事务身份。重新启动 Manager 后，用 **Reopen saved transaction** 选择这个结果文件即可恢复选择；它不会代替写入准入，也不会跳过日志和备份检查。

要准备另一个事务，点击 **Prepare a new transaction** 清空旧事务的选择；旧文件仍保留。以下是供维护人员使用包内审定值的命令行等价入口：

```text
AspexManager updater-prepare --config deployment.json --admission inspect-admission.json --admission-sha256 审定SHA --backup 原始备份目录 --journal 新事务目录 --trace 新日志目录
AspexManager updater-deploy --config deployment.json --admission job-admission.json --admission-sha256 审定SHA --backup 原始备份目录 --journal 已保留事务目录 --trace 另一个新日志目录 --job-sha256 准备阶段给出的精确任务SHA
AspexManager updater-recover --config deployment.json --admission job-admission.json --admission-sha256 审定SHA --backup 原始备份目录 --journal 已保留事务目录 --trace 新恢复日志目录 --job-sha256 原任务SHA --loader-results 本次已完成的Loader目录
```

使用配套的新测试包时，**Start.cmd** 会把本次已完成的加载结果交给 Manager。
等待**本次加载结果已选定**即可，无需找目录或输入校验码。若没有出现该提示，
停在该页面反馈，不要拿旧结果替代。本次连接模式的工具包
完整核验这些记录后绑定实际连接，不会把安装包或原始备份永久锁在电脑的某个插口；
后续新连接可以换插口，但操作期间必须保持连接不变。备份原有采集端口和设备实例记录
保持原样，本地完整 raw 文件仍须核验；换插口不需要重新采集整片 NAND。
旧的固定端口工具包仍执行原限制，不能靠编辑许可转换模式。

命令行在 `updater-prepare`、`updater-deploy` 或 `updater-recover` 后使用
`--loader-results 本次已完成的Loader目录`，恢复命令必须提供。不要复用另一连接的
旧结果，也不要在正在进行的操作中重跑 Loader。Loader 结果是经过核验的宿主记录，
不是硬件生成的会话 nonce，不能替代固件、备份和介质状态检查。

准备阶段仅读取并保存事务。只有工具包明确允许原厂返回，部署才在三份系统副本完整
读回、同步和所有权检查后，
才至多发送一次原厂返回请求（C031）；发送前先持久保存返回标记，已有该标记的事务
会拒绝重新打开或重发返回。仅返回请求被接受不等于已经显示 Home。Manager 确认返回操作成功且后台进程退出后，
若此前未装电池、仅用 USB 供电，应先断开 USB，在关机状态下装回电池，再按 ON/C。
不要在没有电池时一直等普通开机画面。返回状态或后台进程状态不明时，
保留连接、Manager 和日志，不重发请求，也不启动另一操作。

准备阶段读取三个逻辑系统副本并保存精确原像，不会重新采集整片 NAND。进入原厂更新模式须遵循单独审定的流程；准备只读系统映像，不写入它们；启用的原厂返回另行绑定本次已完成的 Loader 结果。部署还需绑定该任务的单独准入；按次副本到主副本顺序写入由目标文件推导的有限范围，每次先持久化 pending 记录，再写入并完整读回。系统逻辑扇区为 2048 字节；原厂恢复证明必须覆盖三个精确逻辑盘上曾修改的最大范围，验证原厂 SB 后的全部 FF 填充。

中断后保留完整旧任务、事务日志、各次运行日志和全部备份，等明确确认后台进程已退出
后再重新连接。在新连接按配套流程完成 Loader，选择其加载结果，重新打开原事务，
使用绑定原任务的配套许可点击**在本次连接上恢复**。普通写入／继续按钮不会把部分完成的任务
直接带到新连接。恢复先将三个系统副本的完整当前状态与原日志核对，包括 pending 范围，
再按同一个冻结计划继续写入并完整读回；不会替换旧任务或编造进度。不要删除 pending
记录、换镜像或修改许可。已有返回标记时遵循上面的一次返回边界，恢复也不能重发返回。

如果仍无法确认写入子进程已退出，应停止后续操作，保持计算器连接和 Manager 程序运行。Manager 会保留备份和事务句柄，拒绝启动另一项操作。Manager 会在原操作线程上自动检查子进程退出状态，也可点击 **Check worker exit now** 立即检查；检查不会重发设备命令或取消请求。只有实际观察到子进程退出后，才释放备份和事务句柄并重新允许继续事务或关闭。时间过去多久都不算退出证明。保留日志，等待界面明确显示退出和句柄释放完成。关闭浏览器标签页并不会停止 Manager 程序或其写入子进程。传输完成收据本身不等于原厂系统已成功重启。

### 实体清理证明与继续操作

Windows Manager 的 **Continue removal over USB** 接受独立审定的实体读取包及其绑定的完整外部备份。私有测试包的启动器可以一次性填入读取包、独立审查哈希和备份目录；界面从包中取得镜像、准入及 profile 等内部身份，用户不必逐项输入。当前仅供模型使用的 finalizer 镜像会在打开 USB 前被拒绝。读取准入只授权已经运行的 finalizer 导出证明，不会自行安装、启动或写入固件，也不要求在首次实体测试前声称已有实体验收。

先点击 **Check selected kit and backup**。在另行准入的 finalizer 已运行时，点击 **Collect USB proof**。本次连接模式会发现唯一的受信 finalizer HID 端点，核验完整 profile、INFO 和事务身份，并在操作期间固定同一句柄；旧固定模式仍核对原端点。finalizer 驻留期间不要重跑 Loader。Manager 完整读取两遍 INFO、终端报告和控制证明，通过保留的 NTFS 目录发布并重新打开每个文件，然后发送 STOP。只有原生句柄关闭且子进程实际成功退出后，才写入完整收据。STOP 回复不能替代物理断开或安全弹出证明。

证明目录会自动填入。**Verify saved USB proof** 重新核验全部文件及七次 USB 交换，**Prepare cleanup continuation** 将原准入和精确控制证明封装为不可变继续包。重启 Manager 后可以重新选择相同审定包并填写已保存的证明目录。终态不能再生成继续包；继续镜像的安装和精确原厂恢复仍由各自独立审定的更新事务授权。若 USB 子进程未确认退出，Manager 同样保留原操作线程、日志和输出目录，自动观察退出且不重发命令。

### 在 Manager 中恢复原厂固件

两个清理阶段结束后，用终态读取包和完整用户归档执行 **Verify saved USB proof**。在 **Reviewed Windows updater → Restore original factory firmware** 中选择恢复配置、独立审定的读取准入和保留的原始系统备份，再点击 **Prepare stock restoration**。读取包可通过直接子文件 `restoration_config` 自动填入恢复配置；此字段只恢复选择，不产生写入权限。

Manager 重新验证终态镜像实际嵌入的准入、两遍 USB 证明和完整用户归档；目标必须逐字节等于保留的原厂 SB，历史最大镜像范围必须等于原始备份恢复证明中的范围。准备后的不可变事务包含这整个历史范围及原厂镜像之后需要恢复为擦除态的尾部。选择绑定该事务的独立 `restore-stock` 写入准入后，点击 **Write or resume stock restoration**。

原厂恢复中断且连接已改变时，保留相同输入，选择新连接已完成的 Loader 结果，点击**在本次连接上继续原厂恢复**，执行上面同样的显式恢复和完整状态核查。这是 Manager 页面操作，没有单独的 `restoration-recover` 命令。

用户归档与原始系统备份分别保留。用户归档先完成刷盘和独立验证，再通过 Windows 原生句柄保持根清单及每个 `fat`/`native` 文件，禁止共享写入和替换，并在句柄保护下重新验证全部内容。每条更新器命令都检查两个备份所有者；子进程退出不明确时，原操作线程继续持有归档、原始备份、事务和日志。重新打开已保存事务时会恢复相应选择，但仍完整执行准入和证据检查。系统副本读回完成不能代替真实原厂启动或安全弹出证明。
