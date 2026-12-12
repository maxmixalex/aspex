#include "stock_profile.h"
#include "stock_producer_native.h"
#include "stock_continuity_native.h"

static uint32_t word(uint32_t address) {
  // NOLINTNEXTLINE(clang-analyzer-core.FixedAddressDereference,performance-no-int-to-ptr)
  return *(volatile const uint32_t*)(uintptr_t)address;
}
static void words(uint32_t* out, uint32_t address, uint32_t count) {
  for (uint32_t i = 0; i < count; ++i)
    out[i] = word(address + i * 4u);
}
static int32_t interrupts(struct ax_stock_producer_snapshot* s) {
  static const uint32_t addresses[5] = {0x80000020u, 0x80000170u, 0x80000030u, 0x80000040u,
                                        0x80000050u};
  /* CPU masks do not stop ICOLL or its input timers. A tick can arrive
   * between DEBUG and STAT, producing an idle/pending pair that never
   * existed in the controller. Require two equal non-acknowledging samples;
   * do not clear requests, change delivery enables or relax assessment. */
  for (uint32_t attempt = 0; attempt < 8; ++attempt) {
    uint32_t first[5], second[5], equal = 1;
    for (uint32_t i = 0; i < 5; ++i)
      first[i] = word(addresses[i]);
    for (uint32_t i = 0; i < 5; ++i) {
      second[i] = word(addresses[i]);
      if (first[i] != second[i])
        equal = 0;
    }
    if (equal) {
      s->control = second[0];
      s->debug = second[1];
      s->vector = second[2];
      s->raw[0] = second[3];
      s->raw[1] = second[4];
      return 0;
    }
  }
  return -1;
}
/* The caller has already masked both IRQ and FIQ through the original
 * critical-section API. Only r0-r2 are used while the FIQ bank is selected;
 * no stack access or banked r8-r14 value escapes that mode. */
__attribute__((naked, noinline)) static uint32_t fiq_stack(void) {
  __asm__ volatile("mrs r1, cpsr\n"
                   "bic r2, r1, #31\n"
                   "orr r2, r2, #17\n"
                   "msr cpsr_c, r2\n"
                   "mov r0, sp\n"
                   "msr cpsr_c, r1\n"
                   "bx lr\n");
}
int32_t ax_spf_capture(struct ax_stock_producer_snapshot* s) {
  uint32_t cpsr;
  __asm__ volatile("mrs %0, cpsr" : "=r"(cpsr));
  /* A partial mask cannot make the temporary FIQ-bank read atomic. */
  if (!s || (cpsr & 255u) != 0xd3u || ax_swc_capture(&s->workers))
    return -1;
  /* STAT is observational. Reading VECTOR would acknowledge an interrupt. */
  if (interrupts(s))
    return -1;
  for (uint32_t i = 0; i < 16; ++i)
    s->priority[i] = word(0x80000060u + i * 16u);
  words(s->irq_flags, 0x1c3bcu, 16);
  words(s->irq_handlers, 0x1c3fcu, 128);
  words(s->lcd_callbacks, 0x2248cu, 2);
  /* 172 bytes, including the formerly unobserved final wheel slot 1BDC8. */
  words(s->timer_globals, 0x1bd20u, 43);
  static const uint32_t timers[] = {0x20044u, 0x1f0e0u, 0x1a688u};
  for (uint32_t i = 0; i < 3; ++i)
    words(s->timers[i], timers[i], 11);
  for (uint32_t controller = 0; controller < 2; ++controller) {
    uint32_t base = controller ? 0x80024000u : 0x80004000u;
    s->dma_config[controller] = word(base);
    s->dma_control[controller] = word(base + 0x10u);
    for (uint32_t channel = 0; channel < 8; ++channel) {
      s->dma[controller][channel][0] = word(base + 0x50u + channel * 0x70u);
      s->dma[controller][channel][1] = word(base + 0x80u + channel * 0x70u);
      s->dma[controller][channel][2] = word(base + 0x90u + channel * 0x70u);
      s->dma[controller][channel][3] = word(base + 0xa0u + channel * 0x70u);
    }
  }
  static const uint32_t usb[] = {0x80080140u, 0x80080148u, 0x80080154u, 0x80080158u, 0x800801a8u,
                                 0x800801acu, 0x800801b0u, 0x800801b8u, 0x800801bcu, 0x800801c0u,
                                 0x800801c4u, 0x800801c8u, 0x800801ccu, 0x80080144u, 0x80080184u,
                                 0x800801b4u, 0x800801d0u, 0x800801a4u};
  for (uint32_t i = 0; i < 18; ++i)
    s->usb[i] = word(usb[i]);
  s->gpmi = word(0x8000c000u);
  s->gpmi_debug = word(0x8000c0c0u);
  s->ecc = word(0x80008000u);
  s->lcd[0] = word(0x80030000u);
  s->lcd[1] = word(0x800300c0u);
  for (uint32_t i = 0; i < 4; ++i)
    s->dcp_sema[i] = word(0x80028110u + i * 64u);
  s->dcp_csc = word(0x80028300u);
  __asm__ volatile("mrc p15, 0, %0, c1, c0, 0" : "=r"(s->protection_cpu[0]));
  __asm__ volatile("mrc p15, 0, %0, c2, c0, 0" : "=r"(s->protection_cpu[1]));
  __asm__ volatile("mrc p15, 0, %0, c3, c0, 0" : "=r"(s->protection_cpu[2]));
  s->protection_cpu[3] = fiq_stack();
  words(s->protection_vectors, 0xffff0000u, 20);
  words(s->protection_events, 0x1f6f0u, 61);
  words(s->protection_mutexes, 0x1f7e4u, 22);
  s->protection_power[0] = word(0x80044000u);
  s->protection_power[1] = word(0x800440b0u);
  s->protection_power[2] = word(0x800440e0u);
  return 0;
}
int32_t ax_spf_enable(uint32_t source, uint32_t enabled) {
  if (source >= 64 || enabled > 1)
    return -1;
  return ((int32_t (*)(uint32_t, uint32_t))AX_STOCK(IRQ_ENABLE))(source, enabled);
}
