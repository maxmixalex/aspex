#include "home_input.h"
#include "stock19148_profile.h"

/* Experimental Rev19148 boundary. The full stock image is checked by the
 * firmware builder; these fingerprints additionally refuse a changed native
 * copy path. No evaluator, object constructor, clipboard or queued pointer is
 * involved. All original memory accesses below are reads. */
static uint32_t word(uintptr_t address) {
  // NOLINTNEXTLINE(performance-no-int-to-ptr)
  return *(const volatile uint32_t*)address;
}
static int aligned(uintptr_t address, uint32_t bytes) {
  return address && !(address & 3u) && address <= UINT32_MAX - bytes;
}
static int fingerprint(void) {
  static const uint32_t ranges[][3] = {{0x1A6FBCu, 22, 0x5D59CA10u},
                                       {0x1A7EB8u, 26, 0x03D51EEAu},
                                       {0x19D6F8u, 124, 0xA4A2BCFCu},
                                       {0x1A7DBAu, 224, 0xA2BF73B9u},
                                       {0x19D44Au, 26, 0x3601DA92u}};
  for (unsigned i = 0; i < sizeof(ranges) / sizeof(ranges[0]); ++i) {
    uint32_t crc = UINT32_MAX;
    // NOLINTNEXTLINE(performance-no-int-to-ptr)
    const volatile uint8_t* bytes = (const volatile uint8_t*)(uintptr_t)ranges[i][0];
    for (uint32_t j = 0; j < ranges[i][1]; ++j) {
      /* Intentional read-only ROM fingerprint for the fixed firmware profile. */
      // NOLINTNEXTLINE(clang-analyzer-core.FixedAddressDereference)
      crc ^= bytes[j];
      for (unsigned bit = 0; bit < 8; ++bit)
        crc = (crc >> 1) ^ (0xEDB88320u & (0u - (crc & 1u)));
    }
    if (~crc != ranges[i][2])
      return 0;
  }
  return 1;
}
int32_t ax_boot_home_inspect(struct ax_boot_home_target* output) {
  if (!output)
    return AX_E_ARGUMENT;
  if (!fingerprint())
    return AX_E_FIRMWARE;
  uintptr_t manager = word(AX19148_MANAGER_POINTER), surface = word(AX19148_G0_POINTER);
  if (!aligned(manager, 0x154u) || !aligned(surface, 0x90u))
    return AX_E_UNAVAILABLE;
  uintptr_t widget = manager + 0xACu;
  if (word(manager + 0x10u) != 0x454010u || word(surface + 0x5Cu) != widget ||
      word(widget + 0x14u) != surface || word(widget + 0x2Cu) != 0x55010Cu ||
      word(0x550170u) != 0x1A7EB9u || word(surface + 0x2Cu) != AX19148_G0_VTABLE ||
      word(surface + 8u) != AX19148_G0_WIDTH || word(surface + 12u) != AX19148_G0_HEIGHT ||
      word(surface + 36u) != AX19148_G0_STRIDE || word(surface + 16u) != AX19148_G0_PIXELS)
    return AX_E_BUSY;
  uintptr_t buffer = word(widget + 0x98u);
  if (!buffer || (buffer & 1u) || buffer > UINT32_MAX - 2u)
    return AX_E_NO_SPACE;
  // NOLINTNEXTLINE(performance-no-int-to-ptr)
  if (*(const volatile uint16_t*)buffer || word(widget + 0x9Cu) || word(widget + 0xA0u))
    return AX_E_BUSY;
  *output = (struct ax_boot_home_target){widget, word(widget + 0xA4u)};
  return AX_OK;
}
int32_t ax_boot_home_insert(uintptr_t widget, const uint16_t* text) {
  /* Caller has just checked Home, focus, an empty existing buffer and strict
   * spare capacity. This original event-7 path copies synchronously and never
   * allocates for that state. The only write is made by the original method. */
  // NOLINTNEXTLINE(performance-no-int-to-ptr)
  return ((int32_t (*)(uintptr_t, const uint16_t*))0x1A6FBDu)(widget, text) == 1 ? AX_OK : AX_E_IO;
}
