# Core30125 archive lifecycle / 轻量 Core 归档完整生命周期

`archive30125-cold-run-r5` completed all 18 commands on 2026-12-09. The
independent, read-only audit is **PASS_WITH_SCOPE_LIMITS** for the exact original
Rev19148 OS model inputs below. Source capture, external USB readback, ordinary
F6 return, ownership cleanup, original HID, original SAVE and normal OFF all
completed. This receipt does not cover a later Core, the newer archive UI,
physical hardware, complete uninstall or a subsequent cold-data check.

本次 18 步运行及独立只读审计全部完成，范围是下列精确构建在模型中的原厂系统执行。
源文件采集、外部 USB 读回、普通 F6 返回、资源释放、原厂 HID、保存及正常 OFF 均通过。
本记录不覆盖后续 Core、新版归档界面、实体机、完整卸载或 OFF 后的另一次冷数据复查。

## Exact artifacts / 精确构建

| Item / 项目 | SHA-256 |
| --- | --- |
| Core `0x30125`, 60,055-byte allocation, 15 physical pages | `4d6dd8a42b8e09466cfadc9dcafea75b39234b8e2025312703f380e324433e39` |
| Archive v2 helper, 37,055-byte allocation, 10 pages | `37726d7541c3087daed1faabf6928727a8c57d231a07b8616acc7e05481d2e20` |
| Frozen observer manifest, 216 local and 1,247 external source files | `cfa2b84486d9afcd1e9c10a97f5ca7e3facba55a3b205b3153d773df43d4cc24` |
| Independent audit | `bf6f831478a8cb3ae20b5cbd2d353ed2911daab60f4cc26c81fd14ee8281d27a` |
| Complete private evidence and recovery package | `a5e4512028d315f618ed0bb478265b38c9633c91cf194f037f8ac3244f1692aa` |

The retained package is 42,081,983 bytes and contains 1,966 individually
verified members: complete journals, external USB copies, frozen sources,
independent audit and matcher tests, real LCD captures, exact build inputs and
the normal-OFF checkpoint. Original files, NAND, raw logs and private tools are
not committed to this public repository.

完整证据包含 1,966 个逐项核对成员，保留全部日志、外部 USB 副本、冻结源码、独立审计、
实际 LCD、构建输入及正常 OFF 检查点。原厂文件、NAND、原始日志及私有工具不进入公开仓库。

## Independently reconstructed observations / 独立重建结果

| Boundary / 边界 | Result / 结果 |
| --- | --- |
| Complete raw transport | 1,951,750 contiguous records; 111,909,438 uncompressed bytes; no post-boot guest memory/register mutation packets |
| Actual CPU and memory | 5,217 entry/return CPU boundaries; 5,325 exact memory reads |
| Source directory | 89 entries: 88 file contents and one explicitly excluded active container |
| Source contents | 278 actual reads including 88 EOF reads; 88 file closes and one directory close; 438,674 content bytes reconstructed from raw transport |
| Native archive and USB | 461 frames, 742,583 bytes, exact source-to-MSC equality |
| Loaded images | Core, maintenance and helper relocated images and fresh BSS match their builds |
| Release | Entire helper 37,055 B, maintenance 18,527 B and Core 60,055 B zeroed before observed original free returns; descriptors and scoped owners cleared |
| Quiet exit | Six quiet state words cleared; 20 CPU/CP15 snapshots and nine actual instruction steps checked; original 152-byte SCSI table restored |
| Original UI and shutdown | One correctly owned original redraw; original HID handshakes, SAVE and normal OFF complete |

The independent stream and USB payload share SHA-256
`3128005ab226acecac493036da9899b825cd51002dee62becaf88d64e470a8ac`.
The completed raw NAND is
`5247e2126aca38d85b213eed1ca2970562254d839ba637d439b464064cfdaf11`;
its lossless gzip is
`40967c9398e941ff8e55c782c5031f04a8ac8e018f18b75b84e10668007c3db4`.

Read buffers are captured after the real read return and one verified ARM
`SUBS r3,r0,#0` instruction, which does not store to memory. The audit records
this exact observation point. It does not call it a pre-caller return capture.
Void free/unload return registers are not interpreted as status results.
Two actual LCD captures are also consistent with their G0 pixels; the separate
visual review finds legible text without clipping or stale archive pixels in
Home, while retaining the need to replace diagnostic wording with shared UI.

读取缓冲区的实际采集时点是原厂 read 返回后的一条已验证、不会写内存的 ARM 指令之后；
审计保留这一精确边界。void 释放函数的返回寄存器不被误当作状态码。LCD 像素一致性及
独立视觉检查均通过基本绘制门槛，但旧助手的诊断文案仍需产品界面改进。

## Preserved limits and failed predecessors / 保留范围与失败前序

The archive remains `logical-tree`, with one unresolved LFN observation.
Raw-directory EOF and opened-handle-to-raw-slot binding remain unproved in this
receipt. It does not authorize conversion or deletion. Matching source paths,
contents and raw directory observations does not replace those contracts.
Quiet diagnostic fields missing from optional observations remain missing;
fault registers alone do not prove the historical abort's first cause.

The R3 observer failure and R4 shared-breakpoint collision remain failed runs.
R5 starts from the healthy staged seed and shares the already owned original
file-open boundary without replacing or retiring the Core observer's watch.
The helper lease binds its actual allocation generation, exact image, active
dispatch owner and Core lease; busy owners keep their observation boundaries.
No deadline or product assertion was weakened, and no earlier raw record was
rewritten to obtain this result.

归档仍为逻辑文件树，保留一项未解析 LFN；本回执没有证明原始目录 EOF 或文件句柄到
原始槽位的绑定，也不授权转换、删除。R3、R4 仍是失败运行。R5 从健康暂存种子重新开始，
共享 Core 已拥有的原厂 open 观察边界，未覆盖或提前删除该边界；没有降低断言、延长期限
或改写旧记录。完整卸载、纯原厂冷启动恢复与 Rev17818 实体机仍有各自的独立验收。
