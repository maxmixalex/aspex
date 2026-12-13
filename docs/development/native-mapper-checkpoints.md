# Native mapper checkpoints

This note documents a narrow **model-only** NAND checkpoint analysis. It does not
authorize physical writes, establish physical-device qualification, or replace
the original strict raw-difference result.

## Fixed evidence identity

Addresses below belong to the reviewed Rev17818 updater image; they are not
portable symbols or a claim about other firmware versions.

| Input | Bytes | SHA256 |
|---|---:|---|
| Original updater SB | 176992 | `471915a767d1cbe4f9c1f0f919fef84984862eeb3568094c3173d09280c062b2` |
| Decoded loaded image | 524288 | `ecd3a14aaf9b4bfb54d76d0a1859b697c89e8af39ea5a7f40ec4d87364726cb3` |

## Three control-flow entry points

1. **Map-block discovery: `0x1091a` / `0x10948`.**
   These select zone/physical maps through `0x10c7c`.
   `0x1008c` and `0x148b8` inspect the first page's OOB signature.
   The checkpoint restriction requires one candidate block of each kind; it
   does not resolve arbitrary competing metadata blocks.

2. **Zone section-index construction: `0x1507e`.**
   Pages are read in increasing order until the first empty metadata entry.
   After header validation, `0x17a1e` derives the section from
   `firstLBA / entriesPerSection`. With this geometry,
   `entriesPerSection = (2048 - 24) / 2 = 1012`.
   `0x14702` unconditionally replaces that section's page-index slot.
   Thus a later valid page for the same section supersedes its earlier page.

3. **Zone section retrieval: `0x14d92`.**
   The reader uses the recorded page index through `0x1475c`.
   Without an index, it searches backward from the last filled page for the
   requested LBA range. This establishes selection from actual control flow,
   rather than a general “highest page wins” assumption.

EXMA uses a different loading path: `0x109b4..0x10a14` reads the selected
physical-map block from page zero, validates the header and two-byte entry
width, and copies the declared entries. The zone append rule must not be
applied to EXMA.

## Two observed forms

- **Append checkpoint:** the earlier zone pages remain unchanged; a new zone
  section and physical-map page occupy previously erased pages.
- **Initialization plus append:** a separately recorded initialization changes
  the earlier zone pages and retires the previous EXMA block, followed by the
  new zone section and EXMA page. Source, initialized, and closed images must
  retain distinct identities and an exact composed difference.

In the latter observation, block 193 contains section pages 0, 1, and 0.
The selected pages are therefore 12354 for section 0 and 12353 for section 1;
the sole EXMA is page 12416. A preceding TTPN/rebuild state must not be
described as the same clean-map loading state.

A later completed stock-restoration stage had its unique source zone in block
194 and a wholly erased destination block 193. Only the two declared source
zone pages and the one EXMA page in block 195 were non-erased in those old
metadata blocks. Initialization retired them and wrote two canonical empty
zone pages in block 193: five initialized pages and six source-to-closed
changes. The complete source section-0 page equals final page 12354. The
287 unique user owners and every mapped raw block are unchanged; the exact
free set loses block 193 and gains block 195. Reject a competing source zone,
a non-erased destination, or any extra non-erased old-zone page.

The fixed updater's rebuild entry is conditional. At 0x10386..0x103be, RTC
field 42 and both map-load return values determine whether existing maps are
loaded; the alternative reaches 0x10e46. Its 0x10e72 call to 0x10cb8 discovers
old LBAM/EXMA blocks and calls 0x1004e. After chip/block bounds checks, that
routine invokes the NAND object's vtable slot +0x6c at 0x10078..0x1007a.
The retained whole-block results, not a guessed low-level function name,
establish the observed retirement. No independent RTC snapshot identifies
which branch condition caused this particular rebuild; TTPN alone is not
treated as that condition.

For either form, verification must recompute complete section coverage,
unique OOB ownership, every mapped user's complete raw block, absence of
metadata/user aliases, the exact free-block set, and defined padding.
Reported observations preserved 287 mapped user blocks and had 540 free
blocks exactly matching wholly erased raw blocks. These counts alone prove
nothing. Reject gaps, extra candidates, unexplained pages, or inconsistent
image/scope bindings. Requiring remaining whole raw pages to be erased is
stricter than the updater's eight-byte empty-metadata test.

## Reproducible evidence references

The retained narrow disassembly excerpts have these SHA256 identities;
machine code and disassembly text are not distributed here.

| Excerpt | SHA256 |
|---|---|
| `map-block-discovery.dis` | `31eaea496f358da9a252ed6e019ddff018170407c49ee22348c864452a0478d8` |
| `section-index.dis` | `4d9aa050bab3753361436258a4e4390c034b3d34c3d612db11247c4a12e9b14c` |
| `zone-page-scan.dis` | `1c7c504305e10a2efcf4f6776a166d5e259d35586bdc412be5288a6ea8658d02` |
| `zone-section-read.dis` | `dc2985e7189a1323dbb1b5ee4ab8852b663d575d92f8996b6d1b37a8229d3b19` |
| `physical-map-load.dis` | `45f6c9030bdeab4b3fd4ebd31bb83cd65e99a636006578fcdddc1530b1070bb4` |

[NXP MQXFFSUG Rev. 1.5, sections 6.5–6.5.2](https://community.nxp.com/pwmxy87654/attachments/pwmxy87654/MQX-Software-Solutions/16099/1/MQX_FFS_User_Guide.pdf)
provides related format context. It is supporting documentation, not proof
that its implementation is byte-identical to this updater.

## 中文摘要

本说明仅用于模型检查点。原厂代码按分段维护页索引，后写的同分段页替换旧索引；
EXMA 使用不同的读取路径。追加形态和初始化后追加形态必须分别核对来源、完整
用户块、唯一映射、空闲集合及全部差异。签名或页号较大本身不能证明安全，也不
构成实机写入许可或实机验收通过。


补充：完整原厂恢复还验证了旧 zone 位于块 194、目的块 193 全部为空的迁移形态。
旧区只有两张 zone 页和一张 EXMA 页，原始记录准确覆盖五页初始化及六页最终差异；
用户块逐字不变，最终活动映射与完整空闲块集合重新核验。竞争源表、非空目的块或
旧区额外非空页仍被拒绝。原厂重建由 RTC/装载返回值控制，不能只凭 TTPN 标签推断。
