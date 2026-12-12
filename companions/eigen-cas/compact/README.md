# Compact Eigen CAS phase profile

This is a separately distributed GPL-2.0-or-later Eigenmath derivative. It uses
the public Aspex ABI and optional executable-memory service v1. The Runtime
does not link the GPL engine. The complete corresponding source and the GPL,
MIT, newlib and GCC runtime notices must accompany a binary distribution.

The supervisor is an ordinary independent AXF with a 16 KiB stack. It alternates
between the natural-math UI module and a fresh engine module. Before returning,
the UI exports plain values and clears every borrowed tree, surface and painter
pointer. Before returning, the engine exports replayable definitions, clears
interrupt and host callbacks, and frees every expression object. No AST, symbol
string, function pointer or module-owned buffer survives unloading its module.
The supervisor owns final stock-UI restoration; intermediate redraws present
the application surface without restoring the stock UI.

Session and editor-draft loading and saving run in a separate synchronous
`persistence.axrt` phase. The supervisor lends the complete source, definitions,
checkpoint and view only for that call, then unloads the phase before editing
or calculation. Only the scalar session generation stays in the supervisor;
legacy selection and matching draft validation complete within one load call.
The existing dual-slot records, failure receipts, history and workspace limits
are unchanged. A retained module allocation after unload is terminal and goes
to Core scope cleanup. This removes cold persistence code from the resident
application without reducing the 4096-byte answer or the 16 KiB stack.

The engine keeps exact rational and arbitrary-precision integer arithmetic,
expansion, supported factorization/simplification, differentiation, supported
integration, polynomial roots, matrices and binary64 numerics. `dsolve(F,y(x),x[,C])`
adds certified first-order linear scalar equations with an explicit real domain;
see `ODE.md` for the leading-coefficient, constant and proof requirements. `solve(expr,x)`
is an explicit alias of polynomial `roots`; it is not a general equation solver.
All 10,000 original prime values are reconstructed from exact sparse anchors.
All 161 integral rules are retained in a checked resource. Rule buffers belong
to individual call frames, including nested integration. A failed pattern is
collected after dropping only its finished temporary roots. Atom blocks grow
only when collection cannot recover a free atom.

The intrinsic constants `pi` and `exp(1)` are protected, like `infty` and
`minfty`. Assigning to them, defining a function with their symbol, or using
them as loop variables reports `pi and exp(1) are reserved constants`. This is
an intentional compatibility change: rebinding an intrinsic constant could
make integration rules produce a mathematically incorrect result. Imported
sessions that attempt such a binding fail explicitly and retain their saved
bytes; the engine does not silently discard the record. The ordinary user
variable `e` is distinct from intrinsic `exp(1)` and remains mutable.

Rule matching checks whether a candidate's pattern or conditions contain an
explicitly excluded operation before evaluating that candidate. Such a rule
cannot match an evaluable compact-profile input, and does not block later
supported rules. Answers are checked by ordinary evaluation only after a rule
matches: an answer requiring an excluded operation still fails explicitly.
The original resource bytes and rule order are retained.

The engine also collects at every 64th atom allocation, at the existing
`alloc()` collection boundary. This reclaims unreachable rationals and their
separate big-integer allocations before an atom block becomes full. The same
registers, saved evaluator frames, operand stack and symbol bindings remain
roots; allocation failures do not initiate collection from arbitrary `malloc`
call sites. The counter resets with the engine. This internal build policy does
not change numeric precision, supported operations or the allocation budget.

Integer power uses left-to-right binary exponentiation so only one growing
power and the original base remain live. Multiplication accumulates a 64-bit
product, existing limb and carry directly into the output; their maximum sum
is `2^64-1`. It no longer allocates a full temporary product row. Remainder
division retains the existing quotient estimates and subtractions but omits
the complete quotient array that was never consumed. These are general bignum
operations, without expression-specific modular-power shortcuts. Existing
signed values, cancellation polling, allocation accounting and whole-engine
failure cleanup remain in use.

Large finite floating-point determinants try a quota-charged binary64 RAM
buffer first, then an optional explicit page store with a cached pivot row.
An allocator or quota refusal selects the smaller fallback without repeating
the expression or increasing its ceiling. Exact rational/symbolic paths retain
the existing representation and algorithm. The entire numeric buffer or page
cache, metadata and row cache count toward the selected work budget, and the
original allocator can still refuse them. See [PAGED-MATH.md](PAGED-MATH.md) for operation order, the extra engine
page, full-application cleanup on permanent failures, and evidence boundaries.

Hermite, Laguerre and Legendre polynomials now retain their upstream exact
recurrences, including generalized Laguerre parameters and associated Legendre
orders. The symbolic Hermite derivative is also retained. This restores three
previously excluded operations; it does not replace their exact arithmetic
with a numeric approximation. The tested module requests 102,783 bytes (26
requested 4 KiB pages), 1,656 bytes more than the adaptive-determinant-only
module. That additional resident page must be included in original-OS memory
acceptance, even for expressions that do not call these functions.

The [capability receipt](polynomial-evidence.json) covers 112 exact rational
checks against independent finite coefficient sums under ASan/UBSan, plus the
full engine contract. The production-ARM capacity contract verifies closed-form
Hermite, generalized Laguerre and associated Legendre identities under both
32 and 48 KiB ceilings, with zero remaining evaluator owners. Those selected
identities peak at 7,132, 7,456 and 7,131 charged bytes respectively. Larger
orders remain subject to the ordinary work, stack and allocation limits.

The supported exact and approximate special functions include `Gamma`,
`erf`/`erfc` and the Bessel functions within the domains documented in
[SPECIAL-FUNCTIONS.md](SPECIAL-FUNCTIONS.md). Real symmetric numerical
eigensystems use the optional module described in [EIGENSYM.md](EIGENSYM.md).
Gaussian `invg` accepts square real numerical matrices: pure rational input
keeps exact elimination and binary64 input uses the same certified path as
`inv`. Symbolic Gaussian pivot conditions are rejected explicitly; ordinary
symbolic `inv` remains available through its adjugate/determinant path.
Differential-equation solving (`dsolve`) now uses the certified first-order
linear adapter in `ODE.md`;
see the [capability audit](EXCLUDED-OPERATIONS.md). Plot-range and
vector helper startup definitions are still omitted. Rules whose answers
require an unsupported mathematical domain can therefore fail. General
rational-expression cancellation and arbitrary integral solvability are not
promised. The symbol table has 256 slots; the small-integer free cache retains
32 blocks. These are bounded capacity/cache choices and do not reduce numeric
precision. A full symbol table or large expression reports a bounded error.

Each evaluation starts by replaying the previous serialized session. Its new
definitions replace that session only after successful evaluation and export.
Cancellation, allocation failure, parser/work limits, unrepresentable session
values and export overflow preserve the previous serialized bindings. The
answer buffer is reused for candidate export while a bounded copy preserves the
computed answer. This avoids a second 4 KiB temporary checkpoint. Session files
use alternating generations with lengths and CRCs through direct public file
I/O; a close error never advances the live save receipt.

Ordered lists and complete tensor shapes are described in [VALUES.md](VALUES.md).
Math → List creates an ordered value; Functions → Lists provides length,
one-based item selection, append and concatenation. Lists may contain scalar
expressions, strings, vectors, matrices or other lists. Matrix construction
accepts one to six rows and columns and preserves each axis, including 1×1,
1×N and N×1. The original-object importer preserves numeric lists as lists and
single-axis matrices as matrices; it still copies at most sixteen numeric
cells and never modifies an original object.

For a natural Equation or System template, Calculate first wraps the complete
expression in Solve and focuses an empty unknown field. Enter the variable
name, or one name per system field using Right, then press Calculate again.
The initial wrapping is one undoable edit. Existing bindings for the chosen
unknowns do not substitute their current values into the problem. A system
uses the exact linear solver; unsupported, inconsistent or underdetermined
systems report an error. A scalar equation retains the polynomial solver;
general bounded numeric solving still requires explicit interval endpoints.

New typed sessions, drafts and complete histories use the `session2.*.cas`,
`editor2.*.cas` and `history2.*.cas` namespaces. Their explicit file versions
prevent older readers from replaying a typed value as an ordinary function.
Old files remain read-only migration and downgrade checkpoints. A valid new
lineage takes precedence; these checkpoints are not merged across versions.

The UI keeps eight complete successful calculations with their answers and
replayable variable snapshots. Checked dual-slot history files survive launch;
Recall leaves current variables alone and Vars explicitly restores a snapshot.
The UI uses an explicit 115,200-byte page store with nine 512-byte cache pages.
If that allocation is refused and cleanup has completed, it falls back to one
512-byte page without changing history capacity. Backing storage is opened only
on the first spill; short histories can remain entirely in the owned RAM cache.
The UI closes any temporary file and releases every cache/allocation before
returning. No history code, handle or cache is resident in the calculation phase.
[NOTEBOOK.md](NOTEBOOK.md) documents bounds, storage checks and failure handling.

For ordinary calculator input, Enter evaluates exactly; Shift then Enter requests
a numerical approximation. The calculator's decimal-log template serializes as
`log(argument)/log(10)`, whereas typed `log(argument)` is the natural logarithm.
After a successful calculation, Shift then Down changes between input and result
focus. With the result selected, F1 switches the saved exact answer and its
decimal display without reevaluating the input. Follow the visible footer:
Shift+Down is a toggle, not an unconditional selection of the result.

F6 from the calculation screen saves the session and the current editor draft,
including an unfinished natural template, and exits. On reopening, the saved
draft and previous result are restored separately; an incomplete new fraction
does not replace the previous answer. A save error remains visible and requires
an explicit second F6 to exit unsaved. Shell Settings can select English, Chinese,
or Follow original OS. The latter follows the original calculator's language;
an explicit English preference remains English even when the original OS is
Chinese. See the [product evidence](../../../docs/development/cas-product-evidence.md)
for the separate Rev17818/Core137 and earlier Rev19148 acceptance boundaries.

The current Rev17818/Core137 combination also completed a focused original-OS
model check of `eigenvec(((2,0),(0,3)))`, `Gamma(0.5)` and `erf(1.0)`, producing
`((1,0),(0,1))`, `1.772453851` and `0.8427007929`. The three numerical modules
loaded with original allocation requests of 6,567, 9,567 and 7,855 bytes,
including scope headers, then unloaded and released successfully. Their
descriptors cleared before normal application/Core exit and SAVE/OFF. The
normal-OFF successor SHA-256 is
`7f08e3a668a627e732950497a53ffa2baae80be4a9aab09b46658ba30975ec45`.
Two earlier input-plan attempts stopped before the intended calculations; the
successful run used confirmed interface transitions and checked complete inputs.
The linked evidence preserves those failures and the separate closing receipts.

日常输入按 Enter 求精确值，先按 Shift 再按 Enter 求数值近似。计算器的 log 模板
表示常用对数；手动输入的 `log(x)` 表示自然对数。Shift、下方向键在输入和结果间
切换焦点，结果被选中后按 F1 切换精确值与小数显示。F6 保存会话和未完成的自然
输入草稿后退出；保存失败时先显示错误，再次按 F6 才会放弃保存退出。语言可在
Shell 设置中选择“跟随原系统”；原系统为中文时，显式选择的 English 不会自动改变。
当前 Rev17818/Core137 组合还实际通过上述特征向量、Gamma 和 erf 三项，模块装入、
释放及正常保存关机均已记录。此前两次输入计划失败仍单独保留，不能合称一次自动
流程全通过；详情及关闭凭据见产品验收文档。

The declared stack remains 16 KiB. Production engine allocation budget defaults to
32 KiB; Tools → Memory offers an explicit 48 KiB setting for larger calculations.
Save keeps this choice in the existing CRC session record. Older sessions and
invalid preference records use 32 KiB. The choice is an allocation ceiling,
not a claim about free physical RAM. Allocation remains lazy and an original
allocator refusal still preserves variables and returns to the UI. No automatic
retry changes the selected budget or repeats an expensive calculation.
The baseline Core 0x30121 original-OS model capacity comparison, before these
bignum changes, reached an original allocator refusal at both limits for
`mod(2^100000,97)`: the failed public API
request was 8,263 bytes, before the configured quota was reached. Both selections
returned to the UI, preserved `a=7`, calculated `a+1` as `8`, released all owners
and completed normal OFF. The separate modeled-provider ARM success at 48 KiB
therefore does not demonstrate that capacity in the original OS. The optimized
engine subsequently reached a larger 12,567-byte public request on the same Core
and healthy seed, but that request was also refused at both limits. Recovery and
normal OFF passed. See the [product evidence](../../../docs/development/cas-product-evidence.md)
for the exact build identities and observed memory boundary.
Parser nesting is 64, the evaluator stack is 500 pointers and the work
limit is one million cooperative polls. ON/C cancels and F6 requests cancellation
followed by save/exit. Polls occur every 64 work checks; they are not a hard
instruction/time deadline. The allocator and original OS may refuse a request
before the configured budget is reached.

Every AXRT resource has a pinned version, extent and CRC. The SDK loader checks
header fields, ranges, sorted unique relocation sites and targets, closes its
file, zeroes BSS, then calls the public owned-memory cache publication service.
Missing publication support is an error. Leaf math modules return a value and
unload before the engine resumes. The loader owns no asynchronous callbacks.

When the optional Home-input capability is present, Tools → Home offers a
confirmation for a complete successful result of at most 30 printable ASCII
characters. Confirming saves the session before leaving; a save failure returns
to the CAS UI. After every phase and history owner has closed, the supervisor
returns a borrowed pointer into its own static answer storage. Core copies that
text before releasing the AXF, and the optional Bootstrap provider rechecks the
empty original Home input after Core has unloaded. It never presses Enter or
stores a variable. Invalid, long, multiline or failed results remain in CAS.
The ordinary Home-probe flow has separate original-OS model evidence for a cold
start, exact visible unevaluated `1/2`, nonempty refusal, cancellation and normal
OFF. The integrated CAS flow also passed on its exact Core 0x30121 build:
Chinese native-font confirmation, cancellation preserving the complete result,
explicit Send, complete application/Core release, visible unevaluated `1/2`,
HID recovery and normal OFF. The failed-save retry and both language layouts have
host contracts; the complete final-platform suite remains separate.

Build from the repository, with the verified upstream snapshot already present
and a fresh output directory:

```sh
python companions/eigen-cas/compact/build.py --output build/cas-compact --jobs 4
python companions/eigen-cas/compact/check_format.py
python companions/eigen-cas/compact/check_runtime.py
python companions/eigen-cas/compact/check_session.py
python companions/eigen-cas/compact/check_ui.py
python companions/eigen-cas/compact/check_notebook.py
python companions/eigen-cas/compact/check_notebook_arm.py --out build/cas-notebook-arm
python companions/eigen-cas/compact/check_engine.py build/cas-compact
python companions/eigen-cas/compact/check_special.py build/cas-compact
python companions/eigen-cas/compact/check_display.py build/cas-compact
python companions/eigen-cas/compact/check_limits.py build/cas-compact
python companions/eigen-cas/compact/check_paged_math.py build/cas-compact
python companions/eigen-cas/compact/check_polynomials.py build/cas-compact
python companions/eigen-cas/compact/check_paged_arm.py build/cas-compact --out build/cas-compact/paged-arm-contract
python companions/eigen-cas/compact/check_bigint.py build/cas-compact
python companions/eigen-cas/compact/check_supervisor.py build/cas-compact
python sdk/tests/check_overlay.py
python companions/eigen-cas/compact/check_phase.py build/cas-compact
python companions/eigen-cas/compact/check_phase.py build/cas-compact --offset 4096
python companions/eigen-cas/compact/check_capacity.py build/cas-compact --out build/cas-compact/capacity-contract
python companions/eigen-cas/compact/check_capacity.py build/cas-compact --special --out build/cas-compact/special-contract
python companions/eigen-cas/compact/check_capacity.py build/cas-compact --limits --out build/cas-compact/limit-contract
```

Set `ARM_SYSROOT` to the pinned GCC 14.2.1/newlib `usr` directory when it is not
at the repository's toolchain location. The builder records source, library,
ELF and resource identities. Install `eigen-cas.axf` under `/Apps` and every file
from `resources/` under `/Resources/CAS`. Resources and AXF form one matched
bundle; do not mix versions. A standalone corresponding-source archive selects
its included `aspex-sdk-snapshot` automatically.

`--upstream PATH` can select an existing verified snapshot. Only files listed in
`SOURCE.json` are copied, and every SHA-256 must match before port preparation.
The builder refuses an existing output directory, records commands in a stable
order, and limits both compilation and LTO to the selected 1–4 jobs. Build receipts
bind the fixture ELF and all resource bytes; the ARM checker rejects an ELF from
another build. CI downloads only the checksum-pinned public source, then runs the
same build, all host contracts and both ARM allocation bases in a separate
companion lane. It does not publish CAS binaries in the platform package.

The ARM contract runs actual ARM926 instructions, actual AXRT parsing,
relocations, publication calls and unloads, at distinct allocation bases, with
an unmapped guard below the exact 16 KiB stack. Its OS allocation, file and cache
services are modeled. It reports every phase's peak allocation and final
ownership. Separate original-OS and physical-device evidence is required for
those environments; the fixture is not a cache-coherency or LCD acceptance test.
Passing also requires all 28 recorded evaluation cases, a balanced stack on
return, no live allocation and no open file. Failure-path publication checks
remain inside the compiled C contract.

The engine's private allocator groups small objects into 1,984-byte public API
requests, with exact larger requests when necessary. It coalesces adjacent free
blocks, grows `realloc` in place when possible, and releases an arena as soon as
its last object is freed. The selected Eigenmath budget still charges every live
object and its tracking header; arena alignment and spare capacity remain
additional real memory demand. The tracking header uses explicit alignment
instead of storing an unused `max_align_t` object. The supervisor retains its
existing direct allocator, and the engine registers no deferred callbacks.
Allocation failure preserves the previous session. These changes reduce public
allocation count and metadata; they do not infer malloc
availability from a free-page counter. The host allocator contract checks
misaligned provider addresses, failed expansion, coalescing, repeated lifecycle
cleanup, provider release errors and 50,000 bounded randomized operations.
Ordinary contract evaluations use the same 32 KiB engine allocation budget as
the default supervisor setting; the deliberate 256-byte allocation-failure case remains separate.

The separate `check_capacity.py` gate runs the same production engine and leaf
math modules at both selectable limits. `mod(2^100000,97)` must return exactly
`61` at both limits. The pre-optimization build's 32 KiB quota OOM is retained
as the baseline, not treated as a required failure after reducing temporary
allocations. The larger `mod(2^150000,97)` must report quota OOM at 32 KiB and
exactly `1` at 48 KiB, using more than 32 KiB of charged engine allocations.
The 13-case gate also checks an assignment followed by OOM, cancellation,
an injected public allocator refusal, restored `a+1` results, explicit return to
32 KiB, a guarded 16 KiB stack, and zero remaining owners after every case.
The provider is synthetic; these results do not establish original-OS capacity
or physical-device margins. Completed cases are written separately so a host
instruction limit cannot erase earlier observations.

`check_bigint.py` compares the exact generated multiplication, power and remainder
functions to 478 independently computed Python-integer cases. It includes signed
operands, zero, maximal carries, limb boundaries, powers with the full unsigned
exponent range for -1/0/1, every allocation-failure position in three selected
operations, cancellation and subsequent reuse. ASan/UBSan check the same C++
functions and their actual bignum allocator with faulting host storage; their
host byte counts are not physical memory measurements.

The generated-engine host contract separately applies AddressSanitizer and
UndefinedBehaviorSanitizer to exact mathematics, matrices, nested calculus,
typed session export/replay, cancellation and successive allocation-failure
positions with recovery. Host pointers and libc differ from ARM, so that
contract uses the port's 512 KiB host budget and host libm; its memory figures
are not target-memory measurements. The ARM phase contract uses the actual
compact allocator and leaf math modules with the 32 KiB production budget.

On the 28-case ARM phase fixture, collection intervals 16, 32 and 64 all pass.
For `expand((x+1)^4)`, intervals 32 and 64 both lower peak public allocations
from 111,952 to 108,032 bytes (including the engine module), while interval 16
uses 106,048 bytes. Their total executed basic-block counts rise by 39.8%,
18.0% and 7.7%, respectively, over collection only at exhausted atom slots.
The selected 64 interval retains the same overall peak public allocation as
32, with fewer scans. These are deterministic instruction-emulator counts,
not hardware timing, original-OS allocation guarantees or physical-page counts.

The separate [rule-file I/O comparison](rule-io-evidence.md) covers two complete
original-OS model trials on the same Core `0x30125` and healthy seed. The
production sequential stream consumes the same 96 rules/6,721 bytes for
`integral(sin(x),x)` with 99 direct file-service calls instead of 480. It includes
all three observed guest intervals, requested-byte ledgers, normal OFF and the
preserved failed observer attempt, with explicit virtual-clock limitations.

After both ARM checks pass, create a matched binary and corresponding-source
distribution with a fresh output directory:

```sh
python companions/eigen-cas/compact/bundle.py --build build/cas-compact --out dist/cas-compact
```

The ZIP contains the AXF, all matching phase and mathematical resources, the full source archive and the GPL,
MIT, newlib and GCC notices. The source archive includes the pinned upstream,
port and compact generators, exact generated engine/rules, SDK compilation
inputs, toolchain/dependency locks and the modeled ARM receipts. Packaging
extracts that archive outside the repository, rebuilds with the selected pinned
compiler, reruns its host contracts, and requires identical AXF, application and
contract ELFs, resources, generated engine and profile before writing the final
package. It rejects changed source, mismatched binaries and unlisted resource
files. Public archives contain no firmware, original-OS state or raw observer
logs. CI runs the same isolated rebuild; its companion artifact includes the
source archive and remains separate from the platform artifact.

The calculation controls introduced in phase `0x10006`, exact/decimal semantics, variables,
2D history, syntax locations and numeric-key acceptance inputs are documented in
[PRODUCT-UI.md](PRODUCT-UI.md).

Phase `0x10007` adds the optional real symmetric numerical eigensolver through
a versioned host callback, preserving the UI POD and Core API. The complete
resource set now has 27 files: 26 identity-pinned AXRT modules and the integral
rules. [EIGENSYM.md](EIGENSYM.md) describes mathematical limits, transactional
D/Q/Ans publication, module lifecycle failures and measured full-arena bounds.
[DECIMAL.md](DECIMAL.md) describes exact binary64 input rounding and stable
session replay. CI and the isolated corresponding-source rebuild execute the
independent leaf oracle, full engine/ARM eigensolver phases and bit-level
decimal replay checks before packaging these resources.

### Editor checkpoint lifetime

Private phase version `0x0001000a` keeps the natural editor's full 8192-byte
serialized checkpoint capacity. Its buffer is owned by the supervisor rather
than embedded in the always-resident view. Before UI entry the supervisor grows
the buffer to full capacity. Between UI and engine phases it retains the exact
used bytes plus their terminator; an empty checkpoint needs no allocation.
Neither the source, session, answer nor 32/48 KiB engine limits change.

The UI borrows that full buffer only until its synchronous return. The engine
receives a null checkpoint pointer and rejects a nonnull one before evaluation.
Saved draft encoding is unchanged. A failed shrink allocation preserves the
existing bytes and capacity; a failed grow exits without entering another UI.
Any failed release transfers remaining cleanup to Core and forbids another
phase. This is explicit allocation lifetime management, not transparent paging,
and it does not promise that every full-size editor state fits available RAM.

The buffer's 8192-byte API payload is not a physical two-page promise: scope
and original allocator headers can make it occupy three 4 KiB pages. A measured
11-page resident AXF plus that full buffer can therefore use 14 pages during UI,
versus the earlier 13-page AXF with its embedded checkpoint. Engine-phase savings
must be assessed alongside UI tree/undo/history peaks, and a failed shrink keeps
the larger owner. Original-OS page observations are required for acceptance;
synthetic API byte counts alone do not establish physical availability.

The source and serialized definitions also have supervisor-owned buffers. Each
has its complete 4096-byte capacity during UI/save. Between phases the owner
retains its terminated contents; the engine validates the borrowed extents.
Session export first completes in the existing answer scratch space. If the
export outgrows the borrowed session, the engine returns an exact public-API
allocation and leaves the old owner unchanged. The supervisor commits that
replacement only after engine retirement. Failed allocation or evaluation
preserves the prior session; release failure remains terminal. The answer and
16 KiB stack retain their existing sizes. Full UI allocations include original
allocator headers, so physical UI and engine peaks require separate measurement.

After a successful exact session export, decimal formatting is the terminal
engine operation. `eigen_finish_answer` reuses that phase's atom/integer pools
instead of allocating a second set solely to preserve an AST that is about to
be retired. Its pure-display and finite-result checks remain active. The caller
retains the exact answer text and complete serialized session, restores the text
if rendering fails, and destroys every evaluator allocation before returning to
the UI. The public read-only `eigen_display_answer` API keeps its independent
pools and existing state-preservation contract.

The ARM symbol table still has 256 entries. Each symbol stores its binding in
the existing padding at byte 12 of its 16-byte atom, and its argument list in
the second union pointer, which symbols do not otherwise use. Compile-time
checks enforce that ARM layout; the 64-bit host keeps a separate binding table.
Initialization visits the same complete ordered symbol names using compact
offset/index tables. The four sorts of atom pointers use iterative heapsort,
with no temporary allocation or recursive stack and worst-case O(n log n) work.

The Bessel and numerical root/eigenvalue leaves rebuild a small, unchanged
subset of newlib 4.5.0.20241231 from `../newlib-math/`. Its source manifest binds
every file to the same archive already pinned for the toolchain, and includes
the complete newlib notices. Function sections and ordinary size-oriented LTO
remove unused routines that otherwise share archive objects; there is no fast
math, replacement approximation, or change to the public newlib wrappers.
These source files and their identities travel in the corresponding-source
bundle, so rebuilding needs no additional network download.

This makes the J/Y leaves four original 4 KiB pages and numerical roots two
pages in the current ARM build. The root leaf requests 8,167 bytes before the
16-byte public allocation scope. The original large-allocation path rounds
that 8,183-byte request to two pages; its separate small-pool growth overhead
does not apply. Exact resource identities, actual original-OS availability,
and full release are still checked for the combined application candidate.
