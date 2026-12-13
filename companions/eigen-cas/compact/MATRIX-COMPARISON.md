# Same-source matrix performance comparison

`build.py --matrix-policy auto|paged|legacy-paged` freezes one of three policies
into its compiler arguments and `build.json`. The default production policy is
`auto`. The other two are explicit comparison builds, with their own complete
application/resources and identities. They are not runtime preferences.

| Policy | Working matrix | Expected 24×24 page reads/writes | Numeric owner |
| --- | --- | --- | --- |
| `auto` | Quota-bound binary64 RAM, pager if refused | 0 / 0 when RAM succeeds | 4,608 B RAM |
| `paged` | Two 512 B pages plus cached pivot row | 111 / 9 when row cache succeeds | 1,448 B |
| `legacy-paged` | Original scalar reads and unconditional writes | 270 / 154 | 1,256 B |

These counts are for `det(float(2*unit(24)))`, whose independent exact answer is
`16777216`. The logical matrix is 4,608 bytes. `legacy-paged` disables the full
RAM attempt, the row cache and unchanged-value write suppression; its numeric
operation and I/O order reproduces the algorithm at commit `54b119f`. It is a
matched modern build of that old matrix policy, not the historical r21 binary.
Every policy still has the current cancellation and ownership guards.

Build all three from one unchanged checkout, with the same `--upstream`,
`ARM_SYSROOT`, compiler and build options. Use distinct output directories:

```sh
python companions/eigen-cas/compact/build.py --upstream UPSTREAM --output AUTO --matrix-policy auto
python companions/eigen-cas/compact/build.py --upstream UPSTREAM --output PAGED --matrix-policy paged
python companions/eigen-cas/compact/build.py --upstream UPSTREAM --output LEGACY --matrix-policy legacy-paged
python companions/eigen-cas/compact/check_matrix_policies.py AUTO PAGED LEGACY --out comparison.json
python companions/eigen-cas/compact/check_paged_arm.py AUTO --comparison --out AUTO/arm-comparison
python companions/eigen-cas/compact/check_paged_arm.py PAGED --comparison --out PAGED/arm-comparison
python companions/eigen-cas/compact/check_paged_arm.py LEGACY --comparison --out LEGACY/arm-comparison
python companions/eigen-cas/compact/matrix_profile.py AUTO --out AUTO/observation
python companions/eigen-cas/compact/matrix_profile.py PAGED --out PAGED/observation
python companions/eigen-cas/compact/matrix_profile.py LEGACY --out LEGACY/observation
```

The sanitizer comparison checks mathematical answers, exact page counts and
failure cleanup. The ARM comparison loads each actual production AXRT through
the same synthetic provider, with 32/48 KiB work quotas and no artificial RAM
refusal. Its 71-byte short transfers produce 8 successful callbacks per full
512-byte page: optimized 888/72 and legacy 2160/1232. These checks establish
route and arithmetic; their host duration and ARM instruction budget are not
Guest elapsed time.

`matrix_profile.py` compiles structure offsets with the exact ARM toolchain and
binds them to unique symbols in the exact engine ELF. It verifies the engine,
SDK implementation and matrix source hashes against the build receipt. The
new report is 40 bytes, with `ram_matrices` and `row_cached_matrices` appended.
An earlier observer frozen to the 32-byte report cannot be reused unchanged.

For original-model measurements, freeze a new observer revision separately
from prior evidence. Keep the same Core/helper, healthy seed, model executable,
normal USB installation flow, input and foreground-call ownership checks.
Bind each case to its own complete matched CAS build and compiled view/request
layouts; never mix resources across builds or phase-ABI versions. Run both
32/48 KiB quotas in each policy, with fresh controlled state. Observe the
existing Guest microsecond counter at the actual engine entry/return and
subtract modulo 2^32; retain those counter reads with the matching call ID,
thread, descriptor and generation. Record load/UI time separately if desired.

The paged observer must verify `cache + 1024 + optional_row_bytes == owner_end`,
where the row tail is 192 bytes for this input. Verify each transfer lies inside
the 1024-byte cache, the first completed writes represent padded binary64 `2 I`,
and subsequent reads equal the last successful writes. The RAM route must
record its actual 4,608-byte API owner and no transient I/O. At the actual
engine return all three routes must report zero live evaluator and numeric
owners, zero retained files and the exact expected answer. A partial or failed
run remains failed evidence. No model execution is performed by these build,
profile or synthetic-provider tools.
