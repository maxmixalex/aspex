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

完整副本写入流程仍是待最终实机验收的候选方案。旧的差分扇区写入路径已禁用，
不要使用旧安装包或继续包绕过这一停止条件。

使用为这台计算器和本次操作提供的配套包：

1. 保留原始备份和完整准备结果。准备必须保存每份系统副本的完整容量，包括固件映像
   结束后的字节。只读成功不授予写入权限。
2. 打开另行审定的安装或继续包，双击 **Start.cmd**。启动器选定精确事务、本次加载
   结果和独立写入许可，无需填写路径、摘要或编辑许可。继续包不会再次运行 Loader。
3. 只启动一次。Manager 先核对其他系统副本，只擦除当前选定副本，写入完整目标，
   全量读回一致后才处理下一份。正常事务会自动依次处理三份副本，不需要每份之间
   再手工确认。
4. 保持 USB 和 Manager，等待结果及后台进程关闭。完成不等于已经正常回到原厂系统。
   按配套的完成说明操作，不自行断开、重启或发送返回请求。

首次安装前保存的完整原厂副本始终是恢复输入。后续更新后也要将它们与原始 NAND
备份、事务和各次日志一同保留。更新前的当前副本是额外记录，不能覆盖首次安装原件。

原始备份仍独立核验。用户确认已有的 Rev17818 备份目录严格包含
`provenance.json`、`Rev17818.bin`、`original.sb` 和 `restore-proof.json` 四个文件。
Manager 完整读取本地 BIN，核对原厂 SB 和恢复证据；缺少采集日志或独立双遍证据时
如实记录，不补造证明。恢复证明仍为 pending 时不能授权部署。模型 normalized NAND
不能替代保留的实体备份。

本次连接模式会核验配套 Loader 回执和日志，并绑定现场唯一原厂 updater。
安装包和原始备份不会永久锁在电脑的某个插口，但操作期间必须保持连接不变。
历史采集身份不改写；不要在活动会话中重跑 Loader 或换用另一会话的结果。
这些宿主记录不能证明硬件生成的会话身份。

只读准备包可在任务尚未写入时提供**取消准备并返回计算器**，取消后该任务不能再写入。
系统写入开始后不能使用这一取消操作。只有返回成功且后台进程确认退出，才按
[简短 Windows 指南](windows-readonly.md)断开 USB、装电池开机。
返回或进程状态不明时停止，不再次请求返回。

### 系统操作失败时

保持 USB 和 Manager，保留完整原事务、各次日志及全部系统原件。不要删除 pending
记录、换映像、再次点击安装／继续，或重跑 Loader。

恢复需要针对实际状态另行审定的新尝试。它先完整核对受保护的副本，再从重新擦除
当前选定副本开始，完整写入并核对；不会从旧扇区进度继续编程。
原事务和首次安装原件保持不变。失败或结果不明的尝试不能通过重开同一包重试。

后台进程未确认退出时，Manager 会保留原有句柄并观察该进程。
**Check worker exit now** 只检查进程，不重发设备命令。
保持连接和应用，等待明确结果；关闭浏览器标签页不代表 Manager 或 USB 子进程已退出。

供维护人员参考：新配置为 `aspex.windows.system-replicas-config.v2`，整个事务使用独立的
`aspex.windows.system-replicas-transaction-admission.v2` 许可。
配套启动器绑定完整任务及必要的源码、备份身份。旧 V1 的
`updater-prepare`／`updater-deploy`／`updater-recover` 命令序列不再是实体写入或恢复步骤。
不要通过改文件名、schema 或复用旧写入许可转换旧事务。本指南本身不授权设备操作，
应使用实际审定的候选包。

### 实体清理证明与继续操作

Windows Manager 的 **Continue removal over USB** 接受独立审定的实体读取包及其绑定的完整外部备份。私有测试包的启动器可以一次性填入读取包、独立审查哈希和备份目录；界面从包中取得镜像、准入及 profile 等内部身份，用户不必逐项输入。当前仅供模型使用的 finalizer 镜像会在打开 USB 前被拒绝。读取准入只授权已经运行的 finalizer 导出证明，不会自行安装、启动或写入固件，也不要求在首次实体测试前声称已有实体验收。

先点击 **Check selected kit and backup**。在另行准入的 finalizer 已运行时，点击 **Collect USB proof**。本次连接模式会发现唯一的受信 finalizer HID 端点，核验完整 profile、INFO 和事务身份，并在操作期间固定同一句柄；旧固定模式仍核对原端点。finalizer 驻留期间不要重跑 Loader。Manager 完整读取两遍 INFO、终端报告和控制证明，通过保留的 NTFS 目录发布并重新打开每个文件，然后发送 STOP。只有原生句柄关闭且子进程实际成功退出后，才写入完整收据。STOP 回复不能替代物理断开或安全弹出证明。

证明目录会自动填入。**Verify saved USB proof** 重新核验全部文件及七次 USB 交换，**Prepare cleanup continuation** 将原准入和精确控制证明封装为不可变继续包。重启 Manager 后可以重新选择相同审定包并填写已保存的证明目录。终态不能再生成继续包；继续镜像的安装和精确原厂恢复仍由各自独立审定的更新事务授权。若 USB 子进程未确认退出，Manager 同样保留原操作线程、日志和输出目录，自动观察退出且不重发命令。

### 在 Manager 中恢复原厂固件

两个清理阶段完成后，保留终态 USB 证明和经过独立核验的完整用户数据归档。
清理证明通过本身不授权替换系统固件。

使用另行审定的恢复包。它核验终态镜像、准入、USB 证明、用户归档以及首次安装前的
原厂系统副本。恢复覆盖每份副本的完整原始容量和原始尾部；只写原厂 SB 前缀，
或把剩余字节一律假定为 FF，都不够。

原厂恢复使用与安装相同的逐副本核对、擦除、完整写入和全量读回。
原始系统备份和用户归档是不同输入，操作期间均应保留；正在使用的归档持续受保护，
不能被替换。

恢复失败或后台进程状态不明时，遵循上面的**系统操作失败时**。
不要用旧 **Write or resume stock restoration** 或 `updater-recover` 继续部分完成的
V1 写入。新的独立恢复尝试必须保留首次安装原件和全部旧日志。
系统副本读回完成不等于已观察到正常开机或可以安全断开。
实体安装、卸载及纯原厂恢复仍待最终验收。
