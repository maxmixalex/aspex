#ifndef ASPEX_ARCHIVE_BINDING_H
#define ASPEX_ARCHIVE_BINDING_H
#include "ax_archive_v2.h"

/* Opt-in evidence for an actual original read-only open. This record is not
 * emitted by existing archive helpers; old archives retain their old status.
 * It binds the original descriptor table and saved raw-directory position,
 * not a guessed name, equal payload or equal first cluster alone. */
#define AX_ARCHIVE_BINDING_BYTES 224u
/* Both selected original revisions initialize their FS pool at 1A6B4 +
 * 80 * one drive: eight 44-byte resident handles, ending at 1A864.
 * This common wire geometry does not establish live native ownership. */
#define AX_ARCHIVE_BINDING_TABLE 0x1a704u
#define AX_ARCHIVE_BINDING_HANDLES 8u
struct ax_archive_binding_snapshot {
  uint32_t thread, fs_pointer, fs_magic, fs_count, fs_owner;
  uint32_t table, count, address;
  int32_t directory, descriptor;
  uint8_t handle[44];
  struct ax_archive_v2_slot slot;
};

/* Owned, process-local join state. It contains no caller pointers and is not
 * a wire format. The identity fingerprint covers all semantic integer fields,
 * its wire hash, exactly the declared name bytes, and the owned preceding-slot
 * index/token as three ordered little-endian words, never struct padding.
 * Callers must not modify that identity between these steps. No raw identity/
 * open buffer has to remain live after preparation returns successfully. */
struct ax_archive_binding_join {
  uint8_t raw_sfn[32], identity_fingerprint[32], open_sha256[32];
  int32_t selected;
  uint32_t stage;
  uint32_t previous_index, previous[2];
};
int32_t ax_archive_binding_join_identity(const void*, uint32_t bytes,
                                         struct ax_archive_v2_identity*,
                                         struct ax_archive_binding_join*);
int32_t ax_archive_binding_join_open(const void*, uint32_t bytes,
                                     const struct ax_archive_v2_identity*,
                                     struct ax_archive_binding_join*);
/* All preparation/decoding outputs remain byte-identical on failure.
 * join_identity starts a fresh context; join_open accepts only its first stage.
 * A consumer retires this context after one successful joined decode. */
int32_t ax_archive_binding_decode_joined(const void*, uint32_t bytes,
                                         const struct ax_archive_v2_identity*,
                                         const struct ax_archive_binding_join*, int32_t directory,
                                         struct ax_archive_binding_snapshot*);

/* Requires an already owned original FS mutex level, the caller's directory
 * and the positive descriptor just returned by read-only open, before any
 * read/seek. It does not acquire/release a mutex or close either descriptor.
 * It samples the same raw slot and handle twice under that owner; failure
 * does not consume any caller ownership. No write/delete ABI is linked. */
int32_t ax_archive_binding_capture_locked(int32_t directory, uint32_t slot, int32_t descriptor,
                                          struct ax_archive_binding_snapshot*);

/* Pure validation/encoding. Identity and open must be the exact existing v2
 * records, not reconstructed names. The output remains unchanged on failure;
 * *written is reset before validation. Inputs and outputs must not overlap. */
int32_t ax_archive_binding_encode(const void* identity, uint32_t identity_bytes, const void* open,
                                  uint32_t open_bytes, const struct ax_archive_binding_snapshot*,
                                  void*, uint32_t capacity, uint32_t* written);
int32_t ax_archive_binding_decode(const void*, uint32_t bytes, const void* identity,
                                  uint32_t identity_bytes, const void* open, uint32_t open_bytes,
                                  int32_t directory, struct ax_archive_binding_snapshot*);
/* v4 child scopes bind the original read-only opener's previous-slot cursor.
 * The scope and identity (including that actual prior raw slot) are mandatory;
 * root/v3 APIs above retain exact SFN-token equality. No arithmetic token offset. */
struct ax_archive_tree_scope;
int32_t ax_archive_tree_binding_encode(const void*, uint32_t, const void*, uint32_t,
                                       const struct ax_archive_binding_snapshot*,
                                       const struct ax_archive_tree_scope*, void*, uint32_t,
                                       uint32_t*);
int32_t ax_archive_tree_binding_decode_joined(const void*, uint32_t,
                                              const struct ax_archive_v2_identity*,
                                              const struct ax_archive_binding_join*,
                                              const struct ax_archive_tree_scope*,
                                              struct ax_archive_binding_snapshot*);
struct ax_archive_binding_tree_locator {
  struct ax_archive_v2_slot slot;
  uint8_t identity_sha256[32];
};
int32_t ax_archive_binding_tree_locator_decode(const void*, uint32_t,
                                               struct ax_archive_binding_tree_locator*);
int32_t ax_archive_binding_encode_tree(const void*, uint32_t, const void*, uint32_t,
                                       const struct ax_archive_binding_snapshot*,
                                       const struct ax_archive_tree_scope*,
                                       const struct ax_archive_binding_tree_locator*, void*,
                                       uint32_t, uint32_t*);
int32_t ax_archive_binding_decode_joined_tree(const void*, uint32_t,
                                              const struct ax_archive_v2_identity*,
                                              const struct ax_archive_binding_join*,
                                              const struct ax_archive_tree_scope*,
                                              const struct ax_archive_binding_tree_locator*,
                                              struct ax_archive_binding_snapshot*);
#endif
