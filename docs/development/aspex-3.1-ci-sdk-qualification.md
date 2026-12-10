# Aspex 3.1 CI and standalone SDK qualification

This record covers the strict-type repair and the previously blocked host,
independent companion and standalone SDK checks on 2026-12-10. It does not
establish original-OS execution, physical-device acceptance or a completed 3.1
release. No firmware, NAND image or model input was used by these checks.

## Source and failure identity

The tested source is commit `0be0a446775c4ec18e4aaa17afc771bb48e36660`, tree
`afffd75d38d154362095493a5751504003a94f85`. Its parent is
`c4fa27432449ff4b8d4235ce89d1f8509902ac41`. The only source change removes the
duplicate `ScopedMachine` protocol and redundant cast in
`companions/eigen-cas/compact/check_inverse_phase.py`: the existing
`ArmMachine` protocol already declares `hook_del`.

The retrieved GitHub Actions logs independently identify the same strict-mypy
failure in all three jobs below. Ruff and formatting had passed; their later
Python or companion checks had not executed. No gate, warning or test was
disabled by the repair.

| Workflow run | Job | Observed failure |
| --- | --- | --- |
| [Build and test 48443099478](https://github.com/maxmixalex/aspex/actions/runs/48443099478) | Python 3.12, `148799662347` | Redundant cast at `check_inverse_phase.py:226` |
| [Build and test 48443099478](https://github.com/maxmixalex/aspex/actions/runs/48443099478) | Python 3.14, `148799662284` | Same redundant cast |
| [Independent GPL CAS companion 48443099564](https://github.com/maxmixalex/aspex/actions/runs/48443099564) | Companion, `148799662242` | Same redundant cast |

## Reproduction and results

The local run used Python 3.12.16, Poetry 2.5.2 and the unchanged `poetry.lock`:
Ruff 0.17.6, mypy 2.3.1, clang-format/clang-tidy 22.1.8 and Unicorn 2.1.4.
The checksum-verified C/newlib and optional C++ package manifests supplied
ARM GCC 14.2.1 (`15:14.2.rel1-1`, 20241119). The native host was Linux x86-64
with glibc 2.41. The source guard reported no maintained-source changes.

```sh
poetry check --lock
poetry sync
poetry run python toolchain/install.py --download
poetry run python toolchain/install_cpp.py --download
export PATH="$PWD/toolchain/sysroot/usr/bin:$PATH"
poetry run poe python-check
poetry run python tools/check_cpp_profile.py --out build/ci-sdk-r5-clean
poetry run python tools/check_overlay_sdk.py --out build/ci-overlay-sdk-r5
poetry run python companions/eigen-cas/prepare_upstream.py --from /path/to/verified-upstream
poetry run python companions/eigen-cas/check.py --out dist/ci-companion-r5
```

`prepare_upstream.py` rechecked all 184 source files against `SOURCE.json` for
upstream commit `8be989f00f2f6f37989bb7fd2e75a83f882fdc49`. The existing verified
snapshot was reused; it was not trusted by directory name.

| Check | Result and scope |
| --- | --- |
| Full Python gate | Ruff passed; 648 files formatted; strict mypy passed all 421 source files. All 615 repository tests and 68 emulator host tests passed. The ARM compiler was available, so applicable bounded ARM fixtures ran. |
| Independent GPL companion | All 14 gate commands passed, including strict types, native analysis, ASan/UBSan host contracts, ARM build/execution, AXF adapter and corresponding-source regeneration. The bundle records 244 source files and 148 generated engine files. |
| Standalone C++17 SDK | All 25 commands passed. Repository and extracted-SDK Hello World and synchronization AXFs were byte-identical. All five maintained C++ translation units passed Clang analysis. |
| Standalone C and optional libraries | Ordinary C built with an intentionally absent C++ input directory. The extracted kit built the optional libraries and examples, and passed the optional-example, natural-math and natural-editor ARM contracts. |
| Standalone overlay SDK | The extracted phase/client linked; the overlay archive had no unresolved support symbols; all 37 host loader checks and the two-phase ARM scenarios passed. |

The clean SDK gate took 64.158 seconds and its measured maximum child-process
RSS was 244,884 KiB. No QEMU process was launched. Local Python 3.14 execution
was not part of this record; the workflow retains its unchanged 3.12/3.14
matrix for subsequent GitHub runs.

## Matched artifact identities

The clean extracted kit's `sdk-source.json` records the tested commit and
`worktree_clean: true`. These are identities of the measured artifacts, not
a release publication or a claim that timestamped ZIP containers are
byte-reproducible.

| Artifact | SHA-256 |
| --- | --- |
| Clean standalone SDK ZIP | `6092a5fc588d9e26b705b4ab439f7640ef231feb3f03fd5c752c1df160076e9f` |
| C++ Hello World AXF, repository and extracted kit | `432ad4693544e1adfae7238b9c7f9306083ddc1890cbd74c355b0f7bf2c168a7` |
| C++ synchronization AXF, repository and extracted kit | `573c86d68388a8d985452c0e6f682879a0e84dc657390fd0d2432b3f788448b7` |
| Isolated overlay client AXF | `5c53dcb4003c04d66429fed8bd9f4a3a83efcd6b7e94172b06a5513c28cc6866` |

The compact production CAS qualification, producer-fence model lifecycle and
destructive-maintenance eligibility remain separate records. In particular,
these successful tests do not qualify the declared filesystem-borrow API's
missing implementation or infer that an unexecuted model candidate passed.
