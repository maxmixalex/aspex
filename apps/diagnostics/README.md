# Independent diagnostics

This manifest builds **System Information** and **Benchmark** as independent
standard C/newlib ARM AXFs, registered in `apps/manifest.json`. The local manifest
also supports an isolated build. The minimum ABI remains 1.7; optional system
information, graphics, text and display services are discovered at runtime. No Runtime, Bootstrap, firmware or
integration object is linked into either application.

```sh
python apps/build.py --manifest apps/diagnostics/manifest.json \
  --out build/diagnostics --dist dist/diagnostics \
  --toolchain-prefix /path/to/arm-none-eabi-
```

The two application IDs are `0x41584C43` and `0x41584C44`. Each manifest reserves
8192 bytes of stack. The manifest's `heap_bytes: 0` means there is no AXF image
heap reservation; it does not prohibit invocation-scoped Runtime allocation.
Benchmark owns two 1024-byte static arrays and holds at most one 1024-byte raw
Runtime allocation at a time. It pairs successful allocations with `mem_free`.
A failed free is reported and stops the workload; the invocation's Runtime scope
then owns any remaining reclamation. These applications create no files or
persistent resources and request managed redraw on normal exit. Frames use the
optional display `present` service, which retains the surface lease; AX_OK means
the original request returned, not that LCD/DMA completed. On older Runtimes or
when this experimental service is unavailable, original periodic refresh remains
in use. Legacy redraw restores the original UI and is never a frame fallback.

System Information shows the actual public API major/minor, firmware revision,
advertised capability mask, optional service-query results and capacity queries.
Capacity uses the public read-only system-information service, independent of the
privileged storage management table that ordinary AXFs do not receive.
FAT sector counts are converted to logical bytes using 512-byte sectors and
64-bit arithmetic. Unknown free-sector counts remain **UNKNOWN**. Original data
allocator total/free/allocation-unit values are separate from the FAT container.
Failed or malformed queries display errors, not zero free space. The optional
hardware service adds configured CPU/HBUS/XBUS rates, the slow-bus target and an
auto-slow flag. These are nominal configuration values, not measured utilization
or instantaneous frequencies. A separate raw-counter page shows the timer's
nominal frequency, RTC seconds and independent RTC milliseconds, and chip ID.
It does not interpret a raw count as calendar time. Battery remains unavailable.
F1/right changes between five pages, left goes back, F2 refreshes queries, F6/ON exits.

Benchmark waits for F3 before running. F1/right or left selects a workload;
F6/ON cancels at a chunk boundary while running and exits from the menu/results.
The bounded workloads are:

| Workload | Maximum work | Cancellation boundary |
| --- | ---: | --- |
| Unsigned integer arithmetic | 16,384 recurrence iterations | 256 iterations |
| Software float arithmetic | 4,096 add/multiply/divide iterations | 64 iterations |
| Real newlib `memcpy` | 524,288 copied bytes | 8 × 1024-byte copies |
| Raw Runtime allocation/free | 256 pairs, 64..1024 bytes | 4 pairs |
| Basic public pixel drawing | 8,192 logical pixels | One 64×16 tile |
| Optional batch drawing | Eight 64×16 Gray8 submissions | One submission |
| Basic ASCII text | 32 eight-character strings | Four strings |
| Optional original font service | 32 eight-character strings | Four strings |

The basic and batch drawing workloads submit the same caller-owned Gray8 tile.
The destination is logical 256×127 G0. The optional service's original [3,3,2]
positional precision is checked before use; this is not a claim of physical
eight-level or 256-level LCD output. Only the known opaque version-1 table is
called. All data remains owned until the synchronous submission returns.

Results use the optional hardware service's nominal 1 MHz microsecond counter
when its validated fast path is available. They show `Elapsed (us)` and retain
the exact start/end values on the information page. This counter is independent
of configured CPU dividers; it does not measure CPU cycles or establish external
clock calibration. The first and last samples use the same service table within
one foreground invocation. If the last sample fails, timing is unavailable while
the workload's completed count and status remain intact.

Without that service, or if the first microsecond sample fails, the entire
measurement uses the original `time_now` counter. Its result is labeled
`Elapsed ticks`; this unknown scale is **not converted to milliseconds**.
Both paths use unsigned 32-bit modulo subtraction and require an interval shorter
than one wrap within one uninterrupted counter lifetime. The
interval includes nonblocking key polling and workload bookkeeping. Setup,
query/describe, initial UI painting and final result painting are outside the
interval. RUNNING is drawn and a display request is issued before timing starts
when the service is available. A zero delta is valid at the selected timer's resolution. Multiple
wraps or clock discontinuities cannot be resolved by two samples. No CPU frequency,
operations-per-second or bandwidth-per-second is inferred. Unsupported jobs
show **NO TIMING COLLECTED**; cancellation and errors report partial completed
work. Integer/float/copy/allocation checksums keep results observable. Float
operations link GCC's software arithmetic; no complex math, `-lm`, stock object
bridge, thread or emulated substitute is provided.

When built with public ABI 1.8 headers, the apps use `aspex_query_service` and
validate exact version, descriptor size, flags, table extent and function
pointers before optional calls. They still load on ABI 1.7, where discovery
returns unavailable. To test new public headers without editing the baseline:

```sh
python apps/diagnostics/tests/build_optional.py \
  --service-root /path/to/aspex-with-public-service-headers \
  --compiler /path/to/arm-none-eabi-gcc
```

That helper copies only public headers into ignored build output and uses a
compiler wrapper. Its separate receipt records the actual header/compiler
hashes. It does not replace baseline headers or raise the manifest requirement.

```sh
python -m unittest tests.test_diagnostic_apps -v
python apps/diagnostics/tests/check_arm.py --dist dist/diagnostics \
  --out build/diagnostics/arm-check --api-minor 7
python apps/diagnostics/tests/check_arm.py --dist dist/diagnostics-v18 \
  --out build/diagnostics-v18/arm-check --api-minor 8
```

The ARM check relocates and executes the packaged AXFs, exercises start/cancel,
unknown/error capacities, both timer wraps, absent/malformed hardware service,
first/last microsecond sample failure, bounded allocation failure and normal
resource release. Display fixtures check request ordering and retention of the
managed surface lease; they do not simulate completed LCD transfer. Screenshots are rasters of public API fixture calls with
synthetic timer/capacity data. They are not original OS screenshots, physical
display observations or hardware benchmark results. Root integration still
needs actual Runtime/model execution and physical acceptance.

## 计时口径

Benchmark 优先使用硬件服务提供的标称 1 MHz 微秒计数器，结果显示“耗时(微秒)”。
它独立于 CPU 分频配置，不是 CPU 周期，也不代表已经完成外部时钟校准。服务缺失、
描述符无效或首次读取失败时，整次测量回退到原厂原始计数，显示“计时差值”，不换算为毫秒。
若末次微秒读取失败，保留已完成工作量，但将时间显示为不可用，绝不混用两个时钟相减。
测量包含按键检查和工作量记账，不含服务发现、初始界面与结果绘制。一次计数回绕由无符号差值处理；
多次回绕、计数器重启或中断生命周期不能由两个采样值辨认。
