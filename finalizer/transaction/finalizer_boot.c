#include <stdint.h>
#include "ax_finalizer_admission.h"
#include "finalizer_package.h"
#include "stock_profile.h"
_Static_assert(AX_FINALIZER_INITIALIZED_DATA_BYTES == 0u,
               "Resident witness requires an immutable image without initialized data");
extern const uint8_t ax_finalizer_package[];
__attribute__((noinline)) void ax_finalizer_loaded(void* base, uint32_t total,
                                                   const uint8_t* package, uint32_t bytes) {
  __asm__ volatile("" : : "r"(base), "r"(total), "r"(package), "r"(bytes) : "memory");
}
/* One ordinary original allocation retains code, BSS, stack and immutable
 * stored evidence on every outcome. The complete original AXRT remains bound
 * inside this fixed loader; its duplicate image payload is not copied twice.
 * The original manager is never resumed. */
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
  if (AX_FINALIZER_IMAGE_BYTES < 4u || (AX_FINALIZER_IMAGE_BYTES & 3u) ||
      AX_FINALIZER_PACKAGE_BYTES < AX_FINALIZER_IMAGE_BYTES ||
      AX_FINALIZER_PACKAGE_BYTES - AX_FINALIZER_IMAGE_BYTES < AX_FINALIZER_ADMISSION_HEADER)
    return -9;
  const uint32_t live = AX_FINALIZER_IMAGE_BYTES + AX_FINALIZER_BSS_BYTES;
  const uint32_t stored = AX_FINALIZER_PACKAGE_BYTES - AX_FINALIZER_IMAGE_BYTES;
  const uint32_t hole = AX_FINALIZER_CODE_OFFSET + 64u;
  if (hole > stored || AX_FINALIZER_RELOCATIONS > (stored - hole) / 4u)
    return -9;
  const uint32_t rounded = (stored + 7u) & ~7u;
  if (live > AX_FINALIZER_ADMISSION_MAX_RESIDENT ||
      rounded > AX_FINALIZER_ADMISSION_MAX_RESIDENT - live)
    return -2;
  const uint32_t total = live + rounded;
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
  for (uint32_t i = 0; i < hole; ++i)
    copied[live + i] = ax_finalizer_package[i];
  for (uint32_t i = hole; i < stored; ++i)
    copied[live + i] = ax_finalizer_package[i + AX_FINALIZER_IMAGE_BYTES];
  for (uint32_t i = 0; i < AX_FINALIZER_IMAGE_BYTES; ++i)
    copied[i] = ax_finalizer_package[hole + i];
  const uint32_t* relocations = (const uint32_t*)(copied + live + hole);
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
                                             live,          AX_FINALIZER_IMAGE_BYTES,   stored};
  ax_finalizer_loaded(owner, total, admission.package, admission.package_bytes);
  return ((int32_t (*)(const struct ax_finalizer_admission*))owner)(&admission);
}
