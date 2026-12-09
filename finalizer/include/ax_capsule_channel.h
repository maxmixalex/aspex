#ifndef ASPEX_FINALIZER_CAPSULE_CHANNEL_H
#define ASPEX_FINALIZER_CAPSULE_CHANNEL_H
#include "ax_removal_purge.h"

/* A single fixed, non-executable input. No filesystem, media or journal backend
 * is present in this layer. Physical BOT ownership is a separate prerequisite.
 * LBA 0 hello and LBA 1 actual DATA_VERIFIED J0 are read-only. Host sends exactly
 * ACK512 at LBA 2, then 1..12 actions within the fixed 4096-byte payload
 * capacity at LBAs 3..10. The final sector is zero-padded. Repeated,
 * overlapping, out-of-order, short or out-of-range writes poison this owner.
 * READ_CAPACITY therefore reports 11 sectors, never an original NAND drive.
 */
#define AX_CAPSULE_SECTOR_BYTES 512u
#define AX_CAPSULE_BYTES 4096u
#define AX_CAPSULE_SECTORS 11u
#define AX_CAPSULE_MAX_ACTIONS 12u
struct ax_capsule_channel {
  uint32_t initialized, host_owned, busy, poisoned, closed, accepted;
  uint32_t ack_received, payload_sectors, synchronized, ejected;
  uint32_t capsule_bytes, payload_sector_count;
  int32_t first_status;
  uint8_t hello[512], journal[512], ack[512], capsule[4096];
};
struct ax_capsule_view {
  const uint8_t *journal, *ack, *capsule;
  uint32_t capsule_bytes;
};
/* A freshly allocated zeroed owner is required. nonce belongs to the exact
 * independent F boot, never to a host request or an old RAM channel. J0 must
 * be the independently inspected DATA_VERIFIED record for its explicit 1..12 purges.
 */
int32_t ax_capsule_channel_init(struct ax_capsule_channel*, const uint8_t journal[512],
                                const uint8_t nonce[16]);
int32_t ax_capsule_channel_begin(struct ax_capsule_channel*);
int32_t ax_capsule_channel_read(struct ax_capsule_channel*, uint32_t lba, void*, uint32_t bytes);
/* expected and actual byte counts are distinct. The real DMA adapter must
 * prove actual completion length AND error-free DMA before calling here; a
 * matching payload hash or completion flag is no substitute. */
int32_t ax_capsule_channel_write(struct ax_capsule_channel*, uint32_t lba, const void*,
                                 uint32_t expected_bytes, uint32_t actual_bytes);
int32_t ax_capsule_channel_sync(struct ax_capsule_channel*);
int32_t ax_capsule_channel_eject(struct ax_capsule_channel*);
/* Call only AFTER original callback/task/endpoint/DMA ownership is detached.
 * A forced/incomplete session can close, but never supplies an accepted view.
 * It is not a reset operation and does not release this resident allocation. */
int32_t ax_capsule_channel_detached(struct ax_capsule_channel*);
/* Foreground verifier must independently confirm ACK, saved external backup,
 * J0 unchanged, actual inventory and current boot. It is not a host flag and
 * must not publish J1 inside the callback. Output is unchanged on any error.
 * Even acceptance here only lends immutable RAM bytes; the v2 journal must
 * separately validate READY intent before creating/reopening the capsule.
 */
typedef int32_t (*ax_capsule_confirm)(void*, const struct ax_capsule_view*);
int32_t ax_capsule_channel_accept(struct ax_capsule_channel*, ax_capsule_confirm, void*,
                                  struct ax_capsule_view*);
#endif
