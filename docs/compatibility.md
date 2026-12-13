> This page retains technical evidence for historical profiles. Current Aspex 3.0
> support and acceptance are listed in [the current compatibility table](user/compatibility.md).

# Firmware compatibility and real-device acceptance

The executable integration target is the **Rev 19148 ARM firmware in the pinned EmuGII model**. The repository does not claim that a modified image has booted on a physical HP 39gII, or that the owner's Rev 17818 device is binary-compatible.

## What is identified

| Input or environment | Evidence and current status |
|---|---|
| Rev 19148 ARM system image | Complete SB SHA-256 is pinned in [inputs.lock.json](../firmware/inputs.lock.json); the original diagnostic consumer reads revision 19148 and formats the 30 October 2013 date. |
| Current bootstrap and independent Runtime | Build receipts bind ELF/BIN/module bytes and exact source snapshots. The system image must retain the original service layout checked by [the profile](../firmware/profiles/rev19148.json). |
| EmuGII USB input model | The tested ELF hash is recorded in each run; original ARM OS and updater code execute in the model. Its boot ROM dispatch and physical peripherals are functional models. |
| Owner's Rev 17818 calculator | Earlier owner-reported ordinary Program execution and Connectivity Kit transfer establish a stock-language/USB baseline. They do not establish third-party ARM execution or matching internal addresses. |
| Earlier genuine ARM SB | SHA-256 `10503001ea0731f2985cb30b9cf27a367e1e0187798836883e344da7cab65253`, 5,950,496 bytes. The prior diagnostic-fragment evidence identifies 31 January 2012; its revision remains unconfirmed. It is not labeled 17818 or 16633. |
| Windows Virtual Calculator | An x86 PE executable, with its own build number. Its behavior can inform object-format research, but its machine code and addresses cannot substitute for a calculator ARM image. |

The profile checker independently validates SB integrity, the ARM revision word and hashes of selected immutable original descriptors, parser code, file-service code and App templates:

```sh
python firmware/compatibility.py --image /path/to/firmware.sb
```

This check detects an incompatible service layout. It does not authenticate arbitrary added code. Building a new system image has the stronger requirement that the **entire original input** matches the pinned stock SHA-256. An AXRT module must additionally match the bootstrap's firmware revision and ABI. Unknown revisions fail closed; changing a displayed number is not a port.

## Rev 17818 investigation

The existing research was reused rather than relabeled. It contains a validated 2013 ARM package, the distinct January 2012 ARM package, Windows simulator samples and owner-reported Rev 17818 ordinary operations. None supplies a verified Rev 17818 ARM image.

A further public-source check on 6 December 2026 (Asia/Shanghai) followed HP's historical calculator download location and the published Connectivity Kit references. The current download page leads to the November 2013 Kit, already covered by the pinned Rev 19148 input. A [9 December 2012 snapshot of the EduCalc download page](https://web.archive.org/web/20121209032538id_/http://www.educalc.net:80/2336121.page) identifies Connectivity Kit **2012.9.4, build 18543** and describes its ROM as **4 September 2012, revision 17818**. That page supplies a concrete acquisition lead; its description is not a verified ARM binary identity.

The observed historical download URL, `http://www.educalc.net:8000/educalc.net/hp39gii-ckit.zip`, returned HTTP 503, and the exact-URL archive index returned no saved download. HP's historical directory and a date-derived September 2012 candidate URL returned HTTP 404. A separately inspected TI-Planet old-Kit entry explicitly identifies a February 2012 build, so it was not relabeled as the September release. These results do not prove that no historical copy exists. No new Rev 17818 ARM sample was acquired, and no revision was inferred from a filename or a Windows Kit build number.

A further [12 March 2013 reply by Tim Wessman on HP Support](https://h30434.www3.hp.com/t5/Tablets-and-Mobile-Devices-Archive-Read-Only/HP-39gII-first-impressions/m-p/5071796/highlight/true) directs the September-update discussion to the same EduCalc page, without supplying a second binary location. It describes the then-current Connectivity Kit workflow as a format-and-update operation. That historical instruction does not establish the non-formatting physical-device behavior required by Aspex; the audited system-only update results here remain model results.

The remaining input needed for a Rev 17818 port is an original ARM image or complete device backup with a verifiable origin and device revision. A port then needs separate entry-point/service profiles, persistent-object and catalog-class checks, pager/allocator validation, and the same cold-start application/update/remove acceptance used for Rev 19148. The current Rev 19148 tool deliberately refuses to patch the unknown older layout.

## What the chip documentation establishes

SigmaTel's original **STMP3770 Product Data Sheet**, revision 1.04, documents encrypted SB boot images, configurable OTP key material and boot/recovery policy. Its boot chapter describes ROM loading, NAND control/layout blocks and fallback to recovery; the DCP chapter describes the OTP-key path. These are chip capabilities, not measurements of this calculator's fuses or installed ROM. See chapters 8, 15 and 31 of the [original manufacturer document, mirrored PDF](https://device.report/m/b72f6feb8d5f8546425c450bf3a42531e29dc4fcbd60f8a759c7644066128b1b.pdf).

The available SB files pass dictionary-MAC, header and whole-image SHA-1, command-checksum and LOAD-CRC checks under the model's single all-zero reset-key configuration. The builder preserves that container policy and recomputes its integrity fields. This is a reproducible model condition. It does **not** measure physical OTP contents, prove the real ROM will accept the rebuilt image, or verify an asymmetric HP publisher signature. The [SB gate](../firmware/sb_gate.py) makes those checks and that scope explicit.

## Storage layout and RTC state

The observed initialized model stores three system regions before its data and
hidden regions. Read-only execution traces show the original empty zone-map
constructor scanning from the first region and selecting system padding block
63. Later, the original data/hidden-region lookup rejects that block with status
`0xf0220076`. The current integration changes one Thumb load at `0x003b5f62`
from `ldr r4, [r3, #0x18]` to `ldr r4, [r5, #4]`, selecting the mapper reserve
already computed from an eligible region. It retains the original range scan,
bad-block handling, metadata checks, erase/write operations and error returns.
The profile records both exact instruction variants and hashes the surrounding
original code; the builder accepts only the complete pinned stock input and
always applies the repair. This is an observed original-code/model-layout
interaction, not a claim that every physical calculator has the same failure.

The original mapper also uses RTC PERSISTENT1 bit 16 as a clean-state flag.
Table 850 and section 19.8.8 of SigmaTel's
[STMP3770 v1.04 data sheet](https://device.report/m/d19868297f397fed514c029980b118e69f2a86df738eaa81af2a5468d62bd04c.pdf)
define all 32 PERSISTENT1 GENERAL bits as read/write. The maintained EmuGII
patch series corrects its earlier four-bit write mask. Focused device tests
cover high-bit writes, SET/CLR/TOG aliases and analog-to-chip-reset restoration;
they do not execute the original OS or prove application persistence.

A fresh model process restores NAND and starts with default RTC state. The
checkpoint is not a complete battery-backed RTC snapshot. Such cold-process
acceptance therefore exercises the original map-reconstruction path, including
the reserved-region repair. A same-process reset can preserve the modeled
analog RTC copy, but the functional boot dispatcher and external host replay
must still be identified explicitly; neither path establishes physical ROM
boot or recovery behavior.

## Conditions for a real Rev 19148 acceptance claim

A real-device result needs evidence from the device itself at each boundary:

1. **Identity:** original ARM image identity, hardware revision and actual storage geometry match the chosen compatibility profile. A diagnostic screen alone cannot establish all internal addresses.
2. **Original update and recovery path:** the physical USB path must be observed accepting the original updater, and non-formatting system-drive read/write semantics must be confirmed. Host emulation of the protocol is insufficient to prove ROM USB or recovery behavior.
3. **Modified-image acceptance:** the actual ROM/OTP policy must accept the candidate through the normal boot/update path. The project has not inferred this from the default model key or changed physical fuse settings.
4. **Cold execution:** the original OS must boot the bootstrap, install an independent Runtime and application through the original USB source receiver and normal Program Catalog RUN action, execute native code and return normally. For streamed installation, the package hashes and each real command result must agree; F8 source readback alone is insufficient. Physical ARM926 cache publication, heap alignment, key events and timing require direct checks.
5. **Persistence and recovery:** new ordinary Programs and Function data must survive Runtime update, disable, payload removal and reinstall. Application files and saved native metadata must remain loadable through the permanent shim. Recovery from interrupted writes and the real flash driver's durability need separate device evidence.

The Windows HID backend connects through the existing Microsoft driver for
original-device identity, directory reads and object backup. These read paths
have been exercised on the owner's Rev 17818 calculator; the separate guarded
ordinary PPL event is documented in [hardware readiness](hardware/readiness.md).
Physical firmware writing and native Aspex installation remain unavailable.
Firmware deployment tools target a new local model-NAND copy and record actual
binary, source, input and output hashes. The conditions above define the
remaining physical acceptance work.

## Removal semantics

Removing the external Runtime is data-preserving: management disables dispatch and can truncate only Aspex Runtime payload files. The permanent name resolver and App class remain so existing saved objects can still be restored by the original OS. Installed apps can later become usable again after Runtime reinstall.

Removing the permanent shim is a different migration. Saved expressions/Programs can contain extended command names, and native App objects contain the added class identity. Those references must be migrated or removed before reverting the system image to pure stock. Full NAND restoration always restores the old data timestamp; it is a disaster-recovery option, not the data-preserving Runtime uninstall implementation.
