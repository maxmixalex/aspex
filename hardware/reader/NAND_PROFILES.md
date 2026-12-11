# Reviewed read-only NAND profiles

The SRAM reader enables array reads only after one of these signatures matches.
All other IDs are reported by INFO with zero geometry and cannot reach READ.
The host independently verifies the ID, geometry, raw mode, transport version
and exact source-derived SRAM build ID before acquisition.

| Profile | Accepted READ ID bytes | Main / spare | Pages / block | Blocks | Address cycles |
| --- | --- | --- | --- | --- | --- |
| Samsung K9F1G08U0D reference | prefix `ec f1 00 95 40` | 2048 / 64 | 64 | 1024 | 2 column + 2 row |
| Hynix H27U1G8F2B | exact `ad f1 00 1d ad f1 00 1d` | 2048 / 64 | 64 | 1024 | 2 column + 2 row |

The new profile follows the Hynix **H27U1G8F2B Rev 1.2, December 2009**
manufacturer datasheet, preserved by the component distributor:
<https://www.farnell.com/datasheets/1605619.pdf>.
Printed page 20, Table 15 identifies `ad f1 00 1d`; page 3 gives the array
organization; page 7, Table 3 specifies four address cycles; pages 8 and 10
specify ordinary page read `00h`, four addresses, `30h`, followed by Ready/Busy
and 2112 serial bytes. The maximum page transfer latency is 25 microseconds.
The older HY27UF081G2A has third ID byte `80` and is **not** this profile.

The exact eight bytes were observed in the CRC-validated 64-byte INFO response
from physical run `20261211T030557059Z-50f67695`. That run used SRAM build
`0d1bae6b6345418431116f1827d80329`, which recognized only the Samsung profile.
It therefore reported zero main/spare/page/block geometry, and the host stopped
at ID admission. It performed zero array reads. The transport, ROM completion,
SRAM reenumeration and INFO framing had succeeded. The first four ID bytes
repeat in the observed eight-byte READ ID transfer; only that complete observed
signature is accepted. A matching manufacturer or capacity byte alone does not
admit another part.

Adding this profile changes only the identity-to-fixed-geometry decision. It
does not change GPMI timing, DMA descriptors, USB transport, the command allowlist,
SRAM reservation or read address generation. `gpmi.c` sends `00 00 00 row_lo
row_hi`, then `30`; it reads all 2048 main and 64 spare bytes with ECC disabled.
The existing 24 MHz clock, conservative setup/hold settings, two-microsecond
Ready/Busy settling delay and bounded 100 ms wait remain in effect. No program,
erase, set-feature, copy-back or OTP operation exists in this reader.

The new payload has a distinct source-derived build ID and independently hashed
ELF, binary and SB image. A new host cannot accept the old zero-geometry INFO
response merely because it knows this ID. The exact full ID remains fixed across
the two acquisition passes. INFO-only admission and a zero-read STOP must succeed
on the physical device before any separate NAND acquisition approval. Model
checks cover both profiles, raw/spare boundary pages, adjacent-ID rejection,
CRC/padding, error latch behavior and STOP across USB reset. These checks are not
physical NAND timing or data-integrity acceptance.
