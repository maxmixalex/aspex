#ifndef ASPEX_REMOVAL_PURGE_H
#define ASPEX_REMOVAL_PURGE_H
#include "ax_removal_journal.h"

/* A fixed resource action, NOT a pathname or a request from an application.
 * Wire: magic[8], index, bytes, raw slot index, token[2], first cluster,
 * raw directory entry[32], content SHA256, complete original chain SHA256,
 * pre/post retained-inventory SHA256, UTF16 byte count, UTF16 name[64],
 * zero[60]. All integers are little endian. The complete wire is the v2
 * journal's pending-action digest. Only the twelve exact resource names are
 * accepted; no prefix, case folding, short-name fallback or mutable AXUN.
 */
#define AX_REMOVAL_PURGE_BYTES 320u
#define AX_REMOVAL_PURGE_CAPSULE_HEADER 256u
struct ax_removal_purge_action {
  uint8_t wire[AX_REMOVAL_PURGE_BYTES];
};
enum ax_removal_purge_presence { AX_REMOVAL_PURGE_PRESENT = 1, AX_REMOVAL_PURGE_REMOVED = 2 };
struct ax_removal_purge_proof {
  uint32_t lease, sequence, presence;
  uint8_t action[32], inventory[32], chain[32], capsule[32];
};
/* These are trusted verifier contracts, not attestations supplied by a host.
 * enter establishes the pre-deserialization fence, sole filesystem owner,
 * resident code/rodata/stack and independently verified complete backup and
 * capsule bindings of the supplied journal record. It returns a fresh lease.
 * A failed enter may already own resources: the engine retains recovery state.
 * No outer NAND lease may surround a callback that can page from NAND.
 *
 * prove independently reopens/reads to EOF/closes and binds the ORIGINAL name,
 * raw slot/SFN/token/cluster, content and complete chain to the action. It also
 * checks the complete current inventory, excluding the explicitly owned v2
 * controls. The chain digest binds the ordered original cluster list and its
 * allocation metadata, not just its length/first cluster. REMOVED means EACH
 * captured cluster is still free (none reused) and the complete post-inventory
 * is exact, including retained names, raw identities/chains and file contents.
 * Equal contents at a reallocated cluster, NOT_FOUND, a directory tombstone,
 * or increased aggregate free space do not satisfy this contract.
 * sequence increases within this lease. capsule is the digest of independently
 * read actual capsule bytes. A failed close/open must retain its physical owner.
 *
 * unlink uses the ordinary original filesystem API for this exact action.
 * sync and prove must finish before cursor publication. quiet verifies all
 * synchronous/asynchronous owners and handles, including the journal adapter;
 * it does not release the lease. leave releases it only after durable commit.
 * All callbacks and their indirect code/data must belong to the same resident
 * transaction owner. This core does not implement the firmware adapter.
 */
struct ax_removal_purge_backend {
  void* user;
  int32_t (*enter)(void*, const struct ax_removal_record*, uint32_t* lease);
  int32_t (*prove)(void*, const struct ax_removal_purge_action*, struct ax_removal_purge_proof*);
  int32_t (*unlink)(void*, const struct ax_removal_purge_action*);
  int32_t (*sync)(void*);
  int32_t (*quiet)(void*);
  int32_t (*leave)(void*);
};
struct ax_removal_purge {
  struct ax_removal_journal* journal;
  struct ax_removal_purge_backend backend;
  /* Immutable, resident AXUPURG1 capsule: magic[8], byte length, count,
   * transaction[16], then PLAN/NATIVE_CAPTURE/BACKUP_RECEIPT/ACTIVE_IDENTITY/
   * FINALIZER_IMAGE/ORIGINAL_IMAGE/TERMINAL_INVENTORY hashes and action wires.
   * It has no authorization flag. Every step hashes all bytes and matches
   * every binding to the actual v2 record before entering the backend. */
  const uint8_t* capsule;
  uint32_t capsule_bytes;
  uint32_t busy, poisoned, lease_owned, lease, sequence;
  int32_t first_status;
};
int32_t ax_removal_purge_digest(const struct ax_removal_purge_action*, uint8_t[32]);
/* Pure whole-capsule validation against an expected READY/PURGING record.
 * This checks no current source, backup durability or confirmation and grants
 * no journal publication. Transport may check a prospective READY record. */
int32_t ax_removal_purge_capsule_check(const uint8_t*, uint32_t, const struct ax_removal_record*);
/* Exactly one action; accepts FINAL_PURGE_READY or FINAL_PURGING only. A
 * pending action may be retried only with a fresh PRESENT proof, or completed
 * with a fresh, full REMOVED proof. An absent name without the chain proof is
 * recovery-only. Every failure after enter retains the owner and poisons this
 * instance; do not zero/reinitialize it to turn an error into a retry.
 * Output is unchanged on failure, including a failed lease release after a
 * durable cursor publication. Recover by fresh journal inspection after the
 * original owner has been independently resolved, or from the complete backup.
 */
int32_t ax_removal_purge_step(struct ax_removal_purge*, const struct ax_removal_snapshot*,
                              const struct ax_removal_purge_action*, struct ax_removal_snapshot*);
#endif
