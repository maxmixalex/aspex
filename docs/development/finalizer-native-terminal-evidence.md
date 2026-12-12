# Native two-stage removal on the original firmware model

The Rev 19148 native finalizer has completed resource removal and terminal
control cleanup on separate copies of an actual stopped model NAND. The normal
flow and a cold continuation after the first control unlink both passed the
independent native wire verifier and the complete v2 restoration receipt gate.
This evidence concerns the pinned original ARM firmware model. It is not a
physical-device acceptance report.

原厂 Rev 19148 ARM 模型中的资源清理、两份控制文件的终态删除，以及首份控制文件
删除后的冷启动续接均已实际执行。完整代码、准入包、备份、原始文件清单、实际内存
读回和双阶段安装链均由独立验证器核对；本记录不把模型验证表述为实体设备验收。

## Bound inputs and actual native execution

The source was an ordinary Catalog removal followed by original SAVE/OFF.
Independent two-pass content capture and a complete native chain census bound
89 files, 242 raw directory slots and 2,163 allocation links. The manifest
contains 12 generated resources and 77 retained files. Every SFN, LFN slot,
opened-handle token, complete chain and content digest remains in the plan.
Opaque existing long-name bytes are preserved; the narrowly validated SFN alias
is used only for read-only access. The finalizer does not normalize their names.

| Bound item | SHA-256 |
| --- | --- |
| Admitted stopped source NAND | `d9ae14a821acda1fdf14c998098993d517c301c8b3827000092e968c4bff6acc` |
| Independently reopened external backup receipt | `b99fae51e90cd8fc6cfc9ca5095f59cf1b464b60ac4f2cefa61add5099f17a35` |
| Native AXRT executable artifact | `83b0449d0aaa6b91d992d2034ca3d84d513163141d67a51f98cdb541f34a490a` |
| Pinned model binary | `e5f85c1528b1110a0fbb04e19ac80c650c72a0edb58a4a132e05eef4bf27085d` |
| Exact original SB restoration target | `1eed3bed373d8721d7ba79aa9d217a18fe40e475dff5395ccf532e0d15b26cc5` |

`build_transaction_core --native-finalizer --native-members 89` records the
complete manifest capacity in the actual compilation and build receipt. The
native parser and outer-image builder reject a larger manifest; the generic
protocol limit remains 256. The native variant does not force-link the unused
abstract owner and RAM capsule-channel adapters. The generic builds retain
those interfaces.

The linked image is 66,312 bytes with 65,968 bytes of BSS, including the private
16 KiB stack and guards. The first-stage package is 118,224 bytes. The complete
resident allocation is 250,504 bytes; the continuation adds exactly 1,024 bytes.
Both allocations, including the original allocation-header allowance and page
rounding, require 62 pages. Actual original pool observations showed 69 unlocked
pages before allocation and seven afterward. The loader checks this reserve
before and after allocation. It never lowers the original five-page reserve;
two additional pages remain for original filesystem/cache work.

The native entry acquires the original boot-work, producer, worker and
filesystem ownership checks before any journal operation. The original power
FIQ/PMI path remains live. DPC continuity, IRQ routing, pending-event admission,
cache ownership, exact file identities and native call ownership remain checked
throughout the operation. An error retains uncertain ownership and parks; it
does not enter the original object manager or reinterpret absence as success.

## Normal two-stage result

Stage one used the real original unlink and sync APIs to remove the 12 resources.
`ASPEXUSB.DAT` was first, so subsequent complete inventory checks did not reread
its 32 MiB payload. The first unlink still required all five pre-unlink content
proofs. Each action retained the full before/after inventory and complete
released-chain checks.

The actual native stage-seven report contained generation 32 of the mirrored
`TERMINAL_SEALED` journal. Both control files remained present; removed and freed
control counts were zero. The observer copied the native 1,024-byte control
proof outside NAND, fsynced it and its directory, reopened identical bytes, and
closed the model without SAVE. The proof includes the actual sealed records,
raw control slots, tokens, complete control chains and content hashes.

Stage two embedded those exact bytes into a new immutable continuation package.
The executable, READY record, all original segments, initial source and earlier
installed-image binding were identical. Cold native entry reacquired its owners,
proved the controls and full retained inventory, deleted and synchronized each
control, and proved both names absent and both original clusters FREE. The
actual stage-nine report retained healthy filesystem, producer and worker
owners, zero unknown owners, and intact stack guards. The model closed with
exit status zero and without SAVE.

| Actual result | SHA-256 |
| --- | --- |
| External pre-unlink control proof | `120b20c3e949df6f61b5d34a3b189cd3773b2150b868c7ca6228eeeabe99d4ea` |
| Sealed record | `87dcb277468638410a2560f4f36866a2fc12ac4e8c9c0395239744e74eb52b3b` |
| Retained terminal inventory | `05aaba3451d495dc95389916b48061cb66b5e5b8af1d732d2bc0776deed21d0d` |
| Stopped normal terminal NAND | `3020cd9b11d9b62731a1398109b02a0aba6702f0e3c2cecc683195794e9d852f` |
| Complete normal v2 restoration receipt | `084656deb304e0c0529bf87e5985b10aa8f1abbf4adef3722f85249aa84890b6` |

Each successful native stage needed only 988 wire records. The verifier replays
actual relocated executable bytes, the immutable package, entry and park
registers, stack guards and native report bytes. A host JSON status alone cannot
satisfy this gate. The receipt also reopens the external backup and complete
semantic report, rebuilds both immutable SBs from the exact original plus their
addons, and binds both three-replica installations and stopped NANDs.

## Observed control interruption and cold recovery

A separate continuation copy stopped at the second `ax_sp_unlink` entry before
executing it. Actual register/name reads identified `AXUR0.DAT` and then
`AXUR1.DAT`. In the fixed native code, reaching the second call requires the
first unlink, storage sync and complete terminal proof to have succeeded.
Independent replay checked 235 exact register/memory pairs across the complete
1,072-record wire. The interrupted NAND hash was
`ff999218dcc52a8d969ae87a93f7a91e1794dc8f520d6e91c9d350019e72d71f`.

All three system replicas were then independently checked against the same
immutable continuation, with zero system-sector writes. Fresh cold native
execution accepted the surviving matching control only after proving the
missing name and every missing control cluster FREE. It completed stage nine
with the same sealed record and terminal inventory. The stopped recovered NAND
hash was `9c4837eba6fbaf119272d866dbd846694032cff79bff2ebc7c20a81bbc369edc`;
the complete revalidated receipt hash was
`391bd062abe1c7ccd9cd0214d52b61e891952f574d8bd47048c6d7093d20825a`.

首删后的中断副本与正常完成副本分别保留。冷续接使用同一不可变控制证明，缺失掩码
来自原厂目录和 FAT 的实际检查，没有主机传入的“已删除”标志，也没有改写 guest
寄存器或内存。部分损坏、身份不符、链未完全释放和未知调用所有权仍拒绝继续。

## Observed generation-one interruption and initial recovery

The initial source had neither control file. A separate mode-zero copy stopped
before the first `AXUR1.DAT` create call, after the actual 512-byte generation-one
record had been written, synchronized and reopened as required by the fixed
journal implementation. Independent replay bound the exact generation-one
bytes and stopped callsite. No resource action had occurred.

After a zero-write check of all three system replicas, cold native entry found
the exact valid generation-one SINGLE pair and absent peer. It verified the
entire original manifest, including the archive payload, before calling
`ax_removal_finish_initial`. A passive return stop observed status zero and the
complete 1,056-byte gen1/gen2 snapshot, including the generation-two previous
record digest and exact pair classification. Both private-stack guards remained
intact. The model then closed without SAVE, before any resource purge. The
recovered stopped NAND hash was
`2546a8b367bb7c4beaa6e9e648d75198227a6bdbd66a6ccc5006471562751617`.

This is a narrowly proven interrupted-initialization continuation. It does not
permit overwriting a corrupt/nonempty peer or infer success from a missing
journal. The resource and terminal completion evidence remains the separate
normal flow above.

## Source and receipt interfaces

The implementation is in `finalizer/transaction/finalizer_entry.c`, the fixed
native journal/inventory/purge adapters, and `finalizer/admission.py` plus its C
verifier. `finalizer/build_finalizer.py` builds the immutable loader;
`finalizer/observe_finalizer.py` observes actual stages;
`finalizer/continue_finalizer.py` binds the durable pre-unlink proof into the
continuation. `migration/terminal_receipt.py` verifies the complete chain.

`tools/model_deploy.py --finalizer-receipt` admits the exact-stock target only
for the bound terminal NAND and image pair. Its required readback extent covers
the maximum of the earlier installed image, both finalizer images and original
SB. For this transaction it is 3,194 sectors. The original bytes and the entire
remaining `0xff` tail must be read back from all three system drives. A terminal
receipt proves admission to that restoration; the separate actual transfer and
pure-stock cold-boot results must establish completion.

## Exact-stock restoration and cold use

The normal terminal copy above was restored through the original ARM updater.
All three system replicas independently read back the exact original SB and
the complete erased tail across 3,194 sectors. Each replica required 202
changed-sector writes. The source NAND remained unchanged and the updater
closed with exit status zero. Its restored output hash was
`5d3d370d746a0e7434d0b2ba2d9c0ea701f613393c35e4dfa6f19a91e178fb11`.

Three subsequent cold boots used only that original firmware and its persisted
successors. There was no Aspex entry, runtime, post-boot code patch or register
rewrite. The original 15 Apps remained; the Aspex Catalog entry was absent.
Home evaluated `2+3` to `5`; retained M1 and L9 displayed `[[1,2],[3,4]]` and
`{2,4,8}`. Function displayed its retained `X*X` expression and parabola.

The ordinary original USB protocol imported and independently read back this
new Program before execution:

```text
EXPORT STOCK5()
BEGIN
RETURN 5;
END;
```

The original Program runner displayed `5`, and a fresh cold boot retained the
identical UTF-16 source and executed it again. A new Note containing
`RESTORED123` also reopened across both later cold boots. Every boot ended
through the ordinary original SAVE/OFF path, including successful filesystem
and media flush returns, followed by process exit zero. The last stopped NAND
hash was `2d20e6b5f2145b0d578ae077eb7b04dd4647a4f024832d11a52ce7d11ff2cc27`.

These new Program/Note operations prove continued original-system usability;
the separate byte and semantic comparisons above establish preservation of
pre-existing user objects. An earlier incomplete hand-edited Program produced
a syntax error and is retained as an unsuccessful intermediate action, not
counted as a successful run.

三副本原厂映像及其完整尾部已实际读回一致；随后纯原厂冷启动验证了应用列表、
计算、矩阵与列表、函数绘图、原厂 USB、Program 执行、Note 持久化和正常关机。
以上仍为 Rev 19148 原厂模型结果，不能替代 Rev 17818 实体机验收。
