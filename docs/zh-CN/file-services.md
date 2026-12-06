# 文件、工作区与 USB 交换卷

Runtime 2.2 的公开 SDK 扩展到 ABI 1.6。应用仍然独立构建为 AXF；原厂文件句柄、
FAT 挂载、USB 回调和安装事务由 Runtime 管理。实体机适用范围以
[兼容性说明](compatibility.md)为准，SDK 接口存在不等于完成了实体机验收。

## 选择数据的归属

| C 文件名 | 数据归属 | 原厂 SAVE | SEND / 导出 |
| --- | --- | --- | --- |
| `settings.dat` | 应用 ID | 所有工作区继续共享同一文件 | 不会自动打包 |
| `workspace:document.dat` | 当前选择的 App 对象 | 保存出一份独立工作区，此后各自修改 | 跟随该 App 的工作区数据 |
| `exchange:/Resources/book.txt` | 用户的交换卷 | 通过明确的路径共享 | 用 USB 文件传输复制或备份 |

没有前缀的文件名保留原来的应用私有存储语义。前两类名称是 UTF-8 文件名，不能
包含目录分隔符，名称本身也不能是 `.` 或 `..`；`settings.dat` 这样的普通名称可以
包含句点。交换卷使用以 `/` 开头的 UTF-8 路径，无法用这些
路径访问原厂系统文件、NAND 页面或 Runtime 内部的安装银行。

FAT 路径比较不区分大小写；工作区名称保持原有的字节精确比较。通过 PPL 调用
`ASPEX()` 时没有选中的 App 工作区，不能使用 `workspace:`。原厂 Apps Catalog
启动的应用会绑定用户实际选择的工作区。

## 标准 C 文件操作

使用 ABI 1.6 的应用在清单中请求 `abi: 65542`、`min_core: 65542`，并按需增加：

| 能力 | 数值 | 用途 |
| --- | ---: | --- |
| `AX_CAP_FILE_SEEK` | 16384 | 文件大小、随机访问、更新与追加 |
| `AX_CAP_PATH_FILES` | 32768 | 交换卷路径、目录、重命名与删除 |
| `AX_CAP_STORAGE_MANAGEMENT` | 65536 | 显式创建交换卷、进入 USB 模式、检查与安装包 |

标准 C SDK 原本需要的内存、文件、命名文件和 realloc 能力仍需保留，合计为
`6912`。ABI 1.3、1.4 与 1.5 已发布的 104、112、116 字节前缀保持不变。
ABI 1.3 的文件槽 0–255 保留原来的应用 ID 文件名；ABI 1.4 命名文件继续由同 ID
应用共享；ABI 1.5 文件仍归当前工作区所有。标准 C 入口仍以 ABI 1.4 前缀和原有
能力为最低要求。应用应按清单声明的 ABI 使用对应的 `AX_API_V1_3_BYTES`、
`AX_API_V1_4_BYTES`、`AX_API_V1_5_BYTES`
或 `AX_API_V1_6_BYTES` 检查服务表大小，并检查版本、能力与函数指针。使用新版
头文件重新构建旧 ABI 应用时，不能改用最新的 `sizeof(struct ax_api)`，否则会在
清单最低版本不变的情况下提高实际运行要求。可选的新服务应先单独检查其前缀和能力。

ABI 1.6 的 `file_seek`、`file_size`、`paths`、`storage` 分别追加在 116、120、124、
128 字节偏移，完整服务表为 132 字节；扩展表还需检查各自的 `size`。所有借用指针、
文件句柄、目录与分配都只属于当前同步调用。关闭操作即使报告错误也已消耗句柄或
C 描述符，不能再次关闭同一个值。Runtime 在卸载应用前清理剩余资源；应用主动关闭
才能在返回前向用户报告写入或持久化失败。

ABI 1.6 支持 `r`、`w`、`a`、`r+`、`w+`、`a+` 及对应的二进制模式。`fseek` 和
`ftell` 使用真实文件位置。定位到文件末尾之后不会立即分配空间；随后写入时，
中间的空隙补零。追加模式在每次写入时重新定位到当前文件末尾。

```c
#include <stdio.h>

int save_document(void) {
  FILE* file = fopen("workspace:document.txt", "w");
  if (!file)
    return 1;
  int failed = fputs("Hello from Aspex\n", file) == EOF;
  if (fclose(file) != 0)
    failed = 1;
  return failed;
}
```

将文件名改为 `exchange:/Resources/document.txt` 即可写入交换卷。父目录需要先
存在。交换卷支持 `mkdir`、`rename`、`remove` / `unlink` 和路径 `stat`，也支持
独占创建。原厂私有文件服务没有已验证的独占创建原语，因此不接受 `O_EXCL`。
跨存储范围的重命名会被拒绝，应改为检查结果的显式复制。

请检查写入的实际字节数和 `fclose` 返回值。`fflush` 将 newlib 缓冲区送到服务层；
关闭文件还会执行相应的持久化操作。工作区写入先形成草稿，成功关闭后才替换旧
数据。普通 FAT 写入不是文档级事务；需要事务语义的应用应使用临时文件、关闭、
校验及明确的替换恢复流程。重命名不承诺原子覆盖现有目标。

交换卷空间耗尽时，已经保存的部分仍以正的短写计数返回；下一次非空写入若无法
取得进展，会返回 `AX_E_NO_SPACE`，标准 C 层映射为 `ENOSPC`。补零过程中空间耗尽
也报告 `ENOSPC`；此前已写入的零可能扩展了文件，但不计入调用方数据的写入字节数，
失败操作也不会回滚这些零。内存分配失败仍为
`AX_E_RESOURCE` / `ENOMEM`，读写或持久化失败仍为 `AX_E_IO` / `EIO`。不要把
内存不足当作磁盘已满，也不要在未检查刷新和关闭结果时认定缓冲写入已经持久化。

直接调用服务返回负的 `AX_E_*` 状态；标准 C 适配器返回对应 C 函数的失败值并设置
`errno`：

| 服务状态 | C `errno` |
| --- | --- |
| `AX_E_ARGUMENT` | `EINVAL` |
| `AX_E_HANDLE` | `EBADF` |
| `AX_E_RESOURCE` | `ENOMEM` |
| `AX_E_UNAVAILABLE` | `ENOTSUP` |
| `AX_E_BUSY` | `EBUSY` |
| `AX_E_RANGE` | `EOVERFLOW` |
| `AX_E_NOT_FOUND` | `ENOENT` |
| `AX_E_EXISTS` | `EEXIST` |
| `AX_E_NOT_DIR` | `ENOTDIR` |
| `AX_E_READ_ONLY` | `EROFS` |
| `AX_E_NO_SPACE` | `ENOSPC` |
| `AX_E_IO`、`AX_E_DIRTY` 及其他服务错误 | `EIO` |

该映射以底层提供分类后的状态为前提。原厂私有文件的打开、读写错误没有已验证的
细分分类时仍为 `AX_E_IO`，不能把打开失败推断成 `ENOENT`。C 适配器还会报告自身
的参数、描述符和不支持操作错误，例如对旧服务表请求定位会得到 `ESPIPE`，跨存储
范围重命名会得到 `EXDEV`。

## 读取目录

```c
#include "aspex_sdk.h"

int count_resources(void) {
  struct aspex_directory* dir = aspex_opendir("exchange:/Resources");
  if (!dir)
    return -1;
  struct ax_directory_entry entry;
  int count = 0, result;
  while ((result = aspex_readdir(dir, &entry)) > 0)
    if (!(entry.info.attributes & AX_PATH_DIRECTORY))
      ++count;
  int closed = aspex_closedir(dir);
  return result < 0 || closed != 0 ? -1 : count;
}
```

`aspex_readdir` 的返回值 `1` 表示一项，`0` 表示结束，`-1` 表示错误并设置 `errno`。
直接调用 `api->paths->dir_read` 时，错误返回负的 `AX_E_*` 状态。目录项由调用方
提供存储。768 字节的名称缓冲区对应 FAT 的 255 个 UTF-16 单元格式上限，并不是
人为的资源数量限制。文件、目录和内存都归当前调用所有；Runtime 会在应用退出
时清理剩余资源，但应用仍应主动关闭资源，以便向用户报告失败。

## USB 模式中的访问归属

交换卷保存在原厂文件系统的 `ASPEXUSB.DAT` 中。电脑只看到该文件内的 512 字节
逻辑扇区，不会获得原厂数据卷、系统副本、恢复区或 NAND 映射元数据的直接访问权。

进入 USB 模式前必须关闭计算器端所有交换卷文件及目录。Runtime 卸载 FatFs、写入
脏状态并提交原厂存储缓存，然后交给电脑访问。此时计算器端的路径操作返回忙。
正常弹出会等待传输完成，提交干净状态，再交回计算器。

传输中断或拔线会留下恢复标记，计算器端禁止继续写入。重新进入 USB 模式，先复制
重要文件，再使用电脑的文件系统检查功能，最后正常弹出。Runtime 不会静默格式化
损坏的卷，也不会把“成功弹出”当成所有文件均无损的证明。

`api->storage->transfer(context)` 是带屏幕提示的同步调用。只有 USB 回调和硬件
状态完成清理后才会返回；Runtime 不能提前卸载。调用后继续绘图时，应重新获取
托管画面，因为该操作会恢复原厂显示状态。

## 计算器端安装

随平台提供的 **Aspex Files** 是普通独立 AXF 应用，使用同一套公开接口。它从原厂
Apps Catalog 启动，让用户选择 USB 传输、查看 Inbox，并在确认后安装 AXF 或更新
AXRT。进入 USB 模式本身不会自动执行复制进来的文件。

存储表原有的 24 字节前缀和 20 字节安装回执保持不变。新增的 `describe` 提供名称、
版本、已安装版本以及 ABI、Core、能力和 Bootstrap 要求；调用前检查表的 `size`
是否至少为 `AX_STORAGE_DESCRIPTION_BYTES`，并初始化输出结构的 `size`。
兼容性被拒绝时，返回的要求只是输入中的声明，不能证明其他内容已通过完整校验；
无法读取元数据时，界面显示文件名。

`install_progress` 需要 `AX_STORAGE_PROGRESS_BYTES`，按检查、复制、提交、目录
协调及成功完成报告阶段。总字节数为零表示该阶段没有字节进度。回调是同步借用的，
可以更新界面，但不能再次安装、改写源文件或切换卷的归属；返回后不保留回调指针。
旧 ABI 1.6 调用方继续使用原有的 `inspect` 和 `install`。

AXF 安装使用已有的校验器、代码银行和安装日志。文件按块复制到非活动暂存银行，
完整读回并提交后才发布新的暂存事务；应用共享文件和现有工作区继续保留。同版本
的包会逐字节比较，内容冲突或降级会被拒绝。

代码已经提交、但原厂目录协调失败时，安装仍报告错误。再次安装完全相同的文件会
重做目录协调，不改写已提交代码，也不增加安装日志的序号。修复不需要人为增加
版本或删除用户工作区。

Files 也支持完整的 `.axapp` 和原厂类型对象 `.hpapp`。前者携带原厂名称、工作区、
Note、关联 Program 和独立 AXF；后者仅有类型对象，名称来自 UTF-8 文件名。Files
中的确认安装会立即完成原本由首次 START 执行的安装事务；原厂 USB 接收仍在
START 时才安装代码。同 ID 的已有工作区保留接收方数据及附件，冲突对象不会被
覆盖。格式细节见[原厂 App 分发](native-app-distribution.md)。

AXRT 先复制到原有 Runtime 暂存文件，再由 Bootstrap ABI 1.2 的回调校验和提交。
当前调用继续使用已经加载的模块；下次调用才选择新 Runtime。Bootstrap 的首次
安装、升级和移除仍是独立的固件部署操作。该回调用有界缓冲区完整验证和复制 AXRT，
不为安装分配第二份 Runtime 执行镜像或 BSS；它保留当前调用实际加载的银行，连续
更新也不改变这份恢复依据。安装成功证明包完整并已提交，不保证下次运行时有足够
原厂堆空间；实际启动仍执行内存分配及备用银行回退检查。

Aspex Files 的初始创建选项分配 4 MiB。这个数字不表示 128 MiB 物理 NAND 都可供
用户使用。SDK 可以请求其他可表示的容量，原厂文件系统决定是否有足够空间。
状态中的容量和可用空间以 512 字节扇区为单位；`free_sectors` 等于
`AX_STORAGE_UNKNOWN_FREE` 时表示无法查询，不能把这个哨兵值显示成容量。
只要交换容器本身有效，即使计算器无法挂载其中的 FAT，也仍可通过 USB 导出给
电脑修复；打开容器不要求先成功挂载文件系统。
直接 AXF、AXRT 安装按块读取；AXF 预览不会分配完整可执行镜像及声明的栈。安装
校验仍使用已有加载器，因此需要镜像和栈的空间。原厂 `.axapp` / `.hpapp` 序列化
接口需要连续的原厂对象，大型容器会比单独 AXF 多占内存。分配失败返回错误并保留
源文件，不进入原厂分配失败时的系统恢复路径。

Files 自身也是需要 Runtime 的 AXF。Catalog 显示 `NO RT` 时，应先通过永久
Bootstrap 的恢复安装路径恢复兼容 AXRT，再用 Files 完成日常更新。完整操作见
[Aspex Files 用户指南](files.md)。

完整结构布局、错误语义和接口说明见 [English SDK reference](../development/file-services.md)。

## 可运行的标准 C 示例

`apps/src/standard_c.c` 的 1.1.1 版本复用现有排序、分配和文本读写示例，提供
`w+`、`r+`、`a+`、随机定位、越过文件末尾写入的零填充，以及共享文件和
`workspace:` 文件各自的持久化运行计数。按 **F1** 重做检查，按 **F6** 退出。
它还检查可表示的大额 `malloc` 和 `realloc` 申请失败后，旧缓冲区仍有效，
后续普通内存申请和文件操作可以继续执行。

Standard C 1.1.1 和 Files 1.0.2 使用修正后的 newlib 适配器，支持共享文件、
工作区文件和交换卷中的 `rb`、`w+b` 等二进制模式。适配器先移除 newlib 的
`O_BINARY` 标记，再校验并转换其他打开标记；未支持的标记仍会返回错误。
Standard C 还接受 FAT 目录返回的 `sdk.txt` ASCII 大小写变体，但文件内容和长度
仍必须完全匹配。

通过 USB 将平台包中的 `examples/sdk.txt`（源码中的 `apps/resources/sdk.txt`）
复制到交换卷的 `Inbox`，保持其 35 字节内容与 LF 换行不变。示例会用公开目录
接口找到该文件，再通过 `fopen("exchange:/Inbox/sdk.txt", "rb")`、`fseek` 和
`fread` 读取。这个外部资源只读；缺少文件时，其他检查仍可运行，资源行会提示
需要文件。各环境的实际运行结果以正式验收记录为准。
