#include "stock_profile.h"
#include "objects.h"
#include <stdint.h>

#ifdef ASPEX_EXPERIMENTAL_OBJECTS
/* Fixed roots are the same pointers read by revision19148's original USB
 * exporter at 0x13f646/0x13f692/0x13f6da/0x13f72c. The original foreground
 * evaluation remains suspended throughout these non-reentrant byte copies. */
static ax_status read_memory(ax_u32 address, void* output, ax_u32 bytes) {
  if (!address || bytes > 0xffffffffu - address)
    return AX_E_FIRMWARE;
  /* Original manager/object ownership supplies the trusted readable address. */
  // NOLINTNEXTLINE(performance-no-int-to-ptr)
  const volatile ax_u8* source = (const volatile ax_u8*)(uintptr_t)address;
  ax_u8* target = output;
  while (bytes--)
    *target++ = *source++;
  return AX_OK;
}
static ax_status read_root(ax_u32 ordinal, ax_u32* output) {
  if (ordinal >= AX_OBJECT_ROOT_COUNT)
    return AX_E_NOT_FOUND;
  /* Revision19148 original object-manager pointer, not Runtime-owned storage. */
  // NOLINTNEXTLINE(clang-analyzer-core.FixedAddressDereference)
  ax_u32 manager = *(const volatile ax_u32*)AX_STOCK(MANAGER_POINTER);
  if (!manager || (manager & 3u))
    return AX_E_UNAVAILABLE;
  ax_u32 offset = ordinal < 27   ? 0x624u + ordinal * 4u
                  : ordinal < 37 ? 0x690u + (ordinal - 27u) * 4u
                  : ordinal < 47 ? 0x8e0u + (ordinal - 37u) * 4u
                  : ordinal < 57 ? 0x908u + (ordinal - 47u) * 4u
                                 : 0x24u;
  if (manager > 0xffffffffu - offset - 4u)
    return AX_E_FIRMWARE;
  return read_memory(manager + offset, output, sizeof(*output));
}
const struct ax_object_backend ax_stock_objects = {read_root, read_memory};
#endif
