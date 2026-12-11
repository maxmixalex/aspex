#include "stock_journal_native.h"
#include "stock_profile.h"

static uint32_t word(uint32_t address) {
  // NOLINTNEXTLINE(clang-analyzer-core.FixedAddressDereference,performance-no-int-to-ptr)
  return *(volatile const uint32_t*)address;
}
int32_t ax_sj_state(struct ax_stock_journal_state* state) {
  state->thread = word(0x1bb90u);
  state->manager = word(0x91a4u);
  state->fs_pointer = word(0x1f878u);
  if (state->fs_pointer != 0x1f84cu)
    return -1;
  state->fs_count = word(state->fs_pointer + 8u);
  state->fs_owner = word(state->fs_pointer + 12u);
  state->nand_count = word(0x22058u);
  state->nand_owner = word(0x2205cu);
  if (state->thread < 0x1000u || state->thread > 0x80000u - 156u || (state->thread & 3u) ||
      word(state->thread) != 0x54485244u)
    return -1;
  return 0;
}
int32_t ax_sj_fs_take(void) {
  return ((int32_t (*)(void))AX_STOCK(FS_TAKE))();
}
int32_t ax_sj_fs_give(void) {
  return ((int32_t (*)(void))AX_STOCK(FS_GIVE))();
}
int32_t ax_sj_cwd(void) {
  return ((int32_t (*)(const char*))AX_STOCK(FILE_CWD))("A:/");
}
int32_t ax_sj_first(void* entry) {
  return ((int32_t (*)(void*, const char*))AX_STOCK(FILE_FIND_FIRST))(entry, "*.*");
}
uint64_t ax_sj_raw_slot(int32_t handle, uint32_t index, uint8_t bytes[32]) {
  /* Natural original calls use r0/r1/r2 and return the two-word directory
   * token in r0/r1. This is not the status-only find-next API. */
  return ((uint64_t (*)(int32_t, uint32_t, void*))AX_STOCK(RAW_DIRECTORY_SLOT))(handle, index,
                                                                                bytes);
}
int32_t ax_sj_name(int32_t handle, uint32_t index, uint16_t name[AX_SJ_NAME_UNITS]) {
  return ((int32_t (*)(int32_t, uint32_t, uint16_t*))AX_STOCK(FILE_LONG_NAME))(handle, index, name);
}
int32_t ax_sj_open(const uint16_t* name, const char* mode) {
  return ((int32_t (*)(const uint16_t*, const char*))AX_STOCK(FILE_OPEN))(name, mode);
}
int32_t ax_sj_read(int32_t handle, void* output, uint32_t bytes) {
  return ((int32_t (*)(int32_t, void*, uint32_t))AX_STOCK(FILE_READ))(handle, output, bytes);
}
int32_t ax_sj_write(int32_t handle, const void* input, uint32_t bytes) {
  return ((int32_t (*)(int32_t, const void*, uint32_t))AX_STOCK(FILE_WRITE))(handle, input, bytes);
}
int32_t ax_sj_seek_start(int32_t handle) {
  return ((int32_t (*)(int32_t, int32_t, uint32_t))AX_STOCK(FILE_SEEK))(handle, 0, 0);
}
int32_t ax_sj_close(int32_t handle) {
  return ((int32_t (*)(int32_t))AX_STOCK(FILE_CLOSE))(handle);
}
int32_t ax_sj_handle(int32_t descriptor, uint8_t output[44]) {
  uint32_t table = word(0x1f87cu), count = word(0x24068u);
  /* The original one-drive initializer assigns its fixed resident pool plus
   * 80 bytes to exactly eight records. Do not dereference a substituted table. */
  if (descriptor < 0 || (uint32_t)descriptor >= count || count != 8u || table != 0x1a704u)
    return -1;
  uint32_t address = table + (uint32_t)descriptor * 44u;
  // NOLINTNEXTLINE(performance-no-int-to-ptr)
  volatile const uint8_t* record = (volatile const uint8_t*)address;
  for (uint32_t i = 0; i < 44; ++i)
    output[i] = record[i];
  return 0;
}
int32_t ax_sj_cache_flush(void) {
  return ((int32_t (*)(void))AX_STOCK(STORAGE_CACHE_FLUSH))();
}
int32_t ax_sj_media_flush(void) {
  return ((int32_t (*)(void))AX_STOCK(STORAGE_MEDIA_FLUSH))();
}
