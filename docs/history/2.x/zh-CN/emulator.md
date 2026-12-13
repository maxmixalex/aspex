> 本页保留 2.x 历史工具流程，其中完整 App 封装与 Program 安装步骤不适用于 3.0。当前使用请参阅[快速入门](../../../zh-CN/quickstart.md)和[3.0 部署](../../../zh-CN/deployment.md)；旧 USB/对象备份结果不代表实体机原生支持。

# 在模拟器中体验 Aspex

维护后的 EmuGII 运行原厂 Rev 19148 ARM 操作系统。本指南中的 Apps Catalog 与
计算器画面都来自实际运行的原厂系统。浏览器面板发送普通按键和鼠标输入，不是
另外绘制的一套计算器界面。

Files 与完整 App 安装需要 Bootstrap ABI 1.2、Runtime 2.2.0 或更新版本，以及
匹配的当前模型和构建回执。旧 2.1 评估环境仍可复现其历史结果，使用新服务前
需要按文档更新平台。当前包的选择见[快速入门](../../../zh-CN/quickstart.md)；开发候选不表示
已宣布正式发布。

## 需要哪些内容

交互会话需要：

1. 维护后的 `qemu-system-arm` 程序及需要配套的主机动态库。
2. 本地经过验证、包含兼容 Bootstrap 的 Rev 19148 镜像。
3. 已初始化 NAND 状态；第一次体验可使用已装好 Runtime、Files 和 GraphPad 的状态。
4. Aspex 面板工具与 Poetry 锁定依赖，或提供这些内容的已准备演示包。

公开源码和发布包不包含 HP 固件或 NAND。原厂 `firmware.sb`、`updater.sb` 本身
也不能代替已初始化 NAND。如果你取得了单独提供的私有评估环境，请使用它的
清单和配套输入；否则参照[原厂输入说明](../../../building.md#original-firmware-inputs)和
[Bootstrap 安装参考](../../../installation.md#1-build-and-install-the-bootstrap)。不要使用
来源不明的 NAND，也不要修改校验值跳过验证。

已准备的 Linux 环境推荐 Ubuntu 24.04 x86-64，包括 WSL2 中的 Ubuntu 24.04。
随附模型要求 glibc 2.38 或更新版本，以及演示包 README 中列出的系统运行库。
Windows 原生 Manager 用于连接原厂 USB 设备；模拟器版本在上述 Linux 环境中运行。

## 打开已准备好的环境

如果取得了单独提供的机主评估包，请完整解压 `Aspex-Demo`，进入该目录运行：

```sh
sh Start-Aspex.sh
```

启动脚本使用随附 Manager 与 `demo/session.json`，不需要另外安装 Python 或
ARM 编译器。请保留所有配套文件及许可证。这个私有环境包含独立提供的 HP 输入，
不是公开 GitHub 下载内容。

自行准备了配套环境时，可用 Linux Manager 打开实际配置文件：

```sh
./AspexManager --model /path/to/session.json
```

源码版本的等效命令为
`poetry run python -m aspex_manager --model /path/to/session.json`。

在浏览器界面点击 **Start emulator**，等待原厂计算器画面。点击 **Apps**，选中
**GraphPad**，再选择 **START**。[快速入门](../../../zh-CN/quickstart.md#绘图保存并返回计算器)
介绍绘图、保存和退出。应用不存在时通过 Files 安装；Files 尚不可用时，可用下方
保留的安装面板流程。打开画面本身不会完成安装。

### 进阶：直接启动面板

在已经执行 `poetry sync` 的 Aspex 源码目录中，填写实际模型与独立输入路径。
下列路径是你自己的本地文件，并非仓库附带文件：

```sh
poetry run python emulator/ui.py \
  --binary /path/to/qemu-system-arm \
  --candidate /path/to/aspex-runtime-rev19148.sb \
  --seed /path/to/stopped-aspex-nand.bin.gz \
  --out runs/first-tour --port 8765
```

若模型需要配套动态库，可增加 `--library-path /path/to/matching/libraries`。每次
选择一个新的 `--out` 目录；工具会先复制 seed，保留输入检查点。

打开终端打印的本地 URL。使用面板按钮或支持的键盘按键，按 **Apps**，选择
**GraphPad → START**。[快速入门](../../../zh-CN/quickstart.md#绘图保存并返回计算器)介绍绘图、保存和退出。

如果没有 GraphPad，seed 可能只含 Bootstrap。需要按下一节安装 Runtime 和
应用；打开面板本身不会完成安装。

## 安装 Runtime 或应用

Files 已安装且模型的 USB/IP 电脑连接已配置时，使用普通 [Files 流程](../../../zh-CN/files.md)：
将完整 `.axapp` 或 AXRT 复制到 `Inbox`，安全弹出，在计算器上检查并确认。
完整 App 携带独立 AXF、工作区、Note 与关联 Program，从原厂 Apps 启动。
USB 仍[按电脑系统分别验收](../../../zh-CN/compatibility.md#usb-电脑系统验收)。仅打开前面板网页
不会在电脑上创建挂载磁盘。

### 可选 Manager 与恢复流程

Files 或 Runtime 尚不可用时，使用保留的 Program 流程。在 Manager 中选择
AXF 或 AXRT 文件，先查看显示的名称、版本与兼容性要求。
点击 **Install selected package**，等待操作完成。Manager 使用原厂 USB 和
Program Catalog 流程，每次只保留一个有界 Program 载体。保留操作返回的状态，
不能仅凭生成了文件认定安装成功。

安装成功后，如果环境已停止，点击 **Start emulator**，再从计算器的 **Apps**
目录启动 GUI 应用。更新应用时选择相同应用 ID 的较新兼容版本；不需要重新构建
Runtime 或固件。开始安装前，先保存当前打开的文档。

命令行可以用 `--out` 指定一个尚不存在的目录，保存传输源码和执行回执：

```sh
poetry run python -m aspex_manager --model /path/to/session.json \
  install dist/apps/hello-world-1.0.1.axf --out build/operations/hello-install
```

AXRT 必须与模型配置中的 Runtime 及其构建回执一致。使用另一份 Runtime 构建时，
需要提供相应的配置与回执；不能用任意 AXRT 跳过身份检查。独立 AXF 安装继续
使用现有已验证 Runtime。

### 进阶：直接运行 Program 流导入器

已验证模型流程通过原厂 USB 接收普通 Program，读回源码，从原厂 Program
Catalog 运行，检查实际原生命令返回，并执行最终存储同步。大小包都使用单个有界
载体，每次只保留当前所需内容。

完整平台构建会生成 `installers/imports-graphpad.stream.json`，包含 Runtime 和
GraphPad。[安装参考](../../../installation.md#2-install-runtime-and-graphpad-through-ordinary-programs)
给出完整命令，包括匹配的 Bootstrap/Runtime 回执和固件检查。输入必须已停止，
输出目录必须新建。
该参考随后使用单独生成的安装流安装 Files，之后普通安装即可使用交换卷。

要另装一个独立应用，可从 AXF 生成安装流：

```sh
poetry run python apps/tools/make_installer.py /path/to/my-app.axf \
  --stream --name AXCHUNK --out prepared/my-app
```

把生成的 `.stream.json` 交给导入器的 `--imports`，并保留 `--execute-stream`。
不需要为这个应用重新构建 Runtime 或 Bootstrap。不要只上传全部同名分段，而
不按顺序执行它们。

成功时，导入报告记录安装流完成及最终同步。失败运行也可能保存 NAND 检查点
用于诊断，因此不能只看是否生成检查点。打开最新成功状态，从 **Apps** 启动应用。

## 管理 Runtime 和应用

先保存当前文档。在 **Manage an installation** 区域选择操作；管理应用时填写
其数字 app ID，然后点击 **Run management operation**，等待操作完成。
Manager 传输有界控制 Program，通过原厂系统执行，验证原生返回与系统保存，
再启动保留的环境。

例如，Hello World 的 app ID 是 7。以下命令在配置好的模型中禁用、重新启用它，
并分别保存回执：

```sh
poetry run python -m aspex_manager --model /path/to/session.json \
  manage app-disable --app-id 7 --out build/operations/hello-disable
poetry run python -m aspex_manager --model /path/to/session.json \
  manage app-enable --app-id 7 --out build/operations/hello-enable
```

`--out` 必须是新目录。成功结果记录 `executed: true` 和
`original_os_save_verified: true`。其他操作包括 `runtime-status`、
`runtime-disable`、`runtime-remove`、`runtime-rollback`、`app-remove`，数据与恢复
含义见[用户手册](../../../zh-CN/manual.md#runtime-更新与恢复)。

实体机模式的 **Prepare management Program** 仅生成本地源码；准备成功不代表
操作已经执行。

## 保留你的修改

GraphPad 的 **SAVE** 保存画布；原厂 **Shift → ON/C** 正常关机保存计算器其余
状态，两者作用不同。

使用 Manager 时，先在应用中保存并退出到 Home，再点击 **Power off**。等待
操作成功后才使用 **Close Manager**。模拟器停止前会执行原厂系统保存流程，
随后配置指向保留的会话状态。**Save OS state and restart** 会先保存，再从该
状态启动新的模拟器进程；这一流程已通过 GraphPad 图画和 Tally 独立工作区验证。

请保留完整环境目录，包括 `demo/session.json` 及其引用的会话目录。便携包保存后
仍保留相对路径，因此移动时要移动整个目录，不能只移动配置文件。复制备份时，
先停止模拟器。

### 进阶：保留直接面板会话

直接使用 `emulator/ui.py` 时：

1. 在应用中保存，退出并回到 Home。
2. 按原厂 **Shift → ON/C** 正常关机，等待原厂操作完成。
3. 在启动面板的终端按 **Ctrl+C**，保留整个会话目录。
4. 下次把该已停止会话的 `nand-working.bin` 作为 `--seed`，另选新的输出目录。

例如：

```sh
poetry run python emulator/ui.py \
  --binary /path/to/qemu-system-arm \
  --candidate /path/to/aspex-runtime-rev19148.sb \
  --seed runs/first-tour/nand-working.bin \
  --out runs/second-tour --port 8765
```

再次使用最初的 seed，会回到它原来的时间点，不会合并上一会话的修改。模型仍在
写入 NAND 时，不要复制或制作检查点。

为已停止会话创建压缩、经过验证的检查点：

```sh
poetry run python tools/model_checkpoint.py snapshot \
  --input runs/second-tour/nand-working.bin \
  --out checkpoints/my-drawing --label "GraphPad saved page"
poetry run python tools/model_checkpoint.py verify checkpoints/my-drawing
```

冷启动持久化测试会从保留状态启动新的模型进程，再检查应用和图画。这与同一
运行进程中关闭、重开 GraphPad 不同。

## 如何理解演示画面

仓库的截图和录像会标明模拟器来源，展示实际原厂系统操作。实体机验收单独
记录在[兼容性说明](../../../zh-CN/compatibility.md)中，包括尚未解决的物理更新、恢复和存储条件。
