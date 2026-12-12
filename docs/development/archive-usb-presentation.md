# Optional bilingual archive transfer view

The `archive-v2-ui` helper adds a complete English/Chinese USB transfer view to
the original-data archive workflow. It is a separate optional helper, version
`0x30002`, and uses the existing version-2 archive disk protocol. The old
`archive-v2` helper remains available. This is an integration candidate; its
new transfer view has not yet completed original-OS LCD and USB qualification.

## Ownership and compatibility

The private synchronous diagnostic context has an optional tail callback.
The Runtime checks the helper version before allocating its archive writer:

| Helper version | Disk protocol | ARM context bytes | Transfer presentation |
| --- | --- | ---: | --- |
| `0x30000` | 1 | 40 | Existing resident fallback |
| `0x30001` | 2 | 40 | Existing resident fallback |
| `0x30002` | 2 | 44 | Borrowed synchronous presenter |

Older helpers receive exactly the old prefix length. The new helper requires
both the full context and its non-null `transfer_view` callback. Unknown and
crossed versions are rejected. No SDK ABI changes or archive-record changes
are hidden in this private extension. An older Core that supports only the
first two helper versions cannot run the new helper.

The helper prepares its presentation object before `begin` acquires archive
ownership. It copies the required small-font metrics and packed glyph bits
into its own bounded object. The verified Rev 19148 font source is borrowed
only during preparation; the object retains no font image pointer or font
service callback. The cache costs 4,068 bytes on ARM, including metadata.

During USB ownership, drawing uses the copied glyphs, helper-owned labels and
the existing pixel/line callbacks. A validated resident display callback is
cached before ownership and used to request presentation. Both current
`UI_THREAD | EXPERIMENTAL` display flags and the stable `UI_THREAD` form are
accepted; unknown flags and non-UI services are refused. Drawing does not
query services, read original fonts or open files. These guarantees do not
claim that every original graphics primitive is independently page-free.

The presenter is borrowed only for the synchronous storage session. No USB
task or callback keeps it after the session returns. The helper, cache and
borrowed surface remain alive throughout all transfer, confirmation and
finishing frames. Original file handles close before transfer begins; an
uncertain source close retains the established failure behavior. The helper
does not restore the original UI or release the resident quiet owner itself.

## Display and bounded storage

The view has a common title bar, connected/disconnected and transfer status,
two KiB counters, and matching Exit/Resume/Stop soft keys. It respects the
original language selected for the archive helper. Every label and decimal
digit must fit its actual column or soft-key extent before the cache is
accepted. If the verified font is unavailable or malformed, preparation
selects a complete resident English fallback.

The original full-width question mark has a positive left bearing of three
pixels. Cache validation therefore checks the bounded bearing together with
actual glyph and label extents instead of assuming every glyph starts within
two pixels of its origin.

A small shared unsigned-decimal formatter uses at most 90 subtractions and
eleven caller-owned bytes. It avoids pulling the division helpers into the
optional maintenance image. With the same mixed ARM/Thumb, `-Oz`, LTO and
split-module build flags, the measured Core `0x30131` candidate uses:

| Allocation | Bytes | 4-KiB pages |
| --- | ---: | ---: |
| Core, including header/alignment allowance | 61,047 | 15 |
| Shell prefix, after omitting its maintenance resource | 55,263 | 14 |
| Maintenance, including header/alignment allowance | 20,335 | 5 |

The glyph cache belongs to the archive helper, not to the resident Core.

## Evidence and remaining qualification

`tests/test_archive_usb_ui.py` compiles the production renderer with ASan and
UBSan. Its synthetic source is freed before drawing. The contract covers
both languages, ten malformed-font cases, complete fallback behavior,
display-service flags, full/partial updates, confirmations, finishing frames
and the maximum 32-bit counters: 1,720 view updates in total. Decimal boundary
strings are checked independently.

A private check against the exact original font image found all 49 English
and 83 Chinese glyphs, with a 12-pixel line height and maximum 11 by 11 bitmap.
Both caches still rendered after the entire source image was overwritten and
freed. Original font bytes remain outside the repository and distribution.
This is source-coverage and memory-lifetime evidence, not an LCD screenshot.

`tests/test_archive_sink.py` executes the native writer through FatFs and
independently parses the produced stream, including the new helper/disk pair.
The version-pair tests keep unknown and crossed versions rejected. Existing
legacy transfer callbacks retain their null-presenter fallback path.

A separate three-case ARM926 contract executed the built helper itself. Old
40-byte contexts and absent tail callbacks returned `AX_E_ABI` before surface
borrowing or file operations. The valid case closed all source descriptors
before the synchronous provider called the helper's three real ARM drawing
phases. It checked every callback's preserved registers, stack and ARM state,
and the final helper return without an original-UI redraw. The provider and
files were synthetic; original USB, Core teardown and LCD qualification are
separate requirements.

The earlier Core29 Chinese run reached the real archive result page and
captured the existing English fallback on the actual model LCD. Its later
independent Linux readback was interrupted by host OOM, so it is not a
complete archive qualification. The new helper/Core combination must still
run both language plans, independent USB verification, original HID recovery,
normal exit and OFF on the same frozen build before product acceptance.
