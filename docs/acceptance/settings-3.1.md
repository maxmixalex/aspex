# Settings across cold start and update / 设置冷启动与更新验收

**Result: PASS for the exact model runs below, 2026-12-08 UTC+08:00.**
This covers Shell preferences, original-font display, USB readback and ordinary
Runtime update. It is not a final-candidate or physical-device certification.

**结果：以下精确原厂系统模型运行通过，中国时间 2026 年 12 月 8 日。** 范围包括 Shell
配置、原厂字体显示、USB 读回和普通 Runtime 更新，不代表最终候选或实体机认证。

## Observed sequence / 实际执行

| Run / 运行 | Observed operations / 操作 | Independent checks / 独立核对 |
|---|---|---|
| `settings-run` | Follow option; explicit English then Simplified Chinese; dual-volume status; long Unicode filename and preview; both capacity pages / 跟随选项、独立中英文、双卷状态、长 Unicode 文件名与预览、两页容量 | 50 commands, 710 calls, 10 G0/LCD pairs; one Linux USB readback; original save/OFF / 50 条命令、710 次调用、10 对 G0/LCD、一次 Linux USB 读回、正常保存关机 |
| `dynamic-stack-run2` | Fresh process from the first run's normal-OFF seed; ordinary AXRT update; two new-Runtime USB sessions / 从前一运行正常 OFF 种子新进程冷启动、普通 AXRT 更新、新 Runtime 下两次 USB | 54 commands, 876 calls, four G0/LCD pairs; three slot readbacks including the pre-update baseline; original HID and save/OFF / 54 条命令、876 次调用、四对 G0/LCD、含更新前基线的三次配置读回、原厂 HID 与正常 OFF |

The chosen slot stays generation 2, Simplified Chinese, dual-volume bars and
name order. Slot A is the retained generation-1 English record. Both are 32-byte
records whose actual Linux-file SHA-256 values match independently parsed
fields and CRCs. The earlier retention tar did not export these two files;
the separate actual-file hash checks provide their evidence.

生效槽始终为第 2 代，简体中文、双卷容量条、名称顺序；A 槽保留第 1 代英文配置。两槽
均为 32 字节，实际 Linux 文件 SHA-256 与独立解析字段及 CRC 匹配。既有保全 tar 未导出
这两份配置文件，它们的证据来自另外执行的实际文件哈希检查。

| Slot / 槽 | Generation / 代数 | SHA-256 |
|---|---:|---|
| `/System/Settings/shell.a` | 1 | `46d5d0165fb1632aa68daf03f5e89348e964e71c2f3febfc2d4151e9ad93d65f` |
| `/System/Settings/shell.b` | 2 | `c37e91ac09ae90ed10e2d569bbabbe97001412f7a15b147dd322817ffeaa526a` |

The cold Settings page, post-update Settings page and final post-USB Settings
page have identical packed G0 SHA-256
`c1fcf68ea2f759043ef700d4b1ddffa6cd9e3adb6818d924b30c36da26c9fdb9`.
This is a comparison of actual captured content; successful display requests
alone are not treated as LCD completion fences.

冷启动、更新后及最终 USB 后的实际设置页 G0 哈希相同，见上面的精确值。这比较的是实际
采集内容，没有把显示请求成功当作 LCD 已完成刷新的屏障。

## Input identities / 输入身份

| Input / 输入 | SHA-256 |
|---|---|
| Rev19148 system input / 原厂系统输入 | `e5861be16c69043bd1606926d4c331bb2c083221f77bf8bae96b83a4a9891f15` |
| Model executable / 模型程序 | `e5f85c1528b1110a0fbb04e19ac80c650c72a0edb58a4a132e05eef4bf27085d` |
| Initial Runtime `0x30102` | `9e378979d3a4ca69f55497ee4ca350897b63ee6b10601e40c4e54d2649e1541a` |
| Updated Runtime `0x30103` | `bb489afd6ba58772efb465d22ecf0c20de5016b39cc33cf8310df8e62a8b92fd` |
| First run independent audit / 第一组独立审计 | `d164c5ab80fb0ce978c9e0801e8c42a15c20f31b9db2f6187c1bc64336e65bab` |
| Cold/update independent audit / 冷启动更新独立审计 | `783d00f64e740eed8bee5e3320f007514839df2996921b5a6ad9e676bdd22ef3` |

Loaded Runtime image relocation and fresh BSS were checked against the exact
input in each process. The updated Runtime allocates its USB stack only during
USB ownership and retains it through BUSY stop results until callbacks and
the original controller state are detached. Both new-Runtime sessions exercise
that lifetime and complete ordinary host readback.

各进程核对实际加载映像的重定位、初始 BSS 和精确输入。新 Runtime 只在 USB 期间申请
USB 栈，停止返回 BUSY 时保留它，直到回调和原厂控制器状态解除绑定；两次新 Runtime
USB 会话均执行该生命周期并完成普通主机读回。

## Scope and limits / 范围与限制

The original allocation count changed from 170 to 182 after the first new
Runtime USB session and then stayed 182 after the next. Four heap snapshots,
the interpreted pool fields and the tracked allocation/free ledger are kept
in the private evidence. A balanced Runtime ledger does not prove that every
allocation inside the original OS is unchanged.

第一轮新 Runtime USB 后原厂分配计数从 170 变为 182，下一轮后仍为 182。私有证据保留
四次堆快照、已解释的池字段及跟踪到的申请／释放记录。Runtime 跟踪账目平衡不代表
原厂 OS 内部的每一笔分配都保持不变。

No original-language change, non-ASCII keyboard input, full historical-container
accounting, real battery/clock/CPU provider, arbitrary typed original-object
retention, 64 MiB exhaustion test, complete uninstall or physical deployment is
established by these runs. Newer Runtime exit changes have separate gates.

本记录不证明原厂语言切换、非 ASCII 键盘输入、历史容器完整分类、真实电池／时钟／CPU
提供程序、任意类型原厂对象保全、64 MiB 满盘、完整卸载或实体机部署；后续 Runtime
退出路径变更需要另外验收。

[Actual media and reproduction](../media/3.1-settings/README.md) ·
[Acceptance index / 验收索引](../acceptance.md)
