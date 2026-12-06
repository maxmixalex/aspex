#include "usb.h"
#include "reader_build_id.h"
static struct anr_nand nand;
static struct anr_reader reader;
static struct anr_usb usb;
static const uint8_t build_id[16] = ANR_BUILD_ID;
static const struct anr_backend backend = {&nand, anr_nand_read_id, anr_nand_read_page};
void anr_main(void) {
  const struct anr_io* io = anr_target_io();
  anr_reader_init(&reader, &backend, build_id);
  /* Failed NAND initialization still enumerates and returns ANR_IO to INFO.
   * No USB retry: a fresh SRAM load is required. */
  (void)anr_nand_init(&nand, io);
  if (anr_usb_init(&usb, io, &reader))
    return;
  while (!anr_usb_poll(&usb)) {
  }
  nand.initialized = 0;
}
