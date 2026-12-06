# Contributing

Aspex is maintained as one platform, not as a collection of phase directories. Changes should explain the original-system behavior they improve and include the smallest reproducible verification that addresses that change.

## Development

Follow [building](docs/building.md), install the locked environment with `poetry sync`, and run `poetry run poe check`. Use `poetry run poe format` and `poetry run poe cpp-format` to apply the repository styles. The [code quality guide](docs/development/code-quality.md) lists individual tasks and the compilation database used for ARM analysis. Host checks must not be described as ARM execution. Changes to original function addresses, bootstrap hooks, App callbacks or resource ownership also need original-OS model evidence.

Use ordinary original input paths for acceptance: USB transfers, normal front-panel events and the original updater. Read-only breakpoints and memory observations are appropriate. A host-written result, forced function call or patched return value is not evidence of integration.

## ABI and persistence

Append compatible service slots to the ABI table; preserve all existing offsets. Incompatible contracts require a new major ABI or format. Validate lengths and integer arithmetic before allocation and relocation. Never let pointers to a temporary Runtime or application allocation escape into original OS objects.

Preserve the active file and its recovery journal until a replacement has been fully verified. A missing file is distinct from an I/O failure. Removing an application preserves private data by default. Changes to this behavior must be explicit and independently reviewed.

Keep firmware-specific addresses and original byte checks in the matching profile. An address found in the Windows Virtual Calculator is not an ARM firmware address. Do not populate a new firmware profile by applying a guessed constant offset.

## Repository contents

Commit maintained source, tools, tests, compact dependency locks and user/developer documentation. Do not commit original or modified HP firmware, NAND dumps, disassembly databases, large traces, runtime logs, toolchains, caches or generated build outputs. Evidence bundles may be shared separately; give the relevant input hashes and methodology in concise acceptance documentation.

EmuGII changes belong in the ordered patch series with their upstream GPL notices. Do not vendor the entire upstream tree. Add tests or dynamic evidence for a hardware behavior change, and distinguish a model correction from a calculator-side change.

Preserve existing copyright and license notices. English is preferred for code comments and primary documentation. Keep commits focused on coherent engineering changes rather than individual debugging sessions.
