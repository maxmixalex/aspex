#ifndef ASPEX_READER_USB_H
#define ASPEX_READER_USB_H
#include "device.h"
#define ANR_USB_RESPONSE_BYTES (ANR_RESPONSE_BYTES + 1u)
#if defined(ANR_WINDOWS_FEATURE_V2)
/* Windows collection-wide feature length, including the report ID. The
 * command retains its 32-byte header and requires an all-zero tail. */
#define ANR_USB_REQUEST_BYTES ANR_USB_RESPONSE_BYTES
#else
#define ANR_USB_REQUEST_BYTES (ANR_REQUEST_BYTES + 1u)
#endif
/* Acquisition uses only EP0 HID feature reports. EP1 IN is the HID endpoint. */
struct anr_usb {
  volatile uint32_t qh[10][16] __attribute__((aligned(2048)));
  volatile uint32_t td[2][8] __attribute__((aligned(32)));
  uint8_t request[ANR_USB_REQUEST_BYTES] __attribute__((aligned(32)));
  uint8_t response[ANR_USB_RESPONSE_BYTES] __attribute__((aligned(32)));
  uint8_t control[128] __attribute__((aligned(32)));
  const struct anr_io* io;
  struct anr_reader* reader;
  uint32_t started, expected;
  uint8_t stage, configured, response_valid, extra_zero;
#if defined(ASPEX_FINALIZER_OUTPUT)
  uint8_t report_inflight, response_delivered;
#endif
};
int anr_usb_init(struct anr_usb*, const struct anr_io*, struct anr_reader*);
int anr_usb_poll(struct anr_usb*);
#if defined(ASPEX_FINALIZER_OUTPUT)
/* Retain the entire page on failure. No original OS restoration is attempted. */
int anr_usb_stop(struct anr_usb*);
#endif
#endif
