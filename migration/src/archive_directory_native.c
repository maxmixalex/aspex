#include "ax_archive_directory_native.h"
#include "stock_profile.h"
#include "ax_archive_binding.h"
static uint32_t word(uint32_t address) {
  // NOLINTNEXTLINE(clang-analyzer-core.FixedAddressDereference,performance-no-int-to-ptr)
  return *(volatile const uint32_t*)(uintptr_t)address;
}
int32_t ax_archive_directory_native_state(struct ax_archive_directory_state* s) {
  if (!s)
    return AX_ARCHIVE_V2_E_ARGUMENT;
  int32_t status = ax_archive_fs_native_state(&s->fs);
  if (status)
    return status;
  s->table = word(AX_STOCK(FILE_TABLE_POINTER));
  s->count = word(AX_STOCK(FILE_HANDLE_COUNT_POINTER));
  if (s->table != AX_ARCHIVE_BINDING_TABLE || s->count != 8)
    return AX_ARCHIVE_V2_E_BINDING;
  // NOLINTNEXTLINE(performance-no-int-to-ptr)
  const volatile uint8_t* p = (const volatile uint8_t*)(uintptr_t)s->table;
  for (uint32_t i = 0; i < 8; ++i)
    for (uint32_t j = 0; j < 44; ++j)
      s->handles[i][j] = p[i * 44u + j];
  return 0;
}
int32_t ax_archive_directory_native_cwd(const char* path) {
  return ((int32_t (*)(const char*))AX_STOCK(FILE_CWD))(path);
}
int32_t ax_archive_directory_native_first(void* entry) {
  if (!entry)
    return AX_ARCHIVE_V2_E_ARGUMENT;
  return ((int32_t (*)(void*, const char*))AX_STOCK(FILE_FIND_FIRST))(entry, "*.*");
}
int32_t ax_archive_directory_native_close(int32_t descriptor) {
  if (descriptor < 2 || descriptor >= 8)
    return AX_ARCHIVE_V2_E_ARGUMENT;
  return ((int32_t (*)(int32_t))AX_STOCK(FILE_CLOSE))(descriptor);
}
int32_t ax_archive_directory_native_slot(int32_t descriptor, uint32_t index,
                                         struct ax_archive_v2_slot* s) {
  if (!s || descriptor < 2 || descriptor >= 8 || index > 1)
    return AX_ARCHIVE_V2_E_ARGUMENT;
  uint64_t token = ((uint64_t (*)(int32_t, uint32_t, void*))AX_STOCK(RAW_DIRECTORY_SLOT))(
      descriptor, index, s->raw);
  if ((uint32_t)(token >> 32) & 0x80000000u)
    return AX_ARCHIVE_V2_E_BINDING;
  s->index = index;
  s->role = AX_ARCHIVE_V2_SFN;
  s->token_low = (uint32_t)token;
  s->token_high = (uint32_t)(token >> 32);
  return 0;
}
