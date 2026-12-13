# Explicit mixed-code CAS AXF gate

The existing full Eigenmath engine and natural-input companion can now be packed
and exercised as a separate experimental AXF with an ARM entry and Thumb-1 body.
The prime-table representation remains lossless, and no CAS function, precision,
matrix capacity, parser limit or cancellation path was removed. This remains too
large for the established original-OS ordinary heap path. CPU/API fixture success
does not establish original-OS execution, display completion or hardware success.

`package_mixed.py` requires `--enable-mixed-armv5`. It checks the preserved
experiment's source/ELF identities and all 10,000 prime comparisons, verifies that
the default packer rejects mixed input, and explicitly requests the strict
`arm-thumb-v5tej` reader profile. The packaged payload and relocation list must
equal that reader's output. Unknown profiles, mapping modes, Thumb-2 attributes,
unsupported relocations and unrecognized intervening veneers retain their rejection
behavior. No ABI, Runtime loader, standard SDK build or default compiler mode changes.

The final AXF has a distinct name and application ID (`EIGEN_CAS_X3`, `0x43415831`).
Its description identifies the experiment and the absence of original-OS launch
acceptance. The default ARM reference repacks byte for byte to the frozen
`b50e3c5450cc11d5f84e896dc9be30fd415c1a0e4926434b50d9701ee5e427d9` AXF.

## Artifact and execution evidence

`mixed-axf-20261207.json` records the exact identities, final gate, two-address GUI
results and focused validation. The complete private delivery also contains the
AXF, package/manifest receipts, both engine and GUI reports, full corresponding
source and licensing notices.

| Item | Value |
| --- | --- |
| AXF file bytes | 237,324 |
| AXF SHA256 | `e439044c59dc2b9b8ac03fd323939a003531290f2ae3532c80e5f66ed5304fbd` |
| Linked application ELF SHA256 | `0b332b02c39b7135d24f7590e554940a5f4e5dda55b519691cf7aee2aa887ffd` |
| Engine fixture ELF SHA256 | `58b61c8c8aa0b48b7152eb9cc120f566aa474d055c926962e730776f9538b141` |
| Corresponding-source bytes | 422,882 |
| Corresponding-source SHA256 | `ebe20a37adf30fd11e4b1a8fb1f9cf72a55caa493968d8d044b2dbf4170e93dc` |
| Relocation count | 2,807 |
| Added, validated application veneer-literal sites | 195344, 195588, 195664, 195756 |
| ARM926 fixture load addresses | `0x01000000`, `0x01800000` |

The same engine ELF and reader already passed both nonzero addresses: 19 feature
cases, 64 injected allocation-failure positions, typed session replay, and zero
engine/scope live allocation at return. Those exact-hash reports were reused.
The new packaged AXF was independently executed at both addresses through all
12 existing GUI scenarios: exact evaluation/error rollback, restored session,
natural fraction, natural matrix, ON cancellation, EXIT cancellation, result reuse,
history restore, matrix editing, injected OOM rollback, ABI 1.7 fallback and
unavailable display service. All 24 invocations returned with zero engine live
allocations; scope teardown released any remaining scope-owned allocation.
`redraw` is checked only as original-UI restoration on exit. Display-service
request return is not evidence of LCD/DMA completion.

The first GUI attempts exhausted the existing 300-million-instruction allowance
after 137 of 206 keys in the first scenario, in the linked software pixel routine.
The AXF had not faulted or returned. Raising the explicit experimental allowance
to 600 million let it return, exposing a fixture-configuration mismatch: the local
tree's old API header did not describe the ABI 1.8 snapshot used to build this ELF.
The final runs use that exact preserved SDK snapshot through `ASPEX_SOURCE` and
the bounded 600-million allowance. Both initial failure logs remain in the private
recovery package. Neither issue was resolved by removing a scenario or modifying
the application binary.

The final packaging invocation reused the just-completed GUI reports after checking
AXF, ELF, fixture and API-header hashes, CPU model, address, cleanup, OOM and cancel
outcomes. Without explicit `--engine-evidence` and `--gui-evidence`, the gate executes
both complete fixtures at both addresses. Nine mixed-reader/packer tests and three
AXF metadata tests pass. Ruff check/format and mypy pass for the companion tools,
changed packer and mixed test. The mixed profile's previous 16 ARM archive-producer
regressions remain applicable; no reader rule changed in this follow-up.

## Fixed memory and observed dynamic demand

| Component | Bytes |
| --- | ---: |
| Text | 195,792 |
| Read-only data | 28,360 |
| Initialized data | 1,680 |
| Loaded image | 225,832 |
| BSS | 55,744 |
| Declared application stack | 16,384 |
| Image + BSS + declared stack | 297,960 |
| Loader request including 31-byte alignment allowance | 297,991 |
| GUI fixture allocator peak | 28,864 |
| Independent engine fixture allocator peak | 85,968 |

The fixed loader request needs 73 pages of 4 KiB. The two heap peaks come from
different fixture workloads and must not be added together as simultaneous demand.
They are observed requested-byte peaks, not a worst-case heap guarantee. The engine
budget remains 262,144 bytes, with allocation failure handled by rollback. The GUI
fixture supplies a 1 MiB test arena and does not simulate original allocator
fragmentation or page ownership. Stack writes reached 1,360 bytes in the GUI and
6,192 in the independent engine fixture; these are not worst-case recursive stack
bounds. The application stack declaration stays 16 KiB.

The latest inspected dynamic-stack Runtime is version `0x30103`, ELF SHA256
`89424e70c0bbb76131bcb7066f2f633c3daa8e1f9c99674e42e7bc52ca08abf2`.
Its image is 159,992 bytes, BSS 456, and AXRT file 164,104. Bootstrap's actual
allocation formula (`bootstrap/src/runtime.c`, `header_check`) is
`max(64 + image + BSS, file_bytes) + 7`, hence **164,111 bytes / 41 pages**.
The file and relocation table dominate this request; counting image+BSS alone
would incorrectly claim 40 pages. Compared with the earlier 44-page Runtime,
this changes the static capacity bound by three pages.

The established 75-page physical pool retains at least five pages. Even ignoring
every other original-OS owner, Runtime dynamic allocations and fragmentation, the
41-page Runtime leaves at most **29 pages / 118,784 bytes** for the companion and
its heap. The current fixed CAS and Runtime need 114 pages versus that 70-page
ceiling, a shortfall of 44 pages before dynamic use. The CAS fixed request alone
must shrink by at least 179,207 bytes to enter the optimistic 118,784-byte remainder.
Keeping the observed GUI peak additionally requires at least eight ideally packed
heap pages, giving a 122-page combined lower bound for that workload. Actual scope
allocation headers and per-allocation page rounding can only worsen it.

These are capacity bounds derived from the verified ELF and established allocator
contract, not a live free-page measurement. The conclusion is nevertheless
definite: this unchanged 73-page image cannot fit even if Runtime occupied zero
pages. Splitting the same fixed image into several locked ordinary allocations
does not reduce its physical residency.

The separate original-OS `cas-preflight-run` concerns the frozen ARM AXF, not this
experimental package: its 374,575-byte request returned NULL; `axl_load` returned
`-8`, launch returned `-9`, and the application entry was never reached. The failed
image was zeroed, no failed allocation was freed, and Shell recovery, HID and
normal OFF completed with an independent audit pass. It establishes clean refusal
and recovery, not CAS execution.

## Next bounded route without dropping features

There is one concrete compilation experiment left before redesigning residency:
the current mixed build explicitly links the ARM newlib/libm archives, although
the installed ARM926 toolchain also supplies `newlib/thumb/nofp` and selects
`thumb/nofp` for `-mcpu=arm926ej-s -mthumb -mfloat-abi=soft`. A separate output can
relink the same full sources against those compatible Thumb-1 libraries, validate
their ELF attributes and interworking references, and run this same numerical,
session, GUI and OOM/cancellation gate. This preserves the function set and is a
small, testable investigation; it is not yet a viable-launch claim.

Its ceiling is clear: ARM libm and libc currently contribute 46,464 + 40,272 =
86,736 text bytes. Even the impossible removal of every one of those text bytes
would leave a 211,255-byte fixed request / 52 pages, still 93 pages with Runtime
before heap. Library mode selection alone cannot close the current budget.

After measuring that result, the next go/no-go study must establish a joint
resident-host and CAS working-set target. The existing call graph has a
344-function/56,368-byte recursive engine component, 211 function-address references,
and a conservative object component of 168 objects/126,172 bytes. A limited overlay
prototype is justified only after proving a permanent call/return boundary,
callback ownership, mutable-state lifetime and cancel/OOM unwinding. Merely loading
one feature at a time is unsafe when evaluation recursively re-enters another
feature. The original pager research found a boot-owned fixed HVMI mapping, not
an independently owned file-mapping constructor/destructor suitable for AXF files.
No new pager, allocator flag change, MMU takeover or unverified unload is proposed.
Further library-mode or ABI optimization experiments are paused; the capacity
shortfall remains an explicit blocker.

## Fixed firmware installation is not an independent unload contract

The completed bounded pager study (`cas-pager-research/REPORT.md` in the private
research receipt) supports a narrower distinction. `firmware/build_image.py`
already appends statically linked Bootstrap code to the HVMI system-image section,
checks both copies of the original virtual bound, and retains the six coarse-table
extent below `0x700000`. The inspected boot code `0xEE622` creates one global region
and cache; `0xF4AAE -> 0xEE83E` binds its global device/section, and the worker at
`0x2AE54` reads the system-image section's sectors. This demonstrates an existing
fixed-address firmware-extension mechanism, with lifetime owned by the original OS.

It does **not** establish installation of an independently owned optional companion
region while retaining the current AXF load/unload contract. The current AXF loader
relocates the entire image into its allocation; it has no reviewed split between
fixed paged code and separately owned mutable data. The inspected original pager
has no demonstrated per-component owner token, independent region destruction or
in-flight request drain. Cache invalidation at `0x2A212` and fill completion at
`0x2AEBE` do not provide such an ownership contract. An AXF entry wrapper alone
cannot prove that saved return addresses, function pointers, evaluation callbacks
and pending faults are gone when the companion is unloaded or updated.

Therefore the requested combination—optional formal firmware segment, independent
AXF entry and complete component-unload boundary—is **not currently implementable
from the verified contracts; it remains unproved**. The existing mechanism could
only justify a separately reviewed boot-lifetime firmware component, which changes
installation/update and ownership semantics. This assessment neither invokes an
unknown mapping operation nor proposes replacing the original pager, using PPL/App
to execute the component, or extending the firmware builder in this task.

## Reproduction and corresponding source

Keep the complete source archive beside the experimental AXF. It nests the
unchanged complete source reference
`ab8dc2982e9dcf46f3172d87634f2e79855ed096015382055f2f9df93aef32c9`,
which includes pinned upstream Eigenmath `8be989f00f2f6f37989bb7fd2e75a83f882fdc49`,
the standalone GPL companion, MIT SDK source and notices. The outer archive adds
the exact lossless transform, validated reader, experimental packer, both fixture
drivers and their imports. Re-generating the reference plus prime-gap transform
matched all 148 generated engine files. Every source archive member was read back
and SHA256-verified. No generated upstream tree or binary is vendored into the
product repository.

From the extracted outer source root, with Python/pyelftools/Unicorn 2.1.4 and the
recorded ARM GCC/newlib 14.2.1 toolchain available:

```sh
python companions/eigen-cas/experiments/memory.py \
  --source reference-source.tar.gz --sysroot /path/to/arm-sysroot/usr \
  --variant prime-gap-thumb --out generated
python companions/eigen-cas/experiments/package_mixed.py \
  --enable-mixed-armv5 --experiment-root generated/eigen-cas-source \
  --source reference-source.tar.gz --out gate
```

The first command intentionally records the reference packer's rejection while
finishing its linked engine and prime-value checks. The second packs through the
opt-in profile and executes both full fixtures. Each output directory must be new.
`--runtime-build /path/to/runtime/build.json` additionally validates the corresponding
actual Runtime ELF and emits the capacity calculation. It does not alter the AXF.
