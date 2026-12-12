# CAS product and integer-memory evidence

The independent GPL companion has separate host, ARM-provider and original-OS
model evidence. None of the measurements below represents a physical calculator
test. Each section identifies its own binaries and acceptance boundary;
historical runs are not relabeled as acceptance of a later combination.

## Rev17818 and Core137 focused acceptance

The later Rev17818 original-OS model used Core `0x30137` (3.1.55), the Hynix
`h27u1g8f2b-cs0` profile and chip ID `0x37b00002`. Normal calculator controls
confirmed the Chinese bundled-update page, selected Update, and entered the
actual new Core. The final Chinese footer displayed both Update and Keep current
without truncation. Ordinary MSC copy, complete readback and safe eject then
installed the CAS AXF and all 29 resources. This is model evidence, not physical
device admission or a claim that raw non-system NAND bytes were unchanged.

| Focused check | Actual result |
|---|---|
| Decimal-log template, argument `100`, numerical evaluation | `2`, from `(log(100)/log(10))` |
| Natural two-dimensional `1/3` | Exact `1/3`, then read-only approximate `0.3333333333` |
| Unfinished natural fraction | Saved on ordinary F6 exit and restored on the next cold launch, retaining the prior approximate answer |
| Final lifecycle | CAS return, Shell and Core owner cleanup, original Home, successful original HID exchange and normal SAVE/OFF |

The logarithm loaded and retired `math-log.axrt` twice, for the numerator and
denominator. Both original allocator requests were **3,855 bytes**, returned a
nonzero allocation, and were released successfully. Both module unloads returned
zero and cleared the complete 28-byte descriptor. This checks the original small
numeric-module allocation failure directly; a merely symbolic logarithm would
not satisfy it. It does not establish a worst-case heap margin for other inputs.

A later focused run used the same Core137 and CAS artifacts, starting from the
normal-OFF draft-tail seed below, and checked three remaining numerical leaves:

| Actual input | Actual result | Original allocation, including 16-byte scope header | Load / unload / release call IDs |
|---|---|---:|---|
| `eigenvec(((2,0),(0,3)))` | `((1,0),(0,1))` | 6,567 bytes | 348 / 356 / 357 |
| `Gamma(0.5)` | `1.772453851` | 9,567 bytes | 454 / 462 / 463 |
| `erf(1.0)` | `0.8427007929` | 7,855 bytes | 627 / 635 / 636 |

Each load succeeded on its first attempt, returned a nonzero allocation, and
paired with a successful release. All three unloads returned zero and cleared
the complete 28-byte descriptor. Input and result assertions passed before
normal CAS/Shell/Core retirement, original Home and normal SAVE/OFF. The model
and wrapper exited zero, the source seed was unchanged, and no calls remained
pending. No additional cold boot after this final OFF is claimed.

The two preceding input-plan failures remain separate: the first rejected a
misspelled expression before calculation; the second had not entered Shell and
was rejected by the CAS-live precondition. Neither executed the intended math.
The successful third run confirmed each actual interface transition, selected
eigenvectors from the function menu, corrected unconsumed input keys in the live
session, and checked each complete expression before calculating. These three
runs are **not one uninterrupted passing automatic plan**. No product binary or
mathematical expected value changed.

The linked records retain their actual failures. The first USB audit assumed
that the lazily created Temp directory must already exist; repair/readback and
safe eject completed in the next run without copying the payloads again. That
run then rejected an invalid private Shift-button action. The following run
passed the numeric log and exact/approximate checks and saved the draft, but its
observer read an already retired CAS view after Shell reused the allocation.
The final tail retired those private hooks at the real application-return
boundary, verified the cold-restored draft, and completed Home/HID/SAVE/OFF.
These are separate accepted intervals and a successful closing tail, **not one
uninterrupted passing script**. The final model and wrapper both exited zero;
the source seed was unchanged. No additional cold boot after that final OFF is
claimed.

| Current artifact or closing receipt | SHA-256 |
|---|---|
| Core137 AXRT | `908c063b4c8658beb5185061a47ea84abb7a5b5e04a7a85df7f7dc99f8f713b7` |
| CAS AXF | `a2465f915106360358c74f1b3a416ecbc8dda16fce96381b9c56ee5c8c970786` |
| Engine AXRT | `b4b7d20677c69094cd6aa75659499c2950bbd7076755cdce8da2391900638eb1` |
| Production build receipt | `0ff3f351bdd10a52f2dd3fb729888097be782d40a8e78fe59c29da08bd066bdd` |
| Final draft/exit/OFF observation | `8c7d2f771d3dcc03c2f28364714c090c4bbe0bc57b72d6fe710d39791be2057d` |
| Final closed session | `8ba03685f8e85b05a0e86363de76d75de3e570a81fe48973fdca4bd8e42d5c75` |
| Final normal-OFF raw NAND | `9d40829e79c9f7c50675fede0da77025997aaf1e2ee12588f790a126f8e49273` |
| Later three-case/OFF observation | `8737be977a5d03e37bf938aa15f421348a5d0349bac46c8c724150e7eab7f3e3` |
| Later three-case closed session | `ef65d0d76dc6a443c1845847b48ee9fb6d287507813b3e50cc0250004a804f7a` |
| Later three-case module/owner trace | `af5f6bcfd5efef7d1cf3ab3e2f0bb46f6476c876e1eb2960fa42febc7dad3f4d` |
| Later three-case wrapper exit receipt | `103904b202bc53840873299809484096b31539cea589658d079bebb80210e3ce` |
| Later three-case normal-OFF raw NAND | `7f08e3a668a627e732950497a53ffa2baae80be4a9aab09b46658ba30975ec45` |

All **28 module ELFs** match the earlier lazy-notebook-r2 combination below.
Parsing and comparing every AXRT also gives identical executable payload and
relocation-table bytes; only the target-revision field and its CRC differ.
The integral-rule resource is byte-identical. Thus the earlier `dsolve`,
`eigenval` and Bessel-J cases exercise the same engine and numerical code.
The earlier eigenvector, Gamma and erf advanced-flow evidence retains its own
older engine identity; the later three-case run above now directly covers those
functions in the current Core137 combination. Long matrices and independent SDK
examples were not repeated.

Selected original LCD PNGs are the Chinese update page
(`823d96dd3e053c3876655038a3d2649bf3169ec927c7a14d22d8eacc53814fcd`),
the exact natural fraction
(`ea016e644391b1fb81784a2383f85361d99b10ab8a4ce8ec82cf8e6340d7b755`)
and its approximate display
(`c35e10474cab6c5712fa89a16dd47105d3836ffb545f125b1e814b3d53e6825f`).
They are unaltered selected model states, not generated images or a continuous
real-time recording. No new response-time claim is made by this short flow.

中文：Rev17818 与 Core137 已按正常更新入口完成实际中文提示、数值 log 得到 2、
自然分式精确/近似、未完成草稿冷恢复及 Home/HID/正常保存关机。期间三个私有
观察器/操作计划错误均保留原失败记录，不能合称一次整段通过。28 个模块的 ELF、
实际代码与重定位表和此前 lazy-r2 相同。后续同一 Core137/CAS 组合又实际通过
eigenvec、Gamma(0.5)、erf(1.0) 三项，原厂分别分配6,567／9,567／7,855字节，
装入、卸载及释放均成功，描述符清零，最后正常保存关机。此前两次输入计划失败
分别在算式拼写与CAS存活前置断言停止，未执行目标计算；第三轮逐界面确认并在
同一会话修正输入后通过，不能合称三轮一次全PASS。不重复长矩阵或SDK，也不将
模型结果当作实体机验收。

## Earlier Core33 and lazy-notebook combination

The final focused combination used Core `0x30133` and the unchanged
`cas-notebook-lazy-r2` artifacts on the Rev 19148 original-OS model. Ordinary
calculator keys exercised the current editor, engine, persistence and display.
The requested checks completed across three linked runs; this was **not one
uninterrupted passing run**.

| Check | Observed result |
|---|---|
| Calculator decimal-log key with argument `100` | Numeric `2`; the editor serialized `(log(100)/log(10))` |
| Natural two-dimensional `1/3 + 1/6` | Exact `1/2`, read-only approximate `0.5`, then exact `1/2` |
| History | Complete fraction input and exact answer recalled |
| `eigenval(((2,0),(0,3)))` | `((2,0),(0,3))` |
| `dsolve(d(y(x),x)+y(x),y(x),x)` | `C exp(-x)` |
| `besselj(1.0,0)` | `0.7651976866` |
| Unevaluated natural `1/3` draft | Saved, exited and reopened with denominator and cursor restored |
| Restored draft and Ans | Approximate `0.3333333333`, exact `1/3`, then `1+last` returned `4/3` |
| Chinese interface | Original language 2 plus saved Shell “Follow original OS” resolved CAS language 2 with native text |
| Final lifecycle | Full application/Core owner release, preserved original Home, HID and normal saved OFF |

The first run passed the numerical and exact/approximate prefix, then its
private plan selected the wrong Tools item because it assumed input focus
instead of the actual result focus. The History assertion failed with
`function_mode=6` instead of 4. Ordinary failure cleanup still reached normal
OFF and closed with model exit zero; the overall test remained failed.

The second run cold-booted that exact normal-OFF successor and completed
History, the three advanced computations, draft restoration and Ans. Its
Chinese assertion then failed: the original OS was Chinese, but Shell had an
explicit English preference, so CAS correctly remained English. This was a
second test-plan assumption failure. Its ordinary cleanup also completed normal
OFF; its overall report likewise remained failed.

The final **32/32 passing** tail used actual Settings feedback to select and
save “Follow original OS”. It verified Chinese CAS with the preserved `4/3`
answer and eight history/notebook entries, then full owner release, Home/HID
and normal OFF. All three model sessions closed with exit code zero, unchanged
source seeds and no finalization errors. Those session-close results do not
convert the first two failed test reports into passes. Already successful math
was not repeated to repair the private plans.

| Current artifact or receipt | SHA-256 |
|---|---|
| Core `0x30133` AXRT | `aa828d3575393a13b73089a38492fc5e5e4cb61dd358a1838d9559badbb8c8f3` |
| CAS AXF | `86d3bc18325a679523554c2cb6f66ec12472400c5b428f051e6643d389093ba0` |
| Engine AXRT | `dfe303185e537ee1b3d1514f44f5c887909032879f3e11a62fadc217750439e7` |
| UI AXRT | `ea1c9ddccbff7e2f3c19daa1f287c526f833683b4fbfd838307af235f3b6a974` |
| Production build receipt | `4dc0b881022435342dd5615d68210545296b010219ea991faf5654e6f6cfe2db` |
| Combined checks and separate run outcomes | `7d02574347c789ba7c87565048f22fc3f10b95630f596ff0eb03cae55241ff13` |
| First failed-plan report | `6c5062db55386c77351b653f1f5d543ba5bc390f41d343e91e41df0e3cd798b8` |
| Second failed-plan report | `d3b5888d23875a4098f2993e0d51163c5294fbe8860f24c85c030be2d43c49b1` |
| Final 32-command report | `addf3b28841c502d604375e983fa7bbc4f2e70451b6d6c2f707e1f07ad08a99b` |
| Final normal-OFF raw NAND | `3ce0646a28a975f6fb3897555f8369527a22eb2ba621e6fbe80e7d21bce72989` |

The preserved, unaltered LCD images show the actual completed presentation of
the natural fraction and the Chinese interface. Their PNG hashes are
`ab8d14705cc00c05a95353c36fbe1e68718311f825315043a75f1463b9b325d5`
and `b5354d75709c5bd162f518e05eff0e90a9cfc97816d71a8fd62179e678bf0e22`.
They are selected model LCD states, not generated pictures or physical-device
photographs.

The same lazy-notebook build had already passed its separate 38-command
save/reopen and lifecycle run. With eight history entries it created no
temporary backing file. Measured `1+1` response to the first completed display
presentation was **4.202018–4.206413 guest seconds**, including a 0.060093-second
engine phase and 2.3379 seconds of durable save work. This remains a visible
latency limitation; engine-only timing is not the user response time. The final
combination above makes no new latency claim. The 38-command report hash is
`0ede16a1f64173b721d1556b15449571a9c1d14f24b109fbe1c722c9f78310c1`.

中文摘要：当前 Core33 与 lazy-notebook-r2 的数学、二维输入、精确/近似、历史、
Ans、草稿重开和中文界面已按实际按键完成组合检查。前两次分别保留焦点假设和
语言偏好假设造成的测试计划失败；最后中文设置与退出尾段为 32/32 通过，不能
合称一次完整流程通过。约 4.2 秒的简单计算首屏响应仍是性能限制。

## Three-policy 24 × 24 matrix measurements

The earlier Core `0x30132` comparison used the same expression
`det(float(2*unit(24)))`, result `16777216`, and the same Rev 19148 model binary.
It used separately frozen policy builds. AUTO/RAM and LEGACY ran in native
execution environments; PAGED ran in the Bridge sandbox, and the later native
environment was restored separately. These are guest-counter observations
under different hosts, **not a controlled wall-time speedup or a physical-device
performance claim**. They do not measure the later Core33 notebook UI above.

| Policy | Guest seconds | Matrix RAM bytes | Backing reads / writes | Engine heap peak / final live bytes |
|---|---:|---:|---:|---:|
| AUTO, selected RAM | 1.062422 | 4,608 | 0 / 0 | 13,616 / 0 |
| New PAGED | 23.075283 | 1,448 | 111 / 9 | 13,616 / 0 |
| LEGACY paged | 478.063144 | 1,256 | 270 / 154 | 13,616 / 0 |

AUTO used six bounded pressure-retry ticks, totaling 0.431969 guest seconds;
the two paged runs used none. The RAM and I/O columns describe matrix storage,
not the whole application. The new pager issued 120 backing operations versus
424 for LEGACY, using 192 additional matrix RAM bytes. These operation counts
are directly observed; no cross-host speed multiplier is inferred.

The PAGED determinant body completed before the host-budget stop. That
33-command run remained incomplete, with no normal-OFF claim; a separate
26/26 recovery tail completed save/exit, owners and normal OFF without repeating
the determinant. LEGACY completed its 33/33 run, including a subsequent `1+1`
and normal OFF, with an unchanged source seed and no finalization errors.
Its mathematics summary hash is
`2139c63b2a31476f30424e5d98c1f01b1ea8272ab5e84006fbb5777c47ce5662`;
the PAGED recovery report hash is
`78f42b634e0c5b05a0832d0082fb3c7b64bbfc00d859caacf40312fa92ee229b`.

中文说明：三策略的 Guest 时间、分页读写与内存如表保留；宿主环境不同，不将
时间比值宣称为严格提速。PAGED 的计算主体与恢复关机分别验收，LEGACY 的
33 步完整通过，均不替代当前 Core33 的界面组合记录。

## Earlier frozen production binaries

The 60-command original-OS model run used Core `0x30121` and these identities:

| Input | SHA-256 |
| --- | --- |
| Core AXRT | `5ca7abd45fa5d32f0298cd106bd08b014bb2778f8d7c9bfec96a2db7353fa1be` |
| CAS AXF | `b0c16535244556ce6c11de8b8e809ba00ff4fd1753a6787af71ffa23bfeb8683` |
| Engine AXRT | `252b1837c1ad860502aeddc9684bc34576e531c1a7ce608fa3262813e42567ce` |
| UI AXRT | `e0e9a3861c5d07bb73742a2fafd85a1e29c8b5c9391f71c982f5cec923365102` |

Cold startup verified the platform identity. Normal USB copied the application
and resources and checked every destination hash. Input came through ordinary
calculator keys. Every command and observation was journaled separately; the
read-only audits checked the complete journal hashes. The run finished all 60
commands, original HID recovery and normal saved OFF, with no finalization error.
Its report hash is
`131e6cc829607ae4baca49f74688deb0ff925f2771e9d077f34db5d372365598`.

The supervisor requests 40,576 bytes before the loader's 31-byte alignment
allowance: ten 4 KiB pages, including the unchanged 16 KiB stack. The UI and
engine module requests are 55,711 and 96,847 bytes. UI history resources close
before calculation. These are requested byte extents, not measured physical
page residency.

## Original Home handoff

The CAS evaluated `1/3+1/6` as `1/2`. The original-font Chinese confirmation
showed the complete result and explicit Send/Cancel controls. Cancelling returned
to Tools with the result and its validity intact. Reopening and confirming saved
the session and returned an `AX_RESULT_HOME_INPUT` pointing into the supervisor's
static answer. Core copied the text while that image was still alive.

The independent audit tied the returned pointer to the compiled answer-field
offset and actual BSS bytes, then to the exact capture read and Bootstrap-owned
UTF-16 copy. All application, Shell and Core owners retired before the original
insert. Exactly one insert produced visible `1/2` in the original empty Home
editor without evaluating it. Twelve Home snapshots were checked against their
actual bounded RSP read responses within 2,285,060 contiguous wire records.

Nonempty-input protection and probe cancellation have their own original-OS
evidence in [Home input acceptance](home-input-evidence.md). They are not extra
CAS scenarios in this 60-command run. The CAS failed-save retry, capability
absence, invalid/long result rejection and both font-language layouts have
sanitized host contracts. The integrated English-font flow and the complete
final-platform suite remain to be run.

## General integer changes and remaining capacity limit

The implementation changes three generic operations: left-to-right integer
power retains one growing power; multiplication accumulates each product and
carry directly into its output; remainder division omits an unused quotient
array. No expression-specific modular-power shortcut is present.

The exact generated functions passed 478 Python-integer oracle cases under
ASan/UBSan, including signed values, zero, carry/limb boundaries, allocation
failures, cancellation and recovery. The complete generated-engine host gate
passed 3,064 checks and 355 allocation-failure positions. Production ARM module
gates passed 28 phase cases at two addresses, retaining the 16 KiB stack and
zero live owners on return. The separate 13-case capacity gate uses a synthetic
public-API allocator:

| Expression | 32 KiB ceiling | 48 KiB ceiling |
| --- | --- | --- |
| `mod(2^100000,97)` | exact `61`, charged peak 31,156 B | exact `61`, charged peak 31,156 B |
| `mod(2^150000,97)` | quota exhaustion | exact `1`, charged peak 43,652 B |

The original-OS comparison used the same Core `0x30121` and the same healthy
starting seed as the earlier production baseline. Both 32 and 48 KiB selections
still encountered an original allocator refusal for `mod(2^100000,97)`. Both
preserved `a=7`, returned to the UI, then calculated `a+1` as `8`.

| First original-allocation failure, either ceiling | Earlier engine | Optimized engine |
| --- | ---: | ---: |
| Public API request refused | 8,263 B | 12,567 B |
| Underlying original request refused | 8,279 B | 12,583 B |
| Live temporary original allocations at failure | 15,837 B in 5 blocks | 13,598 B in 4 blocks |
| Sampled physical free / not locked / locked | 2 / 6 / 69 | 3 / 8 / 67 |

The optimized engine progressed to a larger allocation with 2,239 fewer live
temporary original bytes at that boundary. It did not complete this pressure
expression in the original OS. The unchanged entry sample was 0 free, 12 not
locked and 63 locked pages; not-locked pages are not an application heap quota.
The public allocator's 58 observed owners were all released. The final original
allocation ledger retained only the pre-existing 420-byte Bootstrap owner.
The final Home input itself remains original-OS state, so its page sample must
not be compared to an empty-editor endpoint as if the states were identical.

The application/UI byte extents changed along with the engine in this product
comparison. Whole-run allocator peaks and time therefore cannot be attributed
solely to the integer algorithms. This evidence establishes the specific
allocation boundary and recovery behavior; it does not establish additional
physical capacity, an integral speedup or a final-platform memory margin.

## Same CAS on the smaller Core: accepted calculation intervals

A later original-OS model run kept the r13 AXF, engine, UI and all resources
above unchanged, and used Core `0x30124`, SHA-256
`a05870573da5e9efce36681883bc5c48e8a7c548dc2d09e3e6362011980c36a6`.
Its application-stage Core request is 60,047 bytes, or 15 requested 4 KiB pages.
The pressure expression and the 32/48 KiB selections were unchanged. This run
started from a separately saved healthy platform checkpoint; ordinary Home
input was checked before launch, and no identity of unrecorded serialized
session bytes is inferred across the two starting checkpoints.

Both calculations produced exact `61` for `mod(2^100000,97)`. Each reported
31,156 charged peak bytes and zero live evaluator bytes, returned to the UI,
then calculated `a+1` as `8`. The independent interval audit verified complete
command/call/event journal hashes, matched actual return boundaries, replayed
the bounded memory snapshots and accounted for every observed API and original
allocation in those calculation intervals.

| Observation within each completed calculation interval | Core `0x30124` |
| --- | ---: |
| API requested bytes, entry / peak / return | 96,847 / 129,196 / 96,847 B |
| Original requested bytes, entry / peak / return | 198,719 / 231,148 / 198,719 B |
| Observed API or original allocation failures | 0 |
| Previously refused API/original request pair | 12,567 / 12,583 B, now successful |

API and original requests are nested accounting layers and must not be added.
The bounded entry sample contained 59 locked and 16 not-locked physical pages;
later recorded samples contained 60, 63 and 67 locked pages. These are sampled
states, not proof of an unsampled physical peak or an application heap allowance.

**The whole run remains failed.** It completed 59 commands, then rejected the
final Home exit because its composed observer omitted the Home capture wrapper.
The Core returned the Home-ready result with preserved ABI registers, but the
required matching capture observation was absent. No final Home insertion,
complete application/Core retirement, HID recovery or normal OFF acceptance
is claimed for this run. Its original report hash remains
`1ee8889600ae06852b6ae4b06ca8f4645c9eac5160e371ba7b62165a97918c01`;
the independent partial-interval audit hash is
`7ed52001c95fe313f07410deea64a38d3d9dd41ddd673a93d820d303f38b289e`.
The subsequent numeric-page candidate has a different engine and requires its
own original-OS acceptance; these r13 successes are not transferred to it.

## Numeric matrix pages: completed intervals in an interrupted run

The subsequent r21 candidate ran on the same Core `0x30124` identity above.
Its AXF is
`1223120168e91fa2b2ecd2ea0d871d6821c7cc1910ec7c43770f69fc968e7055`;
its engine is
`027bca533a15d51d6e9b9e2a36ead234e6e6de48732d6e3b510b4d0a5e859c82`.
The engine requests 100,231 bytes, or 25 requested pages. The UI request is
55,591 bytes. The supervisor requests 40,528 bytes before loader alignment,
including the unchanged 16 KiB stack. The numerical paging code adds one
requested engine page relative to r13; its backing-data benefit cannot be
reported without this code cost.

Ordinary USB installed the matched AXF and resources. The following calculations
then completed through the original OS. Guest counter time includes original
storage service work; it is not physical-calculator timing or host wall time.

| Expression | Work ceiling | Answer | Full numeric backing | Cache plus metadata | Read / write returns | Guest time |
| --- | ---: | --- | ---: | ---: | ---: | ---: |
| `det(2*unit(12))` | 32 KiB | `4096` | none; exact-number path | none | 0 / 0 | 0.514 s |
| `det(float(2*unit(12)))` | 32 KiB | `4096` | 1,152 B, 3 pages | 1,232 B | 18 / 17 | 14.081 s |
| `det(float(2*unit(24)))` | 32 KiB | `16777216` | 4,608 B, 9 pages | 1,256 B | 270 / 154 | 180.775 s |
| `det(float(2*unit(24)))` | 48 KiB | `16777216` | 4,608 B, 9 pages | 1,256 B | 270 / 154 | 181.483 s |

The independent audit checked the complete first-written matrix against binary64
`2 I`, including each padded page, and every subsequent successful read against
the last successful write to that backing slot. It bound all 883 numeric I/O
calls to actual entry/return registers, the stack fifth argument, the live API
allocation, the exact engine ELF callback and the same foreground thread.
It also checked the returned result-view bytes directly against RSP responses.
This is real mathematical working data, not a standalone storage benchmark.

Each calculation returned with zero live evaluator bytes, numeric store pointers
and transient file owners. Its scope retained only the 100,231-byte engine
module. Charged evaluator peaks were 16,376 bytes for the exact 12 by 12 case,
8,136 bytes for the numerical 12 by 12 case and 21,264 bytes for either numerical
24 by 24 case. These charged amounts are distinct from original allocator
requests or physical page residency. The two workspace ceilings did not change
this numerical workload's peak. No speed improvement is inferred from these
different mathematical paths.

**The whole run remains interrupted and failed.** Only 54 commands were
persisted as complete. The next cancellation helper specified a 30 ms F1, but
neither its physical delivery record nor a matching original key consumption
was persisted. No new engine invocation proved that cancellation started.
The run was stopped once without inserting additional unrecorded keys. Numeric
cancellation, subsequent recovery, Home handoff, final application/Core release,
HID recovery and normal OFF are not accepted by this run.

The original footerless gzip streams remain unchanged. A separate recovery
verified 15,416,494 contiguous complete wire records and their 878,432,517 bytes;
the independent audit decoded 604,184 relevant transport records and checked
1,040 selected calls. The corrected audit hash is
`1a9a35480aef7d783cef8e6253bb296b9e2fab300f11dbeddcc5f2d0d402e2f2`.
Its earlier report had an output-only `complete_bytes` variable reuse error;
the new report records that correction and reruns all checks on the unchanged
original bytes. The original report, failed run and archived predecessor remain
available separately.

## Integral candidate capability correction

The extended production-ARM oracle found that `integral(x^2*exp(x),x)` aborted
with the compact-profile capability error. The rule search evaluated an earlier
`erf` pattern before reaching a later ordinary exponential-polynomial rule.
The fix checks pattern and condition syntax for explicitly excluded operations
before attempting that candidate. It allocates nothing and leaves all 161 rule
records and their order unchanged. A matched answer requiring an excluded
operation still reports unavailable; ordinary condition errors still propagate.

Nine synthetic rule sets cover excluded operations in direct and nested
patterns/conditions, matched and unmatched answers, true/false conditions and a
real condition-evaluation error. Explicit calls to all 13 excluded operations
remain rejected. The generated-engine host contract passed 3,128 checks and
355 allocation-failure positions under ASan/UBSan. Production ARM phase gates
passed 30 cases at two arena offsets, with 7,848 bytes observed of the unchanged
16 KiB stack, zero live owners and a 17,736-byte maximum charged engine peak.
An independent SymPy derivative oracle checked eight actual ARM answers for four
integrals under both workspace ceilings, including the exponential-polynomial
case. These are ARM-provider and host results, not original-OS acceptance of
the corrected integral.

The r24 AXF is
`0ccc290de768a19c5053d1b549568e408ac57b849d8f605bcf63a70243b68de8`;
its engine is
`b3c9eac5172a8c3a1bc607faf5dea82326cf468706001a2e4be993b8090520f3`.
The engine request increases by 200 bytes to 100,431 bytes and remains 25
requested pages. UI, mathematical helper modules and integral-resource bytes
are unchanged. The 19-case paged-math and 13-case capacity production-ARM gates
also pass. The GPL source archive rebuilds the AXF, modules and contract ELF
byte for byte in an isolated directory, including the complete host contracts.
Its source archive hash is
`0574c1255c547b5161414f3b220d6a9b6031ac2ce494642f38e8cccf773a9428`.

## Completed numeric cancellation and Home handoff

A separate 52-command original-OS model run installed the r24 AXF and all its
matched resources through ordinary USB, then ran on Core `0x30125`, SHA-256
`4d6dd8a42b8e09466cfadc9dcafea75b39234b8e2025312703f380e324433e39`.
All 52 commands completed, all observer journals closed, the pending-call list
was empty, original HID returned and the original save/normal-OFF sequence
completed. The starting checkpoint remained unchanged. This is a new complete
run; it does not change the interrupted r21 run's outcome.

The sequence explicitly defined `a=7`, then started
`det(float(2*unit(12)))` using F1. The actual foreground GUI `key_wait(100)`
returned F1 exactly once. After the evaluator completed a genuine 512-byte
numeric backing write, the actual same-engine `key_wait(0)` returned ON/C
exactly once. Separate pinned-model input trace records confirm one press and
one release for each request, with no retries. QMP acceptance alone is not
used as proof of either delivery or consumption.

The cancelled evaluator returned status 6, zero charged live bytes and the
message that previous bindings were preserved. Its numeric store and retained
owner pointers were zero; its scope retained only the 100,431-byte engine.
The two completed writes contained the first 1,024 bytes of the requested
1,152-byte binary64 `2 I` matrix, and the one completed read matched the last
successful write to its backing slot. The remaining matrix page was not
required to reach backing storage before cancellation. The quota-owned page
cache and metadata used 1,232 bytes and were released. No determinant result is
claimed for this cancelled evaluation.

| Allocation layer within the cancelled evaluation | Entry / observed peak / return |
| --- | ---: |
| API requested bytes | 100,431 / 112,846 / 100,431 B |
| Original requested bytes | 202,257 / 215,432 / 202,257 B |
| Temporary successful allocation / release pairs | API 6 / 6; original 15 / 15 |
| Observed allocation failures | 0 |

The API and original layers are nested and must not be added. The evaluator's
own charged peak was 8,136 bytes. Bounded physical samples at engine entry and
return both showed 60 locked and 15 not-locked pages; these samples establish
neither an unsampled physical peak nor a heap allowance.

The next calculation returned `8` for `a+1`, proving recovery with the explicit
prior binding. A subsequent `1/3+1/6` returned `1/2`. Opening and cancelling the
Home preview preserved that expression and result. A second preview followed
by explicit Send copied the static result, completed application and Core
retirement, and only then performed the unique original Home insertion.
The visible original edit contained `1/2` without executing it. Its capacity
was zero at the initial cold Home observation and 32 after normal entry into
the application; these are different lifecycle points, not an invariant
capacity assumption or a private buffer modification.

The unchanged 16 KiB application stack passed the actual loader's guard,
returned-SP and saved-register contract. Across 1,900 observed call boundaries,
the lowest sampled SP implied at least 2,464 bytes used and 13,920 bytes
remaining at that point. This is not a stack watermark and does not bound an
unsampled deeper frame. The separate production-ARM stack observation above
remains a different kind of evidence.

The independent key/data/Home audit streamed the complete wire journal and
rechecked selected raw CPU snapshots, callback arguments, native UTF-16 reads,
result bytes and release ordering. Its SHA-256 is
`6fd93ad601151558f22e61a98f684b5c1641c0b49522919b693952a4fb73e04e`.
A separate memory audit verified 2,321,720 contiguous wire records, 352 sampled
memory reads and the complete 40,559-byte AXF plus 60,055-byte Core erasure and
release; its SHA-256 is
`fc39ccdc4bb285d5a4aa278b8916b9ed91f78d97360dee923b02907a6fad18d1`.
The compressed healthy checkpoint was read to EOF and matched the original
138,412,032-byte medium before any duplicate was removed. No physical-device
test or original-OS validation of the corrected complex integral is implied.

## Complete mathematical, natural-input and session sequence

The subsequent r24/Core `0x30125` original-OS model sequence completed all
280 commands, 26 evaluator invocations and three application launches. It used
the exact AXF, engine, UI and rules identified above, starting from the preceding
normal-OFF checkpoint. The final original save/OFF completed, all journals
closed, no call remained pending and the input checkpoint was unchanged.
The original-OS evidence for the capability correction is now closed by this
separate run; the earlier interrupted and host-only records remain unchanged.

| Actual calculation | Independently checked result |
| --- | --- |
| Inverse of `((1,2,0),(0,1,3),(0,0,1))` | `((1,-2,6),(0,1,-3),(0,0,1))`; multiplication by the input gives the identity |
| `det(((2,1,3),(0,4,5),(1,0,6)))` | `41` |
| `inner(((1,2),(3,4)),((5,6),(7,8)))` | `((19,22),(43,50))` |
| Both `roots` and `solve` for `x^3-6*x^2+11*x-6` | All three distinct exact roots `(1,2,3)` |
| `integral(x^2*exp(x),x)` | `2 exp(x) - 2 x exp(x) + x^2 exp(x)` |
| `integral(x*sin(x),x)` | `sin(x) - x cos(x)` |
| `integral(1/(1+x^2),x)` | `arctan(x)` |
| `100!` and `200!` | Every one of their 158 and 375 decimal digits |

Independent SymPy differentiation of all three **actual returned** integral
strings produced zero residual against their respective integrands. The guest
also returned zero for the derivative identity involving `integral(x*sin(x),x)`.
Guest counter durations were 11.770383, 3.732352 and 0.751338 seconds for the
three integrals in table order. These are instrumented model durations, not
physical-device timings or an I/O-policy A/B comparison.

The shared natural-input UI built `1/3` as a fraction and `defint(x,x,0,1)` as
a bounded integral; their actual evaluator results were `1/3` and `1/2`.
The exact matrix result rendered as a complete bracketed 3 by 3 matrix.
For `100!`, all 158 digits fit the ordinary result pane; expanding the natural
input pane changed the same result to two pages, with the last 38 digits on
page two. Both navigation clamps, Save followed by UI reload, and exact
158-character result reuse passed. The 375-digit `200!` occupied three pages;
all three pages, including their white cells, were checked against independent
integer arithmetic and glyph bitmaps. Recall retained the entire result.
Attempting to reuse that result beyond the 256-character input capacity
preserved the existing expression and answer.

The variable sequence distinguished result recall from restoring a record's
variables. After `a=7` and then `a=9`, recalling the old result `8` left a new
`a+1` equal to `10`; explicitly restoring the old record's variables made it
`8`. Division by zero preserved that binding and the next calculation still
returned `8`. Saving the 48 KiB choice and full `200!` result, exiting, selecting
Chinese and launching again restored the choice, complete history and variable.
Restoring 32 KiB and cancelling a later choice preserved 32 KiB, which remained
saved on the third launch. This is workspace selection and persistence evidence;
it does not establish that a 48 KiB allocation ceiling is fully obtainable.

All 26 engine returns had zero evaluator live bytes, no numeric-pager store,
files, child scopes, threads, mutexes or cleanup error, and only the exact
100,431-byte engine allocation in the application scope. Every observed API
and original allocation interval returned to its entry count, with no rejected
allocation. The largest interval was the exponential-polynomial integral:
API requested bytes were 100,431 / 116,845 / 100,431; original requested bytes
were 202,257 / 218,887 / 202,257. Its evaluator-charged peak was 12,540 bytes.
These layers are nested and must not be added. Engine physical sampling was
intentionally disabled for this long mathematics workload; no physical peak
or available-heap inference is made. Final Core release was separately observed
with 15 primary-free, 67 not-locked and 8 locked pages.

All three actual invocation guards, returned SP and saved-register contracts
passed with the unchanged 16 KiB stack. Across 20,256 call-boundary SP samples,
the lowest observed point used at least 3,056 bytes and left 13,328 bytes.
These are sparse observations, not a continuous stack watermark.

The independent audit verified all 5,266,248 contiguous wire records, 75 selected
CPU entry/return pairs, 109 actual result-state copies and 18 coherent native
framebuffer/LCD cases. Its SHA-256 is
`3ffe53ccf692a10616a29780fdf23f5546edab5dc64542c039bdf6662ffb6d3d`.
A separate module replay compared all 57 actual overlay loads against their
exact relocations: 3,533,376 code/data bytes and 800,752 fresh-zero BSS bytes.
The independent memory audit also checked 196 CPU boundaries, 384 snapshot
reads and all 181,732 erased bytes across three supervisors and the final Core;
its SHA-256 is
`b5957cf9a6d2a339bc538cf45a136734d838e2cde411487b1a0064a52bb1f867`.
The healthy checkpoint was fully decompressed and compared with the original
medium twice before deleting its duplicate raw copy. This remains model
evidence; physical-device acceptance and a new cold-original-list reader are
separate work.
