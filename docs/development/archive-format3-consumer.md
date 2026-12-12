# Archive format 3 consumer contract

Format 3 pairs only with helper version `0x30003`. Its begin/completion magics
are `AXMSCAP3` and `AXMSEND3`, and its frame magic is `0x33434d41`. Existing v2
identity, OPEN, scope, content, seal and end records retain their definitions.
Every non-excluded OPEN must be followed immediately by exactly one kind-13
frame containing the 224-byte `AXHNDL01` record. Its ordinal, file size and
attributes match the current identity; its offset is zero. DATA, including the
mandatory zero-length DATA for an empty file, is accepted only after the binding.

Both the Python stream consumer and the C writer independently validate each
record against the decoded identity, original OPEN observation and directory
scope using the existing binding codec. Missing, duplicated, reordered,
cross-file or malformed bindings fail the capture. An active-container exclusion
has no OPEN and cannot acquire a binding. A terminal record requires every
non-excluded file to have passed binding validation and no pending file/join.

Only a fully validated format-3 summary and its bound file rows set
`opened_handle_to_raw_slot_proven` to true. Each file retains the complete binding
record in the manifest, and the summary records the number of validated bindings.
The guarantee stays `logical-tree`; raw directory EOF is not proved. Conversion
and deletion remain unauthorized. Evidence validation does not authenticate a
producer or prove that an original OS execution occurred.

Format 1 and 2 still require their exact previous helper pairs and frame magics.
Their output semantics do not change, and their handle-binding proof remains
false. A kind-13 record cannot upgrade an old stream implicitly.

## Bounded C join state

The writer retains the existing decoded identity and a 104-byte owned context,
not the 1,152-byte identity wire and 1,130-byte OPEN wire. The context contains
32 raw SFN bytes, the exact OPEN SHA-256, a fingerprint of the decoded identity,
the selected descriptor and the preparation stage. The fingerprint hashes an
explicit little-endian encoding of all identity integer fields, its wire hash,
and exactly the declared name bytes. It never hashes struct padding or unused
name storage and is never persisted as a wire format.

`ax_archive_binding_join_identity` validates an exact wire identity before
publishing both decoded identity and stage-one context. `join_open` validates
the exact OPEN against that unchanged identity and advances to stage two.
`decode_joined` shares the original codec's descriptor-pool, thread/FS owner,
position, cluster, size and raw-slot checks, then compares the identity and OPEN
hashes. These APIs retain no caller pointer and leave outputs unchanged on
failure. The consumer clears the context after a successful binding or an
active-container exclusion. Invalid kind-13 input does not advance or alter the
writer state.

The validator grows from 688 to 796 bytes, an increase of 108 bytes including
the bound-file counter. The context and validator sizes are compile-time gates
in the host fixture. No Core service, original mutex, MMU or NAND behavior is
modified by these consumers.

## Verification

`python -m unittest tests.test_msc_v3 -v` builds a small C consumer fixture and
compares it with the independent Python reader. It checks exact version pairs,
all required ordering transitions, valid and empty files, record/header damage,
every join-context byte, modified identity fields, immutable failure outputs,
caller-buffer overwrite, external copy/readback and unchanged legacy semantics.
A standalone ASan/UBSan build also consumes the synthetic stream.

The exact native compile commands are exported by
`tests.test_msc_v3.compile_command(output, shared=False)` and the same function
with `shared=True`, for CI's compilation database. These tests use synthetic
records and do not replace original-OS producer or USB acceptance.
