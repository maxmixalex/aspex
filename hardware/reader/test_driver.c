#include "usb.h"
#include <assert.h>
#include <stdio.h>

enum fault {
  NONE,
  APBH_RESET,
  CLOCK_BUSY,
  GPMI_RESET,
  READY_LOW,
  TIMER_STOP,
  DMA_BUSY,
  DMA_BUS,
  DMA_TIMEOUT,
  BAD_POINTER,
  USB_RESET,
  USB_FLUSH,
  USB_RACE
};
static struct fixture {
  struct anr_usb usb;
  struct anr_nand nand;
  struct anr_backend backend;
  struct anr_io io;
  struct anr_reader reader;
  uint32_t tick, page, transfers, operation_count, raw_reads;
  enum fault fault;
  unsigned mode;
  uint32_t registers[0x90000 / 4];
  uint8_t identity[8], operations[1024];
} state;
#define REG(address) state.registers[((address) - 0x80000000u) / 4u]
#define USB(offset) (ANR_USB + (offset))
static uint8_t pattern(uint32_t page, uint32_t byte) {
  return (uint8_t)(page * 17u + byte * 3u + (byte >= ANR_MAIN_BYTES ? 91u : 0u));
}
static void* memory(uint32_t address, uint32_t bytes) {
  if (address >= 0x11000u && address + bytes <= 0x11000u + sizeof(state.nand))
    return (uint8_t*)&state.nand + address - 0x11000u;
  if (address >= 0x14000u && address + bytes <= 0x14000u + sizeof(state.usb))
    return (uint8_t*)&state.usb + address - 0x14000u;
  assert(!"DMA escaped the owned SRAM fixture");
  return NULL;
}
static uint32_t physical(void* context, const void* pointer, uint32_t bytes) {
  (void)context;
  if (state.fault == BAD_POINTER)
    return 0;
  uintptr_t p = (uintptr_t)pointer;
  uintptr_t base = (uintptr_t)&state.nand;
  if (p >= base && p - base <= sizeof(state.nand) && bytes <= sizeof(state.nand) - (p - base))
    return 0x11000u + (uint32_t)(p - base);
  base = (uintptr_t)&state.usb;
  if (p >= base && p - base <= sizeof(state.usb) && bytes <= sizeof(state.usb) - (p - base))
    return 0x14000u + (uint32_t)(p - base);
  assert(!"Unknown DMA pointer");
  return 0;
}
static uint32_t read_register(void* context, uint32_t address) {
  (void)context;
  assert(address >= 0x80000000u && address < 0x80090000u && !(address & 3u));
  if (address == ANR_TIMER) {
    if (state.fault != TIMER_STOP)
      ++state.tick;
    return state.tick;
  }
  if (address == ANR_CLK_GPMI && state.fault == CLOCK_BUSY)
    return 1u << 29;
  if (address == ANR_GPMI_DEBUG)
    return state.fault == READY_LOW ? 0 : 1u << 28;
  if (address == USB(0x140) && state.fault == USB_RACE)
    return REG(address) & ~(1u << 13);
  return REG(address);
}
static void dma(void) {
  struct anr_dma* desc = memory(REG(ANR_APBH_NEXT4), sizeof(*desc));
  uint32_t bytes = desc->control >> 16;
  assert(desc->next == 0 && ((desc->control >> 12) & 15u) == 3);
  assert((desc->control & 0xfffu) == (0xc8u | (desc->control & 3u)));
  assert(desc->pio[1] == 0 && desc->pio[2] == 0);
  assert((desc->pio[0] & 0xffffu) == bytes && bytes <= ANR_PAGE_BYTES);
  assert(desc->pio[0] & (1u << 23));
  uint8_t* data = memory(desc->buffer, bytes);
  ++state.transfers;
  if (state.fault == DMA_BUSY) {
    REG(ANR_APBH_SEMA4) = 1u << 16;
    return;
  }
  if (state.fault == DMA_BUS) {
    REG(ANR_APBH_CTRL1) |= 1u << 20;
    return;
  }
  if (state.fault == DMA_TIMEOUT) {
    REG(ANR_GPMI_CTRL1) |= 1u << 9;
    return;
  }
  if ((desc->control & 3u) == 2u) {
    assert(((desc->pio[0] >> 24) & 3u) == 0);
    assert(((desc->pio[0] >> 17) & 3u) == 1 && (desc->pio[0] & (1u << 16)));
    assert(state.operation_count < sizeof(state.operations));
    state.operations[state.operation_count++] = data[0];
    if (data[0] == 0xff) {
      assert(bytes == 1);
      state.mode = 0;
    } else if (data[0] == 0x90) {
      assert(bytes == 2 && data[1] == 0);
      state.mode = 1;
    } else if (data[0] == 0) {
      assert(bytes == 5 && data[1] == 0 && data[2] == 0);
      state.page = data[3] | ((uint32_t)data[4] << 8);
      state.mode = 2;
    } else if (data[0] == 0x30) {
      assert(bytes == 1 && state.mode == 2);
      state.mode = 3;
    } else
      assert(!"Forbidden NAND command");
  } else {
    assert((desc->control & 3u) == 1u && ((desc->pio[0] >> 24) & 3u) == 1u);
    assert(!(desc->pio[0] & (7u << 16)));
    if (state.mode == 1) {
      assert(bytes == 8);
      for (uint32_t i = 0; i < bytes; ++i)
        data[i] = state.identity[i];
    } else {
      assert(state.mode == 3 && bytes == ANR_PAGE_BYTES);
      for (uint32_t i = 0; i < bytes; ++i)
        data[i] = pattern(state.page, i);
      ++state.raw_reads;
    }
  }
}
static void write_register(void* context, uint32_t address, uint32_t value) {
  (void)context;
  assert(address >= 0x80000000u && address < 0x80090000u && !(address & 3u));
  if (address == ANR_APBH_SEMA4) {
    assert(value == 1);
    REG(address) = 0;
    dma();
    return;
  }
  if (address >= ANR_USB && address < ANR_USB + 0x200u) {
    if (address == USB(0x144) || address == USB(0x1ac) || address == USB(0x1bc))
      REG(address) &= ~value;
    else if (address == USB(0x140))
      REG(address) = state.fault == USB_RESET ? value : value & ~2u;
    else if (address == USB(0x1b4)) {
      REG(address) = state.fault == USB_FLUSH ? value : 0;
      REG(USB(0x1b0)) &= ~value;
    } else
      REG(address) = value;
    return;
  }
  uint32_t base = address & ~15u;
  switch (address & 15u) {
  case 4:
    REG(base) |= value;
    break;
  case 8:
    REG(base) &= ~value;
    break;
  case 0:
    REG(address) = value;
    break;
  default:
    assert(!"Unexpected MMIO alias");
  }
  if (base == ANR_APBH_CTRL0 && state.fault != APBH_RESET)
    REG(base) &= ~(1u << 20);
  if (address == ANR_GPMI_CTRL0 + 4u && (value & (1u << 31)) && state.fault != GPMI_RESET)
    REG(base) |= 1u << 30;
}
static void initialize(enum fault fault) {
  state = (struct fixture){0};
  state.fault = fault;
  const uint8_t known[8] = {0xec, 0xf1, 0, 0x95, 0x40, 0, 0, 0};
  for (unsigned i = 0; i < 8; ++i)
    state.identity[i] = known[i];
  state.io = (struct anr_io){NULL, read_register, write_register, physical};
  state.backend = (struct anr_backend){&state.nand, anr_nand_read_id, anr_nand_read_page};
  const uint8_t build[16] = {1, 2, 3, 4};
  anr_reader_init(&state.reader, &state.backend, build);
}
static void nand_contract(void) {
  uint8_t raw[ANR_PAGE_BYTES], id[8];
  initialize(NONE);
  assert(anr_nand_init(&state.nand, &state.io) == 0);
  assert(anr_nand_read_id(&state.nand, id) == 0);
  assert(id[0] == 0xec && id[1] == 0xf1 && id[4] == 0x40);
  const uint32_t pages[] = {0, 1, 63, 64, 32768, 65535};
  for (unsigned j = 0; j < sizeof(pages) / sizeof(pages[0]); ++j) {
    assert(anr_nand_read_page(&state.nand, pages[j], raw) == 0);
    for (uint32_t i = 0; i < sizeof(raw); ++i)
      assert(raw[i] == pattern(pages[j], i));
  }
  uint32_t before = state.transfers;
  assert(anr_nand_read_page(&state.nand, 65536, raw) < 0 && state.transfers == before);
  for (enum fault f = APBH_RESET; f <= BAD_POINTER; ++f) {
    initialize(f);
    assert(anr_nand_init(&state.nand, &state.io) < 0 && !state.nand.initialized);
    before = state.transfers;
    state.fault = NONE;
    assert(anr_nand_read_id(&state.nand, id) < 0);
    assert(anr_nand_read_page(&state.nand, 0, raw) < 0 && state.transfers == before);
  }
  initialize(NONE);
  assert(!anr_nand_init(&state.nand, &state.io));
  state.tick = 0xfffffffcu;
  assert(!anr_nand_read_page(&state.nand, 65535, raw));
}
static void setup(uint8_t type, uint8_t request, uint16_t value, uint16_t index, uint16_t bytes) {
  state.usb.qh[0][10] = type | ((uint32_t)request << 8) | ((uint32_t)value << 16);
  state.usb.qh[0][11] = index | ((uint32_t)bytes << 16);
  REG(USB(0x1ac)) |= 1;
  assert(anr_usb_poll(&state.usb) == 0);
}
static void complete(unsigned direction, const uint8_t* input, uint32_t actual) {
  uint32_t expected = state.usb.td[direction][1] >> 16;
  assert(actual <= expected);
  if (input) {
    uint8_t* target = memory(state.usb.td[direction][2], actual);
    for (uint32_t i = 0; i < actual; ++i)
      target[i] = input[i];
  }
  state.usb.td[direction][1] = (expected - actual) << 16;
  uint32_t bit = direction ? 1u << 16 : 1;
  REG(USB(0x1b0)) &= ~bit;
  REG(USB(0x1bc)) |= bit;
  assert(anr_usb_poll(&state.usb) == 0);
}
static void put(uint8_t* p, uint32_t value) {
  for (unsigned i = 0; i < 4; ++i)
    p[i] = (uint8_t)(value >> (i * 8));
}
static uint32_t get(const uint8_t* p) {
  return p[0] | ((uint32_t)p[1] << 8) | ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}
static void request(uint8_t bytes[ANR_USB_REQUEST_BYTES], uint32_t op, uint32_t page) {
  for (unsigned i = 0; i < ANR_USB_REQUEST_BYTES; ++i)
    bytes[i] = 0;
  bytes[0] = 1;
  put(bytes + 1, ANR_MAGIC);
  put(bytes + 5, (ANR_VERSION << 16) | op);
  put(bytes + 9, 123);
  put(bytes + 13, page);
  put(bytes + 21, op == 2 ? ANR_PAGE_BYTES : 0);
  put(bytes + 29, anr_crc32(bytes + 1, 28));
}
static void exchange(uint32_t op, uint32_t page) {
  uint8_t bytes[ANR_USB_REQUEST_BYTES];
  request(bytes, op, page);
  setup(0x21, 9, 0x301, 0, ANR_USB_REQUEST_BYTES);
  complete(0, bytes, ANR_USB_REQUEST_BYTES);
  complete(1, NULL, 0);
  setup(0xa1, 1, 0x302, 0, ANR_USB_RESPONSE_BYTES);
  assert(state.usb.expected == ANR_USB_RESPONSE_BYTES);
  assert(state.usb.response[0] == 2 && get(state.usb.response + 9) == 123);
  assert(get(state.usb.response + 29) == anr_crc32(state.usb.response + 1, 28));
  complete(1, NULL, ANR_USB_RESPONSE_BYTES);
  complete(0, NULL, 0);
}
static void usb_contract(void) {
  initialize(NONE);
  assert(!anr_nand_init(&state.nand, &state.io));
  assert(!anr_usb_init(&state.usb, &state.io, &state.reader));
  setup(0x80, 6, 0x100, 0, 18);
  assert(state.usb.control[8] == 9 && state.usb.control[9] == 0x12);
  complete(1, NULL, 18);
  complete(0, NULL, 0);
  setup(0, 9, 1, 0, 0);
  complete(1, NULL, 0);
  uint32_t before = state.transfers;
  for (unsigned value = 0; value < 256; ++value) {
    setup(0x40, (uint8_t)value, 0xffff, 0xffff, 0xffff);
    assert((REG(USB(0x1c0)) & 0x10001u) == 0x10001u);
  }
#if defined(ANR_WINDOWS_FEATURE_V2)
  const uint16_t invalid[] = {0, 1, 31, 32, 33, 34, 2144, 2146, 65535};
#else
  const uint16_t invalid[] = {0, 1, 31, 32, 34, 65535};
#endif
  for (unsigned i = 0; i < sizeof(invalid) / sizeof(invalid[0]); ++i) {
    setup(0x21, 9, 0x301, 0, invalid[i]);
    assert((REG(USB(0x1c0)) & 0x10001u) == 0x10001u);
  }
  assert(state.transfers == before);
  uint8_t bytes[ANR_USB_REQUEST_BYTES];
  request(bytes, 1, 0);
  setup(0x21, 9, 0x301, 0, ANR_USB_REQUEST_BYTES);
  complete(0, bytes, ANR_USB_REQUEST_BYTES - 1u);
  assert(!state.usb.response_valid && state.transfers == before);
#if defined(ANR_WINDOWS_FEATURE_V2)
  /* Every command padding byte is checked before any NAND callback. */
  for (unsigned i = ANR_REQUEST_BYTES + 1u; i < ANR_USB_REQUEST_BYTES; ++i) {
    request(bytes, 1, 0);
    bytes[i] = 1;
    setup(0x21, 9, 0x301, 0, ANR_USB_REQUEST_BYTES);
    complete(0, bytes, ANR_USB_REQUEST_BYTES);
    assert(!state.usb.response_valid && state.transfers == before);
    assert((REG(USB(0x1c0)) & 0x10001u) == 0x10001u);
  }
#endif
  exchange(1, 0);
#if defined(ANR_WINDOWS_FEATURE_V2)
  assert(get(state.usb.response + 33 + 52) == 2145);
  assert(get(state.usb.response + 33 + 56) == 2);
  assert(get(state.usb.response + 33 + 60) == 0);
#endif
  assert(!get(state.usb.response + 13) && state.reader.known_geometry);
  exchange(2, 65535);
  assert(!get(state.usb.response + 13) && get(state.usb.response + 21) == ANR_PAGE_BYTES);
  for (uint32_t i = 0; i < ANR_PAGE_BYTES; ++i)
    assert(state.usb.response[33 + i] == pattern(65535, i));
  exchange(65535, 0);
  assert((int32_t)get(state.usb.response + 13) == ANR_BAD_OPERATION);
  before = state.transfers;
  setup(0x21, 9, 0x301, 0, ANR_USB_REQUEST_BYTES);
  state.tick += 2000001u;
  assert(!anr_usb_poll(&state.usb));
  assert(!state.usb.response_valid && state.transfers == before);
  exchange(3, 0);
  before = state.transfers;
  REG(USB(0x144)) |= 1u << 6;
  assert(!anr_usb_poll(&state.usb));
  assert(state.reader.stopped && !state.usb.response_valid);
  setup(0, 9, 1, 0, 0);
  complete(1, NULL, 0);
  exchange(2, 0);
  assert((int32_t)get(state.usb.response + 13) == ANR_STOPPED && state.transfers == before);
  for (enum fault f = USB_RESET; f <= USB_FLUSH; ++f) {
    initialize(f);
    assert(anr_usb_init(&state.usb, &state.io, &state.reader) < 0);
    assert(state.reader.stopped);
  }
  initialize(NONE);
  assert(!anr_usb_init(&state.usb, &state.io, &state.reader));
  state.fault = USB_RACE;
  REG(USB(0x1ac)) = 1;
  assert(anr_usb_poll(&state.usb) < 0 && state.reader.stopped);
}
int main(void) {
  nand_contract();
  usb_contract();
  puts("{\"status\":\"pass\",\"scope\":\"production-driver-register-contract\","
       "\"physical_proof\":false,\"nand_fault_modes\":10,\"unknown_usb_requests\":256,"
       "\"raw_oob_verified\":true,\"stop_survives_usb_reset\":true}");
  return 0;
}
