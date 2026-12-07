# 104 ordinary AXF returns on Runtime 3.1

`long-sequence-run3` completed 26 rounds of Hello, GraphPad, Tally and Standard C
in the Rev19148 original-OS model, with **104 application returns, 52 Standard C
workloads, three ordinary USB readbacks and normal OFF**. The independent audit
and the separate temporal/pixel supplement both passed. This is acceptance of
the exact `0x00030103` Runtime below; newer Runtime changes need their own checks.

![Four real application screens](../media/3.1-long-sequence/overview.png)

The [selected media](../media/3.1-long-sequence/README.md) retain seven application
screens and one separately identified Shell screenshot. They are selected
states with fixed display holds, not a recording of elapsed execution time.

## Exact identity

| Input or record | Identity |
| --- | --- |
| Runtime | `0x00030103`, SHA-256 `bb489afd6ba58772efb465d22ecf0c20de5016b39cc33cf8310df8e62a8b92fd` |
| Frozen model/controller source | `c8fc6141b958df9b23665cf1dea8e90ad0059f83` |
| Original-OS model binary | SHA-256 `e5f85c1528b1110a0fbb04e19ac80c650c72a0edb58a4a132e05eef4bf27085d` |
| Initial raw NAND | SHA-256 `0db062877d549e7b9cd0f1ebc6730be279b5214ddf5d3923b0de8fef8b3a265d` |
| Final raw NAND | SHA-256 `4307f59560093244951f705ae6594e3e4fc579b53c82f2342591f7e12af47793` |
| Original independent audit | SHA-256 `dc6c45cde0ac377adad7dc4b2f21e16760adc4cbab2188fb73ec6477e519dacf` |
| Supplemental audit | SHA-256 `7cc5f8cd164f0ab9f5eabe896bb06d9661396500f9aa36f8dc972fc23f53e44b` |

The final checkpoint was created at **2026-12-07 17:54:53 UTC**, or
**2026-12-08 01:54:53 UTC+8**. The complete source, firmware, seed, four AXF and
media identities are in [sources.json](../media/3.1-long-sequence/sources.json).
Firmware, NAND, original font data and raw journals remain in the private
evidence package; they are not distributed with these images.

## What was checked

| Evidence | Observed result |
| --- | --- |
| Ordinary input sequence | 1,196 commands; 37,152 observed calls; 1,033 completed physical key/click actions |
| Applications | Hello → GraphPad → Tally → Standard C, repeated 26 times; all 104 loads, entries, cleanups and unloads returned successfully |
| Loaded inputs | Every AXF matched the planned directory and hash; each relocated image, zero BSS and entry PC was independently checked using the frozen parser |
| Actual display | 182 distinct ready presentations: Hello 26, GraphPad 52, Tally 52, Standard C 52; each matched current G0 and actual LCD |
| Standard C | Private and public counters advanced from 12 to 64; all 52 drawn counter values 13…64 and all seven PASS-label regions were independently checked |
| Allocation ownership | 12,988 successful raw allocation/release pairs and 2,378 scoped pairs; both tracked ledgers were empty after final Shell exit |
| Heap samples | 106 captures: one before the sequence, one after each application return and one after final USB; pool 0 had 24 unlocked pages in every sample |
| Shutdown | Original HID handshake restored; ordinary OFF/save and original flush returns completed; process exited 0 |

Standard C ran twice per launch, so 52 workloads do not mean 52 separate
Standard C launches. Its OOM recovery labels were checked on the real model;
the allocator journal records the deliberate oversized allocation refusals.
This does not stand in for unexecuted fault branches or the larger CAS app.

USB readbacks used the ordinary original-OS mass-storage path with no new copy
payloads. Each Linux host readback checked exact retained files and the complete
expected archive inventory, including GraphPad's two saved pages, Tally's
private/public value, and Standard C's private/public sequence files.

| USB batch | Applications already returned | Standard C counter | Tally value | Completed SCSI commands |
| --- | ---: | ---: | ---: | ---: |
| Command 461 | 40 | 32 | 10 | 186 |
| Command 914 | 80 | 52 | 20 | 186 |
| Command 1188 | 104 | 64 | 26 | 186 |

Each dynamic USB stack lifecycle had one `BUSY` stop followed by a successful
stop. Its owner and guards remained valid while busy; original callbacks were
restored before stack and DMA ownership were released. The stack request was
16,407 bytes. This is not a measured total physical USB peak.

## Independent temporal and pixel supplement

The supplement rescanned all **8,455,004 raw RSP records**. It bound each heap
and graphics capture to the frozen harness's exact contiguous query grammar,
the planned operation order and its completed-call interval. Every graphics
capture also had to remain in the correct application invocation, after its
own unique ID5 request, across the declared ordinary key wait, and between
physical input edges. Later identical memory could not satisfy an earlier
frame. All **130,048 scaled RGB pixels per frame** were compared, covering all
four pixels of each 2×2 logical pixel.

The original journal did not attach `wire_seq` to `command_start`. These command
intervals are reconstructed from the frozen query grammar and call/key fences;
the supplement does not invent additional historical timestamps. It binds six
observer helpers to the original plan and 228 frozen Python files to their Git
objects. Four negative checks rejected a later identical Hello frame, a later
heap sample, a duplicate used to fill a missing capture, and a changed non-top-left
scaled pixel. Original audit and observer files remain unchanged.

## Limits and retained failures

The original allocation counter was **170 initially and 183 finally**. Its
changes are preserved. Stable unlocked-page counts and complete tracked
ownership do not establish whole-original-OS leak freedom, active application
peak memory, or a universal capacity guarantee.

The 1,239 ID5 calls include Shell presentations; only the 182 specified AXF
frames have the complete G0/LCD comparison above. The separately published
post-USB Shell screenshot has a verified command-journal identity and observed
selection, without a separate G0 comparison for that frame. ID5 success remains
a submitted original refresh request, not a hardware completion fence.

`long-sequence-run` remains a failure caused by host storage exhaustion.
`long-sequence-run2` remains a failure: its GraphPad readiness assertion expected
key-wait argument `100`, while the existing application uses `30000`. Run 3
corrected that expected argument in a new plan; the old failure and original
wait bound were retained. No failed attempt was relabeled as success.

This run does not accept newer `0x00030104` Runtime display/unload changes,
physical Rev17818 hardware, cold persistence from its final checkpoint, typed
original-user-data retention, full uninstall, or large Eigenmath execution.
The large CAS companion has separate clean allocation-refusal evidence; it did
not run in this sequence. The optional MIT math/graphics example also has
[separate acceptance media](../media/3.1-sdk/README.md).

## 中文说明

本页对应精确 `bb489… / 0x30103` Runtime 的原厂 OS 模型实测：四个 AXF
依次循环 26 轮，共 104 次正常返回；Standard C 每次启动执行两次工作负载，
52 个画面中的私有与公共计数逐一核验为 13 至 64。三批普通 USB 读回分别发生在
第 40、80、104 次返回后，随后恢复原厂 HID 并正常 OFF。

补充审计将 106 次堆读取、182 次 G0 读取按原始查询顺序与调用/按键边界逐一绑定，
每帧全部 2×2 放大像素匹配。106 次退出后采样均有 24 个 pool-0 未锁页，但原厂
分配计数从 170 变为 183；不据此宣称整个原厂系统无泄漏或运行峰值已证明。
媒体采用固定停留采样，不表示实时帧率。原失败记录保留，更新的 Runtime、实机、
完整卸载和大型 CAS 运行仍需各自验收。
