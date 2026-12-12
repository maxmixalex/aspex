# Rev17818 Runtime predeployment review

The Rev17818 builder continues to emit `ordinary-model-only` records. An ARM
build, a successful boot, or a changed metadata field cannot make that build
eligible for a physical Windows transaction.

`firmware.qualify_runtime.inspect_evidence` reviews an existing exact build. It
does not run the model, collect another NAND backup, or grant device permission.
It reopens the following inputs:

- The original SB, generated SB, Bootstrap ELF/build inputs, embedded AXRT, full
  Runtime build receipt and source snapshots. The SB must reconstruct from those
  inputs. The complete split Core/Shell configuration retains the 15-page Core
  limit.
- The closed ordinary front-panel run, actual Core/Shell observations and its
  closed NAND. Runtime relocation is recomputed from the supplied executable;
  scope cleanup, erased Shell release and the original normal-OFF assessment
  must succeed for that exact module and SB.
- The existing complete native terminal-removal receipt, reopened through
  `migration.terminal_receipt.validate_model_receipt`. This validates the actual
  backup, both finalizer stages, native observations, transfer records and
  stopped medium. Its earlier installed image must be this exact Runtime SB.

The returned facts identify these inputs with SHA-256. A separate review must
select the complete fact set using schema
`aspex.runtime.predeployment-review.v1`, operation `qualify-runtime`, and both
`physical_device_acceptance: false` and `firmware_writes_permitted: false`.
The review digest must be selected independently of the candidate file.

`qualify` repeats those checks and writes a new output directory containing:

| File | Purpose |
| --- | --- |
| `aspex-runtime-rev17818.sb` | The unchanged reviewed SB |
| `candidate.json` | A separate `aspex.runtime.qualified-image.v1` envelope |
| `build.json` | The original Bootstrap build receipt |
| `model-candidate.json` | The unmodified model image receipt |
| `runtime-build.json` | The original embedded Runtime build receipt |
| `predeployment-review.json` | The independently selected review |

The qualified envelope preserves the original model-only scope. It binds the
original receipts and the reviewed evidence; it does not rewrite their history
or claim a physical result. Private model evidence and original firmware remain
outside the public repository and public release assets.

For the existing Windows transaction, `TargetProof.image_receipt` is the new
`candidate.json`, and `TargetProof.bootstrap_receipt` is `build.json`. The
independently reviewed transaction bindings must include
`predeployment_review_sha256`. The target verifier performs all existing SB,
source, integration-patch, append-range and veneer checks before validating the
review and actual embedded AXRT. Unqualified Rev17818 model targets are rejected
in the Windows context. Established Rev19148 target validation is unchanged.

The actual device/port identity, retained backup, read-only preparation, exact
prepared job, explicit user write authorization and recovery conditions remain
separate requirements of the existing Windows updater admission. This review
does not satisfy physical release acceptance: installation, applications,
shutdown, update, backup and uninstall still require observed device results.
