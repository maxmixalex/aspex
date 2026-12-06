# 第一个原生图形应用

本教程从独立 C 源码开始，生成 AXF，安装到原厂操作系统，再从 Apps 启动。
它使用与 GraphPad 相同的 SDK 和构建器。完整维护示例见
[`apps/src/hello.c`](../../apps/src/hello.c)。

执行目标是受支持的 Rev 19148 模拟器。实体计算器仍需完成独立的
[硬件兼容性验收](compatibility.md)。

## 1. 准备开发环境

先按[构建指南](../building.md)安装 Linux 系统依赖、Poetry 2.x 和固定版本的
ARM GCC/newlib。在仓库根目录执行：

```sh
poetry sync
poetry run python toolchain/install.py --download
export PATH="$PWD/toolchain/sysroot/usr/bin:$PATH"
mkdir -p build/hello-project
```

如果下载的是 `aspex-platform-2.2.5.zip`，请完整解压后进入
`Aspex-2.2.5/SDK/`。把上面的 `poetry sync` 换成 `poetry sync --only main`；
步骤 1–4 的其他构建命令相同。这个独立 SDK 包含应用构建器、头文件和示例，
不包含 Manager、模拟器工具或完整仓库测试。SDK 内的 README 链接到本在线
教程，不需要本地 `docs/` 目录。

构建应用只需要 SDK、编译器和应用源码，不会链接 Bootstrap、Runtime 或 HP
固件。后续安装则需要一个已经准备好的兼容 Aspex 目标。

## 2. 编写程序

把以下内容保存为 `build/hello-project/main.c`。也可以直接执行
`cp apps/src/hello.c build/hello-project/main.c` 复制维护示例。

```c
#include "aspex_sdk.h"
#include "aspex_text.h"

/* This application is linked independently of Bootstrap and Runtime. */
int main(void) {
  const struct ax_api* api = aspex_api();
  void* surface = api->managed_surface(api->context);
  if (!surface)
    return 1;

  for (ax_i32 y = 0; y < 127; ++y)
    api->line(surface, 0, y, 255, y, 0);
  api->line(surface, 26, 34, 229, 34, 7);
  api->line(surface, 26, 88, 229, 88, 7);
  api->line(surface, 26, 34, 26, 88, 7);
  api->line(surface, 229, 34, 229, 88, 7);
  aspex_draw_text(api, surface, 95, 49, "HELLO WORLD", 7);
  aspex_draw_text(api, surface, 74, 66, "NATIVE C ON HP 39GII", 7);
  aspex_draw_text(api, surface, 80, 108, "F6 OR ON TO EXIT", 7);

  for (;;) {
    ax_u32 key = api->key_wait(100);
    if (key == AX_KEY_F6 || key == AX_KEY_ON_C)
      break;
  }
  return api->managed_redraw(api->context) == AX_OK ? 0 : 2;
}
```

`aspex_api()` 借用本次调用的服务表，`managed_surface` 借用原厂图形表面；不要
释放它，也不要在 `main` 返回后继续保存其指针。绘图使用公开像素和线段接口。
`aspex_text.h` 提供小型 A–Z、0–9 点阵字体，其他字符按空白占位，不代表完整
Unicode 字体或系统终端。

按键等待具有有限超时，内部事件和超时继续等待；F6 或 ON/C 退出。
`managed_redraw` 用于恢复原厂界面，因此这里在退出时调用，而不是每画一条线就
调用。SDK 执行 C 退出处理，Runtime 回收本次调用拥有的资源。示例返回 0 表示
正常结束，1 表示表面不可用，2 表示界面恢复失败。

## 3. 描述应用包

把下面内容保存为 `build/hello-project/manifest.json`：

```json
{
  "abi": 65540,
  "min_core": 65540,
  "apps": [
    {
      "artifact": "my-hello-1.0.0",
      "source": "main.c",
      "name": "MY_HELLO",
      "display_name": "My Hello",
      "description": "My first native graphical application.",
      "app_id": 1001,
      "app_version": 65536,
      "capabilities": 7970,
      "stack_bytes": 16384,
      "heap_bytes": 0,
      "entry_kind": "gui",
      "standard_c": true
    }
  ]
}
```

源码路径相对于 manifest。也可以把工程放在仓库外，不需要把应用加入平台主
manifest，更不需要链接到固件。

| 字段 | 意义 |
| --- | --- |
| `app_id: 1001` | 包更新及私有文件的稳定身份；分发自己的应用时选择未占用 ID |
| `app_version: 65536` | 即 `0x00010000`，本示例首版；更新必须增加 |
| `abi` / `min_core: 65540` | ABI 1.4，示例使用该兼容前缀，也可在之后的 1.5、1.6 服务表上运行 |
| `entry_kind: "gui"` | 建立原厂 Apps 条目，不要求 PPL 参数 |
| `standard_c: true` | 链接 SDK 的 main 适配器和实际 newlib 库 |
| `capabilities: 7970` | 标准 C 内存、文件和 realloc，加键盘、直接绘图和托管绘图 |
| `stack_bytes: 16384` | 本示例的栈分配，实际程序需按调用深度和库使用调整 |
| `heap_bytes: 0` | 不内置固定工作区，动态分配使用原厂堆 |

仓库随附 Hello World 的 ID 为 7。本教程特意使用独立 ID 和文件名，避免覆盖
该示例。显示名称只是元数据，不是唯一身份。可按[AXF 格式](../../runtime/FORMAT.md)
增加单色图标，也可以直接提供 `icon.png`，由[PNG 转换工具](../development/icons.md)
生成兼容的元数据，原有 `data_hex` 仍可用。

## 4. 独立构建并验证 AXF

```sh
poetry run python apps/build.py \
  --manifest build/hello-project/manifest.json \
  --out build/hello-objects --dist dist/hello
poetry run python runtime/tools/axf.py verify dist/hello/my-hello-1.0.0.axf
```

产物包括 `dist/hello/my-hello-1.0.0.axf`、完整的 `my-hello-1.0.0.axapp`、
`build/hello-objects/` 中的 ELF，以及记录
编译器、源码、库和包校验值的 `build-report.json`。核对 ID、名称、GUI 入口、ABI，
并确认报告中的 `core_link_inputs: []`。

打包器检查 ELF32 ARM EABI5、ARM926 属性、入口、内部重定位及准确尺寸。构建
成功还不等于应用已经在原厂系统中运行。

## 5. 传输一个完整 App

目标已有 Bootstrap ABI 1.2 和 Runtime 2.2 时，从 Apps 打开 **Aspex Files**，进入
USB 模式，把 `dist/hello/my-hello-1.0.0.axapp` 复制到 `Inbox`。安全弹出后，在 Files
中检查并确认安装；不需要预装对应 AXF。直接继续步骤 7，从原厂 Apps Catalog
选择 **My Hello**。按键和实际电脑系统验收范围见 [Files 指南](files.md)。

原厂 SEND 也能携带完整对象，在接收后的首次 START 时安装。已经检查的 CK 没有
App 文件导入菜单。需要自定义初始工作区、Note 或关联 Program 时，使用
[App 打包工具](native-app-distribution.md)。独立 AXF 也可直接复制并由 Files 安装。

### 可选兼容安装器

使用独立 SDK 时，请另行下载 Linux Manager，用其中的可执行文件打开一个
已配置好的模拟器会话：

```sh
/path/to/AspexManager/AspexManager --model /path/to/session.json
```

选择 `dist/hello/my-hello-1.0.0.axf`，检查元数据后点击
**Install selected package**。Manager 会逐段传输和执行 Program，验证原厂系统
保存，并启动保存后的计算器环境。随后直接在同一面板继续步骤 7。应用的启动
入口仍是原厂 Apps Catalog；Manager 负责安装。所需会话配置见
[模拟器指南](emulator.md#打开已准备好的环境)。

以下源码命令需要包含 `aspex_manager` 的完整仓库，仅准备安装文件，不进行传输：

```sh
poetry run python -m aspex_manager inspect dist/hello/my-hello-1.0.0.axf
poetry run python -m aspex_manager prepare dist/hello/my-hello-1.0.0.axf \
  --out prepared/hello --name AXSETUP
```

这会生成 `prepared/hello/AXSETUP.stream.json` 和共享 `AXSETUP` 导出名称的编号
源码。每一段执行完成后再用下一段替换，不能一次上传全部文件。Prepare 不会
传输或执行。实体机原生安装仍不可用；[Windows 指南](windows.md)区分已实现的
探测、对象备份和原生部署。

需要明确观察的模拟器流程时，也可以使用已有顺序载体格式：

```sh
poetry run python apps/tools/make_installer.py dist/hello/my-hello-1.0.0.axf \
  --stream --name AXCHUNK --out prepared/hello-stream
```

生成的 `prepared/hello-stream/my-hello-1.0.0.stream.json` 描述有界同名分段、源码
校验值和预期管理结果。不要在顺序执行前一次上传全部同名源码。

## 6. 进阶：通过源码观察器安装

如果 Files 或 Manager 已经安装应用，请跳过此步骤。此替代流程需要完整源码仓库。
先完成[模型准备和 Runtime 安装](../installation.md)。下面沿用该指南的
`build/platform/`、`build/emulator/` 输出，并要求停止状态中的 Bootstrap 和
Runtime 与回执匹配。`checkpoints/current/nand.bin.gz` 必须替换为自己的最新兼容
停止状态，它不是仓库文件。

```sh
poetry run python emulator/usb_import.py \
  --seed checkpoints/current/nand.bin.gz \
  --firmware build/platform/firmware/aspex-runtime-rev19148.sb \
  --build-dir build/platform/bootstrap \
  --runtime build/platform/runtime/aspex-runtime.axrt \
  --runtime-build build/platform/runtime-build \
  --binary build/emulator/qemu-system-arm \
  --binary-receipt build/emulator/build-receipt.json \
  --imports prepared/hello-stream/my-hello-1.0.0.stream.json \
  --execute-stream --usb-ui --out runs/hello-install
```

导入器使用原厂 USB 接收、源码验证和 Program Catalog，观察实际返回结果。报告
应记录安装流和最终同步成功，且没有错误。失败运行也可能保存诊断 NAND 检查点，
因此不能仅凭文件生成判断安装成功。

## 7. 启动、退出与重启检查

通过 Manager 安装时，使用窗口中已经运行的计算器面板。通过源码观察器安装时，
等导入器退出后，再用以下命令打开保存的状态：

```sh
poetry run python emulator/ui.py \
  --binary build/emulator/qemu-system-arm \
  --candidate build/platform/firmware/aspex-runtime-rev19148.sb \
  --seed runs/hello-install/nand-checkpoint.bin.gz \
  --out runs/hello-use --port 8765
```

打开打印的本地 URL，按 **Apps**，选中 **My Hello → START**，应看到带边框的
HELLO WORLD。按 **F6** 或 **ON/C** 退出，并确认原厂 Home 仍可使用。这些观察
共同构成运行验收，不能用 AXF 校验或主机测试替代。

在 Manager 中点击 **Power off**，再点 **Start emulator**，验证新进程能够
恢复已保存环境。直接使用面板时，先用原厂 **Shift → ON/C** 正常关机，然后
停止模型，从 `runs/hello-use/nand-working.bin` 启动新会话。
确认 Apps 条目仍能打开。Hello
本身不写个人文件；GraphPad 和标准 C 示例覆盖独立的文件持久化契约。

## 8. 更新应用

修改显示文字，保留 `app_id: 1001`，把 `app_version` 增加到 `65537`，并把
`artifact` 改为 `my-hello-1.0.1`。用新的输出目录重建，再走同一安装流程。
应用更新不需要重新构建固件。正常流程会拒绝同版本重复安装，不要修改包校验
来跳过版本管理。

文件模式、内存所有权、stdio 支持范围和生命周期详见[完整 C SDK](../../sdk/README.md)，
质量检查见[统一任务说明](../development/code-quality.md)。分发链接了标准 C 库的
应用时，保留相应 newlib 和 libgcc 许可声明。
