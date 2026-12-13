#include "usb.h"
#include "reader_build_id.h"
static struct anr_nand nand;
static struct anr_reader reader;
static struct anr_usb usb;
static const uint8_t build_id[16] = ANR_BUILD_ID;
#if defined(ANR_BOOT_CONFIG_INFO)
static const struct anr_backend backend = {&nand, anr_nand_read_id, NULL};
#else
static const struct anr_backend backend = {&nand, anr_nand_read_id, anr_nand_read_page};
#endif
void anr_main(void) {
  const struct anr_io* io = anr_target_io();
  anr_reader_init(&reader, &backend, build_id);
#if defined(ANR_BOOT_CONFIG_INFO)
  /* Snapshot only these three fixed public configuration registers. Never open
   * the OTP read bank: a closed-bank shadow value is explicitly indeterminate. */
  reader.boot_ocotp_ctrl = io->read(io->context, 0x8002c000u);
  if ((reader.boot_ocotp_ctrl & 0x1100u) == 0x1000u)
    reader.boot_ocotp_shadow = io->read(io->context, 0x8002c1b0u);
  reader.boot_chipid = io->read(io->context, 0x8001c310u);
#endif
  /* Failed NAND initialization still enumerates and returns ANR_IO to INFO.
   * No USB retry: a fresh SRAM load is required. */
  (void)anr_nand_init(&nand, io);
  if (anr_usb_init(&usb, io, &reader))
    return;
  while (!anr_usb_poll(&usb)) {
  }
  nand.initialized = 0;
}
