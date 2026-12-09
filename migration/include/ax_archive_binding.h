#ifndef ASPEX_ARCHIVE_BINDING_H
#define ASPEX_ARCHIVE_BINDING_H
#include "ax_archive_v2.h"

/* Opt-in evidence for an actual original read-only open. This record is not
 * emitted by existing archive helpers; old archives retain their old status.
 * It binds the original descriptor table and saved raw-directory position,
 * not a guessed name, equal payload or equal first cluster alone. */
#define AX_ARCHIVE_BINDING_BYTES 224u
/* Rev19148's original FS pool is 1A6B4 + 80 * one drive. It contains eight
 * 44-byte handle records in resident RAM, ending exclusively at 1A864. */
#define AX_ARCHIVE_BINDING_TABLE 0x1a704u
#define AX_ARCHIVE_BINDING_HANDLES 8u
struct ax_archive_binding_snapshot {
  uint32_t thread, fs_pointer, fs_magic, fs_count, fs_owner;
  uint32_t table, count, address;
  int32_t directory, descriptor;
  uint8_t handle[44];
  struct ax_archive_v2_slot slot;
};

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
#endif
