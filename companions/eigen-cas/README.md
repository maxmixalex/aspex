# Independent Eigen CAS companion

This is a separately distributed **GPL-2.0-or-later** Eigenmath derivative for
Aspex. It is **not the Eigenmath Prizm port by gbl08ma at tny. internet media**.
The engine is pinned to `gbl08ma/eigenmath` commit
`8be989f00f2f6f37989bb7fd2e75a83f882fdc49`. The Aspex Runtime/Core does not link
this engine. The port, application and build/check scripts in this directory
are GPL-2.0-or-later (see `eigenmath-port/LICENSE`). `sdk/src/ax_mathui.c` and `ax_mathdoc.c` are optional MIT libraries
with neutral public types and no engine AST or stock-OS address dependency.

这是单独发行的 GPL CAS 应用，不属于 Runtime/Core，也不是原 Prizm 应用。
正式分发 AXF 时应同时保留本目录生成的完整对应源码包、GPL/MIT 许可证和
newlib/GCC 运行库声明；不能只提供下载上游源码的链接来替代对应源码包。

The repository maintains only the port, generator, application and pinned source
index. It intentionally does not vendor generated engine copies or upstream
binaries. A distribution source archive contains the actual pinned text sources,
all modifications as the generation script, port/application source, exact MIT
SDK source, licenses and build/check scripts. No Prizm binary library, libfxcg,
libstdc++, C++ exceptions, RTTI, firmware or NAND image is linked or packaged.

## Current behavior

The existing Eigenmath core supports exact rationals, large integers,
polynomial expansion/factorization/roots, symbolic differentiation, supported
integrals, matrices and floating approximations. It is not a general-purpose
`solve`: `solve(x^2-2,x)` remains symbolic. Nor does the tested simplifier cancel
every rational expression. Integral/factorization examples do not establish
that arbitrary inputs are solvable.

The legacy `redraw`/`managed_redraw` functions restore the original UI; they
must only be used on exit. They do not present an application frame. The earlier
`f05f3c0b...` fixture incorrectly treated restoration as presentation; actual
stock-OS observation invalidated that assumption. The corrected app requests
optional display service ID 5 after finishing each raster. Present retains the
managed surface lease; AX_OK says the original request returned, not that LCD/DMA
completed. With ABI 1.7 or an unavailable service, original periodic refresh
remains in use. It never substitutes legacy redraw for present. Actual LCD
acceptance remains separate from these request and lease checks.
The GUI maps a software Mono1 raster to logical 0/7 line calls, with fixed
6×7 ASCII glyphs; no physical gray-level claim is made.

Input has 256 bytes. Natural templates support fractions, powers, roots, 2×2
matrices, definite integrals and sums. Left/right move across text/field edges;
Edit mode adds up/down field navigation. A separate matrix builder creates
2–6 rows and columns, then exact source-span replacement edits any cell. The
bounded syntax renderer displays supported results in two dimensions and
supports parent/child/sibling selection and source-exact reuse. Unsupported
syntax or layout limits retain the original textual result; F3 in Result mode
switches to paged text. There is no silent conversion of an unsupported result.

The eight most recent input expressions can be recalled. History is written as
comment records in the same checksummed generation as saved definitions. If all
history cannot fit beside the definitions, the app saves definitions and says
that history did not fit. This is bounded command history, not an unbounded
result notebook; results themselves are not stored across launches.

| Control | Behavior |
| --- | --- |
| F1 | Evaluate the current input |
| F2 | Insert the selected character/template, or perform the current mode action |
| F3 | Backspace; in Result mode toggle math/text view |
| F4 | Cycle Char → Functions → Result → Math → History → Edit → Matrix |
| F5 | Save session definitions and fitting history |
| F6 | Save and exit; after a save error, F6 again exits unsaved |
| ON/C while idle | Clear input |
| ON/C during calculation | Cooperative cancellation, followed by attempted variable rollback |
| F6 during calculation | Cancel, attempt rollback, save and exit |
| Char/Functions/Math mode Up/Down | Select a character or template |
| Result math / Edit text mode arrows | Up parent; Down first child; Left/Right sibling |
| Result mode F2 | Copy the exact selected result source into input |
| History mode Up/Down and F2 | Select and recall input |
| Edit text mode F2 | Mark the selected source span; next insertion replaces it |
| Edit natural mode arrows / F2 | Navigate fields / clear selected field for replacement |
| Matrix mode arrows / F2 | Up/Down rows, Left/Right columns / create zero-filled matrix |

This palette-based mapping works through the current public key interface. It
is not a claim of complete HP physical-keyboard or Unicode math input support.

From fresh launch, F1 evaluates `1/3+1/6` to `1/2`. For an editable 2×3 matrix:
F4 six times, Right, F2, Down twice, F2, Down five times, F2, F1 gives
`((5,0,0),(0,0,0))`. To reuse the numerator of `1/2`: F4 twice, Down, F2.

## Failure and persistence boundaries

The engine has a 256 KiB charged-allocation budget and one million cooperative
polls. Its parser is capped at 64, its expression stack at 500 pointers, and
integer tensor-size products are checked. Interrupt callbacks run every 64
polls. These limits are not hard instruction/time bounds or a measured physical
key-cancel latency guarantee.

Before evaluation, the application exports a bounded definition checkpoint.
On error, OOM, limit or cancellation the adapter resets all engine-owned memory,
then the GUI tries to replay the checkpoint. It explicitly reports restored
variables or a cleared session. An export that cannot represent a value or fit
its buffer preserves bindings; allocation failure during export may require a
full reset and is explicitly reported as a cleared session. Ordinary evaluation
is blocked when its checkpoint cannot be made; `clear` remains available.

`session.0.cas` and `session.1.cas` are app-private relative files. Each contains
a version, generation, length and CRC32. Save overwrites the alternate slot;
load selects the newest complete valid record. Tests cover truncation/CRC
fallback, save-capacity rejection, definition/history replay and error rollback.
They do not prove physical power-loss durability or the stock filesystem's
flush semantics. Sessions are replayable definitions, not serialized heaps.
Floats use 17 significant digits and variable bindings use `quote` to preserve
save-order dependencies. Quoted/newline strings, nonfinite floats, singleton
tensor axes and overly deep values are rejected. Reflective AST identity is
not guaranteed. Internal controls and the previous result are not saved.

## Build and corresponding source

Requires C/C++, make, Python 3.12, pyelftools, Unicorn, and the project's pinned
ARM GCC 14.2.1/newlib toolchain. The source distribution already includes
`eigenmath-upstream` and `aspex-sdk-snapshot`; a repository checkout can copy a
verified existing snapshot or download pinned public text with
`prepare_upstream.py --download`.

```sh
cd companions/eigen-cas
python prepare_upstream.py --from /path/to/eigenmath-upstream
python prepare_port.py
python check_host.py
ARM_SYSROOT=/path/to/arm-sysroot/usr python build_arm.py
python check_arm.py
python check_axf_app.py
python bundle_source.py --out dist
```

Inside an extracted source distribution, first run `python prepare_upstream.py`
without `--from` to verify the included files, then use the same remaining
commands. `ASPEX_SOURCE` optionally selects a different repository/snapshot;
the exact SDK inputs are hashed and included in the bundle. `ARM_SYSROOT` must
contain `bin/arm-none-eabi-gcc`, `include/newlib` and
`lib/arm-none-eabi/newlib`. The engine's 145 generated C++ translation units are
recreated from verified source plus explicit substitutions; edit
`prepare_port.py`, not generated `eigenmath-port/src`.

`SOURCE.json` records both pinned Git blob IDs and hashes of the historically
normalized text snapshot (LF conversion plus one terminal newline). The verifier
accepts the snapshot or the exact upstream blob and checks normalization.
The GPL application has ID `0x43415331`, preview version `0x30100`, ABI/min-Core
1.7 and a 16 KiB declared stack. It does not require ABI 1.8.

`bundle_source.py` requires passing host/ARM/UI contracts for the packaged AXF,
checks that compilation inputs still match, and extracts its own archive to
verify exact engine-source regeneration. It creates AXF plus the complete
source archive, GPL/MIT/runtime notices and a source/artifact manifest. The
source and binary must remain together in companion distribution. None of
these tools mark the companion accepted on stock OS or physical hardware.

## Measured preview evidence

Baseline recovery AXF: 299,244 bytes,
`21d6f0e7be607d737f2c76da54661be6dc02a7ace3c62b7d9515611cd2520ec0`.
Its image+BSS+stack was 350,656 bytes. The previous preview with the known
restoration-as-presentation bug was 313,112 bytes,
`f05f3c0b596203428c6a161fa44d9f648a0914f454f58ef372f7be44fd06dda0`,
with image+BSS+stack 374,248 bytes. The corrected display-service build is
313,400 bytes, `c716b7b18b5e2e5582d219cfc5654c6a823e22ddef2fa344cdbae4008373acc4`.
Its image+BSS+stack is 374,536 bytes, or 374,567 bytes with loader alignment and
guards. This contiguous allocation is separate from the dynamic working heap
and allocator/newlib/filesystem costs. Adding the full configured engine budget
to that loader allocation gives 636,711 bytes before additional costs.
`heap_bytes=0` means no static linker heap segment, not no dynamic allocations.

Host contracts run with ASan/UBSan: 3,969 engine checks and 481 allocation-failure
positions; 6,000 independent graphics reference cases; template/navigation,
source-exact layout and 10,000 parser fuzz cases; history and dual-slot recovery.
LSan is not enabled. ARM engine contracts execute actual ARM/newlib instructions
for 19 features and 64 allocation-failure positions. Twelve packaged, relocated
AXF invocations cover input, natural fraction/matrix, editable 2×3 matrix,
source reuse, history restart, variable recovery, ON/F6 cancellation and a real
malloc failure, plus ABI 1.7 and unavailable-display fallback. The corrected GUI
API fixture rejects drawing after restoration consumes a surface borrow and
requires restoration only at exit. It checks 945 present requests across ten
service-enabled invocations, and zero on the two fallback invocations. Its
raster snapshots and request returns do not establish actual LCD presentation.

GUI observed peak allocation is 28,864 bytes; written stack is 1,168 bytes.
Engine reset leaves zero engine-owned bytes; 448 newlib bytes remain until
invocation-scope cleanup. The engine fixture's larger example set observes
64,010 charged engine bytes, 85,968 API allocation bytes and 7,232 stack bytes.
These are observed examples, not worst-case proofs. They do not establish a
real device's contiguous stock-allocator capacity. Original-OS model and
physical-device acceptance must record their own exact binary hash separately.

The independent gate is `python companions/eigen-cas/check.py --download --out
 dist/cas-companion` from a repository checkout (omit `--download` for an
existing verified snapshot). It checks maintained C/C++ formatting and Clang
syntax, strict Python types, host sanitizers, ARM execution, packaged GUI and
source reconstruction. `.github/workflows/cas-companion.yml` runs this lane
separately. The default native Runtime gate does not acquire GPL engine source
or link this companion; its ordinary SDK lane still checks the MIT math library.
