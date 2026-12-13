# Complete result reuse and paged history

This change raises the compact companion input extent from 257 to 4096 bytes
(including NUL), independently of the original Home handoff contract. The
internal phase version is 0x00010004; mixed supervisor/UI/engine versions are
rejected. It adds 3839 bytes to the persistent phase view, not to Core.

A structured result is copied from its exact source span. An unsupported result
is retained as complete linear text, excluding terminal display newlines.
375-digit factorial results and inputs of 4095 bytes can be edited and submitted.
A capacity error leaves the existing input unchanged. This remains an explicit
application budget, not an unlimited expression claim.

Paged notebook slots are sized from the input, answer and session capacities
and rounded to a 512-byte boundary (12800 bytes; 115200 logical bytes for nine
slots). History rows retain only a 256-byte preview, marked separately. Preview
rows never enter the executable session serialization; recall reads the entire
record and validates its full CRC, including bytes beyond the preview.

## Verification

- `compact/check_ui.py`: host UI key sequences reuse and edit complete 375- and
  4095-digit results and retain unsupported linear syntax.
- `compact/check_notebook.py`: ASan/UBSan covers long input/result persistence,
  reopen, preview exclusion from session commands and corruption beyond byte
  600. Existing short-write/save-failure and repeated-phase ownership cases pass.
- `compact/check_notebook_arm.py`: ARM and Thumb versions pass 295670 checks,
  with a 16 KiB reserved stack and balanced owned resources.
- `compact/check_session.py`: generation, CRC, short-I/O and variable persistence
  contracts remain passing.

These are host and isolated ARM contracts. They do not establish final original
OS LCD interaction, final combined module memory peaks, or physical hardware
acceptance. Natural editor integration and the final product run are separate
required evidence.
