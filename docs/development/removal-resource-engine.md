# Recoverable resource purge engine

`migration/src/removal_purge.c` executes one explicitly selected resource action
against the existing v2 journal. It is a portable core with trusted verifier and
filesystem callbacks, not an original-firmware adapter or an accepted uninstall.
The original mutable AXUN path stays closed. The read-only F5/F6 builds keep their
existing meaning and do not link this code.

An immutable `AXUPURG1` capsule binds the exact transaction, plan, native capture,
independent backup receipt, active identity, finalizer, original firmware and
pre-purge terminal inventory. Its complete SHA256 must equal the v2 record's
expected capsule. Each 320-byte action binds the exact UTF16 name, raw directory
slot/SFN/token/first cluster, length, full content SHA256, complete chain SHA256,
and inventories before and after the action. The twelve existing resource names
are an exact allowlist; matching a name does not establish ownership. Capsule
membership, inventory continuity and duplicate physical identities are checked
before any callback. There is no editable authorization boolean.

The engine requires a healthy, freshly reread v2 pair and an already verified
`FINAL_PURGE_READY` or `FINAL_PURGING` record with zero typed actions. Ordinary
Catalog deletion and SAVE supply the separate prior typed transition; this core
cannot modify `calc.settings`. Every action follows this order:

1. Acquire the resident, fenced filesystem owner; verify the capsule/backup and
   exact current inventory and target through original read/EOF/close semantics.
2. Publish the pending action through the existing two-slot sync/readback
   journal, then obtain another fresh target proof before calling unlink.
3. Call ordinary original unlink, sync, and independently prove complete chain
   release and the exact retained inventory before publishing the cursor.
4. Verify all file/journal/task/callback owners are quiet, then release the lease.

Every failure after acquiring or attempting to acquire the owner poisons this
instance and retains its lease state. A failed release after cursor publication
also returns failure; the output is unchanged and a later recovery must inspect
the actual journal. The existing owner wrapper preserves physical handles after
failed close and unknown ownership after failed open. It must not be reset to
silence these errors.

An interrupted pending action has three distinct outcomes. A fresh exact PRESENT
proof permits the same unlink. A fresh full REMOVED proof permits cursor
publication without a second unlink. A missing name without complete cluster and
inventory proof requires recovery. The original directory deletion precedes its
chain truncation, so a tombstone is insufficient. Every original chain cluster
must be free; cluster reuse, increased aggregate free count, and same contents
at new retained-file clusters are all insufficient. A partially released chain
requires separately verified recovery or restoration of the complete model
backup. This engine does not repair or guess allocation metadata.

`tests/test_removal_purge.py` compiles the real C codec, journal, owner and engine
under ASan/UBSan. The harness checks two consecutive actions, capsule membership,
callback reentry, durable pending bytes at unlink, fresh witnesses, eleven
failure points, failed-close physical ownership, restart before unlink, restart
after complete unlink, the tombstone/allocated-chain window, reused clusters and
retained-file relocation. These are abstract callback tests. They do not prove
the original filesystem, its exclusion from background writers, residency under
locks, or actual power-loss behavior.

The remaining adapter gates are concrete: obtain and bind complete original FAT
chains; prove the exclusive early filesystem owner and closed native handles;
keep all callback code, literals, veneers, data and the transaction stack inside
the pinned owner before taking its lease; validate the same conditions through
real model interruptions. An outer NAND lock cannot cover page-faulting code.

Resource purge is followed by a separate terminal handoff. Its externally saved
capsule and complete backup must remain independently recoverable while the two
control slots and any on-device capsule are deleted. Missing controls never
imply completion. Only an exact fresh terminal inventory and full allocation
proof permit the original updater to restore the three system drives. A mixed
finalizer/original image is resumable only through an exact write-ahead batch
frontier and full readback of all three drives; unknown bytes require recovery.
Pure-stock cold Apps, Program, Note, objects, HID and normal SAVE/OFF are the
acceptance gate. Diagnostic park is not OFF, and leaving the control resources
behind is not complete uninstall.
