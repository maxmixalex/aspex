#ifndef ASPEX_READER_DEVICE_H
#define ASPEX_READER_DEVICE_H
#include "protocol.h"

/* Register facts: STMP3770 v1.04 chapters 4, 9, 11, 13 and 23.
 * This injectable bus runs the production driver in host/ARM contracts. */
struct anr_io {
  void* context;
  uint32_t (*read)(void*, uint32_t address);
  void (*write)(void*, uint32_t address, uint32_t value);
  uint32_t (*physical)(void*, const void* memory, uint32_t bytes);
#if defined(ASPEX_FINALIZER_OUTPUT)
  /* Only the MMU-on resident profile supplies cache maintenance. Regions
   * are complete, exclusively owned 32-byte lines. The old SRAM reader has
   * neither this field nor any added cache operation. */
  int (*cache)(void*, void* memory, uint32_t bytes, uint32_t operation);
#endif
};
#if defined(ASPEX_FINALIZER_OUTPUT)
enum anr_cache_operation { ANR_CACHE_CLEAN = 1, ANR_CACHE_INVALIDATE = 2 };
#endif
static inline void anr_barrier(void) {
#if defined(__thumb__) && defined(ASPEX_FINALIZER_OUTPUT)
  /* ARM926 Thumb1 has no CP15 encoding. The resident boundary is ARM and
   * enters through ordinary interworking; no processor-mode bit is changed. */
  extern void ax_finalizer_output_barrier(void);
  ax_finalizer_output_barrier();
#elif defined(__arm__)
  uint32_t zero = 0;
  __asm__ volatile("mcr p15, 0, %0, c7, c10, 4" : : "r"(zero) : "memory");
#else
  __asm__ volatile("" : : : "memory");
#endif
}
#define ANR_SRAM_BEGIN 0x00010000u
#define ANR_SRAM_END 0x00020000u
#define ANR_TIMER 0x8001c0c0u
#define ANR_APBH_CTRL0 0x80004000u
#define ANR_APBH_CTRL1 0x80004010u
#define ANR_APBH_NEXT4 0x80004210u
#define ANR_APBH_SEMA4 0x80004240u
#define ANR_GPMI_CTRL0 0x8000c000u
#define ANR_GPMI_CTRL1 0x8000c060u
#define ANR_GPMI_DEBUG 0x8000c0c0u
#define ANR_PINCTRL 0x80018000u
#define ANR_CLK_GPMI 0x80040080u
#define ANR_CLK_SEQUENCE 0x800400e0u
#define ANR_USB 0x80080000u
#define ANR_USBPHY 0x8007c000u
struct anr_dma {
  uint32_t next, control, buffer, pio[3];
};
struct anr_nand {
  const struct anr_io* io;
  uint32_t initialized;
  struct anr_dma dma __attribute__((aligned(32)));
  uint8_t command[8] __attribute__((aligned(4)));
  uint8_t raw[ANR_PAGE_BYTES] __attribute__((aligned(32)));
};
int anr_wait(const struct anr_io*, uint32_t address, uint32_t mask, uint32_t expected,
             uint32_t microseconds);
int anr_nand_init(struct anr_nand*, const struct anr_io*);
int anr_nand_read_id(void*, uint8_t id[8]);
int anr_nand_read_page(void*, uint32_t page, uint8_t raw[ANR_PAGE_BYTES]);
const struct anr_io* anr_target_io(void);
#endif
