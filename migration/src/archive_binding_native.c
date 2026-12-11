#include "stock_profile.h"
#include "ax_archive_binding.h"

_Static_assert(sizeof(struct ax_archive_binding_snapshot) == 132, "complete byte comparison");

static uint32_t word(uint32_t address) {
  // NOLINTNEXTLINE(clang-analyzer-core.FixedAddressDereference,performance-no-int-to-ptr)
  return *(volatile const uint32_t*)(uintptr_t)address;
}
static int32_t sample(struct ax_archive_binding_snapshot* s) {
  s->thread = word(AX_STOCK(CURRENT_THREAD_POINTER));
  s->fs_pointer = word(AX_STOCK(FS_MUTEX_POINTER));
  if (s->fs_pointer != AX_STOCK(FS_MUTEX) || s->thread < 0x1000u || s->thread > 0x80000u - 156u ||
      (s->thread & 3u) || word(s->thread) != 0x54485244u)
    return AX_ARCHIVE_V2_E_BINDING;
  s->fs_magic = word(s->fs_pointer);
  s->fs_count = word(s->fs_pointer + 8u);
  s->fs_owner = word(s->fs_pointer + 12u);
  s->table = word(AX_STOCK(FILE_TABLE_POINTER));
  s->count = word(AX_STOCK(FILE_HANDLE_COUNT_POINTER));
  if (s->fs_magic != 0x4d555445u || s->fs_count != 1 || s->fs_owner != s->thread ||
      s->directory < 0 || s->descriptor < 0 || s->directory == s->descriptor ||
      s->count != AX_ARCHIVE_BINDING_HANDLES || (uint32_t)s->descriptor >= s->count ||
      (uint32_t)s->directory >= s->count || s->table != AX_ARCHIVE_BINDING_TABLE)
    return AX_ARCHIVE_V2_E_BINDING;
  s->address = s->table + (uint32_t)s->descriptor * 44u;
  // NOLINTNEXTLINE(performance-no-int-to-ptr)
  const volatile uint8_t* handle = (const volatile uint8_t*)(uintptr_t)s->address;
  for (uint32_t i = 0; i < 44; ++i)
    s->handle[i] = handle[i];
  uint32_t directory_address = s->table + (uint32_t)s->directory * 44u;
  // NOLINTNEXTLINE(performance-no-int-to-ptr)
  const volatile uint8_t* directory = (const volatile uint8_t*)(uintptr_t)directory_address;
  if (directory[0] != 1 || handle[0] != 1 || handle[2] != 1)
    return AX_ARCHIVE_V2_E_BINDING;
  return 0;
}
int32_t ax_archive_binding_capture_locked(int32_t directory, uint32_t slot, int32_t descriptor,
                                          struct ax_archive_binding_snapshot* output) {
  if (!output || slot > AX_ARCHIVE_V2_MAX_SLOT)
    return AX_ARCHIVE_V2_E_ARGUMENT;
  struct ax_archive_binding_snapshot samples[2] = {0};
  for (uint32_t i = 0; i < 2; ++i) {
    struct ax_archive_binding_snapshot* s = &samples[i];
    s->directory = directory;
    s->descriptor = descriptor;
    int32_t status = sample(s);
    if (status)
      return status;
    for (uint32_t byte = 0; byte < 32; ++byte)
      s->slot.raw[byte] = i ? 0x5a : 0xa5;
    /* The original helper owns only its recursive mutex level inside this
     * call; our checked outer level remains held across both observations. */
    uint64_t token = ((uint64_t (*)(int32_t, uint32_t, void*))AX_STOCK(RAW_DIRECTORY_SLOT))(
        directory, slot, s->slot.raw);
    if ((uint32_t)(token >> 32) & 0x80000000u)
      return AX_ARCHIVE_V2_E_BINDING;
    s->slot.index = slot;
    s->slot.role = AX_ARCHIVE_V2_SFN;
    s->slot.token_low = (uint32_t)token;
    s->slot.token_high = (uint32_t)(token >> 32);
  }
  struct ax_archive_binding_snapshot final = samples[1];
  int32_t status = sample(&final);
  if (status)
    return status;
  const uint8_t *first = (const uint8_t*)&samples[0], *second = (const uint8_t*)&samples[1],
                *last = (const uint8_t*)&final;
  for (uint32_t i = 0; i < sizeof final; ++i)
    if (first[i] != second[i] || second[i] != last[i])
      return AX_ARCHIVE_V2_E_BINDING;
  *output = final;
  return 0;
}
