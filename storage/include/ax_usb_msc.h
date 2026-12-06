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

/* Internal archive lease; not an application-facing service. Begin serializes
 * HID shutdown on original worker 0 and pauses the original OTG monitor. It
 * acquires no FAT handles or DMA. Only AX_OK permits archive I/O. Pair every
 * attempted begin with end, including failed begins. While held, MSC start
 * borrows the lease and stop returns to quiet; HID stays off until final end.
 * End is idempotent AX_OK when no ownership was taken. AX_EXCHANGE_E_BUSY
 * means original restoration or an MSC callback is not yet detached: retain
 * the Runtime and retry. End never returns another error with live ownership. */
ax_status ax_usb_msc_quiet_begin(void);
ax_status ax_usb_msc_quiet_end(void);

#endif
