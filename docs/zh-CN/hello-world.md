# 第一个 Aspex 原生应用

应用独立链接为 ARM AXF，不链接 Bootstrap、Runtime 或 HP 固件。应用通过公开服务
访问显示、按键、内存与文件；`main` 返回或 C `exit` 结束后，Runtime 回收应用资源，
重新显示原 Shell 目录及选中项。完整示例是
[`apps/src/hello.c`](../../apps/src/hello.c)。

## 准备和编译

按 [SDK 入门](../../sdk/README.zh-CN.md)准备宿主与锁定的 Linux ARM GCC/newlib
工具链。源码仓库使用 `poetry sync`；独立 SDK 解压后的 `Aspex-<版本>/SDK/` 使用
`poetry sync --only main`。SDK 已包含本教程、应用构建所需的 Python 导入和全部
示例源码。完整平台构建及仓库门禁另见[构建说明](../building.md)。

```sh
poetry run python toolchain/install.py --download
export PATH="$PWD/toolchain/sysroot/usr/bin:$PATH"
poetry run python apps/build.py --out build/apps --dist dist/apps
poetry run python runtime/tools/axf.py verify dist/apps/hello-world-3.0.0.axf
```

默认产生 GraphPad、Standard C、Hello World、Tally、System Information 和 Bounded
Benchmark 六个普通 AXF。没有 `.axapp`、`.hpapp` 或 PPL 安装程序。构建报告记录
源码、编译器、链接库和产物哈希。

自己的项目可以复制 `apps/src/hello.c`，在独立 manifest 中填写相对源码路径、独立的
`app_id` 和 `app_version`。本示例声明 API/core 1.7 为最低要求，数值为 `65543`；
可选 1.8 服务另行查询。
`entry_kind: "gui"` 指定图形入口，`standard_c: true` 使用 SDK 的 main/newlib 适配。
图形入口不会增加原厂 Apps 条目。完整可直接复制的 manifest 及编译命令见
[英文教程](../development/hello-world.md#describe-the-axf)。

`aspex_api()` 和 `managed_surface` 返回借用对象，不要释放或在退出后保留。
`managed_redraw` 用于应用结束时恢复受管理界面，不是每次画线后的刷新调用。
3.1 开发示例完成画面后可调用 `aspex_display_present()`；旧 Runtime 返回不可用时
保留原有周期刷新，不调用界面恢复来代替显示请求。新服务返回不等于 LCD 已完成显示。
SDK 的字体是小型位图字体，不表示已有 Unicode 控制台。

## 复制和运行

在已部署兼容 Aspex 的目标上打开 **Aspex** 或按 **ALPHA + APPS**，通过
**DISK → USB TRANSFER** 把 AXF 复制到 `/Apps`，安全弹出后选择文件并按 **RUN**。
Hello World 按 F6 或 ON 返回 Shell。AXF 也可放在其他支持的 FAT 目录中运行。

相对文件名 `note.txt` 存在 `/Data/<八位大写十六进制应用 ID>/` 下。移动或重命名
AXF 不改变私有数据位置。共享文件使用 `ASPEX:/Documents/note.txt`，外部资源使用
`ASPEX:/Resources/`。应检查打开、读写和关闭错误。

继续阅读[文件服务](file-services.md)、[分发](native-app-distribution.md)和
[SDK 合同](../../sdk/README.md)。构建通过不等于原厂系统执行、冷启动持久性或实体机
原生支持已经验收；当前范围见[兼容性](compatibility.md)。
