# Canonical Aspex entry removal

This note records the narrow serialized Catalog change used when an explicitly
selected, fully archived Aspex 3.0 platform entry is removed. It is source-level
format evidence, not a claim of model or physical-device uninstall acceptance.

The pinned original Rev 19148 SB SHA-256 is
`1eed3bed373d8721d7ba79aa9d217a18fe40e475dff5395ccf532e0d15b26cc5`.
No original firmware bytes are included in this repository.

A read-only recheck used candidate SB
91708d344ae3c361dfd0d5f1ee8a9544fb1969bcbc01870204e697fd6e19416a.
The exact ranges 0x10A474..0x10A528, 0x10ADE0..0x10B3EA, and
0x10B3EA..0x10B6AC do not overlap any stock patch in that candidate's Bootstrap
build receipt. This does not label the entire candidate as pristine firmware.

The canonical file is exactly `Aspex.hpapp` and contains 60 bytes. Its fixed
words are class 15, schema 1, one 32-byte AXCA record, AXCA schema 1, App ID
0x41535058, version 0x00030000, ABI 1, flags 1, and zero metadata bytes. The four
original numeric-setting words are preserved without assuming their defaults.
Any different name, ID, version, fixed structure, metadata, or trailer prevents
the special removal policy. An ordinary user App is never deleted by this rule.

The original writer at 0x10B3EB passes the 0x470-byte configuration header from
manager+0x1B4 to typed writer 0x1658CD at 0x10B466. Its callback at 0x10ADE0
writes names in the unsorted manager+0x1C array order. The count at file offset
0x1BC is manager+0x370. The word at 0x1C0 is sort mode (manager+0x374), not a
selected-App index. The byte at 0x1C4 (manager+0x378) is read by boolean UI
branches at 0x1440BC, 0x1445AE, and 0x152E76; 0x157C76 reads it for a widget and
0x157C8E clears it. Its full containing word is preserved.

The reader callback at 0x10A529 restores raw names. Finalization at 0x10A474
compacts missing entries and updates the count; 0x10A51C loads the first retained
raw entry and 0x10A522 selects it via 0x10B75A. The live current-App pointer is
manager+0x18, outside the serialized header. Original Catalog deletion at
0x10B6AD likewise selects the first other raw entry when deleting the current
App, then shifts the raw array at 0x10B71A..0x10B72E.

The converter therefore removes only the exact UTF-16 Aspex name record and
decrements the count. Remaining App names keep their order. All other fixed
header bytes remain exact. If Aspex was first, the original cold loader chooses
the next retained App; otherwise the previous first App remains first. Duplicate
or empty names and removal of the sole saved App are rejected. An absent Aspex
name needs no count change. Saved view/editor state must still pass the existing
inactive Home classifier. Ordinary history/Ans bindings are transformed before
the name record is removed; reported reference indices continue to refer to the
archived source.

The platform body itself stays in the exact recovery archive; it is marked for
explicit deletion, not replaced with a Function placeholder. Associated
Aspex.hpappnote and Aspex.hpappprgm files are retained; Program command bindings
can be unbound while preserving source. Resource-file purge selections remain
separate. The helper and receipt must require matching explicit canonical
selection, archived original bytes, the settings transformation, and verified
absence after unlink before claiming complete removal.

A typed-file rewrite path additionally needs a proved original save before the
complete backup, followed by no normal save after that rewrite. Otherwise a
still-live original manager could overwrite the converted settings. Original
firmware restoration and physical transport acceptance are separate gates.

The model-only alternative in `finalizer/catalog_removal.py` and
`finalizer/catalog_observation.py` observes ordinary original Catalog deletion
and then allows the original manager to serialize its own state through normal
SAVE/OFF. It does not apply the converter bytes to hot settings. Its narrow
selection accepts only the canonical platform removal, no additional command
unbinding or archived companion deletion. Before the selected-App callback can
continue, the observer requires a new original read-only open, constructor-bound
raw identity, complete exact 60-byte read and successful close, plus matching
live App metadata/body and the original saved Catalog order.

Original deletion attempts types 2, 7 and 8. The observer checks the actual
UTF-16 unlink paths and the selected raw slot returned by original lookup before
the unlink mutation. Types 7 and 8 must report absent; resolving any real
companion slot stops the model before that operation can mutate it. Return
association uses the original current task and exact stack depths. Original
Catalog compaction must retain the same other object pointers and names in
order. Re-entering the platform factory after deletion is rejected because it
could regenerate the platform entry. The guard attaches before cold boot so an
already-cached App body does not substitute for a fresh filesystem read.

These are executable observation gates and negative fixtures, not a completed
native-deletion run or a general storage exclusion guarantee. The selected
operation must still be independently replayed from raw RSP, followed by normal
SAVE/OFF and a fresh capture verifying the unselected original data. Verified
owned-container cleanup, original updater restoration and pure-stock cold
validation remain separate steps. No physical write path is enabled.
