# Model identity and rebuild receipts

`tools/model_identity.py` accepts either an exact retained model executable or
a successful rebuild receipt bound to the current source lock. Main-OS USB
import requires the physical-input model. The interactive viewer records the
executable identity but does not apply this acceptance gate.

Reconstruct the pinned upstream commits and Aspex patch series as described in
[the model build instructions](README.md). A completed `rebuild.py` run emits a
`build-receipt.json`. Pass both its executable and receipt to the model tools:

```sh
python tools/model_identity.py \
  --binary build/emulator/qemu-system-arm \
  --binary-receipt build/emulator/build-receipt.json \
  --require-usb-inputs
```

The validator requires the actual Linux x86-64 ELF SHA-256, current
`sources.lock.json` hash, pinned upstream commits, all 54 model-file checks,
the exact configure flags, a fresh object directory and successful completion
of the `qemu-system-arm` build. A source-only verification receipt is insufficient.

Each acceptance run records the actual binary and its provenance. Receipt paths
are historical build locations; moving the completed binary and receipt does
not require those directories to remain present. A local receipt is not a
signature or a dynamic acceptance result. A new binary needs its own execution
evidence before it can be described as having reproduced original-OS behavior.

The retained physical-input reference ELF SHA-256 is
`0a375a1bae7f00d076c39489b2dd314e18f38ec7e6922c54d15be0c24201a7f6`.
Its build and execution evidence are preserved outside the source repository.
No binary or complete third-party source archive is distributed in this tree.

## NAND page programming

The current `nand-program-bits-v5` model applies NAND bitwise programming to
both data and spare bytes: a page program cannot restore zero bits to one.
An explicit block erase is required before rewriting a system replica. This
corrects the earlier model's ordinary-memory overwrite behavior. Retained
older ELF execution does not validate this constraint.

The model still stores decoded data/OOB and does not simulate physical ECC8
parity or partial-program limits. A passing model write is not physical NAND
acceptance; real-device erase, program and independent readback are required.
