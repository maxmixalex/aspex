#include <stdint.h>
#include "ax_finalizer_admission.h"
#include "finalizer_package.h"
#include "stock_profile.h"
extern const uint8_t ax_finalizer_package[];
__attribute__((noinline)) void ax_finalizer_loaded(void* base, uint32_t total,
                                                   const uint8_t* package, uint32_t bytes) {
  __asm__ volatile("" : : "r"(base), "r"(total), "r"(package), "r"(bytes) : "memory");
}
/* One ordinary original allocation retains code, BSS, stack and immutable
 * package on every outcome. The original manager is never resumed. */
int32_t ax_finalizer_load(int32_t fs_status, uint32_t incoming_sp) {
  if (fs_status)
    return -1;
#ifdef ASPEX_FINALIZER_PARAMETERIZED_LOADER
  /* Only these two immutable dimensions vary between admitted transactions.
   * An unfilled distribution template must park before any allocation/read. */
  if (AX_FINALIZER_PACKAGE_BYTES < AX_FINALIZER_ADMISSION_HEADER ||
      AX_FINALIZER_PACKAGE_BYTES > AX_FINALIZER_ADMISSION_MAX_PACKAGE ||
      (AX_FINALIZER_PACKAGE_BYTES & 3u) || (AX_FINALIZER_CODE_OFFSET & 3u) ||
      AX_FINALIZER_CODE_OFFSET < AX_FINALIZER_ADMISSION_HEADER ||
      AX_FINALIZER_CODE_OFFSET > AX_FINALIZER_PACKAGE_BYTES - 64u ||
      AX_FINALIZER_IMAGE_BYTES > AX_FINALIZER_PACKAGE_BYTES - AX_FINALIZER_CODE_OFFSET - 64u ||
      AX_FINALIZER_RELOCATIONS >
          (AX_FINALIZER_PACKAGE_BYTES - AX_FINALIZER_CODE_OFFSET - 64u - AX_FINALIZER_IMAGE_BYTES) /
              4u)
    return -9;
#endif
  const uint32_t live = AX_FINALIZER_IMAGE_BYTES + AX_FINALIZER_BSS_BYTES;
  const uint32_t total = live + ((AX_FINALIZER_PACKAGE_BYTES + 7u) & ~7u);
  if (total > AX_FINALIZER_ADMISSION_MAX_RESIDENT)
    return -2;
  /* Include the original allocation header and preserve its five-page heap
   * reserve plus two pages for original filesystem/cache work. */
  const uint32_t required_pages = (total + 16u + 4095u) / 4096u;
  const uint32_t reserve_pages = AX_STOCK(ORIGINAL_HEAP_RESERVE_PAGES) + 2u;
  uint32_t unlocked = ((uint32_t (*)(uint32_t))AX_STOCK(UNLOCKED_PAGE_COUNT))(0);
  if (unlocked > AX_STOCK(OCRAM_PHYSICAL_PAGES) || unlocked < required_pages + reserve_pages)
    return -7;
  void* owner = 0;
  int32_t status = ((int32_t (*)(void**, uint32_t, uint32_t, uint32_t))AX_STOCK(ALLOCATE_STATUS))(
      &owner, total, 1, 2);
  if (status || !owner)
    return -3;
  uint32_t address = (uint32_t)owner;
  if ((address & 7u) || address > UINT32_MAX - total ||
      (address <= incoming_sp && incoming_sp - address < total) ||
      ((int32_t (*)(void*, uint32_t))AX_STOCK(ALLOCATION_GUARD))(owner, total))
    return -4;
  unlocked = ((uint32_t (*)(uint32_t))AX_STOCK(UNLOCKED_PAGE_COUNT))(0);
  if (unlocked > AX_STOCK(OCRAM_PHYSICAL_PAGES) || unlocked < reserve_pages)
    return -8;
  uint8_t* copied = owner;
  for (uint32_t i = 0; i < total; ++i)
    copied[i] = 0;
  for (uint32_t i = 0; i < AX_FINALIZER_PACKAGE_BYTES; ++i)
    copied[live + i] = ax_finalizer_package[i];
  const uint8_t* code = copied + live + AX_FINALIZER_CODE_OFFSET;
  for (uint32_t i = 0; i < AX_FINALIZER_IMAGE_BYTES; ++i)
    copied[i] = code[64u + i];
  const uint32_t* relocations = (const uint32_t*)(code + 64u + AX_FINALIZER_IMAGE_BYTES);
  uint32_t previous = 0;
  for (uint32_t i = 0; i < AX_FINALIZER_RELOCATIONS; ++i) {
    uint32_t site = relocations[i];
    if ((site & 3u) || site > AX_FINALIZER_IMAGE_BYTES - 4u || (i && site <= previous))
      return -5;
    uint32_t* value = (uint32_t*)(copied + site);
    if ((*value & ~1u) >= live)
      return -6;
    *value += address;
    previous = site;
  }
  ((void (*)(void*, uint32_t))AX_STOCK(DCACHE_CLEAN_DRAIN))(owner, AX_FINALIZER_IMAGE_BYTES);
  ((void (*)(void))AX_STOCK(ICACHE_INVALIDATE))();
  struct ax_finalizer_admission admission = {copied + live, AX_FINALIZER_PACKAGE_BYTES, copied,
                                             live, AX_FINALIZER_IMAGE_BYTES};
  ax_finalizer_loaded(owner, total, admission.package, admission.package_bytes);
  return ((int32_t (*)(const struct ax_finalizer_admission*))owner)(&admission);
}
