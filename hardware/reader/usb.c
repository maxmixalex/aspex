/* Queue layout/controller sequencing adapted from the MIT TinyUSB STMP
 * driver; full notice in LICENSE-TinyUSB.txt. The bounded EP0 state machine
 * and restricted acquisition interface are independent. */
#include "usb.h"
#define USB_COMMAND (ANR_USB + 0x140u)
#define USB_STATUS (ANR_USB + 0x144u)
#define USB_INTERRUPT (ANR_USB + 0x148u)
#define USB_ADDRESS (ANR_USB + 0x154u)
#define USB_LIST (ANR_USB + 0x158u)
#define USB_PORT (ANR_USB + 0x184u)
#define USB_OTG (ANR_USB + 0x1a4u)
#define USB_MODE (ANR_USB + 0x1a8u)
#define USB_SETUP (ANR_USB + 0x1acu)
#define USB_PRIME (ANR_USB + 0x1b0u)
#define USB_FLUSH (ANR_USB + 0x1b4u)
#define USB_COMPLETE (ANR_USB + 0x1bcu)
#define USB_ACTIVE (ANR_USB + 0x1b8u)
#define USB_ENDPOINT (ANR_USB + 0x1c0u)
#define EP0_BOTH 0x00010001u
enum stage { IDLE, DATA_IN, DATA_OUT, STATUS_IN, STATUS_OUT };
/* pid.codes 1209:0001 is private-testing only, not a unique/product identity. */
#if defined(ASPEX_FINALIZER_OUTPUT)
static const uint8_t device[] = {18, 1, 0, 2, 0, 0, 0, 64, 0x09, 0x12, 1, 0, 0, 3, 1, 2, 0, 1};
static const uint8_t report[] = {0x06,
                                 0x00,
                                 0xff,
                                 0x09,
                                 1,
                                 0xa1,
                                 1,
                                 0x15,
                                 0,
                                 0x26,
                                 0xff,
                                 0,
                                 0x75,
                                 8,
                                 0x85,
                                 1,
                                 0x09,
                                 1,
                                 0x96,
                                 ANR_RESPONSE_BYTES & 255u,
                                 ANR_RESPONSE_BYTES >> 8,
                                 0xb1,
                                 2,
                                 0x85,
                                 2,
                                 0x09,
                                 2,
                                 0x96,
                                 ANR_RESPONSE_BYTES & 255u,
                                 ANR_RESPONSE_BYTES >> 8,
                                 0xb1,
                                 2,
                                 0x85,
                                 3,
                                 0x09,
                                 3,
                                 0x95,
                                 1,
                                 0x81,
                                 2,
                                 0xc0};
#elif defined(ANR_WINDOWS_FEATURE_V2)
static const uint8_t device[] = {18, 1, 0, 2, 0, 0, 0, 64, 0x09, 0x12, 1, 0, 0, 2, 1, 2, 0, 1};
static const uint8_t report[] = {0x06, 0x00, 0xff, 0x09, 1, 0xa1, 1,    0x15, 0,    0x26, 0xff,
                                 0,    0x75, 8,    0x85, 1, 0x09, 1,    0x96, 0x60, 8,    0xb1,
                                 2,    0x85, 2,    0x09, 2, 0x96, 0x60, 8,    0xb1, 2,    0x85,
                                 3,    0x09, 3,    0x95, 1, 0x81, 2,    0xc0};
#else
static const uint8_t device[] = {18, 1, 0, 2, 0, 0, 0, 64, 0x09, 0x12, 1, 0, 0, 1, 1, 2, 0, 1};
static const uint8_t report[] = {0x06, 0x00, 0xff, 0x09, 1,    0xa1, 1,    0x15, 0,    0x26,
                                 0xff, 0,    0x75, 8,    0x85, 1,    0x09, 1,    0x95, 32,
                                 0xb1, 2,    0x85, 2,    0x09, 2,    0x96, 0x60, 8,    0xb1,
                                 2,    0x85, 3,    0x09, 3,    0x95, 1,    0x81, 2,    0xc0};
#endif
static const uint8_t configuration[] = {
    9, 2,    34,   0, 1, 1, 0,    0x80,           50, 9, 4, 0,    0, 1, 3, 0, 0, 0,
    9, 0x21, 0x11, 1, 0, 1, 0x22, sizeof(report), 0,  7, 5, 0x81, 3, 2, 0, 10};
static uint32_t rd(const struct anr_usb* usb, uint32_t address) {
  return usb->io->read(usb->io->context, address);
}
static void wr(const struct anr_usb* usb, uint32_t address, uint32_t value) {
  usb->io->write(usb->io->context, address, value);
}
static void clear(uint8_t* data, uint32_t bytes) {
  for (uint32_t i = 0; i < bytes; ++i)
    data[i] = 0;
}
static int fault(struct anr_usb* usb) {
  usb->reader->stopped = 1;
  usb->response_valid = 0;
  wr(usb, USB_COMMAND, rd(usb, USB_COMMAND) & ~1u);
  return -1;
}
#if defined(ASPEX_FINALIZER_OUTPUT)
static int cache(struct anr_usb* usb, volatile void* data, uint32_t bytes, uint32_t operation) {
  if (!usb->io->cache || usb->io->cache(usb->io->context, (void*)data, bytes, operation))
    return fault(usb);
  anr_barrier();
  return 0;
}
#endif
static int flush(struct anr_usb* usb) {
  wr(usb, USB_FLUSH, EP0_BOTH);
  if (anr_wait(usb->io, USB_FLUSH, EP0_BOTH, 0, 10000u) ||
      anr_wait(usb->io, USB_PRIME, EP0_BOTH, 0, 10000u))
    return fault(usb);
  wr(usb, USB_COMPLETE, EP0_BOTH);
  usb->stage = IDLE;
  return 0;
}
static void stall(struct anr_usb* usb) {
  usb->stage = IDLE;
  wr(usb, USB_ENDPOINT, rd(usb, USB_ENDPOINT) | EP0_BOTH);
}
static int submit(struct anr_usb* usb, unsigned direction, uint8_t* data, uint32_t bytes,
                  enum stage stage) {
  if (direction > 1 || bytes > ANR_USB_RESPONSE_BYTES)
    return fault(usb);
  uint32_t descriptor = usb->io->physical(usb->io->context, (const void*)usb->td[direction], 32);
  uint32_t buffer = bytes ? usb->io->physical(usb->io->context, data, bytes) : 0;
  if (!descriptor || (descriptor & 31u) || (bytes && !buffer))
    return fault(usb);
  for (unsigned i = 0; i < 8; ++i)
    usb->td[direction][i] = 0;
  usb->td[direction][0] = 1;
  usb->td[direction][1] = (bytes << 16) | (1u << 15) | (1u << 7);
  usb->td[direction][2] = buffer;
  uint32_t end = buffer + bytes;
  for (unsigned i = 1; i < 5; ++i) {
    uint32_t page = (buffer & ~4095u) + 4096u * i;
    if (page < end)
      usb->td[direction][2 + i] = page;
  }
  usb->qh[direction][2] = descriptor;
  usb->qh[direction][3] = 0;
  usb->expected = bytes;
  usb->stage = (uint8_t)stage;
  usb->started = rd(usb, ANR_TIMER);
#if defined(ASPEX_FINALIZER_OUTPUT)
  /* Never clean QH's second line: hardware owns SETUP at +40/+44 even
   * during a data submission. Descriptor and buffers have distinct lines. */
  if ((bytes && cache(usb, data, (bytes + 31u) & ~31u, ANR_CACHE_CLEAN)) ||
      cache(usb, usb->td[direction], 32, ANR_CACHE_CLEAN) ||
      cache(usb, usb->qh[direction], 32, ANR_CACHE_CLEAN))
    return -1;
#endif
  anr_barrier();
  wr(usb, USB_PRIME, direction ? 1u << 16 : 1u);
  return 0;
}
static int send(struct anr_usb* usb, const uint8_t* data, uint32_t bytes, uint32_t requested) {
  if (bytes > requested)
    bytes = requested;
  if (bytes > sizeof(usb->control))
    return fault(usb);
  for (uint32_t i = 0; i < bytes; ++i)
    usb->control[i] = data[i];
  usb->extra_zero = (uint8_t)(bytes < requested && !(bytes & 63u));
  return submit(usb, 1, usb->control, bytes, DATA_IN);
}
static int status_in(struct anr_usb* usb) {
  return submit(usb, 1, usb->control, 0, STATUS_IN);
}
static int string(struct anr_usb* usb, unsigned index, uint32_t length) {
  if (!index) {
    static const uint8_t language[] = {4, 3, 9, 4};
    return send(usb, language, sizeof(language), length);
  }
#if defined(ASPEX_FINALIZER_OUTPUT)
  const char* value = index == 1 ? "Aspex" : "Finalizer proof output";
#elif defined(ANR_WINDOWS_FEATURE_V2)
  const char* value = index == 1 ? "Aspex" : "SRAM NAND Reader v2";
#else
  const char* value = index == 1 ? "Aspex" : "SRAM NAND Reader";
#endif
  uint32_t bytes = 2;
  while (*value && bytes + 2u <= sizeof(usb->control)) {
    usb->control[bytes++] = (uint8_t)*value++;
    usb->control[bytes++] = 0;
  }
  usb->control[0] = (uint8_t)bytes;
  usb->control[1] = 3;
  return send(usb, usb->control, bytes, length);
}
static int set_configuration(struct anr_usb* usb, uint32_t value) {
  usb->configured = (uint8_t)value;
  usb->response_valid = 0;
  usb->qh[3][0] = (2u << 16) | (1u << 29);
  usb->qh[3][2] = 1;
#if defined(ASPEX_FINALIZER_OUTPUT)
  if (cache(usb, usb->qh[3], 32, ANR_CACHE_CLEAN))
    return -1;
#endif
  wr(usb, USB_ENDPOINT + 4u, (2u << 2) | (3u << 18) | (value ? 0x00c00000u : 0u));
  return status_in(usb);
}
static int setup(struct anr_usb* usb, const uint8_t raw[8]) {
  uint32_t type = raw[0], request = raw[1];
  uint32_t value = raw[2] | ((uint32_t)raw[3] << 8);
  uint32_t index = raw[4] | ((uint32_t)raw[5] << 8);
  uint32_t length = raw[6] | ((uint32_t)raw[7] << 8);
  usb->extra_zero = 0;
#if defined(ASPEX_FINALIZER_OUTPUT)
  usb->report_inflight = 0; /* A new SETUP cancels an unfinished response. */
#endif
  wr(usb, USB_ENDPOINT, 0x00800080u); /* New setup releases control stalls. */
  if (type == 0x80 && request == 6) {
    if (value == 0x100 && !index)
      return send(usb, device, sizeof(device), length);
    if (value == 0x200 && !index)
      return send(usb, configuration, sizeof(configuration), length);
    if ((value >> 8) == 3 && (value & 255u) <= 2 &&
        (index == 0 || (index == 0x409 && (value & 255u))))
      return string(usb, value & 255u, length);
  }
  if (type == 0x81 && request == 6 && !index) {
    if (value == 0x2200)
      return send(usb, report, sizeof(report), length);
    if (value == 0x2100)
      return send(usb, configuration + 18, 9, length);
  }
  if (type == 0 && request == 5 && value <= 127 && !index && !length) {
    if (status_in(usb))
      return -1;
    wr(usb, USB_ADDRESS, (value << 25) | (1u << 24));
    return 0;
  }
  if (type == 0 && request == 9 && value <= 1 && !index && !length)
    return set_configuration(usb, value);
  if (type == 0x80 && request == 8 && !value && !index && length == 1)
    return send(usb, &usb->configured, 1, 1);
  if ((type == 0x80 || (type == 0x81 && usb->configured)) && request == 0 && !value && !index &&
      length == 2) {
    static const uint8_t status[2] = {0, 0};
    return send(usb, status, 2, 2);
  }
  if (type == 0x82 && request == 0 && !value && length == 2 &&
      (index == 0 || index == 0x80 || (index == 0x81 && usb->configured))) {
    uint32_t endpoint = index & 15u, shift = (index & 0x80u) ? 16 : 0;
    usb->control[0] = (uint8_t)((rd(usb, USB_ENDPOINT + endpoint * 4u) >> shift) & 1u);
    usb->control[1] = 0;
    return send(usb, usb->control, 2, 2);
  }
  if (usb->configured && !index) {
    if (type == 0x81 && request == 10 && !value && length == 1) {
      usb->control[0] = 0;
      return send(usb, usb->control, 1, 1);
    }
    if (type == 0x01 && request == 11 && !value && !length)
      return status_in(usb);
    /* USB exposes no register/RAM address, SB command or generic NAND command. */
    if (type == 0x21 && request == 9 && value == 0x301 && length == ANR_USB_REQUEST_BYTES) {
      usb->response_valid = 0;
#if defined(ASPEX_FINALIZER_OUTPUT)
      usb->response_delivered = 0;
#endif
      clear(usb->request, sizeof(usb->request));
      return submit(usb, 0, usb->request, ANR_USB_REQUEST_BYTES, DATA_OUT);
    }
    if (type == 0xa1 && request == 1 && value == 0x302 && length == ANR_USB_RESPONSE_BYTES &&
        usb->response_valid) {
#if defined(ASPEX_FINALIZER_OUTPUT)
      usb->report_inflight = 1;
      usb->response_delivered = 0;
#endif
      return submit(usb, 1, usb->response, ANR_USB_RESPONSE_BYTES, DATA_IN);
    }
    if (type == 0xa1 && request == 1 && value == 0x103 && length == 2) {
      usb->control[0] = 3;
      usb->control[1] = usb->reader->stopped;
      return send(usb, usb->control, 2, 2);
    }
    /* Feature-only acquisition has no periodic interrupt reports. */
    if (type == 0x21 && request == 10 && (value == 0 || value == 3) && !length)
      return status_in(usb);
    if (type == 0xa1 && request == 2 && (value == 0 || value == 3) && length == 1) {
      usb->control[0] = 0;
      return send(usb, usb->control, 1, 1);
    }
  }
  if (type == 0x02 && request == 1 && !value && index == 0x81 && !length && usb->configured) {
    wr(usb, USB_ENDPOINT + 4u, 0x00cc0008u);
    return status_in(usb);
  }
  stall(usb);
  return 0;
}
static int reset(struct anr_usb* usb) {
  if (flush(usb))
    return -1;
  for (unsigned endpoint = 0; endpoint < 10; ++endpoint)
#if defined(ASPEX_FINALIZER_OUTPUT)
    /* SETUP may arrive as soon as reset completes. Its second cache line
     * belongs to hardware throughout the controller lifetime. */
    for (unsigned i = 0; i < 8; ++i)
#else
    for (unsigned i = 0; i < 16; ++i)
#endif
      usb->qh[endpoint][i] = 0;
  usb->qh[0][0] = (64u << 16) | (1u << 29) | (1u << 15);
  usb->qh[1][0] = (64u << 16) | (1u << 29);
  usb->qh[0][2] = usb->qh[1][2] = 1;
  usb->configured = usb->response_valid = usb->extra_zero = 0;
#if defined(ASPEX_FINALIZER_OUTPUT)
  usb->report_inflight = usb->response_delivered = 0;
#endif
  clear(usb->request, sizeof(usb->request));
  clear(usb->response, sizeof(usb->response));
  wr(usb, USB_ADDRESS, 0);
  wr(usb, USB_SETUP, 0xffffffffu);
  wr(usb, USB_ENDPOINT, 0x00800080u);
  for (unsigned endpoint = 1; endpoint < 5; ++endpoint)
    wr(usb, USB_ENDPOINT + endpoint * 4u, (2u << 2) | (2u << 18));
#if defined(ASPEX_FINALIZER_OUTPUT)
  for (unsigned endpoint = 0; endpoint < 10; ++endpoint)
    if (cache(usb, usb->qh[endpoint], 32, ANR_CACHE_CLEAN))
      return -1;
#endif
  return 0;
}
int anr_usb_init(struct anr_usb* usb, const struct anr_io* io, struct anr_reader* reader) {
#if defined(ASPEX_FINALIZER_OUTPUT)
  if (!usb || !io || !reader || !io->read || !io->write || !io->physical || !io->cache)
    return -1;
#endif
  usb->io = io;
  usb->reader = reader;
  uint32_t list = io->physical(io->context, (const void*)usb->qh, sizeof(usb->qh));
  if (!list || (list & 2047u))
    return -1;
  wr(usb, 0x80040004u, 1u << 18); /* PLLCTRL0 SET EN_USB_CLKS */
  wr(usb, 0x8001c008u, 1u << 2);  /* DIGCTL CTRL CLR USB_CLKGATE */
  wr(usb, ANR_USBPHY + 0x38u, 3u << 30);
  wr(usb, ANR_USBPHY + 8u, 0xffffffffu);
  wr(usb, USB_COMMAND, 0);
  wr(usb, USB_INTERRUPT, 0);
  wr(usb, USB_COMMAND, 2);
  if (anr_wait(io, USB_COMMAND, 2, 0, 100000u))
    return fault(usb);
  wr(usb, USB_MODE, 2);
  wr(usb, USB_OTG, 1u << 3);
  wr(usb, USB_PORT, rd(usb, USB_PORT) | (1u << 24));
  wr(usb, USB_LIST, list);
  if (reset(usb))
    return -1;
  wr(usb, USB_STATUS, 0xffffffffu);
  anr_barrier();
  wr(usb, USB_COMMAND, 1);
  return 0;
}
int anr_usb_poll(struct anr_usb* usb) {
  uint32_t status = rd(usb, USB_STATUS);
  wr(usb, USB_STATUS, status);
  if (status & (1u << 6))
    return reset(usb);
  if (status & (1u << 1))
    return fault(usb);
  if (rd(usb, USB_SETUP) & 1u) {
    uint8_t raw[8];
    unsigned attempts;
    for (attempts = 0; attempts < 8; ++attempts) {
      wr(usb, USB_COMMAND, rd(usb, USB_COMMAND) | (1u << 13));
      anr_barrier();
#if defined(ASPEX_FINALIZER_OUTPUT)
      if (cache(usb, &usb->qh[0][8], 32, ANR_CACHE_INVALIDATE))
        return -1;
#endif
      for (unsigned i = 0; i < 8; ++i)
        raw[i] = (uint8_t)(usb->qh[0][10 + i / 4] >> ((i % 4) * 8));
      if (rd(usb, USB_COMMAND) & (1u << 13))
        break;
    }
    wr(usb, USB_COMMAND, rd(usb, USB_COMMAND) & ~(1u << 13));
    if (attempts == 8)
      return fault(usb);
    wr(usb, USB_SETUP, 1);
    if (flush(usb))
      return -1;
    return setup(usb, raw);
  }
  uint32_t complete = rd(usb, USB_COMPLETE) & EP0_BOTH;
  if (complete) {
    wr(usb, USB_COMPLETE, complete);
    unsigned direction = usb->stage == DATA_IN || usb->stage == STATUS_IN;
    uint32_t bit = direction ? 1u << 16 : 1u;
    if (usb->stage == IDLE || !(complete & bit))
      return 0;
    anr_barrier();
#if defined(ASPEX_FINALIZER_OUTPUT)
    if (cache(usb, usb->td[direction], 32, ANR_CACHE_INVALIDATE))
      return -1;
#endif
    uint32_t token = usb->td[direction][1];
    if ((token & 0xe8u) || (token >> 16)) {
      usb->response_valid = 0;
      stall(usb);
      return 0;
    }
    if (usb->stage == DATA_OUT) {
#if defined(ASPEX_FINALIZER_OUTPUT)
      if (cache(usb, usb->request, (ANR_USB_REQUEST_BYTES + 31u) & ~31u, ANR_CACHE_INVALIDATE))
        return -1;
#endif
      if (usb->expected != ANR_USB_REQUEST_BYTES || usb->request[0] != 1) {
        usb->response_valid = 0;
        stall(usb);
        return 0;
      }
      for (uint32_t i = ANR_REQUEST_BYTES + 1u; i < ANR_USB_REQUEST_BYTES; ++i) {
        if (usb->request[i]) {
          usb->response_valid = 0;
          stall(usb);
          return 0;
        }
      }
      usb->response[0] = 2;
      anr_handle(usb->reader, usb->request + 1, ANR_REQUEST_BYTES, usb->response + 1);
      usb->response_valid = 1;
      return status_in(usb);
    }
    if (usb->stage == DATA_IN) {
      if (usb->extra_zero) {
        usb->extra_zero = 0;
        return submit(usb, 1, usb->control, 0, DATA_IN);
      }
      return submit(usb, 0, usb->control, 0, STATUS_OUT);
    }
#if defined(ASPEX_FINALIZER_OUTPUT)
    if (usb->stage == STATUS_OUT && usb->report_inflight) {
      usb->report_inflight = 0;
      usb->response_delivered = 1;
    }
#endif
    usb->stage = IDLE;
  }
  if (usb->stage != IDLE && rd(usb, ANR_TIMER) - usb->started >= 2000000u) {
    if (flush(usb))
      return -1;
    usb->response_valid = 0;
    stall(usb);
  }
  return 0;
}
#if defined(ASPEX_FINALIZER_OUTPUT)
int anr_usb_stop(struct anr_usb* usb) {
  usb->reader->stopped = 1;
  usb->response_valid = 0;
  wr(usb, USB_INTERRUPT, 0);
  wr(usb, USB_COMMAND, rd(usb, USB_COMMAND) & ~1u);
  if (anr_wait(usb->io, USB_COMMAND, 1, 0, 10000u) || flush(usb) ||
      anr_wait(usb->io, USB_ACTIVE, EP0_BOTH, 0, 10000u))
    return -1;
  wr(usb, USB_LIST, 0);
  anr_barrier();
  return 0;
}
#endif
