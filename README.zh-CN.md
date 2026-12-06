# Aspex 3.0

**在 HP 39gII 原厂操作系统内运行的常驻 ARM 应用环境。**

[English](README.md) · [快速开始](docs/zh-CN/quickstart.md) ·
[Shell 手册](docs/zh-CN/manual.md) · [架构](docs/zh-CN/architecture.md) ·
[C SDK](docs/zh-CN/hello-world.md) · [兼容性](docs/zh-CN/compatibility.md)

原厂 Apps 列表中只有一个 **Aspex** 入口。打开它，或按 **ALPHA + APPS**，
即可进入 Runtime 内置的文件 Shell。选中普通 `.axf` 文件并按 **RUN**，
应用便执行原生 ARM 代码；退出后返回同一个 Shell 目录和选中项。
整个会话期间 Runtime 保持常驻。

应用、资源和文档都是 Aspex FAT 卷上的普通文件，可通过 USB 大容量存储传输，
也可直接在 Shell 中管理。应用私有数据按稳定的应用 ID 存放，重命名或移动
AXF 不会改变其数据目录。SDK 提供标准 C `main`、newlib、动态内存、图形、
按键和随机访问文件接口。

**3.0.0 当前是开发候选版本。** 已实现功能、主机测试和 ARM 合约测试，
与完整的原厂系统验收分开记录。[3.0 验收记录](docs/zh-CN/acceptance-3.0.0.md)
标明具体模型版本和未完成项目。本候选版本不宣称真机部署、Rev 17818 原生支持，
也不宣称已经完成 Windows/macOS USB 大容量存储验收。

## 组成

| 组件 | 职责 |
|---|---|
| 常驻 Bootstrap，ABI 1.4 | 原厂入口和快捷键、Runtime 选择、不可变恢复 Runtime、暂存启动诊断 |
| 独立 AXRT Runtime 3.0 | 常驻 Shell、AXF 校验与加载、应用资源作用域、FAT 和 USB 服务 |
| 普通 AXF 应用 | 独立链接的 ARM 程序、显示元数据和所需 API 声明 |
| FAT 卷 | `/Apps`、`/Data`、`/Resources`、`/Documents`、`/System/Updates` |
| C SDK，ABI 1.7 | newlib 标准 C、图形、按键、私有/公共文件及目录操作 |
| 模型与主机工具 | 可复现构建、只读检查、检查点和逐项验收 |

正常发行包包含 GraphPad、Hello World、Tally 和 Standard C 四个应用。
Shell 属于 Runtime；正常 3.0 分发不再生成独立 Files AXF、每应用原厂 App
封装或 Program 安装器。

## 使用

在已安装匹配 Bootstrap 的环境中：

1. 从原厂 Apps 打开 **Aspex**，或按 **ALPHA + APPS**。
2. 进入 **DISK → USB TRANSFER**，将 AXF 复制到 `/Apps`，资源复制到
   `/Resources`，然后在电脑端安全弹出 USB 卷。
3. 选中 AXF，按 **RUN** 或 ENTER。应用正常退出后返回常驻 Shell。

Shell 提供单选/多选、翻页、目录选择、复制、移动、重命名、删除、新建目录、
排序、文件详情和文本预览。**SHIFT** 或 **MORE** 切换三页软键菜单。
默认 FAT 容量为 32 MiB；DISK 菜单显示卷容量、原厂文件系统剩余空间并提供显式扩容。
请求扩容时保留现有文件，不会静默格式化已有卷。

Runtime 更新仍是独立 `.axrt` 文件。在 Shell 中选中并确认 **UPDATE**，
系统验证并提交非活动存储槽；退出并重新进入 Aspex 后使用新 Runtime。
首次安装 Bootstrap 属于特定固件版本的系统部署，参见[部署说明](docs/zh-CN/deployment.md)。
普通 Runtime 会话仍兼容 Bootstrap ABI 1.3 前缀；暂存启动诊断需要包内的 ABI 1.4。

## 构建与开发

使用 Python 3.12+、Poetry 2.x 和锁定的 Linux ARM GCC/newlib 工具链。
不带 `--stock` 的源码构建不需要 HP 固件：

```sh
poetry sync
poetry run python toolchain/install.py --download
export PATH="$PWD/toolchain/sysroot/usr/bin:$PATH"
poetry run python reproduce.py --out build/aspex-3.0
poetry run python tools/bundle_platform.py --build-dir build/aspex-3.0 --out dist/platform
```

流程先构建 Runtime，再把完全相同的 AXRT 字节嵌入 Bootstrap 作为恢复数据，
随后独立构建应用并运行加载器、Shell、资源所有权、FatFs 和 ARM newlib 合约测试。
正常包排除旧版测试样例、HP 固件、NAND 状态、工具链归档和模拟器二进制。
内附 SDK 可以独立构建四个应用，公开包包含校验和及许可声明。

[编写应用](docs/zh-CN/hello-world.md) · [文件 API](docs/zh-CN/file-services.md) ·
[应用示例](apps/README.md)

## 历史记录与许可

[2.x 验收记录](docs/acceptance.md)和[旧画面](docs/media/README.md)只对应当时的精确构建。
其中的 Catalog、Files 和完整 App 工作流属于旧架构，不能作为 3.0 的截图或验收结论。
模型、USB 主机和真机结果继续分别记录在[兼容性表](docs/zh-CN/compatibility.md)中。

Aspex 自有代码采用 [MIT 许可](LICENSE)。EmuGII/QEMU 修改继续遵守上游 GPL，
newlib、libgcc 和其他依赖的声明见 [THIRD-PARTY.md](THIRD-PARTY.md)。
公开包不包含 HP 固件。Aspex 是独立项目，与 HP 无隶属关系。
