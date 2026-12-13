# Independently reviewed finalizer predeployment qualification

The immutable finalizer builder still emits
`aspex.finalizer.native-model-image.v2` with `model_only: true`. Its original
candidate, build receipt and evidence remain unchanged. A successful model run
is not physical acceptance, and qualification is not a USB read or write permit.

`finalizer.qualification.inspect_evidence(model_image, component, original,
model_receipt, stopped_nand, terminal_image, image_name=...)` reopens the existing
inputs and returns `(facts, retained_bytes)`. It does not create a review.

The verifier checks the actual SB and its embedded admission, exact AXRT and
component ELF, immutable loader ELF sections and entry/package symbols,
maintained source files against both build snapshots, explicit compile scope,
and reconstruction of the selected SB from the exact stock image and addon.
It then calls the existing `migration.terminal_receipt.validate_model_receipt`.
That verifier reopens the complete backup and semantic evidence, both finalizer
stages and their actual RSP observations, updater readbacks, control proof,
continuation state, model binary and stopped NAND. A summary saying that a model
passed cannot substitute for those inputs. Both stages must be covered by the
same complete terminal evidence, including when qualifying the first stage.

The separate review is `aspex.finalizer.predeployment-review.v1`, with exactly:

- `schema`: the value above.
- `operation`: `qualify-finalizer`.
- `physical_device_acceptance`: `false`.
- `firmware_writes_permitted`: `false`.
- `bindings`: the exact verified facts below.

The binding keys are `revision`, `stage`, `candidate_sha256`,
`model_candidate_sha256`, `admission_sha256`, `original_sha256`,
`component_receipt_sha256`, `component_elf_sha256`, `loader_elf_sha256`,
`code_sha256`, `source_closure_sha256`, `physical_profile_sha256`,
`model_receipt_sha256` and `backup_receipt_sha256`. The source closure hashes
canonical JSON containing the complete `loader` and `component` source maps.
The exact review file SHA-256 must be supplied independently of that file.
There is no helper that creates or approves a review.

`qualify(model_image, component, original, model_receipt, stopped_nand,
terminal_image, review, review_sha256, output, image_name=...)` repeats the
verification and requires that independent review to match. It creates a new
directory containing:

| File | Meaning |
| --- | --- |
| `finalizer.sb` | Unchanged, exactly reviewed model-tested SB bytes |
| `admission.bin` | Unchanged embedded admission bytes |
| `candidate.json` | Separate `native-image.v1` predeployment qualification |
| `model-candidate.json` | Original model candidate, preserved byte for byte |
| `model-receipt.json` | Original full model terminal receipt |
| `component-build.json` | Original component build receipt |
| `predeployment-review.json` | Independently supplied review, preserved byte for byte |

The qualified candidate embeds the original receipt bytes and review so that
existing immutable transaction journals can retain the proof without referring
to a developer's filesystem. It explicitly keeps physical-device admission,
physical acceptance and firmware-write permission false. The model receipt
inside it continues to identify a model-only observation.

For a physical read kit, `bindings.predeployment_review_sha256` is selected by
the independently supplied kit digest. `exact_image(..., physical=True,
predeployment_review_sha256=...)` verifies that anchor, the preserved proof and
the actual embedded bytes. Changing only a schema or `model_only` field fails.
For Windows exact-stock restoration, the separate updater admission must bind
the same review digest. It flows through preparation, `validate_target_proof`,
the stock-restoration target proof and journal reopening. The retained archive,
actual stage-nine two-read USB evidence, original SB and historical restore span
remain required. Model-only operation keeps its existing behavior.

This API is for preparation and independent review of private test kits. The
ordinary Manager user does not type these internal hashes or operate a model.
No current physical acceptance or completed Rev17818 lifecycle proof is asserted
by adding this code. An absent complete model receipt or independent review
leaves qualification blocked; a separate exact-device and exact-job write
admission remains mandatory before any physical deployment.

## Existing Windows transaction entry

A qualified finalizer uses the existing `TargetProof` with its qualified
`candidate.json` as `image_receipt` and its unchanged `admission.bin` as
`bootstrap_receipt`. This is a separate Windows-only target family. It requires
an independently bound `predeployment_review_sha256`; model receipts and other
contexts remain ineligible. Compatibility and the ordinary updater's real SB
plan still run. The finalizer family reuses the exact embedded-package verifier;
it does not inherit or relax the ordinary Bootstrap hook checks.

The initial cleanup target must follow the admission's exact installed image.
The continuation must follow the exact precontrol SB in its preserved model
receipt. Existing immutable journal replay derives the same bytes and bindings
again. A new transaction cannot use an unrelated starting image.

The reviewed deployment configuration supplies `user_archive`, selecting the
complete external archive directory without an additional manual hash field.
Its independent physical admission binds both `finalizer_admission_sha256` and
`user_archive_receipt_sha256`. Manager holds the existing `ArchiveOwner` during
prepare, write and resume. Archive identity is checked before every updater
command, and an unconfirmed worker exit retains the archive with the raw backup,
journal and trace. Missing or changed archive evidence stops the operation.

The optional source test `ASPEX_TEST_REV17818_ORIGINAL` supplies a private exact
original SB for real assembly/profile/plan/journal integration checks. The test
uses a synthetic small addon, admission and review; it is neither executable
lifecycle evidence nor a physical qualification. No firmware file is included
in source distribution or written as a deliverable by that test.
