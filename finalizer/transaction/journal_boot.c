#include <stdint.h>
#include "journal_module.h"
#include "stock_profile.h"

extern const uint8_t ax_journal_module[];
__attribute__((noinline)) void ax_journal_trial_ready(void* base, uint32_t bytes) {
  __asm__ volatile("" : : "r"(base), "r"(bytes) : "memory");
}
/* This immutable loader neither addresses user paths nor resumes the manager.
 * Every byte used by the transaction, including callbacks, BSS and guarded
 * stack, is copied into one original-allocator-owned resident arena. Retain it
 * on every exit; only a subsequent cold model boot begins another ownership. */
int32_t ax_journal_trial_load(int32_t fs_status, uint32_t incoming_sp) {
  if (fs_status)
    return -1;
  void* owner = 0;
  const uint32_t total = AX_JOURNAL_IMAGE_BYTES + AX_JOURNAL_BSS_BYTES;
  int32_t status = ((int32_t (*)(void**, uint32_t, uint32_t, uint32_t))AX_STOCK(ALLOCATE_STATUS))(
      &owner, total, 1, 2);
  if (status || !owner)
    return -2;
  uint32_t address = (uint32_t)owner;
  if ((address & 7u) || address > UINT32_MAX - total ||
      (address <= incoming_sp && incoming_sp - address < total) ||
      ((int32_t (*)(void*, uint32_t))AX_STOCK(ALLOCATION_GUARD))(owner, total))
    return -3;
  uint8_t* copied = owner;
  for (uint32_t i = 0; i < AX_JOURNAL_IMAGE_BYTES; ++i)
    copied[i] = ax_journal_module[64u + i];
  for (uint32_t i = AX_JOURNAL_IMAGE_BYTES; i < total; ++i)
    copied[i] = 0;
  for (uint32_t i = 0; i < AX_JOURNAL_IMAGE_BYTES; ++i)
    if (copied[i] != ax_journal_module[64u + i])
      return -4;
  const uint32_t* relocations = (const uint32_t*)(ax_journal_module + 64u + AX_JOURNAL_IMAGE_BYTES);
  uint32_t previous = 0;
  for (uint32_t i = 0; i < AX_JOURNAL_RELOCATIONS; ++i) {
    uint32_t site = relocations[i];
    if ((site & 3u) || site > AX_JOURNAL_IMAGE_BYTES - 4u || (i && site <= previous))
      return -5;
    uint32_t* value = (uint32_t*)(copied + site);
    if ((*value & ~1u) >= total)
      return -6;
    *value += address;
    previous = site;
  }
  ((void (*)(void*, uint32_t))AX_STOCK(DCACHE_CLEAN_DRAIN))(owner, AX_JOURNAL_IMAGE_BYTES);
  ((void (*)(void))AX_STOCK(ICACHE_INVALIDATE))();
  ax_journal_trial_ready(owner, total);
  return ((int32_t (*)(void))owner)();
}
