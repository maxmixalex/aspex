# Resident NAND metadata store / 驻留 NAND 元数据写入

## Scope / 范围

The Rev19148 image builder now replaces one four-byte call in the original
resident NAND-copy routine with the equivalent byte store and an ARMv5 Thumb
NOP. This removes a demonstrated lock-held instruction-page dependency. It does
not replace the original NAND mapper, alter its lock or error paths, or establish
that the historical 2.2.3 allocation-overlap issue is resolved.

Rev19148 构建器将原驻留 NAND 复制函数的一处四字节调用，替换为等价的字节写入和
ARMv5 Thumb NOP，消除已观测到的持锁取指缺页依赖。原 NAND 映射、锁、读写、擦除
及错误处理路径均保留。此项修正不等于 2.2.3 历史分配重叠问题已经解决。

## Evidence and controlled comparison / 证据与对照

With the frozen `a454a822…` SB and `5a077100…` Runtime, the Standard C workload
repeatedly stopped while writing its small private seek-test file. Four bounded
read-only snapshots established this dependency cycle:

```mermaid
flowchart LR
    M["Main thread"] -->|"waits for code page"| Q["Page 0xE9000"]
    Q -->|"served by"| P["Pager thread"]
    P -->|"waits for"| L["NAND mutex"]
    L -->|"owned by"| M
```

The saved main PC was `0xE9E28`, with return LR `0x26829`. The active pager
request and its saved call frames matched that page. The main thread owned
mutex `0x22050`; the pager waited indefinitely for it. Other thread run counters
continued changing. This was a particular blocked dependency cycle, not evidence
that every thread had stopped.

Two additional controls narrowed the necessary conditions. Rejecting the huge
allocation requests in the SDK size guard still reproduced the cycle. Keeping
the application loaded and invoking F1 again also reproduced it on the third
workload pass, after two actual PASS screens. Thus neither the original huge
allocation-failure path nor application exit/unload/reload was necessary for
these reproductions. The sampling intervals in those reports are **host wall
time**, not an independently measured guest clock.

低 RAM 只读记录将主线程、有效页请求、pager 栈和 mutex owner 连成完整等待环。
其他线程仍被调度。两个独立对照分别排除了“大请求必须进入原厂分配器”和“必须先退出
重载 AXF”这两个必要条件；它们并未确定所有分页行为或历史内存异常的根因。

The first controlled alternative changed only the specified resident call and
its SB LOAD checksum/CRC. HVMI, resources, Bootstrap, Runtime, application,
resource bytes and initial NAND remained the same. Its exact complete SB hash is
`1c443c567a275c36c4404c47ecaaf2bfc80b01b6ee61de03a9f52b70182c7c74`.
The maintained builder independently reproduced that same image from the pinned
original input and the frozen Bootstrap build.

| Controlled model result / 模型对照 | Outcome / 结果 |
|---|---|
| Original resident call; one application entry, Enter/F1/F1 | First two passes succeeded; third entered the recorded wait cycle |
| Inlined store; otherwise identical inputs | Four complete passes showed PASS, with private/public counters 1, 2, 3, 4 |
| Revised candidate after fourth pass | F6 returned to Shell; ESC exited; original normal OFF completed |
| Physical hardware | Not established by this comparison |

The first alternative run used the candidate's normal declared SB host LOAD at
startup, with the existing post-boot write guard intact. Its initial seed still
contained the older system images, so that comparison alone was not deployment
evidence. A subsequent original-updater run read all three complete old replicas
before writing, changed exactly 57 sectors of 2,048 bytes per replica in the
order `0x70`, `0x60`, `0x50`, then read all 3,184 sectors of each complete target.
All three hashes matched the candidate above. The independent wire auditor
confirmed zero data-drive writes, zero erase/format commands, zero unchanged
sectors written and an unchanged input seed.

An independent original-OS restart then used that updated NAND, without another
USB transfer or application/resource import. Four separate entries of the
retained Standard C AXF each completed the entry workload and one F1 repeat:
eight complete PASS screens, with private/public counters continuing from 4 to
5–12. Each F6 returned to the actual Shell with the same directory and selection;
ESC and the original normal OFF completed. All call breakpoints were removed
before the first application entry. These records establish this bounded model
deployment/restart path, not physical hardware acceptance or an exhaustive
multi-application pressure result.

首轮单变量实验后，又通过原厂更新器执行三副本升级：写入前完整核对旧副本，每份仅写
57 个 2,048 字节扇区，最后完整读回 3,184 个扇区，三份目标哈希一致。独立 wire 审核
确认没有写用户数据卷、擦除/格式化命令或重复写未变化扇区。随后从更新后的 NAND
独立启动，无须重传 AXF 或资源；四次启动 Standard C，每次再按 F1，共八遍实际 PASS，
私有/公共计数从 4 延续至 5–12。每次 F6 返回原目录和选择位置，最后 ESC、正常 OFF
均完成。这是有界模型验收，多个应用长序列和真实硬件仍有单独的验收范围。

| Closed record / 已闭合记录 | Exact result / 精确结果 |
|---|---|
| Original-updater independent audit | `PASS`; report SHA-256 `742d300516e861e32efa372731fb19344b4ef2feb787826c4d9aa8ff612b51aa` |
| Updated NAND supplied to the independent restart | `d5ec6cbe8318b796d21d175cdb61eec752d0776a8865d1dc1a3cede8afc35ae5` |
| Final actual PASS screen (both counters 12) | `c3736567e55ef86d39c7783919cf76b32d152ed881fc1c6788f8c4842ec385c2` |
| NAND after that run's normal OFF | `ff0e991002477a0f09f5eea91c9f72d80c72e7eef26fb5aaafd0754d1ab11aa0` |

The private checkpoint retains the original inputs, raw logs, complete reports,
screens and NANDs; these are not added to the source repository. The maintained
source and the public hashes above identify the tested transformation.

## Exact instruction contract / 精确指令契约

At the pinned `0x26824` call site, `r0` is the metadata buffer, `r1=0`, `r2=8`
and `r3` is the metadata word OR 2. The helper performs the byte store at
`r0+r1+r2`, preserves callee-saved registers and SP, and returns zero. Therefore
the required effect at this one call site is:

| Before / 原指令 | After / 替代指令 |
|---|---|
| `BL 0xE9E28` (`c3f000fb`) | `STRB r3, [r0, #8]`; `MOV r8, r8` (`0372c046`) |

This is **live-out equivalence**, not immediate full-state or exception
equivalence at `0x26828`. The original helper's temporary r0/r3/flags/LR values
are overwritten before their next use; the next indirect callback overwrites LR.
Its temporary eight bytes below SP are no longer live after the helper returns.
The revised path intentionally omits that temporary frame and the helper fetch.
`MOV r8,r8` is used instead of the later-architecture `BF00` NOP encoding.

The ARM contract test compares r0–r12, SP, LR, PC, CPSR, the complete synthetic
metadata buffer and live caller stack after the next callback. It covers all
256 metadata low bytes and all 16 initial NZCV combinations, with varied upper
bits and registers. The revised test machine has **no mapping at the helper's
address**, so an accidental remaining fetch fails. This test is not a NAND or
MMU implementation and does not claim exception-equivalent execution.

这里比较后续仍有效的寄存器、标志位和内存。原 helper 的临时返回值与 LR 在继续路径
中先被覆盖再使用，失活栈字节无需一致；取指异常行为本来就是要改变的部分。单元测试
故意不映射原 helper 地址，避免仅在“页面恰好存在”的条件下通过。

## Build and compatibility gates / 构建与兼容检查

The profile fingerprints the caller prefix, continuation and both startup/paged
copies of the unchanged helper. It recognizes only the exact original call or
the exact replacement. Resident bytes are resolved through one complete host
LOAD, with overlapping LOAD/FILL regions rejected. A virtual code address is
never treated as an offset into encrypted host bytes.

The builder updates the affected LOAD CRC and command checksum, retains every
LOAD destination/length and CALL/JUMP order, and reruns the complete SB integrity
gate. It independently limits the changed plaintext offsets and checks the
unmodified resources and descriptor table. This is an SB compatibility change;
an AXRT-only update cannot install it. The profile remains specific to the pinned
Rev19148 image and provides no Rev17818 address substitution.

构建器同时锁定调用前后指令及 helper 的两份原始字节指纹，只接受精确的原版/修正版。
驻留地址必须唯一落入完整 LOAD，禁止重叠或跨边界覆盖。变更后重新检查 SB 完整性、
LOAD CRC、命令校验、资源及描述表，不改变加载位置、尺寸或执行顺序。AXRT 更新不能
替代这项系统镜像更新，Rev17818 也不能复用这些地址。

Sources: [profile](../../firmware/profiles/rev19148.json),
[host LOAD resolver](../../firmware/host_load.py),
[builder](../../firmware/build_image.py),
[ARM contract test](../../tests/test_resident_nand_store.py),
[address-boundary tests](../../tests/test_host_load.py).
