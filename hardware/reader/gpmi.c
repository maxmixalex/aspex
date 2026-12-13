#include "device.h"

/* Independent read-only driver: no ECC engine, FTL, page program, erase,
 * feature write or OTP service. The command buffer is never host controlled. */
static uint32_t rd(const struct anr_io* io, uint32_t address) {
  return io->read(io->context, address);
}
static void wr(const struct anr_io* io, uint32_t address, uint32_t value) {
  io->write(io->context, address, value);
}
int anr_wait(const struct anr_io* io, uint32_t address, uint32_t mask, uint32_t expected,
             uint32_t microseconds) {
  uint32_t started = rd(io, ANR_TIMER);
  /* A stopped timer must not turn a failed peripheral into an infinite wait.
   * Unsigned subtraction also handles the microsecond counter wrapping. */
  for (uint32_t polls = 0; polls < 1000000u; ++polls) {
    if ((rd(io, address) & mask) == expected)
      return 0;
    if (rd(io, ANR_TIMER) - started >= microseconds)
      break;
  }
  return -1;
}
static int delay(const struct anr_io* io, uint32_t microseconds) {
  uint32_t started = rd(io, ANR_TIMER);
  for (uint32_t polls = 0; polls < 1000000u; ++polls)
    if (rd(io, ANR_TIMER) - started >= microseconds)
      return 0;
  return -1;
}
static int failed(struct anr_nand* nand) {
  nand->initialized = 0;
  /* Stop channel 4. A failed transfer cannot be followed by another NAND
   * command until a complete payload restart. This does not reset the CPU. */
  wr(nand->io, ANR_APBH_CTRL0 + 4u, 1u << 20);
  return -1;
}
static int transfer(struct anr_nand* nand, int read, int command, uint32_t bytes) {
  const struct anr_io* io = nand->io;
  if (!bytes || bytes > (read ? sizeof(nand->raw) : sizeof(nand->command)))
    return failed(nand);
  uint32_t data = io->physical(io->context, read ? nand->raw : nand->command, bytes);
  uint32_t descriptor = io->physical(io->context, &nand->dma, sizeof(nand->dma));
  if (!data || !descriptor || (data & 3u) || (descriptor & 3u))
    return failed(nand);
  nand->dma = (struct anr_dma){.next = 0,
                               .control = (bytes << 16) | (3u << 12) | (1u << 7) | (1u << 6) |
                                          (1u << 3) | (read ? 1u : 2u),
                               .buffer = data,
                               .pio = {(read ? 1u << 24 : 0u) | (1u << 23) |
                                           (command ? (1u << 17) | (1u << 16) : 0u) | bytes,
                                       0, 0}};
  /* PIO: CTRL0 / COMPARE / ECCCTRL. ECCCTRL is always zero: main+spare
   * bytes reach SRAM without BCH/ECC transformation. */
  wr(io, ANR_APBH_CTRL1 + 8u, (1u << 20) | (1u << 4));
  anr_barrier();
  wr(io, ANR_APBH_NEXT4, descriptor);
  wr(io, ANR_APBH_SEMA4, 1);
  if (anr_wait(io, ANR_APBH_SEMA4, 0x00ff0000u, 0, 100000u) ||
      (rd(io, ANR_APBH_CTRL1) & (1u << 20)) || (rd(io, ANR_GPMI_CTRL1) & (1u << 9)))
    return failed(nand);
  anr_barrier();
  return 0;
}
static int ready(struct anr_nand* nand) {
  if (delay(nand->io, 2) || anr_wait(nand->io, ANR_GPMI_DEBUG, 1u << 28, 1u << 28, 100000u))
    return failed(nand);
  return 0;
}
static void field(const struct anr_io* io, uint32_t address, uint32_t mask, uint32_t value) {
  wr(io, address + 8u, mask);
  wr(io, address + 4u, value);
}
int anr_nand_init(struct anr_nand* nand, const struct anr_io* io) {
  nand->io = io;
  nand->initialized = 0;
  wr(io, ANR_PINCTRL + 8u, 3u << 30);
  wr(io, ANR_APBH_CTRL0 + 8u, (3u << 30) | (1u << 12));
  wr(io, ANR_APBH_CTRL0 + 4u, 1u << 20);
  if (anr_wait(io, ANR_APBH_CTRL0, 1u << 20, 0, 10000u))
    return failed(nand);
  /* HP39gII board pin assignments, independently expressed from its public
   * board reference. Only NAND pins change; no FTL or SDRAM initialization. */
  field(io, ANR_PINCTRL + 0x100u, 0xffffu, 0);
  field(io, ANR_PINCTRL + 0x140u, 3u << 30, 1u << 30);
  const uint32_t controls =
      (3u << 18) | (3u << 16) | (3u << 14) | (3u << 12) | (3u << 6) | (3u << 2) | 3u;
  field(io, ANR_PINCTRL + 0x110u, controls, 3u << 14);
  field(io, ANR_PINCTRL + 0x200u, 0x33333333u, 0x22222222u);
  field(io, ANR_PINCTRL + 0x220u, 0x33003033u, 0x22002022u);
  field(io, ANR_PINCTRL + 0x230u, 0x33u, 0x22u);
  wr(io, ANR_CLK_SEQUENCE + 4u, 1u << 4);
  wr(io, ANR_CLK_GPMI, 1); /* 24MHz XTAL / 1; no PLL reprogramming. */
  if (anr_wait(io, ANR_CLK_GPMI, 1u << 29, 0, 10000u))
    return failed(nand);
  wr(io, ANR_GPMI_CTRL0 + 8u, 3u << 30);
  wr(io, ANR_GPMI_CTRL0 + 4u, 1u << 31);
  if (anr_wait(io, ANR_GPMI_CTRL0, 1u << 30, 1u << 30, 10000u))
    return failed(nand);
  wr(io, ANR_GPMI_CTRL0 + 8u, 3u << 30);
  if (anr_wait(io, ANR_GPMI_CTRL0, 3u << 30, 0, 10000u))
    return failed(nand);
  wr(io, ANR_GPMI_CTRL1, (1u << 3) | (1u << 2));
  wr(io, ANR_GPMI_CTRL0 + 0x70u, 0x00010203u);
  wr(io, ANR_GPMI_CTRL0 + 0x80u, 600u << 16);
  nand->command[0] = 0xff; /* Volatile device RESET, never array program/erase. */
  if (transfer(nand, 0, 1, 1) || ready(nand))
    return -1;
  nand->initialized = 1;
  return 0;
}
int anr_nand_read_id(void* context, uint8_t id[8]) {
  struct anr_nand* nand = context;
  if (!nand->initialized)
    return -1;
  nand->command[0] = 0x90;
  nand->command[1] = 0;
  if (transfer(nand, 0, 1, 2) || transfer(nand, 1, 0, 8))
    return -1;
  for (unsigned i = 0; i < 8; ++i)
    id[i] = nand->raw[i];
  return 0;
}
int anr_nand_read_page(void* context, uint32_t page, uint8_t raw[ANR_PAGE_BYTES]) {
  struct anr_nand* nand = context;
  if (!nand->initialized || page >= ANR_PAGE_COUNT)
    return -1;
  nand->command[0] = 0x00;
  nand->command[1] = nand->command[2] = 0;
  nand->command[3] = (uint8_t)page;
  nand->command[4] = (uint8_t)(page >> 8);
  if (transfer(nand, 0, 1, 5))
    return -1;
  nand->command[0] = 0x30;
  if (transfer(nand, 0, 1, 1) || ready(nand) || transfer(nand, 1, 0, ANR_PAGE_BYTES))
    return -1;
  for (unsigned i = 0; i < ANR_PAGE_BYTES; ++i)
    raw[i] = nand->raw[i];
  return 0;
}
