# Acceptance and evidence

This record separates source/build checks, original-OS execution in EmuGII, and
physical-device conditions. The model executes the original Rev 19148 ARM OS;
host-only loader tests do not count as application execution. Large traces,
original HP inputs and NAND checkpoints are retained separately from this source
repository.

## Build boundary

The current maintained source builds three independent layers and seven example
packages. The complete build checks that no application object is linked into
Runtime and no Runtime implementation object is linked into an application.
Host ownership, allocator, stdio, container and transaction checks pass under
ASan/UBSan. Formatting and Python checks pass.

| Current build product | Bytes | SHA-256 |
|---|---:|---|
| Permanent bootstrap | 6,172 | `e6f52a18cf9b079e06fbc97d863b41d709b4a365b81d8e9b0626e0267ac0ab82` |
| Runtime 2.0.2 AXRT | 23,716 | `2b3a233b90390b30f0b9693c7e7a4533488161e8e2cf563de72779ba1ed0284e` |
| GraphPad 1.0.0 AXF | 3,344 | `de77fcbbd44ba8357f75e6a64066ce3bc253b11322ea840ca48598c7134fb929` |
| Standard C 1.0.0 AXF | 46,636 | `b5b4f38bb2d23f3e0087b0b78b3e49f930e53eb89343c9925aaf75ea0c237805` |

The SDK's standard-C example has a declared loaded extent of 62,320 bytes and
links real pinned newlib/libgcc archive members. Its host contracts and ARM link
are distinct from executing that application on the original OS.

A fresh remote checkout of commit `5401e18a478fa2d89ef2b20c4b5dc60c12ce8d1d`
installed its own Python environment and checked compiler packages, with the
previous workspace environment unset. Formatting, host tests and the complete
build passed; all nine primary products matched that commit's reviewed build.
The optional integrated image also matched when built from newly extracted HP
inputs. The corresponding [GitHub CI run](https://github.com/maxmixalex/aspex/actions/runs/47558541655)
passed. The subsequent 2.0.2 changes retain identical bootstrap and application
bytes and change only the independently loaded Runtime.

The [official Kit extraction](building.md#original-firmware-inputs) was exercised
from the downloaded, hash-verified HP installer through MSI and CAB to both
original SB files. The outputs match the original firmware/updater identities in
`firmware/inputs.lock.json`. The installer and custom actions were not executed.

## Original updater and system deployment

The original ARM updater has completed both full installation and differential
system installation in the pinned physical-input model. All three complete
system replicas were read back. The audited USB commands contain no data-drive
write, media erase or format operation.

The first independent-bootstrap candidate required 148 changed 2,048-byte
sectors per replica, instead of all 3,118 sectors. Full and differential runs
produced the same complete NAND bytes. A later bootstrap candidate required ten
changed sectors per replica and also passed full base preflight and target
readback, in replica order `0x70`, `0x60`, `0x50`. These counts describe the
tested candidate pairs; every later candidate must recompute its own delta.

The current final bootstrap also fixes native App names being mistaken for
localized built-in names. The entry veneer is guarded by exact original bytes,
and its stock continuation was checked for register/stack equivalence. That
instruction-level check is not, by itself, a complete original-UI acceptance.

## Program transport and native Apps

An original-system installation run transported an independent Runtime 2.0.0
and GraphPad through thirteen sequential, same-name Program carriers. It used
the original F7 source receiver and F8 readback, ordinary Program Catalog RUN,
and actual native command returns. All 100 expected native returns and all
26 original RUN/evaluation returns matched; the sixteen observed Runtime loads
matched the independent AXRT image after relocation and zero BSS initialization.
The observed carrier name/source was checked before each RUN.

Both final SEAL commands succeeded. The host model was then externally
terminated with SIGKILL during the last USB disconnect, after transfer of the
small completion receipt and before normal OFF. This run proves completed
package publication at the original file-service boundary; it does not claim
normal OFF or generic power-loss safety.

A separate new-process cold boot from that retained state restored sixteen
original App objects, including GraphPad as native class 15. Ordinary Apps
selection and START then reached the permanent class callback, independently
loaded Runtime, and GraphPad's ARM entry with zero PPL arguments and its private
application stack. The original display showed GraphPad's canvas and softkeys.
This is actual original-OS Catalog activation. The user path does not type an
`ASPEX()` expression.

In the normally closed baseline run, ordinary draw/direction keys produced a
seven-pixel stroke. SAVE wrote and reopened a 752-byte `page1.dat`, with SHA-256
`752a5f306741b341257caa790616e3706a17dfd62ae7c188b79f79cbef030896`, valid CRC,
EOF and successful closes. F6 returned to original Home. A new `2+3` evaluation
returned 5, `42` was stored to A, and original Function retained `F1(X)=X*X`
and displayed its parabola. The run then used ordinary OFF input and exited
normally. The observer recorded no post-boot guest writes; an independent
audit reconstructed all 17 AXF relocations and matched the actual application
image, private stack, preserved registers and empty resource scope after exit.

The final-bootstrap differential deployment used that normally stopped,
data-bearing state. All three target system copies passed readback; the input
checkpoint remained unchanged, and no user-data drive writes were issued.

The consolidated final-bootstrap/Runtime-2.0.2 lifecycle acceptance is still
being completed. Runtime 2.0.1 has already been independently published through
the original Program receiver and RUN path; the Standard C and additional AXF
installation stream is in progress. Runtime 2.0.2 adds synchronization of all
original SAVE copies, preserves live numeric settings across lazy body loading,
and deletes only the selected copy until the last copy uninstalls its package.
Its seven bounded ARM adapter checks use stubbed stock APIs and do not establish
original-UI acceptance. Final copy/update/disable/delete/Clear All behavior,
Runtime rollback/purge/reinstall, Standard C execution and cold file persistence
must be tied to their actual run receipts before being marked passed here.

## How to assess a run

The maintained workflows retain source and input identities, command reports,
readback hashes, actual calls/returns, screenshots and a verified stopped NAND.
For original-OS behavior, check the complete chain:

1. The input firmware, bootstrap and model match their recorded identities.
2. The original updater installed the expected system copies, or the supplied
   latest stopped state derives from an audited installation.
3. A package's Program sources reconstruct its full independent container and
   each expected original command actually returns before publication.
4. The selected original Apps row starts the intended application identity.
5. The observed ARM Runtime and AXF bytes match their independently built files;
   stack and callee-saved register handoffs are preserved.
6. Application services operate and cleanup returns to an ordinary original
   view; normal calculations and App operations remain usable.
7. A new process restores the expected package state and application data.

USB transactions use the model's peripheral host interface. After the declared
functional ROM boot, acceptance tools do not inject guest executable code,
register values or a new application PC. Read-only debugger observation and
ordinary front-panel input are recorded separately from peripheral transfers.

## Physical devices and Rev 17818

No physical modified-image boot or native application execution is claimed.
The actual device's ROM/OTP acceptance, recovery transport, flash behavior and
cache/service contracts require device evidence. The available older ARM image
has a January 2012 date and is not a verified Rev 17818 sample. The concrete
September 2012 Kit acquisition lead and unsuccessful download attempts are
documented in [Compatibility](compatibility.md).
