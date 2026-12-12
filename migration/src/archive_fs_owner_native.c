#include "stock_profile.h"
#include "ax_archive_fs_owner_native.h"

static uint32_t word(uint32_t address) {
  // NOLINTNEXTLINE(clang-analyzer-core.FixedAddressDereference,performance-no-int-to-ptr)
  return *(volatile const uint32_t*)(uintptr_t)address;
}
int32_t ax_archive_fs_native_state(struct ax_archive_fs_state* s) {
  if (!s)
    return -1;
  s->thread = word(AX_STOCK(CURRENT_THREAD_POINTER));
  s->thread_magic = word(AX_STOCK(MAIN_THREAD));
  s->fs_pointer = word(AX_STOCK(FS_MUTEX_POINTER));
  s->fs_magic = word(AX_STOCK(FS_MUTEX));
  s->fs_count = word(AX_STOCK(FS_MUTEX) + 8u);
  s->fs_owner = word(AX_STOCK(FS_MUTEX) + 12u);
  s->nand_magic = word(AX_STOCK(NAND_MUTEX));
  s->nand_count = word(AX_STOCK(NAND_MUTEX) + 8u);
  s->nand_owner = word(AX_STOCK(NAND_MUTEX) + 12u);
  return 0;
}
int32_t ax_archive_fs_native_take(void) {
  return ((int32_t (*)(void))AX_STOCK(FS_TAKE))();
}
int32_t ax_archive_fs_native_give(void) {
  return ((int32_t (*)(void))AX_STOCK(FS_GIVE))();
}
