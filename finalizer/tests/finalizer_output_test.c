#include "ax_finalizer_output.h"
#include "finalizer_admission_fixture.h"
#include "ax_sha256.h"
#include <assert.h>
#include <stdio.h>

static struct ax_finalizer_admission_fixture fixture;
static struct ax_finalizer_terminal_report report;
static uint8_t proof[1024];
static struct ax_finalizer_output output;
static struct anr_usb usb;
static uint8_t dma[4096];
static uint32_t regs[0x90000 / 4], tick, cleans, invalidations;
static int bad_mapping, stuck, cache_failure;
#define REG(a) regs[((a) - 0x80000000u) / 4u]
#define USB(a) (ANR_USB + (a))
static void fill(void* p, uint8_t value, size_t n) {
  uint8_t* b = p;
  while (n--)
    *b++ = value;
}
static void copy(void* destination, const void* source, size_t n) {
  uint8_t* d = destination;
  const uint8_t* s = source;
  while (n--)
    *d++ = *s++;
}
static uint32_t get(const uint8_t* p) {
  return p[0] | (uint32_t)p[1] << 8 | (uint32_t)p[2] << 16 | (uint32_t)p[3] << 24;
}
static void put(uint8_t* p, uint32_t value) {
  for (uint32_t i = 0; i < 4; ++i)
    p[i] = (uint8_t)(value >> (i * 8));
}
static void hash(const void* p, uint32_t n, uint8_t digest[32]) {
  struct ax_sha256 s;
  ax_sha256_begin(&s);
  ax_sha256_update(&s, p, n);
  ax_sha256_end(&s, digest);
}
static void initialize(void) {
  fill(&output, 0, sizeof output);
  fill(&usb, 0, sizeof usb);
  fill(&report, 0, sizeof report);
  fill(proof, 0, sizeof proof);
  fill(regs, 0, sizeof regs);
  fill(dma, 0, sizeof dma);
  bad_mapping = stuck = cache_failure = 0;
  tick = cleans = invalidations = 0;
  struct ax_removal_record r = {0};
  uint8_t capsule[576] = {0};
  r.generation = 12;
  r.phase = AX_REMOVAL_TERMINAL_SEALED;
  r.operation = 1;
  r.capture_sequence = r.boot_sequence = r.cursor = r.total = 1;
  fill(r.transaction, 0x41, 16);
  for (uint32_t i = 0; i < 12; ++i)
    fill(r.hash[i], (uint8_t)(i + 1), 32);
  assert(!ax_finalizer_admission_fixture(&fixture, &r, capsule, sizeof capsule));
  copy(report.magic, "AXFTERM2", 8);
  report.version = 2;
  report.bytes = 1024;
  report.stage = 7;
  report.member_count = 1;
  report.fs_owned = report.worker_owned = report.producer_owned = 1;
  hash(fixture.canonical, fixture.admission.package_bytes, report.admission_sha256);
  copy(report.code_sha256, r.hash[5], 32);
  copy(report.plan_sha256, r.hash[0], 32);
  copy(report.capsule_sha256, r.hash[7], 32);
  copy(report.inventory_sha256, r.hash[10], 32);
  assert(!ax_removal_encode(&r, report.sealed_record));
  copy(proof, "AXFCTL01", 8);
  put(proof + 8, 1);
  put(proof + 12, 1024);
  copy(proof + 16, r.transaction, 16);
  hash(report.sealed_record, 512, proof + 32);
  copy(proof + 64, report.sealed_record, 512);
  struct ax_sha256 controls;
  ax_sha256_begin(&controls);
  ax_sha256_update(&controls, "AXCTRL01", 8);
  for (uint32_t i = 0; i < 2; ++i) {
    uint8_t* c = proof + 576 + i * 224;
    static const char name[] = "AXUR0.DAT";
    for (uint32_t j = 0; j < 9; ++j)
      c[j * 2] = j == 4 ? (uint8_t)('0' + i) : (uint8_t)name[j];
    put(c + 20, 512);
    put(c + 24, 1);
    put(c + 28, 1);
    put(c + 32, i + 20);
    put(c + 36, 1);
    put(c + 40, i + 200);
    copy(c + 48, i ? "AXUR1   DAT" : "AXUR0   DAT", 11);
    c[48 + 26] = (uint8_t)(10 + i);
    put(c + 48 + 28, 512);
    put(c + 128, 10 + i);
    put(c + 132, 0x0fffffffu);
    copy(c + 136, proof + 32, 32);
    uint8_t index[4];
    put(index, i);
    ax_sha256_update(&controls, index, 4);
    ax_sha256_update(&controls, c + 24, 8);
    ax_sha256_update(&controls, c + 32, 48);
    ax_sha256_update(&controls, c + 128, 40);
  }
  ax_sha256_end(&controls, report.control_manifest_sha256);
  assert(!ax_finalizer_output_init(&output, &fixture.admission, &report, proof));
}
static uint32_t read_register(void* context, uint32_t address) {
  (void)context;
  assert(address >= 0x80000000u && address < 0x80090000u && !(address & 3));
  return address == ANR_TIMER ? ++tick : REG(address);
}
static void write_register(void* context, uint32_t address, uint32_t value) {
  (void)context;
  /* This compiled profile is USB only: every NAND, ICOLL, POWER and timer
   * write is rejected by the fixture rather than hidden behind a mock. */
  assert((address >= ANR_USB && address <= USB(0x1d0)) || address == 0x80040004u ||
         address == 0x8001c008u || address == ANR_USBPHY + 0x38u || address == ANR_USBPHY + 8u);
  if (address == USB(0x144) || address == USB(0x1ac) || address == USB(0x1bc))
    REG(address) &= ~value;
  else if (address == USB(0x140))
    REG(address) = value & ~2u;
  else if (address == USB(0x1b4)) {
    REG(address) = stuck ? value : 0;
    if (!stuck) {
      REG(USB(0x1b0)) &= ~value;
      REG(USB(0x1b8)) &= ~value;
    }
  } else if (address == USB(0x1b0)) {
    REG(address) |= value;
    REG(USB(0x1b8)) |= value;
  } else
    REG(address) = value;
}
static uint32_t physical(void* context, const void* p, uint32_t n) {
  (void)context;
  uintptr_t offset = (uintptr_t)p - (uintptr_t)&usb;
  if (bad_mapping || offset > 4096 || n > 4096 - offset)
    return 0;
  return 0x70000u + (uint32_t)offset;
}
static int cache(void* context, void* p, uint32_t n, uint32_t op) {
  (void)context;
  uintptr_t offset = (uintptr_t)p - (uintptr_t)&usb;
  assert(!(offset & 31u) && !(n & 31u) && offset <= 4096 && n <= 4096 - offset);
  if (cache_failure)
    return -1;
  if (op == ANR_CACHE_CLEAN) {
    /* The DMA-owned SETUP cache line can never be cleaned, even on reset. */
    assert(offset >= 64 || offset + n <= 32);
    copy(dma + offset, p, n);
    ++cleans;
  } else {
    assert(op == ANR_CACHE_INVALIDATE);
    copy(p, dma + offset, n);
    ++invalidations;
  }
  return 0;
}
static const struct anr_io io = {0, read_register, write_register, physical, cache};
static void setup(uint8_t type, uint8_t request, uint16_t value, uint16_t length) {
  put(dma + 40, type | (uint32_t)request << 8 | (uint32_t)value << 16);
  put(dma + 44, (uint32_t)length << 16);
  REG(USB(0x1ac)) |= 1;
  assert(!anr_usb_poll(&usb));
}
static void complete(uint32_t direction, const uint8_t* input, uint32_t actual) {
  uint32_t offset = (uint32_t)((uintptr_t)usb.td[direction] - (uintptr_t)&usb);
  uint32_t expected = get(dma + offset + 4) >> 16;
  assert(actual <= expected);
  if (input) {
    uint32_t target = get(dma + offset + 8) - 0x70000u;
    assert(target < 4096 && actual <= 4096 - target);
    copy(dma + target, input, actual);
  }
  put(dma + offset + 4, (expected - actual) << 16);
  uint32_t bit = direction ? 1u << 16 : 1;
  REG(USB(0x1b0)) &= ~bit;
  REG(USB(0x1b8)) &= ~bit;
  REG(USB(0x1bc)) |= bit;
  assert(!anr_usb_poll(&usb));
}
static void command(uint32_t op, uint32_t selector) {
  uint8_t request[ANR_USB_REQUEST_BYTES] = {1};
  put(request + 1, AX_FINALIZER_OUTPUT_MAGIC);
  put(request + 5, 0x10000u | op);
  put(request + 9, 1);
  put(request + 13, selector);
  put(request + 21, op == AX_OUTPUT_READ ? 1024 : 0);
  put(request + 29, anr_crc32(request + 1, 28));
  setup(0x21, 9, 0x301, ANR_USB_REQUEST_BYTES);
  complete(0, request, ANR_USB_REQUEST_BYTES);
  assert(!usb.response_delivered);
  complete(1, 0, 0);
  setup(0xa1, 1, 0x302, ANR_USB_RESPONSE_BYTES);
  assert(!usb.response_delivered);
  complete(1, 0, ANR_USB_RESPONSE_BYTES);
  assert(!usb.response_delivered);
  complete(0, 0, 0);
  assert(usb.response_delivered);
}
static void fixture_file(const char* path, const void* data, size_t bytes) {
  FILE* file = fopen(path, "wb");
  assert(file && fwrite(data, 1, bytes, file) == bytes && !fclose(file));
}
int main(int argc, char** argv) {
  if (argc == 5) {
    /* Explicit unit-test export. No backup, device or deployment authority. */
    initialize();
    fixture_file(argv[1], fixture.canonical, fixture.admission.package_bytes);
    fixture_file(argv[2], &report, sizeof report);
    fixture_file(argv[3], proof, sizeof proof);
    fixture_file(argv[4], output.info, sizeof output.info);
    return 0;
  }
  assert(argc == 1);
  initialize();
  assert(!anr_usb_init(&usb, &io, &output.reader));
  setup(0, 9, 1, 0);
  complete(1, 0, 0);
  command(AX_OUTPUT_READ, 0);
  assert((int32_t)get(usb.response + 13) == ANR_RANGE);
  command(AX_OUTPUT_INFO, 0);
  assert(!get(usb.response + 13) && get(usb.response + 21) == 192);
  command(AX_OUTPUT_READ, 0);
  assert(!get(usb.response + 13) && get(usb.response + 21) == 1024);
  assert(get(usb.response + 33 + 16) == 7);
  command(AX_OUTPUT_READ, 1);
  assert(!get(usb.response + 13) && output.reads == 2);
  for (uint32_t op = 4; op < 256; ++op) {
    command(op, 0);
    assert((int32_t)get(usb.response + 13) == ANR_BAD_OPERATION);
  }
  command(AX_OUTPUT_READ, 2);
  assert((int32_t)get(usb.response + 13) == ANR_RANGE);
  command(AX_OUTPUT_STOP, 0);
  assert(output.reader.stopped && output.stop_requested && usb.response_delivered);
  assert(ax_finalizer_output_stop_complete(&output, &usb));
  assert(!anr_usb_stop(&usb) && !REG(USB(0x158)) && !(REG(USB(0x140)) & 1));
  assert(cleans && invalidations);
  initialize();
  assert(!anr_usb_init(&usb, &io, &output.reader));
  setup(0, 9, 1, 0);
  complete(1, 0, 0);
  command(AX_OUTPUT_STOP, 0);
  assert(ax_finalizer_output_stop_complete(&output, &usb));
  command(AX_OUTPUT_INFO, 0);
  assert((int32_t)get(usb.response + 13) == ANR_STOPPED && usb.response_delivered);
  assert(!ax_finalizer_output_stop_complete(&output, &usb));
  initialize();
  assert(!anr_usb_init(&usb, &io, &output.reader));
  setup(0, 9, 1, 0);
  complete(1, 0, 0);
  command(AX_OUTPUT_INFO, 0);
  proof[900] ^= 1;
  command(AX_OUTPUT_READ, 1);
  assert((int32_t)get(usb.response + 13) == ANR_IO && output.reader.stopped &&
         !output.stop_requested);
  stuck = 1;
  assert(anr_usb_stop(&usb) && REG(USB(0x158)) == 0x70000u);
  initialize();
  bad_mapping = 1;
  assert(anr_usb_init(&usb, &io, &output.reader) && !REG(USB(0x140)));
  initialize();
  assert(!anr_usb_init(&usb, &io, &output.reader));
  cache_failure = 1;
  REG(USB(0x1ac)) = 1;
  assert(anr_usb_poll(&usb) && output.reader.stopped && !(REG(USB(0x140)) & 1));
  puts(
      "Terminal output: fixed evidence, separate DMA cache lines, STOP status completion, no NAND");
  return 0;
}
