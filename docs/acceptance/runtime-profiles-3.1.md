# Optional mixed Runtime: original-OS acceptance

The opt-in `arm-thumb-v5tej` Runtime completed an ordinary update and two C++
application launches in a fresh original-OS model process. Its bootstrap
allocation uses **32 pages instead of 41**. The default ARM build remains
unchanged; the mixed profile is experimental and has not passed physical-device
or final-candidate long-sequence acceptance. [Machine-readable record](runtime-profiles-3.1.json).

可选 `arm-thumb-v5tej` Runtime 已完成普通更新，并在新的原厂系统模型进程中连续运行
两次 C++ 应用。Bootstrap 分配从 **41 页降至 32 页**。默认 ARM 构建保持不变；混合
构建仍为实验选项，尚未完成实体机或最终候选长序列验收。

## Exact build / 精确构建

| Item / 项目 | Identity / 身份 |
|---|---|
| Tested Runtime version / 测试版本 | `0x30109`; development test identifier, not a release / 开发测试编号，非正式发行 |
| AXRT size / 文件大小 | 127,496 bytes |
| AXRT SHA-256 | `11700f0fadad3832fc42f01d5e2ccb98700c2dc40e1c36f3567e4f6993cca5ed` |
| Image + BSS / 映像与 BSS | 123,208 + 456 bytes |
| Bootstrap raw allocation / 原始分配请求 | 127,503 bytes; 32 × 4,096-byte pages |
| Previous ARM control / 原 ARM 对照 | `0x30106`, 164,416 bytes; SHA-256 `c0e42652ac0bdf694d1b03b01a473ed03fe4902ab8b833e4d2aaac1739d6b76f`; 41 pages |
| C++ application / C++ 应用 | 17,172-byte AXF; SHA-256 `1ef5c0cb614a5f0c394f2d3e2930b94ac582c1f620dffd4975551e2cc392f5dc`; 33,847-byte / 9-page load allocation |

The build keeps the AXRT entry, original-OS adapters and existing assembly in
ARM state. Portable C units use ARMv5TEJ Thumb instructions. ARM adapter C units
also disable sibling calls: otherwise an optimized tail `BX` may pass an upstream
Thumb return address directly into the original firmware. This policy preserves
a separately linked ARM return at those boundaries. It does not change the AXRT
wire format, the public ABI prefix or the application execution model.

AXRT 入口、原厂适配层和已有汇编保持 ARM 状态，可移植 C 单元使用 ARMv5TEJ Thumb。
ARM 适配层 C 单元还禁用尾调用优化，防止优化后的 `BX` 把上游 Thumb 返回地址直接
传入原厂函数。容器格式、公开 ABI 前缀及单应用执行方式均未变化。

The emitted-call review covered 13 ARM boundary C objects and 686 linked calls,
with no non-LR `BX` or external `R_ARM_JUMP24` tail transfer in those objects.
Instruction-level tests execute both the previous tail-call form and the linked
form at two nonzero relocation bases. The previous form supplies a Thumb LR;
the corrected form supplies an ARM LR. These are bounded compiler and execution
contracts; the original-OS observations below provide separate evidence.

## Ordinary update and cold execution / 普通更新与冷启动

Both phases ran the original Rev19148 ARM OS in EmuGII, with ordinary controls,
a Linux USB host and normal original save/OFF. No post-boot guest memory or
register writes were used. Dates are 2026-12-07 UTC / 2026-12-08 UTC+08:00.

| Phase / 阶段 | Observations / 实际观察 |
|---|---|
| Ordinary update / 普通更新 | 32 commands, 562 calls. Exact old and new Runtime images/relocations/BSS checked, ordinary USB copy and remount readback, original HID and normal OFF. No AXF runs in this phase. / 32 条命令、562 次调用；精确映像校验、USB 重挂读回、原厂 HID 及正常 OFF，本阶段未运行 AXF。 |
| Fresh cold process / 新进程冷启动 | 51 commands, 718 calls, two successful C++ entries/returns, three complete LCD states, 29 display requests, USB file readback, original HID and normal OFF. / 51 条命令、718 次调用、两次 C++ 成功启动返回、三幅完整 LCD、USB 读回及正常 OFF。 |
| Actual instruction states / 实际指令状态 | 582 ARM and 105 Thumb Runtime entries matched exact ELF function symbols and architectural return state. This count covers observed entries, not every compiled function. / 实际观察的入口与 ELF 及返回状态相符，不代表每个函数均已执行。 |
| Display and cleanup / 显示及清理 | Resource scope retired, AXF image freed, then the display ticket consumed before the original callback. Both launches have distinct nested original-function, ARM-adapter and Thumb-restore returns. / 作用域清理后释放映像，原厂回调前消费恢复票据，三层返回顺序均单独核验。 |
| LCD / 实际画面 | Three states each matched all 130,048 displayed scale-2 pixels against the actual 256 × 127 G0 image. Readiness and each capture were bound to the command's raw event interval. / 三幅画面逐像素匹配，并绑定各自命令的原始采样区间。 |
| File / 文件 | Existing 17 bytes read before any AXF/MSC activity; both application writes closed successfully; Linux remount readback matched `C++17: 1 2 5 7 9\n`. The identical rewrites do not prove a new generation survived another cold boot. / 启动应用前冷读原 17 字节，两次写入关闭及 Linux 重挂读回一致；相同内容重写不构成新一代冷启动持久性证明。 |

The original redraw function actually received ARM LR state, returned to the
ARM adapter, and that adapter then returned to the Thumb restore function. The
restoration ticket was already empty during both original callbacks. Neither
callback ran on an AXF stack or in an unloaded image. Application-scoped dynamic
allocations, explicit file close and local C++ owners were independently checked.
A successful display request itself is still not a hardware completion fence.

实际原厂重绘函数收到 ARM LR，返回 ARM 适配器后，再回到 Thumb 恢复函数。原厂回调
期间恢复票据已清空，回调未运行于 AXF 栈或已卸载映像；应用内存、显式文件关闭和
C++ 局部对象释放分别核验。显示请求返回成功仍不等于硬件刷新完成屏障。

### Memory observations / 内存观察

| Cold command / 冷启动命令 | Original allocation counter / 原厂计数 | Pool 0 not-locked pages / 未锁页 |
|---|---:|---:|
| Initial Shell / 初始 Shell | 170 | 33 |
| Before first launch / 首次启动前 | 171 | 33 |
| First application active / 首次运行中 | 178 | 22 |
| First return / 首次返回 | 183 | 32 |
| Second application active / 第二次运行中 | 190 | 21 |
| Second return / 第二次返回 | 183 | 32 |
| After USB / USB 后 | 184 | 32 |

The matched old/new idle observations show nine additional not-locked pages
(24 → 33), consistent with the smaller Runtime allocation. These values are
original-pool observations, not promised `malloc` capacity or a measure of every
system resource. The original allocation counter changes above remain visible;
balanced application ownership is not proof that all original-system allocations
are leak-free. No frame-rate or physical CPU-speed improvement is claimed.

原 ARM 与混合构建的闲置对照为 24 → 33 个未锁页，与 Runtime 少占九页相符。这不是
可供 `malloc` 使用的保证容量，也不是全部系统资源统计。原厂计数变化如表保留，应用
资源平衡不代表整个原厂系统无泄漏。本记录不宣称帧率或实体 CPU 性能提升。

## Audit revision / 审计器修订

The first cold audit rejected a duplicate owner: `file_app_entry` records carry
an annotation of their enclosing Runtime, which the general state checker
incorrectly treated as another Runtime invocation. The corrected independent
checker uses the actual `ax_boot_call` invocation and requires every annotation
to match its enclosing call's identity, interval and thread. It still rejects
two real owners. Six negative cases reject wrong entry/return states, missing
Thumb observations, duplicate or missing real owners, and altered annotations.

The original checker, failed audit log, frozen plan and all original observations
are retained. No Runtime, command, readiness condition, timeout or guest evidence
was changed. The full independent audit was rerun with the corrected owner
classification; this is an audit correction, not a replay or a repaired screenshot.

首次冷启动审计把应用入口中“所属 Runtime”的附加信息误判为第二个 Runtime 调用。
修订版以实际 `ax_boot_call` 为调用所有者，并核验附加信息的身份、区间和线程一致。
六项负例覆盖错误指令状态、缺失 Thumb 记录、重复／缺失真实所有者及篡改附加信息。
初版审计及失败日志均保留，Runtime、命令、就绪条件、超时和运行证据没有改变。

| Evidence / 证据 | SHA-256 |
|---|---|
| Update audit / 更新审计 | `014407199b28829af098d54900ae9c9326960a7a4fba61700aabc51ba2760a76` |
| Cold audit v2 / 冷启动审计 v2 | `1df44ce6312b7de960210d326a4023ee3d438ba14c23614e2ec75028076a2f83` |
| Cold raw NAND / 冷启动关闭 NAND | `b1308bf71e2c74d67a9f89b5d7dd36fa91555cdd6c64cc5393d2dbf814469e91` |
| Cold compressed NAND / 压缩 NAND | `5de34b7c8d428ff2ce5db27d90d9813d38b13d464603c6acb936875dfebf49d0` |

## Reproduction and limits / 重建及边界

From a complete source checkout with the pinned toolchain installed:

```sh
python integration/build_runtime.py \
  --out build/runtime-mixed --dist build/runtime-mixed/dist \
  --version 0x30109 --experimental-services --instruction-set arm-thumb-v5tej
python -m unittest tests.test_arm_mixed tests.test_runtime_mixed tests.test_runtime_boundaries -v
```

These commands build the candidate and run instruction-level contracts; they do
not perform original-OS acceptance. The maintained ARM CI lane also builds the
optional mixed profile and executes the interworking contracts. Release packaging
continues to select the default Runtime output.

This Runtime does **not** enable the separate experimental memory-admission
policy. The earlier 17-page C++ pressure failure, large CAS loading, complete
removal, full-disk/unplug recovery, physical Rev17818 support and the final
candidate's full long sequence remain separate gates. Combining build options
requires new acceptance of the combined artifact. The preliminary `0x30107`
update was not used as this cold seed and is not evidence for preserved original
LR state. See [C++ on the ARM control](cpp-30106.md) and the
[acceptance index](../acceptance.md).

这些命令只完成构建和指令级合同，不能替代原厂系统验收。发行包继续选择默认 Runtime。
本候选未启用独立的实验性内存准入策略；17 页 C++ 压力失败、大型 CAS、完整卸载、
满盘／拔线恢复、Rev17818 真机及最终长序列均需单独闭合。组合不同选项后需要重新
验收组合产物。早期 `0x30107` 更新不作为本次冷启动种子或原厂 LR 状态保全证据。
