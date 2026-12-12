#include "device.h"
static uint32_t target_read(void* context, uint32_t address) {
  (void)context;
  /* Only driver-owned peripheral addresses reach this boundary. SoC register
   * addresses are integer constants, not allocated C objects. */
  // NOLINTNEXTLINE(performance-no-int-to-ptr)
  return *(volatile uint32_t*)(uintptr_t)address;
}
static void target_write(void* context, uint32_t address, uint32_t value) {
  (void)context;
  /* This is the target boundary into the peripheral MMIO address space. */
  // NOLINTNEXTLINE(performance-no-int-to-ptr)
  *(volatile uint32_t*)(uintptr_t)address = value;
}
static uint32_t target_physical(void* context, const void* memory, uint32_t bytes) {
  (void)context;
  uintptr_t address = (uintptr_t)memory;
  if (address < ANR_SRAM_BEGIN || address >= ANR_SRAM_END || bytes > ANR_SRAM_END - address)
    return 0;
  return (uint32_t)address;
}
const struct anr_io* anr_target_io(void) {
  static const struct anr_io io = {0, target_read, target_write, target_physical};
  return &io;
}
