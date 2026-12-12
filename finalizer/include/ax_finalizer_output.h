#ifndef ASPEX_FINALIZER_OUTPUT_H
#define ASPEX_FINALIZER_OUTPUT_H
#include "ax_finalizer_entry.h"
#include "usb.h"
#if !defined(ASPEX_FINALIZER_OUTPUT)
#error This header requires the separate read-only terminal USB profile
#endif

#define AX_FINALIZER_OUTPUT_MAGIC 0x314f4641u
#define AX_FINALIZER_OUTPUT_INFO_BYTES 192u
enum ax_finalizer_output_operation { AX_OUTPUT_INFO = 1, AX_OUTPUT_READ = 2, AX_OUTPUT_STOP = 3 };
struct ax_finalizer_output {
  struct anr_reader reader;
  const struct ax_finalizer_terminal_report* report;
  const uint8_t* proof;
  uint8_t info[AX_FINALIZER_OUTPUT_INFO_BYTES];
  uint32_t initialized, identified, reads, stop_requested;
};
/* This initializes a fixed read-only view after actual successful stage7/9.
 * It grants no filesystem/controller ownership or physical deployment right.
 * All pointed-to report/evidence bytes must outlive the entire USB owner. */
int32_t ax_finalizer_output_init(struct ax_finalizer_output*, const struct ax_finalizer_admission*,
                                 const struct ax_finalizer_terminal_report*, const uint8_t* proof);
struct ax_stock_producer_fence;
void ax_finalizer_output_native(const struct ax_finalizer_admission*,
                                struct ax_stock_producer_fence*,
                                const struct ax_finalizer_terminal_report*, const uint8_t* proof);
void ax_finalizer_export(const struct ax_finalizer_terminal_report*);
/* Matches the actual last successfully delivered STOP response. This alone
 * does not prove controller shutdown, host persistence or authorization. */
int ax_finalizer_output_stop_complete(const struct ax_finalizer_output*, const struct anr_usb*);
_Static_assert(sizeof(struct anr_usb) == 4096u, "One resident DMA page including EP0 descriptors");
#endif
