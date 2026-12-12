# Aspex C 与可选 C++ SDK

应用是独立 ARM AXF，通过公开 `services/include/aspex.h` 使用 Aspex 服务，不需要链接
Bootstrap、Runtime 或原厂固件。目标为 ARM926EJ-S、小端 ARM EABI5、软浮点。
日常运行只需要复制 AXF；编译器仅在开发电脑使用。[English](README.md)

## 从一个可运行示例开始

可使用独立 `aspex-sdk-<version>.zip`、平台包中的 `SDK/` 目录或源码目录。
在解压后的 SDK 根目录，安装固定依赖并构建：

```sh
poetry sync --only main
poetry run python toolchain/install.py --download
export PATH="$PWD/toolchain/sysroot/usr/bin:$PATH"
poetry run python apps/build.py --out build/my-apps --dist dist/my-apps
poetry run python runtime/tools/axf.py verify dist/my-apps/hello-world-3.0.0.axf
```

需要 Python 3.12+、Poetry 和支持固定 Linux x86-64 工具链的宿主；锁定编译器要求
glibc 2.38+。完整源码中的测试任务另外需要开发依赖。正常清单构建六个普通 AXF，
不生成原厂 App 封装或 Program 安装器。输出目录与 build report 保存实际命令及输入摘要。
已有工具链可用 `--toolchain-prefix /path/to/arm-none-eabi-`，已有核验过的 C++ 输入
可用 `--cpp-dir /path/to/cpp-sysroot`；不必为每次 SDK 解压复制依赖。普通 C 不需要
安装可选 C++ 输入。包内数学图形 ARM checker 需要 `poetry sync` 的开发依赖及 Unicorn；
仅构建应用使用上面的 main 依赖即可。

通过 Shell 的 USB 模式把 AXF 复制到 `/Apps`，安全弹出，选中并运行；F6／ON 或程序
正常返回后回到同一个 Shell。Standard C 示例另需要复制 `apps/resources/sdk.txt`，
并用 `python apps/generate_resources.py --output build/resources/sdk-large.dat` 生成
大资源，两者放入 `/Resources`。大文件按块读取，不整体装进内存。

应用可以实现 `axf_app_entry`，或用 `standard_c: true` 编写 `int main(void)`。
从已知示例复制 manifest 和源文件，再设置新的稳定 `app_id`、版本及要求；同 ID
共享 `/Data/<八位十六进制ID>/`，移动或重命名 AXF 不改变数据身份。清单中源路径
相对于清单文件。`apps/build.py --manifest PATH` 单独构建应用，不重新编译 Runtime。

## 选择接口与库

| 任务 | 使用的接口／文档 |
|---|---|
| C 内存与文件 | newlib `malloc/free`、stdio、字符串／格式化；[英文完整契约](README.md) |
| C++17 | [同步 C++ 配置](cpp-profile.md)，显式 opt-in；普通 C 不依赖 C++ 输入 |
| 可选服务 | [查询与生命周期](native-services.md)，服务查询存在不等于提供程序可用 |
| 原厂字体／UTF-8 | [文字服务](native-services.md#text-and-language)，或独立 `unicode` 编解码库 |
| 软件绘图、数学布局 | [可选库](optional-libraries.md)：`softgfx`、`mathui`；只链接应用所选库 |
| 自然数学编辑、未完成草稿、精确原文复用 | [数学公共契约](natural-math.md)、[独立示例与验证](examples/natural-math/README.md)；不含 CAS 引擎 |
| 有界大数据 | [显式分页](paged-memory.md#中文用法与边界)，通过字节偏移与短期 page view 访问 |
| 显式装入并卸载代码阶段 | [同步覆盖模块](overlays.md)，缺少 ID8 时返回不可用 |
| 规划大应用的数据缓存、代码阶段与同时驻留预算 | [大应用实践](large-applications.md)，含独立 SDK 构建与检查命令 |
| C 数值工作线程、独立 errno 与作业内存恢复 | [显式 newlib 工作线程配置](newlib-workers.md)、[完整示例](examples/c-workers/README.md)，需 ID6 v2 |
| 读取原厂变量、列表与矩阵 | [复制读取契约](../docs/development/original-objects.md)，可选实验 ID9 |
| 实验性地在退出后把短文本交给原厂 Home 空输入框 | [可选配对构建契约](../docs/development/original-home-input.md)、[独立示例](examples/home-input/README.md)，需用户自行确认或存储 |
| 原厂计算任务 | [任务生命周期](../docs/development/original-threads.md)，可选实验 ID6 |
| 计算任务间的队列、信号与周期通知 | [可选同步库](synchronization.md)、[后台任务示例](examples/sync-progress/README.md) |
| C++ 类型化队列与原厂计算任务 | [C++ 后台任务示例](examples/cpp-sync/README.md)，显式 join 并保留未清理的所有权 |
| 只读硬件观测 | [硬件契约](../services/HARDWARE.md)、[独立例程](examples/hardware/README.md)，可选实验 ID7 |
| 正确解读计时与绘图测量 | [Benchmark 计数器与 ARM 指令证据](../docs/development/performance-evidence-3.1.md#中文) |
| 查询能力与测试 | [默认诊断源](../apps/diagnostics/)、[Memory Benchmark](examples/memory-benchmark/README.md) |

无前缀 UTF-8 文件名是应用私有目录中的单个文件名，不接受目录分隔符或越界路径。
`ASPEX:/Documents/example.txt`、`aspex:/Documents/example.txt` 与绝对 FAT 路径
`/Documents/example.txt` 访问共享文件。运行期间保持设备侧卷所有权，不能与 USB 主机
同时操作。检查写入、关闭与清理错误；`fflush` 只排空 C 缓冲，不能单独承诺介质提交。
未安装输出回调时 `stdout/stderr` 不会自动显示到 LCD；按键使用公开 key API。

## 可选服务与图形

ABI1.8 在旧表之后追加查询字段。启动检查仍按应用自己声明的旧前缀与能力要求，
不要把旧应用的检查改成最新 `sizeof(struct ax_api)`。用 `aspex_query_service()`
先确认查询字段存在，再核对服务版本、表大小、标志与函数指针；处理不可用和其他错误。

| 服务 ID | 当前职责 |
|---|---|
| 1 | 原厂字体度量、单行 UTF-8 测量／绘制、原厂语言标签 |
| 2 | 已验证几何的 Gray8／Mono1 批量复制到管理表面 |
| 3 | 当前调用作用域所有的排他临时文件，供分页库使用 |
| 4 | 只读 Aspex／原厂存储信息，不授予磁盘管理权限 |
| 5 | 请求原厂显示服务传输当前表面，保留借用及活动刷新间隔 |

文字、批量图形和显示请求提供程序在默认 Runtime 中关闭，显式开发构建才能启用。
它们限同步前台调用，父作用域被子调用挂起时不能绘图。服务表、context、表面和文件
句柄不能在应用返回后保留。此环境没有独立进程地址空间，原生指针仍由应用负责。

字体复用原厂已有字形，SDK 不带原厂字库。单次文字最多 255 个标量／1,020 UTF-8
字节；无效编码、NUL 和控制字符被拒绝，换行与段落由应用布局。宽度和省略按像素与
UTF-8 边界处理；缺字按所选策略报错或显示 `?`。这不是中文输入法、复杂文字整形、
双向排版或组合字符编辑；合法 Unicode 也不保证原厂有对应字形。

当前管理区域为 256×127。Gray8 会量化到原厂逻辑灰阶，不能宣称 256 个物理灰阶。
应用合成完成后可调用 `aspex_display_present(api)`；不可用时保留原有周期刷新，其他
错误走正常清理。成功只表示请求返回，不是 DMA／LCD 完成屏障。旧 `redraw`／
`managed_redraw` 用于恢复原厂界面，不能作为绘制提交或缺失服务的替代。

## C++ 与内存边界

```sh
poetry run python toolchain/install_cpp.py --download
poetry run python apps/build.py --manifest sdk/examples/cpp-hello/manifest.json \
  --out build/cpp-hello --dist dist/cpp-hello
```

manifest 需同时选择 `standard_c: true` 和 `cxx_profile: "cpp17-sync-v1"`。普通作用域
退出支持自动对象 RAII；`new (std::nothrow)` 失败返回空指针，可显式返回并清理。
普通 `new` 失败以状态125终止应用，没有异常展开或析构保证；库 `abort` 路径为134。
异常、RTTI、TLS、线程及线程安全静态初始化不可用，相关不支持依赖会被构建审计拒绝。

`"sdk_libraries": ["paged"]` 选择显式分页库。store 的 logical bytes、库块与 cache
bytes 是不同数值；底层文件、Runtime、程序映像和栈还有额外开销。page view 在 unpin
后失效，缓存已全 pin 时返回 busy。它不修改 `malloc/new`、MMU、原厂 pager 或线程，
不是透明 swap／mmap。销毁会丢弃临时数据，检查失败后的非空 owner 并按契约重试清理。

## 分发与验收

保持稳定 ID，发布不同字节时提高应用版本，并随包保留 MIT 及实际链接的 newlib／GCC
许可。SDK 的 `mathui` 提供布局，不是 CAS 引擎，也不是原厂数学对象接口。当前应用
另有显式开启的原厂计算任务 ID6 和原厂对象纯复制读取 ID9；它们有独立生命周期限制，
不提供 worker 的 C 库／UI、原厂对象写回或表达式求值。ID7 可读取配置时钟、计时器与
原始 RTC 计数，不定义日历纪元；CPU 调频、电压控制与电量测量接口仍不可用。
服务查询成功与具体工作负载的原厂验收是不同证据。

完整源码的独立 C++ 门禁是 `poetry run python tools/check_cpp_profile.py --out NEW_DIR`。
它包括实际 ARM AXF 合约与解压 SDK 构建。宿主／ARM 夹具、原厂 OS 模型和实体机各有
独立证据；一个服务定义、成功编译或原始计时值不能替代实际执行和硬件验收。

已完成的精确原厂模型记录分别见 [数学／Unicode／批量图形示例](../docs/media/3.1-sdk/README.md)、
[显式分页工作负载](../docs/media/3.1-diagnostics/README.md#memory-benchmark)、
[分页清理后的冷启动](../docs/acceptance/paged-memory-cold-3.1.md)、
[128 KiB CSV／代码覆盖模块与修正后的自然数学界面](../docs/development/sdk-original-model-3.1.md) 和
[Runtime 0x30106 的 9 页 C++ 示例](../docs/acceptance/cpp-30106.md)。这些记录不代表
实体机通过、17 页压力故障已修复或较大 CAS 已执行，也不将实验混合 Runtime／guard
候选纳入本 SDK 契约或称为完整 3.1 发行。
