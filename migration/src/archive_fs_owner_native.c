#include "stock_profile.h"
#include "ax_archive_fs_owner_native.h"

static uint32_t word(uint32_t address) {
  // NOLINTNEXTLINE(clang-analyzer-core.FixedAddressDereference,performance-no-int-to-ptr)
  return *(volatile const uint32_t*)(uintptr_t)address;
}
int32_t ax_archive_fs_native_state(struct ax_archive_fs_state* s) {
  if (!s)
    return -1;
  s->thread = word(0x1bb90u);
  s->thread_magic = word(0xa3c4u);
  s->fs_pointer = word(0x1f878u);
  s->fs_magic = word(0x1f84cu);
  s->fs_count = word(0x1f854u);
  s->fs_owner = word(0x1f858u);
  s->nand_magic = word(0x22050u);
  s->nand_count = word(0x22058u);
  s->nand_owner = word(0x2205cu);
  return 0;
}
int32_t ax_archive_fs_native_take(void) {
  return ((int32_t (*)(void))AX_STOCK(FS_TAKE))();
}
int32_t ax_archive_fs_native_give(void) {
  return ((int32_t (*)(void))AX_STOCK(FS_GIVE))();
}
