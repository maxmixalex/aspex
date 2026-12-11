# Matched matrix policy qualification

The three production policies use the same numeric determinant algorithm and
source. `auto` keeps a sufficiently small numeric matrix in RAM, `paged` uses
the row cache, and `legacy-paged` retains the earlier paged access pattern. The
comparison uses `det(float(2*unit(24)))`, an empty session, identical input and
workspace limits, and the exact result `16777216`. The matrix contains 576
binary64 values and occupies 4608 logical bytes. No input-specific algorithm
or smaller matrix is selected for the comparison.

The qualification on production source `df440250210c3ed29f80f53ea51bf889e6a520f1`
uses GCC 14.2.1, `--jobs 1`, the final intrinsic PI/E guards, and the supervisor
checkpoint owner. Each build
receipt binds its source, compiler options, complete resources and module
bytes. `matrix_profile.py` separately compiles the observation layout and binds
it to the exact production engine ELF.

| Policy | Engine allocation request | Nominal 4096-byte pages | Numeric owner bytes | Logical page reads / writes |
| --- | ---: | ---: | ---: | ---: |
| `auto` | 135087 | 33 | 4608 | 0 / 0 |
| `paged` | 134999 | 33 | 1448 | 111 / 9 |
| `legacy-paged` | 134895 | 33 | 1256 | 270 / 154 |

The page column rounds the engine request only. It does not establish the
original allocator's actual charge or available contiguous pool space. The
production app declares 44536 bytes for its image, BSS and stack in all three
builds; the allocator request includes 31 alignment bytes, for 44567 bytes
(11 nominal pages, 489 bytes of margin). The auto engine has only 81 bytes of
nominal margin below 33 pages. Dynamic checkpoint storage is separately owned
and observed; it is not included in that resident app request.

The public application ABI remains `0x10008`. The private synchronous phase
contract is `0x10009`: the compiled view is 10448 bytes, the evaluation request
is 56 bytes, and the supervisor checkpoint owner is 8 bytes. Each policy has
its own exact ELF-bound phase and matrix observation layouts. The engine
receives no checkpoint pointer. Between phases, the full 8192-byte UI owner
normally shrinks to its exact used extent plus a terminator, or releases empty
storage. A failed shrink allocation preserves the original full owner.

The earlier three builds on `1abe180` remain separate preliminary evidence.
Their resources and phase `0x10008` layouts are not reused for this comparison.

`check_matrix_policies.py` passes 31 host cases with AddressSanitizer and
UndefinedBehaviorSanitizer. All policies use the same 131072-byte host quota;
this is a 64-bit sanitizer fixture quota, not a production ARM quota. Besides
the reference determinant and existing failure boundaries, it evaluates four
24-by-24 matrices against an independent exact rational determinant oracle:

| Matrix | Exact determinant | Observed absolute error, all policies |
| --- | ---: | ---: |
| `2 I`, with leading block `[[0,3],[2,2]]` | -25165824 | 0 |
| Identity with its last diagonal entry zero | 0 | 0 |
| Identity with entries `(1,2)=1/2`, `(2,1)=1/4` | 7/8 | 0 |
| Identity plus the all-ones matrix | 25 | 0 |

These are determinant output error checks, not inverse residual claims. The
oracle operates on exact rational inputs without using the production floating
pivot decisions. Each case records the input binary64 hash and absolute and
scaled errors.

The matched production ARM modules also pass the reference input at both
32768- and 49152-byte evaluator quotas. Their evaluator peaks are respectively
24472, 21312 and 21120 bytes. All six runs return the exact result with zero
retained RAM and file handles, balanced stack and preserved callee-saved
registers. The synthetic API peaks are 161584, 158352 and 158048 bytes,
respectively. The synthetic provider deliberately splits I/O into short transfers:
its callback reads/writes are `0/0`, `888/72` and `2160/1232`. These callback
counts are distinct from logical page transfers and original filesystem calls.

Build all policies with the same pinned upstream directory and compiler, then
run the following tools for the matching outputs:

```sh
python companions/eigen-cas/compact/build.py --jobs 1 --matrix-policy auto --output build/matrix-auto
python companions/eigen-cas/compact/build.py --jobs 1 --matrix-policy paged --output build/matrix-paged
python companions/eigen-cas/compact/build.py --jobs 1 --matrix-policy legacy-paged --output build/matrix-legacy-paged
ASPEX_COMPACT_JOBS=1 python companions/eigen-cas/compact/check_matrix_policies.py build/matrix-auto build/matrix-paged build/matrix-legacy-paged --out build/matrix-host.json
python companions/eigen-cas/compact/matrix_profile.py build/matrix-auto --out build/matrix-auto/observation
python companions/eigen-cas/compact/check_paged_arm.py build/matrix-auto --comparison --out build/matrix-auto/arm-comparison
```

Run the final two commands for each policy. Later actual original-OS policy
measurements, including the exact Core and independently frozen artifacts,
are in [CAS product evidence](cas-product-evidence.md#three-policy-24--24-matrix-measurements).
Those guest-counter observations distinguish calculation completion from
the separately closed recovery tail and do not claim a cross-host wall-time
speedup. The earlier 180.775/181.483-second evidence remains historical for
its own artifact identity. Host execution times and synthetic ARM timing do
not replace the original-OS measurements.
