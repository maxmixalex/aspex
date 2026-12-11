# Aspex 原生部署与恢复

当前原生地址配置面向维护版 EmuGII 模型中的 **Rev 19148 原厂 ARM OS**。
以下是模型部署流程，不是已经验收的真机安装教程。
[兼容性](compatibility.md)和 [验收索引](../acceptance.md)分别记录各类结果。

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

## 经审定的 Windows 更新事务

Manager 的 `updater-prepare` 与 `updater-deploy` 是实体更新器入口，需要独立审定的配置和准入文件，绑定具体设备、物理端口、固件 profile、备份及目标字节。它们不会自行进入更新模式、复位计算器、擦除 NAND，或接受任意 SCSI 命令。实体安装仍须通过设备适配、原厂恢复证明及真实 Windows 传输验收。

复用已经保留的原始备份。用户确认已有的 Rev17818 备份目录严格包含 `provenance.json`、`Rev17818.bin`、`original.sb`、`restore-proof.json` 四个文件。程序完整读取本地 BIN 并核对独立 SHA-256；来源记录如实保留“无采集日志、无独立双遍证据”，不会补造证明。原厂 SB 必须通过完整性和固件 profile 核验。恢复证明仍为 pending 时不能授权部署。仅供模型使用的 normalized NAND 不是实体恢复材料。

双击 **AspexManager.exe**，在 **Reviewed Windows updater** 中选择审定的部署配置、读取准入文件及其独立保留的哈希、原始备份目录。事务目录和日志目录可以留空；点击 **Read system copies and prepare update** 后，Manager 会创建新目录并保留精确事务身份。准备阶段不会写入计算器。

准备完成后，Manager 自动填入事务身份并清空读取准入。选择绑定该事务的独立写入准入，再点击 **Write or resume reviewed system update**；每次尝试都会创建新日志。日志目录中的 `result.json` 保留必要路径和事务身份。重新启动 Manager 后，用 **Reopen saved transaction** 选择这个结果文件即可恢复选择；它不会代替写入准入，也不会跳过日志和备份检查。

要准备另一个事务，点击 **Prepare a new transaction** 清空旧事务的选择；旧文件仍保留。以下命令仅是可选等价入口：

```text
AspexManager updater-prepare --config deployment.json --admission inspect-admission.json --admission-sha256 审定SHA --backup 原始备份目录 --journal 新事务目录 --trace 新日志目录
AspexManager updater-deploy --config deployment.json --admission job-admission.json --admission-sha256 审定SHA --backup 原始备份目录 --journal 已保留事务目录 --trace 另一个新日志目录 --job-sha256 准备阶段给出的精确任务SHA
```

准备阶段只读取三个逻辑系统副本并保存精确原像，不会重新采集整片 NAND。进入原厂更新模式须遵循单独审定的流程；这里的准备命令仅发送主机读取请求。部署还需绑定该任务的单独准入；按次副本到主副本顺序写入由目标文件推导的有限范围，每次先持久化 pending 记录，再写入并完整读回。系统逻辑扇区为 2048 字节；原厂恢复证明必须覆盖三个精确逻辑盘上曾修改的最大范围，验证原厂 SB 后的全部 FF 填充。

中断后保留备份、事务目录和日志，先确认写入子进程已经结束，再使用同一任务 SHA 及新的日志目录继续。程序先检查 pending 范围，再决定是否重放完全相同的目标字节；不要删除日志或换入另一个镜像。

如果仍无法确认写入子进程已退出，应停止后续操作，保持计算器连接和 Manager 程序运行。Manager 会保留备份和事务句柄，拒绝启动另一项操作。Manager 会在原操作线程上自动检查子进程退出状态，也可点击 **Check worker exit now** 立即检查；检查不会重发设备命令或取消请求。只有实际观察到子进程退出后，才释放备份和事务句柄并重新允许继续事务或关闭。时间过去多久都不算退出证明。保留日志，等待界面明确显示退出和句柄释放完成。关闭浏览器标签页并不会停止 Manager 程序或其写入子进程。传输完成收据本身不等于原厂系统已成功重启。
