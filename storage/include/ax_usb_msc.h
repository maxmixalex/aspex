#ifndef ASPEX_USB_MSC_H
#define ASPEX_USB_MSC_H

#include "ax_exchange.h"

struct ax_usb_msc_status {
  ax_u32 active;
  ax_u32 connected;
  ax_u32 ejected;
  ax_u32 busy;
  ax_u32 commands;
  ax_u32 read_sectors;
  ax_u32 written_sectors;
  ax_u32 last_error;
};

/* Exact Rev19148 binding. These calls only borrow an already-open exchange
 * volume. The synchronous caller must retain the Runtime until stop returns
 * success. The original USB task, endpoints, controller and HID restoration
 * remain owned by the original OS; no original NAND drive is exported. */
ax_status ax_usb_msc_start(struct ax_exchange*);
void ax_usb_msc_status(struct ax_usb_msc_status*);
/* Normal stop waits for safe SCSI eject. Forced stop preserves the volume's
 * dirty marker. AX_EXCHANGE_E_BUSY means a callback/CSW is still draining;
 * yield through normal stock key_wait and retry, keeping Runtime resident. */
ax_status ax_usb_msc_stop(ax_u32 force);

#endif
