# Resident terminal USB output: native model evidence

The final R3 component completed both native removal stages and the separate
read-only USB evidence export on copied Rev 19148 NAND. Both model processes
closed with exit status 0, without an original-OS SAVE after removal. This is
model acceptance; it does not admit a physical calculator or Rev 17818.

The component source is local commit `6aae1d4`, published with the identical
tree as `dd901b0d9d57bf7a724c59a05599bacb1008d544`. The AXRT SHA-256 is
`d0c8a498a7c0d2ad4dff29ca73d6430fa1863088bc5068009e3ade7dd0d48be1`.
The mixed ARM/Thumb component has 55,152 immutable code bytes and 74,432 BSS
bytes, including its 16 KiB stack and private DMA storage. Including the actual
package, alignment and allocation header, the two stages require 58 and 59
pages. The observed early-boot baseline is 69 available pages; the original
five-page reserve and two-page filesystem allowance were retained.

## Actual two-stage results

The initial copied NAND was the successful ordinary Catalog removal result
`d9ae14a821acda1fdf14c998098993d517c301c8b3827000092e968c4bff6acc`.
The admitted external backup receipt remained
`b99fae51e90cd8fc6cfc9ca5095f59cf1b464b60ac4f2cefa61add5099f17a35`.
The complete manifest contains 89 members, 12 authorized resource actions and
77 retained original members. The large active-container resource is the first
action; every existing native inventory and chain check remains enabled.

| Evidence | First stage | Continuation stage |
| --- | --- | --- |
| SB SHA-256 | `b05a1f700906bcdfce8d99367f9fa6c924643287e41f25ac9482b4a5e12b1a3d` | `c4d599caddd25171584cf512e74065f26b9c1ce37f1a457bb3d4d7636779fdaf` |
| Admission SHA-256 | `468059ed81f8bc9b798eb76fdbd02099065b8cf66edea06a3308fe6337dddbd3` | `fa94abc08380a65e4fd068d58234ff5ca9e24e68cb133ebce0e01dc058b8f410` |
| Actual terminal stage | 7, SEALED before control removal | 9, both controls absent and both chains FREE |
| Closed NAND SHA-256 | `bdb2063df5f7d9965d7b37623a56410a3ecca76cb57e38216128f8d64f43218f` | `adcbab7455ce644f31237ba27ac544362f36923bd5f9d492f70eaf9fde83cbe5` |
| Full RSP wire SHA-256 | `79579d4804cf9b5b89a5a00efb7fb0b530ea2961326d63b2045a07b72db3b9e3` | `e3ab3875c3ad7aa120bc547c10020d413e13ea7dbe52072fb4245b5513a1c6f8` |
| USB feature wire SHA-256 | `7564f759a9cf2177278c2efe4e45130a01b9f62fee8aa11b92f63ed318c7fd2d` | `77299e416dcaaf5b7aa64e18481f6a137ac94754a618d5fb1a7be48bec8cc105` |

Each stage completed all seven USB exchanges, including two independent reads
of the terminal report and control proof. The host flushed and reopened the
saved bytes before requesting STOP. The exact exported control proof is
`43e623b4df52173e243bb4cef83af16d8c60ea0edf6095ef01a92efddd27aeac`.
`continue_finalizer.prepare_usb` replayed those actual exchanges and added only
that 1,024-byte proof to the continuation. The code, READY record and all nine
original admission segments stayed identical.

Both native stages reached STOP through ordinary scheduling. The bounded
observer recorded states `3, 3, 3, 3, 5`, without changing PC, timers or registers.
After completion, USB RUN, INTR, LIST, PRIME and ACTIVE were all zero. The
correct POWER_RESET address `0x800440e0` read 2 before and after export. The
normal VBUS profile was observed; PMI/FIQ remained enabled, while the original
filesystem, worker and producer owners remained held. The ordinary deletion
admission predicate was unchanged.

The USB receipt itself deliberately reports
`controller_detachment_observed=false`: receiving a STOP response is not a
scheduler or DMA-completion observation. The separate native model wire records
establish the controller state above. The host receipt also leaves physical
acceptance and removal authorization false.

The independent full two-stage gate reopened the external backup, complete
semantic report, actual embedded images, both native wires, installation
readbacks and closed NAND. Its receipt SHA-256 is
`d8d7135d0b8ee612d3bae51d3dadcb7d9f4a857c399e5d219421f8e74eee254e`.
The required future original-image restoration span remains all 3,194 sectors,
including the earlier larger installed extent and its `0xff` tail.

Private evidence is retained under `recovery/finalizer-output-stage1-r3`,
`recovery/finalizer-output-stage2-r3`, and
`recovery/finalizer-output-terminal-receipt-r3.json`. The compact acceptance
record is `recovery/finalizer-output-acceptance-r3.json`, SHA-256
`a0ae536d6dfaf584bad1d553e7c9b8c89a80a1cc2ae5bbb60a5e0a459baef11c`.
Original firmware, NAND and user backup payloads are private inputs.

## Regression and Manager checks

The production protocol/admission fixture passed ASan/UBSan. Targeted tests
cover actual compiled ARM page translation, owned DMA cache lines, rejected
foreign MMIO access, STOP response identity, bounded natural completion wait,
changed second reads and malformed or incomplete evidence. The exact R3
component flags passed strict clang-tidy for all four changed compile
configurations; no checks or warnings were suppressed. The existing default
NAND Reader profile and frozen physical Reader kit were not replaced.

The earlier R2 run's observer stopped checking before the original one-tick
sleep completed. Its failed report and complete successful USB reads remain
unchanged. R3 includes the bounded wait and the strict successful-STOP response
check; R2 was not relabeled as a successful native close.

Manager now exposes `finalizer-verify` and `finalizer-continue`, plus the
**Verify saved removal proof** desktop section. Both require the independently
reviewed whole-image SHA-256, actual image directory, complete saved USB output
and bound external backup. Verification decodes the actual SB and compares the
embedded immutable admission. The continuation action uses the existing
`prepare_usb` implementation and independently reopens its output.

The new Manager CLI processed the actual R3 first-stage evidence and produced
exactly the admission bytes installed in R3 stage two. The desktop handler
independently verified the actual second-stage receipt and reported
`controls-removed`. That integration record is
`recovery/manager-recovery-r3-integration.json`, SHA-256
`f8e4e9e0a77fa0f87b49c7411a707db44d762ccfb32261e06b6e4e71114e32b1`.
These Manager operations use local files only. Physical updater launch,
finalizer activation and factory restoration still require the separate actual
device/profile/backup admission; no valid physical finalizer admission has yet
been established for Rev 17818.
