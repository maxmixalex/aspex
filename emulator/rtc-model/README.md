# RTC PERSISTENT1 contract

SigmaTel's *STMP3770 Product Data Sheet*, version 1.04 (2008-03-14), section
19.8.8, page 630, Table 850 defines PERSISTENT1 bits 31:0 as a writable GENERAL
field. Section 19.3 describes the shadow-to-analog copy and software ownership
of registers 1 through 5. The original HP Rev 19148 NAND mapper uses bit 16 of
PERSISTENT1 for its saved-map flag.

Patch 17 corrects the model's `0x0000000f` write mask to `0xffffffff`. Register
aliases, copy timing, reset values and VMState serialization are unchanged.
A newly created model still starts with zero in PERSISTENT1. A NAND-only
checkpoint does not contain RTC state; this correction does not change that
checkpoint contract.

Primary reference: [STMP3770 v1.04, page 630](https://device.report/m/d19868297f397fed514c029980b118e69f2a86df738eaa81af2a5468d62bd04c.pdf#page=630).

## Focused peripheral checks

Use the existing qtest framework from the pinned EmuGII source reconstructed by
`emulator/prepare.py`. Install `pytest` and `pytest-asyncio` in the test environment.
From the Aspex checkout:

```sh
ASPEX_EMUGII_SOURCE=/absolute/path/to/build/emulator-source/emugii
ASPEX_MODEL=/absolute/path/to/build/emulator/qemu-system-arm
PYTHONPATH="$ASPEX_EMUGII_SOURCE/tests/stmp3770_contract" \
EMUGII_QEMU_BINARY="$ASPEX_MODEL" \
EMUGII_QEMU_CWD="$(dirname "$ASPEX_MODEL")" \
python -m pytest emulator/rtc-model/test_persistent1.py -q
```

The tests cover the unchanged zero reset value, all 32 writable bits, SET/CLR/TOG,
the pending-copy flags, an analog-to-shadow refresh, and high-bit retention after
an ordinary chip reset. They supersede the pinned upstream test that incorrectly
treated PERSISTENT1 bits 31:4 as reserved. They reuse the upstream device harness;
no HP image or ARM program is executed. Device checks alone do not prove native
application persistence or real-calculator acceptance.
