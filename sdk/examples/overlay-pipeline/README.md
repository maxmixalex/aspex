# Two executable phases with one supervisor

This standalone SDK example reads `/Documents/overlay-input.csv` and displays
count, minimum, maximum and sum. The bundled input produces **6, -9, 28, 42**.
Replace it with comma/ASCII-whitespace-separated signed 16-bit integers, up to
65,535 values. Input is streamed through a 128-byte phase-owned buffer; invalid
numbers, unsupported syntax, I/O errors and oversized input counts return errors.

```sh
python sdk/examples/overlay-pipeline/build_pipeline.py --out build/overlay-pipeline \
  --toolchain-prefix arm-none-eabi-
python sdk/examples/overlay-pipeline/check_pipeline_arm.py --build build/overlay-pipeline
```

Install `dist/overlay-pipeline-0.1.0.axf` as an ordinary application and copy
`dist/Resources/Overlays/` and `dist/Documents/overlay-input.csv` to the matching
paths on the Aspex volume. The read-only sample never rewrites the input. It
requires ABI 1.8, the optional executable-memory service ID8 and the usual file,
memory, display and key services. It reports an unavailable resource on-screen
and returns normally when a phase or service cannot be loaded.

The builder first packs `analyze.axrt` and `report.axrt` using the generic
`sdk/build_overlay.py`, then copies their generated identity headers into the
staged supervisor source. The supervisor's accepted version/length/CRC therefore
comes from the trusted build. The resource file being loaded cannot redefine
its expected identity. All build metadata, ELF files, maps, compiler stack-usage
files and exact commands remain in the output directory.

`pipeline.c` owns one `ax_overlay` and a caller-owned `phase_data` record. It
loads analysis, invokes the exact phase ABI through `ax_overlay_invoke`, waits
for normal return, wipes/releases that image, closes the input, and only then
loads report formatting. Report strings are copied into the supervisor's data;
the result screen does not retain a phase pointer. No phase registers a callback
or starts a worker. A failed unload leaves `pipeline.image` as a cleanup-only
owner and prevents the second load. `overlay_pipeline_end` retries that cleanup;
normal invocation scope cleanup is the final owner if the application returns
with a failed release.

The example does not claim that this small program is smaller than a monolithic
build. Its purpose is an executable, independently reusable lifecycle pattern.
At most one phase allocation is live, but its image/BSS, the supervisor, declared
stack, filesystem working memory and original OS owners still require ordinary
RAM. Original-OS model and physical-device acceptance remain separate from an
ARM API-boundary execution test.

The optional development check requires the pinned Unicorn dependency. It runs
the exact linked supervisor and both real AXRT files at two relocation bases,
with deliberately short file reads and unaligned allocations. Twelve executions
cover valid results, invalid input, corrupted report resources, missing ID8,
publication errors and failed release followed by cleanup retry. It asserts
phase entry occurs after file close/BSS clearing/publication, verifies that
active guard ownership is present while phase instructions execute, and checks
complete erasure before every release. Its JSON receipt is separate from the
build receipt and explicitly does not claim original OS or hardware execution.

中文版：此例用两个独立代码模块依次完成 CSV 统计与结果格式化。主程序保留纯数据，
前一模块完全返回并擦除释放后才装入后一模块；同步 guard 阻止模块执行期间被卸载。
构建器生成的版本、大小、CRC 固定在主程序，不从待加载文件取得“预期身份”。失败时
保留清理 owner，不继续装入下一模块。它展示通用阶段生命周期，不是透明分页，也不把
示例的小文件大小当作实际内存收益。
