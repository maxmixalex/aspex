# Model-only sector update journal V1

`tools/model_deploy.py` has an explicit, opt-in continuation path for an interrupted
compatible SB update in the original-updater model. The default invocation still
requires all three replicas to contain the complete supplied base image before
any write. Journal V1 accepts mixed replicas only when their bytes follow the
same immutable job and its durable progress records.

**V1 requires a positively recognized Bootstrap build and refuses every
exact-stock target, including Bootstrap removal, before launching a model.** The existing exact-stock migration-receipt gate is unchanged.
F→O continuation remains blocked pending independent terminal-state and user-data
proofs. This journal is not a full uninstall, a physical USB recovery tool, an
independent boot witness, or proof that user-data contents survived an interruption.

## Inputs and use

Use the same verified model binary, original updater, source files, optional
model rebuild receipt, base SB and target SB throughout a job. Keep these inputs,
the matching image-builder `candidate.json` and Bootstrap `build.json`, the
private journal directory, and each closed NAND/run directory. Journal files
contain private firmware bytes and must stay outside the public repository.

The journal parent must already exist. Every path component must be a real
directory, without symlinks or `..`. Creation requires an absent destination and
makes it private to its owner. An exclusive `flock` is held from before model
launch until the installer has closed. This is a Linux host path; there is no
physical-device backend.

Start a new job with a stopped seed and a new output directory:

```sh
python tools/model_deploy.py \
  --base /private/base.sb --target /private/target.sb \
  --updater /private/original-updater.sb --binary /private/qemu-system-arm \
  --seed /private/closed-seed.bin --out /private/first-run \
  --journal-create /private/update-journal \
  --journal-target-receipt /private/target-image/candidate.json \
  --journal-bootstrap-receipt /private/target-bootstrap/build.json
```

The creation receipts must come from the current recognized image builder and
`bootstrap/build.py` family (`aspex.bootstrap.build.v1`, no linked Runtime or
applications). The gate checks their hash linkage, whole target hash, all required
Aspex integration variants, current builder/SB-parser/profile/source hashes, the
actual appended Bootstrap bytes at `0x6B85B0`, and both exact C03 veneers against
the receipt's in-range ARM entry points. Both raw receipts are archived in the
journal and revalidated on resume. `exact_original_image=false` alone is
insufficient: the general compatibility check permits selected original and
Aspex instruction forms and is not a Bootstrap-presence test. Diagnostic finalizer
builds outside this positively checked family are refused by V1; their separately
reviewed legacy deployment path is unchanged.

This is a known-build-family gate for retained build receipts, not authentication
or semantic verification of arbitrary third-party code. It does not prove the
Bootstrap will boot or that a compiler produced the declared source faithfully.

Supply the existing `--binary-receipt` and `--library-path` options when required
by that model package. The program prints `journal_job_sha256` after publishing
and reopening the immutable job and initial state, before the first C123 write.
Retain that exact value separately. It identifies `job.json`, including its
artifact hashes and derived batches; it is not a signature or a substitute for
trusted initial preparation.

After an interrupted model process has fully stopped, preserve its run and NAND.
Resume from that **closed interrupted NAND** into another new output directory:

```sh
python tools/model_deploy.py \
  --base /private/base.sb --target /private/target.sb \
  --updater /private/original-updater.sb --binary /private/qemu-system-arm \
  --seed /private/first-run/nand-working.bin --out /private/resumed-run \
  --journal-resume /private/update-journal \
  --journal-sha256 THE_RETAINED_64_HEX_JOB_SHA256
```

The model installer makes a fresh working copy and verifies the input seed did
not change. It never resumes by modifying the original seed or a previous run.
The initial source-file and copied raw-NAND hashes remain in the immutable job.
A resumed seed is expected to differ after an interrupted write: acceptance is
based on the complete drive table and all three authorized system spans described
below. Bytes outside those spans, including user data, are outside this journal's
proof. Do not pass a live NAND file or infer whole-NAND integrity from success.

If initial publication failed before a complete job plus `state-00000000.json`
exists, that directory grants no continuation. Preserve it for diagnosis. An
existing job/generation is never replaced, reset, or silently turned into a new
base. Source changes also invalidate resume; retain the original tooling instead
of editing a job or its progress records to bypass an identity mismatch.

## Frozen scope and state transitions

The initial original-updater inventory reads the full C005 drive table, C012
sector sizes, and complete planned spans for tags 0x50, 0x60 and 0x70 before any
C123 command. Each replica must match the entire supplied base prefix. Its
actual remaining tail bytes are archived independently; assumed erased padding
is never substituted for these preimages.

The job stores the exact table bytes, 2048-byte geometry, capacities, all three
preimages, supplied base and target hashes, source/model/updater identities, exact raw target receipts and
initial seed hashes. Every load recomputes the compatibility plan, span, exact
per-replica changed-sector sets and consecutive batches of at most four sectors.
The span is the sector-rounded maximum of the base and target lengths, with a
32 MiB V1 limit. The target suffix is explicitly padded with `0xff`. Write order
is 0x70, then 0x60, then 0x50. No caller-provided range is an authority.

| Durable state | Accepted current bytes | Next action |
|---|---|---|
| Start or verified cursor | Earlier batches equal target; all later and unchanged sectors equal that replica's archived preimage | Publish intent for the next derived batch |
| Pending intent | Same rule outside this one exact batch; only this batch may contain arbitrary torn bytes | Read pending extent; if already target, verify without replay; otherwise write its exact frozen target bytes and read back |
| Verified next cursor | Pending extent has matched target | Continue; read the complete finished replica before entering another tag |
| Complete | All three complete target spans have been read back | A repeated invocation rechecks identity and all target spans, with no write |

On restart, the complete table must match before the host reads the selected
replicas. All three complete spans are classified before any write. Unchanged
sectors within the span remain bound to the exact per-replica preimage, including
an unchanged tail. An unexpected byte in an earlier, future or unchanged sector
stops continuation. Unknown bytes never become a replacement base image.

Each generation includes the immutable job hash, previous record hash, derived
cursor, action and exact pending batch. Loading checks every generation from
zero, with no gaps, extra records, alternative transitions, or caller-supplied
batch arithmetic. A complete chain begins with `start`, even for a zero-write job.

Publication creates a private exclusive temporary file, writes and fsyncs it,
links it to the final generation name without replacement, fsyncs the directory,
removes the temporary link, fsyncs again, then reopens and compares the exact
published bytes. Only then may an intent authorize C123. A returned command must
have successful status and zero residue; its exact batch must read back before
a verified generation can be published. Complete target-span readback precedes
the terminal generation. Temporary leftovers grant no permission. Publication,
transport and readback failures retain the last published records and stop the
current attempt; they do not reset a pending intent.

## Current verification boundary

`tests/test_model_deploy_journal.py` uses synthetic nonuniform data and a fake
original-updater transport. It exercises production journal persistence, whole
chain validation, current-media classification and command sequencing without
firmware or model execution. Coverage includes every one of the 8,193 prefix
completion boundaries in a four-sector write, interruption at each derived batch,
failure after every durable generation, fsync failures at publication boundaries,
status/residue/short-read failures, already-completed pending writes, incorrect
replica/tail/table/geometry, chain and artifact tampering, no-overwrite publication,
real exclusive locking, no-follow path/file checks, missing initial generations,
and positive target-family/receipt/append/veneer checks. The exhaustive byte loop
uses an already durable pending state and exercises classification plus repair;
the separate generation tests use real files, links and fsyncs.

These are host fault contracts. They do not establish actual original-model
interruption/resume acceptance, actual NAND power-loss behavior, mixed F/O
continuation, a terminal finalizer proof, physical-device behavior, or completed
uninstall. Model acceptance must use the exact frozen code/input combination and
retain its own closed before/after evidence; earlier model runs do not cover V1.

Run the bounded host contracts with:

```sh
python -m unittest tests.test_model_deploy_journal tests.test_model_deploy -q
```
